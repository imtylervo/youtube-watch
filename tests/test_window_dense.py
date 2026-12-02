"""--from/--to (a time window) and --dense N (frames per second) (4.4.0).

Times in every output stay those of the full video. Unit tests for the parts, then the whole
extract-v3.sh on synthetic clips (a local file, and a link through a fake yt-dlp that honours
--download-sections the way the real one does: the clip starts at 0).
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from test_correctness import PipelineTest, make_clip

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"


def parse_time_fn():
    """The script's own parse_time() function, to call it from a tiny bash program."""
    source = (SCRIPTS / "extract-v3.sh").read_text()
    start = source.index("parse_time() {")
    return source[start:source.index("\n}\n", start) + 3]


def parse_time(value):
    r = subprocess.run(["bash", "-c", parse_time_fn() + 'parse_time "$1"', "_", value],
                       capture_output=True, text=True, timeout=10)
    return r.stdout.strip() if r.returncode == 0 else None


class ParseTimeTests(unittest.TestCase):
    def test_accepted_spellings(self):
        self.assertEqual(parse_time("30:00"), "1800")
        self.assertEqual(parse_time("1:02:03"), "3723")
        self.assertEqual(parse_time("01:02:03"), "3723")
        self.assertEqual(parse_time("90"), "90")
        self.assertEqual(parse_time("30:08"), "1808")     # 08 is not octal
        self.assertEqual(parse_time("0:09"), "9")
        self.assertEqual(parse_time("125:00"), "7500")    # minutes past an hour

    def test_refused_spellings(self):
        for bad in ("", "1:75", "1:2", "a:00", "-5", "1:00:60", "1.5", "1:00:00:00", ":30"):
            self.assertIsNone(parse_time(bad), bad)


class WindowTranscriptTests(unittest.TestCase):
    SCRIPT = SCRIPTS / "window-transcript.py"

    def run_it(self, text, *args):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "t.txt"
            src.write_text(text, encoding="utf-8")
            r = subprocess.run([sys.executable, str(self.SCRIPT), str(src), *args],
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout

    def test_keeps_only_the_window_with_full_video_times(self):
        text = "29:50  before\n30:00  first\n0:30:30  middle\n30:59  last\n31:00  after\n"
        out = self.run_it(text, "--from", "1800", "--to", "1860")
        self.assertEqual(out, "30:00  first\n30:30  middle\n30:59  last\n")

    def test_shift_turns_clip_times_into_full_video_times(self):
        # Whisper on the cut audio of 59:50-61:00 writes times from 00:00
        out = self.run_it("00:00  hello\n00:12  past the hour\n", "--from", "3590", "--to", "3660",
                          "--shift", "3590")
        self.assertEqual(out, "59:50  hello\n01:00:02  past the hour\n")

    def test_unpadded_youtube_api_times_and_plain_lines(self):
        out = self.run_it("1:05  one\nmore of one\n2:10  two\n", "--from", "60", "--to", "120")
        self.assertEqual(out, "01:05  one\n01:05  more of one\n")


class AnalyzerWindowTests(unittest.TestCase):
    def test_zones_cover_only_the_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp) / "t.txt"
            t.write_text("\n".join(f"{m:02d}:{s:02d}  words words words words" for m in range(30, 32)
                                   for s in range(0, 60, 5)), encoding="utf-8")
            plan_path = Path(tmp) / "plan.json"
            subprocess.run([sys.executable, str(SCRIPTS / "analyze-transcript.py"), str(t), "--out",
                            str(plan_path), "--duration", "3600", "--window", "1800", "1860"],
                           check=True, capture_output=True, text=True)
            plan = json.loads(plan_path.read_text())
        self.assertEqual(plan["window"], [1800, 1860])
        self.assertEqual(plan["duration_sec"], 3600)
        self.assertEqual(plan["zones"][0]["start_sec"], 1800)
        self.assertEqual(plan["zones"][-1]["end_sec"], 1860)
        # a 60 s window is sampled like a short clip (at least every 5 s), not like a 1-hour talk
        self.assertTrue(all(z["every_sec"] <= 5 for z in plan["zones"]), plan["zones"])


