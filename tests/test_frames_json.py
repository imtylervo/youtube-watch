"""frames.json: a run's results as data, without parsing Markdown (4.5.0)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_correctness import PipelineTest, make_clip
from test_comments_resume import FAKE_FASTER_WHISPER, FAKE_YTDLP
from test_library import make_run

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "make-frames-json.py"

SETTINGS = ["id=abc", "url=https://example.com/v/1", "quality=high", "max_frames=300", "from=", "to=",
            "dense=", "ocr=1", "whisper=1", "whisper_model=base", "prefer_whisper=0", "vocab=Secret Name",
            "yt_dlp_args=deadbeef", "skill_version=9.9.9", "local_file=/home/someone/private/clip.mp4|1|2"]


def build(d, *extra, settings=SETTINGS):
    return subprocess.run([sys.executable, str(SCRIPT), str(d), "--video-id", "abc", "--duration", "40",
                           "--resolution", "320x180", *extra, *settings], capture_output=True, text=True, timeout=60)


def load(d):
    return json.loads((Path(d) / "frames.json").read_text(encoding="utf-8"))


class FramesJsonTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = make_run(self._t.name, "abc",
                          [(0, "intro line"), (4, "still the first frame"), (12, "second frame speech"),
                           (31, "near the end")],
                          ocr={"frame_0002.jpg": "slide text with enough characters"},
                          title="A talk about zebras", frame_times=(0, 10, 20, 30))
        (self.d / "transcript.source").write_text("youtube-api\n")
        (self.d / "frame_index.txt").write_text(
            "frame_0001.jpg\t00:00\tnormal\nframe_0002.jpg\t00:10\tdense\n"
            "frame_0003.jpg\t00:20\tscene\nframe_0004.jpg\t00:30\tnormal")
        (self.d / "sheets").mkdir()
        (self.d / "sheets" / "sheet_01.jpg").write_bytes(b"jpg")
        (self.d / "sheets" / "index.txt").write_text("sheet_01.jpg\t0001-0003\t00:00 00:10 00:20\n")

    def test_one_entry_per_frame_with_speech_ocr_sheet_and_label(self):
        r = build(self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = load(self.d)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual([f["file"] for f in data["frames"]], [f"frames/frame_000{i}.jpg" for i in (1, 2, 3, 4)])
        self.assertEqual([f["t"] for f in data["frames"]], [0, 10, 20, 30])
        self.assertEqual([f["label"] for f in data["frames"]], ["normal", "dense", "scene", "normal"])
        first, second, third, fourth = data["frames"]
        self.assertEqual(first["speech"], "intro line still the first frame")   # until the next frame
        self.assertEqual(second["speech"], "second frame speech")
        self.assertEqual(third["speech"], "")
        self.assertEqual(fourth["speech"], "near the end")
        self.assertEqual(second["ocr"], "slide text with enough characters")
        self.assertEqual(first["ocr"], "")
        self.assertEqual([f["sheet"] for f in data["frames"]], ["sheets/sheet_01.jpg"] * 3 + [None])
        self.assertTrue(all(f["section"] is None for f in data["frames"]))      # a short video has no sections

    def test_top_block_has_video_source_and_only_the_chosen_settings(self):
        build(self.d)
        data = load(self.d)
        self.assertEqual(data["video"]["id"], "abc")
        self.assertEqual(data["video"]["title"], "A talk about zebras")
        self.assertEqual(data["video"]["duration_sec"], 40)
        self.assertEqual(data["video"]["url"], None)          # meta.json had no webpage_url
        self.assertEqual(data["video"]["window"], None)
        self.assertEqual(data["transcript_source"], "youtube-api")
        self.assertEqual(data["settings"], {"quality": "high", "max_frames": 300, "from_sec": None, "to_sec": None,
                                            "dense": None, "ocr": True, "whisper": True, "whisper_model": "base",
                                            "prefer_whisper": False, "resolution": "320x180",
                                            "skill_version": "9.9.9"})
        text = (self.d / "frames.json").read_text(encoding="utf-8")
        for private in ("Secret Name", "deadbeef", "/home/someone", "example.com"):
            self.assertNotIn(private, text)

    def test_no_cookie_key_even_when_meta_json_has_one(self):
        meta = {"id": "abc", "title": "t", "webpage_url": "https://example.com/watch?v=abc",
                "cookies": "SID=secret", "formats": [{"cookies": "SID=secret"}], "http_headers": {"Cookie": "x"}}
        (self.d / "meta.json").write_text(json.dumps(meta))
        build(self.d)
        text = (self.d / "frames.json").read_text(encoding="utf-8")
        self.assertNotIn("secret", text)
        self.assertNotIn("ookie", text)
        self.assertEqual(load(self.d)["video"]["url"], "https://example.com/watch?v=abc")

    def test_window_run_keeps_full_video_times_and_names_the_window(self):
        settings = [s for s in SETTINGS if not s.startswith(("from=", "to="))] + ["from=10", "to=30"]
        self.assertEqual(build(self.d, settings=settings).returncode, 0)
        data = load(self.d)
        self.assertEqual(data["video"]["window"], {"from_sec": 10, "to_sec": 30})
        self.assertEqual((data["settings"]["from_sec"], data["settings"]["to_sec"]), (10, 30))
        self.assertEqual([f["t"] for f in data["frames"]], [0, 10, 20, 30])     # the folder's own times, untouched

    def test_fractional_dense_times_stay_numbers(self):
        (self.d / "frame_index.txt").write_text("frame_0001.jpg\t00:30.5\tdense\nframe_0002.jpg\t01:05\tnormal")
        build(self.d)
        self.assertEqual([f["t"] for f in load(self.d)["frames"]], [30.5, 65])

    def test_sections_name_the_file_holding_each_frame(self):
        (self.d / "sections").mkdir()
        (self.d / "sections" / "section_01.md").write_text(
            "# One [00:00–00:15]\n\n### [00:00] frame_0001.jpg\n[00:00] intro line\n\n### [00:10] frame_0002.jpg (dense)\n")
        (self.d / "sections" / "section_02.md").write_text("# Two [00:20–00:40]\n\n### [00:20] frame_0003.jpg (scene)\n")
        build(self.d)
        self.assertEqual([f["section"] for f in load(self.d)["frames"]],
                         ["sections/section_01.md", "sections/section_01.md", "sections/section_02.md", None])

    def test_a_frame_whose_file_is_gone_is_left_out_and_every_listed_file_exists(self):
        (self.d / "frames" / "frame_0003.jpg").unlink()
        build(self.d)
        data = load(self.d)
        self.assertEqual(len(data["frames"]), 3)
        for f in data["frames"]:
            self.assertTrue((self.d / f["file"]).is_file(), f["file"])

    def test_it_is_valid_json_with_text_that_needs_escaping(self):
        (self.d / "transcript.txt").write_text('00:00  he said "hi" \\ and\ttabbed — «x» 日本語\n', encoding="utf-8")
        build(self.d)
        self.assertIn('he said "hi"', load(self.d)["frames"][0]["speech"])
        subprocess.run([sys.executable, "-m", "json.tool", str(self.d / "frames.json")], check=True,
                       capture_output=True)

    def test_without_sheets_or_transcript_it_still_writes(self):
        for p in (self.d / "sheets").iterdir():
            p.unlink()
        (self.d / "sheets").rmdir()
        (self.d / "transcript.txt").unlink()
        (self.d / "transcript.source").unlink()
        self.assertEqual(build(self.d).returncode, 0)
        data = load(self.d)
        self.assertTrue(all(f["sheet"] is None and f["speech"] == "" for f in data["frames"]))
        self.assertEqual(data["transcript_source"], "none")

    def test_a_folder_without_frames_is_an_error_and_writes_nothing(self):
        (self.d / "frame_index.txt").unlink()
        r = build(self.d)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.d / "frames.json").exists())
        self.assertFalse((self.d / "frames.json.part").exists())


class PipelineFramesJsonTests(PipelineTest):
    def setUp(self):
        super().setUp()
        (self.root / "fakebin" / "yt-dlp").write_text(FAKE_YTDLP)
        self.env["FAKE_MEDIA"] = str(make_clip(self.root / "clip.mp4", 12))
        self.env["FAKE_DURATION"] = "12"
        self.env["FAKE_ID"] = "fakeid"
        self.env["FAKE_WHISPER_RUNS"] = str(self.root / "whisper-runs")
        venv = self.root / "whisper-venv4"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(venv)], check=True)
        site = subprocess.run([str(venv / "bin" / "python"), "-c",
                               "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                              check=True, capture_output=True, text=True).stdout.strip()
        (Path(site) / "faster_whisper").mkdir()
        (Path(site) / "faster_whisper" / "__init__.py").write_text(FAKE_FASTER_WHISPER)
        self.py = str(venv / "bin" / "python")

    def watch(self, *args, **env):
        return self.run_script("https://example.com/v/1", "--prefer-whisper", *args,
                               YOUTUBE_WATCH_PYTHON=self.py, **env)

    def test_every_run_writes_a_valid_frames_json_and_a_rerun_rebuilds_it(self):
        r = self.watch()
        self.assertEqual(r.returncode, 0, r.log[-2000:])
        out = Path(r.results["OUT_DIR"])
        data = load(out)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["video"]["id"], "fakeid")
        self.assertEqual(data["video"]["duration_sec"], 12)
        self.assertEqual(data["transcript_source"], "faster-whisper-large-v3-turbo")
        self.assertEqual(len(data["frames"]), int(r.results["FRAME_COUNT"]))
        self.assertTrue(all((out / f["file"]).is_file() for f in data["frames"]))
        self.assertTrue(all(f["sheet"] for f in data["frames"]))
        self.assertIn("first spoken line", " ".join(f["speech"] for f in data["frames"]))
        subprocess.run([sys.executable, "-m", "json.tool", str(out / "frames.json")], check=True, capture_output=True)
        (out / "frames.json").unlink()
        r2 = self.watch()
        self.assertIn("reusing", r2.log)
        self.assertEqual(load(out), data)

    def test_window_run_has_full_video_times_and_the_window(self):
        r = self.watch("--from", "2", "--to", "9")
        self.assertEqual(r.returncode, 0, r.log[-2000:])
        data = load(r.results["OUT_DIR"])
        self.assertEqual(data["video"]["window"], {"from_sec": 2, "to_sec": 9})
        self.assertGreaterEqual(min(f["t"] for f in data["frames"]), 2)
        self.assertLessEqual(max(f["t"] for f in data["frames"]), 9)


if __name__ == "__main__":
    unittest.main()