class IndexTimeTests(unittest.TestCase):
    def test_times_round_to_hundredths_and_never_spill(self):
        sys.path.insert(0, str(SCRIPTS))
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("efp", SCRIPTS / "extract-frames-from-plan.py")
            efp = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(efp)
        finally:
            sys.path.pop(0)
        self.assertEqual([efp.index_time(t) for t in (0, 1800, 1800.5, 61.25, 18.999, 59.996, 3700.333)],
                         ["00:00", "30:00", "30:00.5", "01:01.25", "00:19", "01:00", "61:40.33"])


class IndexFractionTests(unittest.TestCase):
    def test_build_understanding_reads_fractional_times(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "frame_index.txt").write_text("frame_0001.jpg\t30:00\tdense\nframe_0002.jpg\t30:00.5\tdense\n"
                                               "frame_0003.jpg\t30:01\tscene\n", encoding="utf-8")
            (d / "transcript.txt").write_text("30:00  hello there\n30:01  next\n", encoding="utf-8")
            out = subprocess.run([sys.executable, str(SCRIPTS / "build-understanding.py"), str(d)],
                                 check=True, capture_output=True, text=True).stdout
        self.assertIn("### [30:00.5] frame_0002.jpg (dense)", out)
        self.assertIn("### [30:01] frame_0003.jpg (scene)", out)


# Honours --download-sections "*FROM-TO" like the real yt-dlp: the clip starts at 0. Checked 2026-12-02:
# with 2026.10.21 against the full stream (clip time t is video time FROM + t, no drift); with
# 2026.11.23 against a second section starting at another second (the direct stream returned 403).
FAKE_YTDLP = r'''#!/usr/bin/env python3
import json, os, re, shutil, subprocess, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
if "--version" in args:
    print("2099.01.01"); sys.exit(0)
if "--print" in args:
    print("fakeid|NA|" + os.environ.get("FAKE_DURATION", "NA")); sys.exit(0)
if "--dump-single-json" in args:
    print('{"title": "fake"}'); sys.exit(0)
out = args[args.index("-o") + 1] if "-o" in args else None
if "--write-subs" in args:
    if os.environ.get("FAKE_VTT"):
        shutil.copy(os.environ["FAKE_VTT"], out.replace("%(ext)s", "en.vtt"))
    sys.exit(0)
if out:
    out = out.replace("%(ext)s", "mp4")
    if "--download-sections" in args:
        a, b = re.fullmatch(r"\*(\d+)-(\d+)", args[args.index("--download-sections") + 1]).groups()
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", a, "-i", os.environ["FAKE_MEDIA"],
                        "-t", str(int(b) - int(a)), out], check=True)
    else:
        shutil.copy(os.environ["FAKE_MEDIA"], out)
    sys.exit(0)
sys.exit(1)
'''


def mmss_to_sec(t):
    m = re.fullmatch(r"(\d+):(\d{2}(?:\.\d+)?)", t)
    return int(m.group(1)) * 60 + float(m.group(2))


class WindowPipelineTests(PipelineTest):
    def setUp(self):
        super().setUp()
        (self.root / "fakebin" / "yt-dlp").write_text(FAKE_YTDLP)

    def index(self, out):
        rows = [l.split("\t") for l in (out / "frame_index.txt").read_text().splitlines() if l.strip()]
        return [(r[0], mmss_to_sec(r[1]), r[2]) for r in rows]

    def test_local_file_window_dense_keeps_full_video_times(self):
        clip = make_clip(self.root / "talk.mp4", 30, source="testsrc=size=320x180:rate=10")
        r = self.run_script(clip, "--from", "0:10", "--to", "0:20", "--dense", "2",
                            YOUTUBE_WATCH_PYTHON=self.whisper_python())
        self.assertEqual(r.returncode, 0, r.log[-2000:])
        out = Path(r.results["OUT_DIR"])
        self.assertRegex(out.name, r"^talk-[0-9a-f]{8}_10s-20s$")
        frames = self.index(out)
        self.assertTrue(frames)
        self.assertTrue(all(10 <= t < 20 for _, t, _ in frames), frames)
        self.assertTrue(any(t != int(t) for _, t, _ in frames), "2 fps gives half seconds")
        # testsrc changes every frame, so at 2 fps about 20 frames survive the duplicate filter
        self.assertGreaterEqual(len(frames), 15)
        # Whisper heard only the 10 s window, and its times were moved to the full video's
        transcript = (out / "transcript.txt").read_text()
        self.assertIn("00:10  audio is 10.0 seconds long", transcript)
        self.assertIn("00:12  and this is the second spoken line", transcript)
        header = (out / "understanding.md").read_text()
        self.assertIn("**Window:** 00:10–00:20", header)
        self.assertTrue(clip.exists())

    def test_local_window_frame_matches_the_full_video_at_that_time(self):
        clip = make_clip(self.root / "clock.mp4", 30, source="testsrc=size=320x180:rate=10")
        r = self.run_script(clip, "--from", "12", "--to", "16", "--no-whisper", "--dense", "1")
        self.assertEqual(r.returncode, 0, r.log[-2000:])
        out = Path(r.results["OUT_DIR"])
        name, t, _ = self.index(out)[1]
        ref = self.root / "ref.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(clip),
                        "-frames:v", "1", str(ref)], check=True)
        diff = subprocess.run(["ffmpeg", "-loglevel", "info", "-i", str(out / "frames" / name), "-i", str(ref),
                               "-lavfi", "psnr", "-f", "null", "-"], capture_output=True, text=True).stderr
        self.assertRegex(diff, r"average:(inf|[3-9]\d)", f"frame at {t}s is another moment: {diff[-300:]}")

    def test_link_window_downloads_only_the_section_and_shifts_times(self):
        self.env["FAKE_MEDIA"] = str(make_clip(self.root / "full.mp4", 40))
        r = self.run_script("https://example.com/v/1", "--from", "20", "--to", "30", "--dense", "1",
                            FAKE_DURATION="40", YOUTUBE_WATCH_PYTHON=self.whisper_python())
        self.assertEqual(r.returncode, 0, r.log[-2000:])
        out = Path(r.results["OUT_DIR"])
        self.assertEqual(out.name, "fakeid_20s-30s")
        # video and audio downloads; subtitles come whole and are trimmed afterwards
        downloads = [c for c in self.calls() if "-o" in c and "--write-subs" not in c]
        self.assertEqual(len(downloads), 2, downloads)
        for call in downloads:
            self.assertEqual(call[call.index("--download-sections") + 1], "*20-30", call)
            self.assertLess(call.index("--download-sections"), call.index("--"))
        frames = self.index(out)
        self.assertTrue(frames and all(20 <= t < 30 for _, t, _ in frames), frames)
        self.assertIn("00:20  audio is 10.0 seconds long", (out / "transcript.txt").read_text())

    def test_window_folder_never_overwrites_the_full_run(self):
        self.env["FAKE_MEDIA"] = str(make_clip(self.root / "full.mp4", 12))
        full = self.run_script("https://example.com/v/1", "--no-whisper", FAKE_DURATION="12")
        part = self.run_script("https://example.com/v/1", "--no-whisper", "--from", "2", "--to", "6",
                               FAKE_DURATION="12")
        self.assertEqual(full.returncode, 0, full.log[-1500:])
        self.assertEqual(part.returncode, 0, part.log[-1500:])
        self.assertNotEqual(full.results["OUT_DIR"], part.results["OUT_DIR"])
        self.assertTrue((Path(full.results["OUT_DIR"]) / "understanding.md").exists())

    def cut_clip(self, name):
        """30 s: red until 17 s, then blue (one hard cut at 17 s)."""
        path = self.root / name
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                        "-f", "lavfi", "-i", "color=c=red:s=320x180:r=10:d=17",
                        "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=10:d=13",
                        "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p", str(path)], check=True)
        return path

    def assert_cut_at_17(self, out):
        scenes = [t for _, t, label in self.index(out) if label == "scene"]
        self.assertEqual(scenes, [17], self.index(out))

    def test_a_scene_change_in_a_local_window_keeps_its_time(self):
        r = self.run_script(self.cut_clip("cut.mp4"), "--no-whisper", "--from", "10", "--to", "25")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assert_cut_at_17(Path(r.results["OUT_DIR"]))

    def test_a_scene_change_in_a_downloaded_window_keeps_its_time(self):
        self.env["FAKE_MEDIA"] = str(self.cut_clip("cut.mp4"))
        r = self.run_script("https://example.com/v/1", "--no-whisper", "--from", "10", "--to", "25",
                            FAKE_DURATION="30")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assert_cut_at_17(Path(r.results["OUT_DIR"]))

    def test_a_kept_full_video_is_not_used_as_the_window(self):
        """--no-cleanup left the whole video in --out; a window run there must fetch the window."""
        self.env["FAKE_MEDIA"] = str(make_clip(self.root / "full.mp4", 30))
        out = self.root / "shared"
        r = self.run_script("https://example.com/v/1", "--no-whisper", "--no-cleanup", "--out", out,
                            FAKE_DURATION="30")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertTrue((out / "video.mp4").exists())
        r = self.run_script("https://example.com/v/1", "--no-whisper", "--from", "20", "--to", "24",
                            "--dense", "1", "--out", out, FAKE_DURATION="30")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertTrue([c for c in self.calls() if "--download-sections" in c])
        name, t, _ = self.index(out)[0]
        ref = self.root / "ref.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", self.env["FAKE_MEDIA"],
                        "-frames:v", "1", str(ref)], check=True)
        diff = subprocess.run(["ffmpeg", "-loglevel", "info", "-i", str(out / "frames" / name), "-i", str(ref),
                               "-lavfi", "psnr", "-f", "null", "-"], capture_output=True, text=True).stderr
        self.assertRegex(diff, r"average:(inf|[3-9]\d)", f"frame at {t}s is another moment: {diff[-300:]}")

    def test_to_defaults_to_the_end_and_is_clamped_to_it(self):
        self.env["FAKE_MEDIA"] = str(make_clip(self.root / "full.mp4", 12))
        r = self.run_script("https://example.com/v/1", "--no-whisper", "--from", "4", "--to", "99",
                            FAKE_DURATION="12")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertTrue(r.results["OUT_DIR"].endswith("fakeid_4s-12s"))

    def test_bad_windows_are_refused_before_any_download(self):
        self.env["FAKE_MEDIA"] = str(make_clip(self.root / "full.mp4", 4))
        for args, message in ((["--from", "1:75"], "--from"), (["--from", "10", "--to", "5"], "before"),
                              (["--from", "50"], "past the end"), (["--dense", "0"], "--dense"),
                              (["--dense", "x"], "--dense"), (["--dense", "11"], "--dense")):
            r = self.run_script("https://example.com/v/1", "--no-whisper", *args, FAKE_DURATION="40")
            self.assertEqual(r.returncode, 1, (args, r.log[-800:]))
            self.assertIn(message, r.stderr, args)
            self.assertFalse([c for c in self.calls() if "-o" in c], args)

    def test_dense_on_a_long_video_without_a_window_asks_for_one(self):
        self.env["FAKE_MEDIA"] = str(make_clip(self.root / "full.mp4", 4))
        r = self.run_script("https://example.com/v/1", "--no-whisper", "--dense", "2", FAKE_DURATION="700")
        self.assertEqual(r.returncode, 1, r.log[-800:])
        self.assertIn("--from/--to", r.stderr)
        self.assertIn("1400 frames", r.stderr)
        self.assertFalse([c for c in self.calls() if "-o" in c])
        # with --max-frames the user has chosen a budget: go on
        r = self.run_script("https://example.com/v/1", "--no-whisper", "--dense", "2", "--max-frames", "20",
                            FAKE_DURATION="700")
        self.assertEqual(r.returncode, 0, r.log[-1500:])

    def test_dense_over_budget_says_it_was_thinned(self):
        clip = make_clip(self.root / "busy.mp4", 30)
        r = self.run_script(clip, "--no-whisper", "--dense", "4", "--max-frames", "20")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertLessEqual(int(r.results["FRAME_COUNT"]), 20)
        self.assertIn("--max-frames 20", r.stderr)


if __name__ == "__main__":
    unittest.main()
