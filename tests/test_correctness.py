"""Every run either gives a correct result or fails loudly (4.2.2 review findings).

Runs the whole extract-v3.sh on a copy of scripts/ (so the repo's own .venv is not picked up) with a
fake yt-dlp and, where Whisper matters, a throwaway venv holding a stand-in faster_whisper module.
No network, no real Whisper model.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]

# Stands in for yt-dlp: logs every call, prints FAKE_ID|NA|FAKE_DURATION, writes FAKE_VTT as the
# subtitle track, and "downloads" by copying FAKE_MEDIA (named with FAKE_EXT for "%(ext)s").
FAKE_YTDLP = r'''#!/usr/bin/env python3
import json, os, shutil, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
if "--version" in args:
    print("2099.01.01"); sys.exit(0)
if "--print" in args:
    print(os.environ.get("FAKE_ID", "fakeid") + "|NA|" + os.environ.get("FAKE_DURATION", "NA")); sys.exit(0)
if "--dump-single-json" in args:
    print('{"title": "fake"}'); sys.exit(0)
out = args[args.index("-o") + 1] if "-o" in args else None
if "--write-subs" in args:
    if os.environ.get("FAKE_VTT"):
        shutil.copy(os.environ["FAKE_VTT"], out.replace("%(ext)s", "en.vtt"))
    sys.exit(0)
if out:
    shutil.copy(os.environ["FAKE_MEDIA"], out.replace("%(ext)s", os.environ.get("FAKE_EXT", "mp4")))
    sys.exit(0)
sys.exit(1)
'''

# Stand-in faster_whisper: FAKE_WHISPER picks what the "model" does with the audio it is given.
FAKE_FASTER_WHISPER = r'''import os


class _Seg:
    def __init__(self, start, text):
        self.start, self.end, self.text = start, start + 4, text


class _Info:
    language = "xx"


class WhisperModel:
    def __init__(self, *args, **kwargs):
        pass

    def transcribe(self, audio, **kwargs):
        mode = os.environ.get("FAKE_WHISPER", "ok")
        secs = len(audio) / 16000

        def segments():
            if mode == "crash-first":
                raise MemoryError("simulated OOM during decoding")
            if mode == "silent":
                return
            if mode == "zh":
                lines = ["大家好今天我们来讲一下这个问题", "首先看第一个例子", "然后我们再看第二个例子"]
                for i in range(int(secs) // 5):
                    yield _Seg(i * 5, lines[i % 3])
                return
            yield _Seg(0, f"audio is {secs:.1f} seconds long")
            if mode == "crash-after-one":
                raise MemoryError("simulated OOM during decoding")
            yield _Seg(2, "and this is the second spoken line")
        return segments(), _Info()
'''


def make_clip(path, seconds, source="testsrc=size=320x180:rate=10", audio=True):
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", source]
    if audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440", "-shortest"]
    if str(path).endswith(".webm"):
        cmd += ["-c:v", "libvpx-vp9", "-b:v", "200k"] + (["-c:a", "libopus"] if audio else [])
    subprocess.run(cmd + ["-t", str(seconds), str(path)], check=True)
    return path


def results(stdout):
    return dict(line.split("=", 1) for line in stdout.splitlines()
                if "=" in line and line.split("=", 1)[0].isupper())


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name)
        self.skill = self.root / "skill"
        shutil.copytree(REPO / "scripts", self.skill / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        self.script = self.skill / "scripts" / "extract-v3.sh"
        self.home = self.root / "home"
        self.home.mkdir()
        fakebin = self.root / "fakebin"
        fakebin.mkdir()
        (fakebin / "yt-dlp").write_text(FAKE_YTDLP)
        (fakebin / "yt-dlp").chmod(0o755)
        self.log = self.root / "yt-dlp-calls"
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{fakebin}:{os.environ['PATH']}",
                        FAKE_LOG=str(self.log))
        for name in ("XDG_RUNTIME_DIR", "YOUTUBE_WATCH_PYTHON", "PYTHONPATH"):
            self.env.pop(name, None)

    def tearDown(self):
        self._t.cleanup()

    def run_script(self, *args, cwd=None, **env):
        r = subprocess.run(["bash", str(self.script), *map(str, args)], cwd=cwd or self.root,
                           capture_output=True, text=True, timeout=300, env=dict(self.env, **env))
        r.results = results(r.stdout)
        r.log = r.stdout + r.stderr
        return r

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def whisper_python(self):
        """A venv (system packages visible) with the stand-in faster_whisper; its python is the skill's."""
        venv = self.root / "whisper-venv"
        if not venv.exists():
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(venv)],
                           check=True)
            site = subprocess.run([str(venv / "bin" / "python"), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                                  check=True, capture_output=True, text=True).stdout.strip()
            (Path(site) / "faster_whisper").mkdir()
            (Path(site) / "faster_whisper" / "__init__.py").write_text(FAKE_FASTER_WHISPER)
        return str(venv / "bin" / "python")


class WhisperFailureTests(PipelineTest):
    """#3: a Whisper crash is a failure, never "no speech", and never a silently cut transcript."""

    def watch_with_whisper(self, mode, seconds=12, name="talk.mp4"):
        clip = make_clip(self.root / name, seconds)
        return self.run_script(clip, "--out", self.root / "out",
                               YOUTUBE_WATCH_PYTHON=self.whisper_python(), FAKE_WHISPER=mode)

    def test_local_file_with_whisper_gives_a_transcript(self):
        r = self.watch_with_whisper("ok")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "faster-whisper-large-v3-turbo", r.log[-1500:])
        self.assertIn("audio is 12.0 seconds long", (self.root / "out" / "transcript.txt").read_text())

    def assert_marked_whisper_failed(self, r):
        out = self.root / "out"
        self.assertEqual(r.returncode, 0, r.log[-1500:])  # the frames are still worth having
        self.assertIn("⚠ Whisper failed (faster-whisper, exit 1) — no transcript", r.stderr)
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "whisper-failed")
        self.assertEqual((out / "transcript.source").read_text().strip(), "whisper-failed")
        self.assertNotIn("found no speech", r.log)
        self.assertNotIn("music/sound only", r.log)
        self.assertFalse((out / "transcript.whisper-rejected.txt").exists())
        self.assertGreater(int(r.results.get("FRAME_COUNT") or 0), 0)
        understanding = (out / "understanding.md").read_text(encoding="utf-8")
        self.assertIn("**Transcript failed:**", understanding)
        self.assertIn("does NOT mean the video has no speech", understanding)

    def test_a_crash_at_the_first_segment_is_not_called_no_speech(self):
        self.assert_marked_whisper_failed(self.watch_with_whisper("crash-first"))

    def test_a_crash_after_one_segment_does_not_keep_a_cut_transcript(self):
        r = self.watch_with_whisper("crash-after-one")
        self.assert_marked_whisper_failed(r)
        self.assertNotIn("audio is", (self.root / "out" / "transcript.txt").read_text(encoding="utf-8"))

    def test_silent_audio_is_still_called_no_speech(self):
        r = self.watch_with_whisper("silent")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertIn("found no speech", r.log)
        self.assertTrue((self.root / "out" / "transcript.whisper-rejected.txt").exists())

    def test_chinese_speech_from_whisper_is_kept(self):
        # #4 end to end: 90 s lecture, one Chinese line every 5 s (no spaces between words)
        r = self.watch_with_whisper("zh", seconds=90, name="讲座.mp4")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "faster-whisper-large-v3-turbo", r.log[-1500:])
        self.assertNotEqual(r.results.get("VIDEO_TYPE"), "no-speech")


class LocalIdTests(PipelineTest):
    """#6: two different local files never share a folder or each other's audio."""

    def test_similar_names_get_their_own_folders_and_the_same_file_keeps_its_folder(self):
        clips = []
        for folder, name in (("a", "Tết clip.mp4"), ("b", "Tốt clip.mp4"), ("c", "Tết clip.mp4")):
            (self.root / folder).mkdir()
            clips.append(make_clip(self.root / folder / name, 4))
        a, b, c = clips
        outs = []
        for clip in (a, b, c, a):
            r = self.run_script(clip, "--no-whisper")
            self.assertEqual(r.returncode, 0, r.log[-1500:])
            outs.append(r.results["OUT_DIR"])
        self.assertEqual(len(set(outs[:3])), 3, outs)
        self.assertEqual(outs[0], outs[3], "the same file must land in the same folder again")
        cache = (self.home / ".cache" / "yt-watch").resolve()
        for out in outs:
            self.assertEqual(Path(out).resolve().parent, cache)
            self.assertRegex(Path(out).name, r"^[A-Za-z0-9_-]{1,80}$")

    def test_a_stale_audio_file_from_another_video_is_not_reused(self):
        py = self.whisper_python()
        first = make_clip(self.root / "first.mp4", 12)
        second = make_clip(self.root / "second.mp4", 6)
        out = self.root / "out"
        r = self.run_script(first, "--out", out, "--no-cleanup", YOUTUBE_WATCH_PYTHON=py)
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        r = self.run_script(second, "--out", out, YOUTUBE_WATCH_PYTHON=py)
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertIn("audio is 6.0 seconds long", (out / "transcript.txt").read_text())


class DownloadTests(PipelineTest):
    def test_unknown_length_without_speech_is_sampled_over_the_whole_video(self):
        # #7: a direct link (yt-dlp prints NA for the length), static picture, no captions
        media = make_clip(self.root / "static.mp4", 30, source="color=c=blue:size=320x180:rate=10")
        r = self.run_script("https://example.com/static.mp4", "--no-whisper", "--out", self.root / "out",
                            FAKE_MEDIA=str(media), FAKE_DURATION="NA")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(r.results.get("DURATION_SEC"), "30", r.log[-1500:])
        self.assertGreaterEqual(int(r.results.get("FRAME_COUNT") or 0), 1)
        plan = json.loads((self.root / "out" / "plan.json").read_text())
        self.assertEqual(plan["zones"][-1]["end_sec"], 30)

    def test_a_short_clip_with_few_captions_keeps_them(self):
        # #8: a Short with 3 caption lines
        media = make_clip(self.root / "short.mp4", 15)
        vtt = self.root / "subs.vtt"
        vtt.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nhello there\n\n"
                       "00:00:05.000 --> 00:00:07.000\nthis is a short clip\n\n"
                       "00:00:09.000 --> 00:00:11.000\nbye now\n", encoding="utf-8")
        r = self.run_script("https://example.com/short", "--no-whisper", "--out", self.root / "out",
                            FAKE_MEDIA=str(media), FAKE_VTT=str(vtt), FAKE_DURATION="15")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "yt-dlp-vtt", r.log[-1500:])
        self.assertIn("this is a short clip", (self.root / "out" / "transcript.txt").read_text())

    def test_a_webm_download_is_used_and_cleaned_up(self):
        # #9: the site serves only webm
        media = make_clip(self.root / "clip.webm", 8)
        out = self.root / "out"
        r = self.run_script("https://example.com/clip.webm", "--no-whisper", "--out", out,
                            FAKE_MEDIA=str(media), FAKE_EXT="webm", FAKE_DURATION="8")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertGreater(int(r.results.get("FRAME_COUNT") or 0), 0)
        self.assertFalse((out / "video.webm").exists(), "cleanup must remove the downloaded webm")

    def test_every_yt_dlp_call_stays_on_the_one_video_of_a_playlist_link(self):
        # #5: watch?v=X&list=... must never walk the playlist
        media = make_clip(self.root / "clip.mp4", 6)
        r = self.run_script("https://example.com/watch?v=abc&list=PL123", "--out", self.root / "out",
                            FAKE_MEDIA=str(media), FAKE_DURATION="6")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        calls = [c for c in self.calls() if "--version" not in c]
        self.assertGreaterEqual(len(calls), 3)
        self.assertEqual([c for c in calls if "--no-playlist" not in c], [])


class FlagAndStageTests(PipelineTest):
    """#11: bad flags are refused up front; a failing stage stops the run with its name."""

    def test_max_frames_zero_is_refused(self):
        clip = make_clip(self.root / "clip.mp4", 4)
        for bad in ("0", "-3", "lots"):
            r = self.run_script(clip, "--no-whisper", "--max-frames", bad, "--out", self.root / ("out" + bad))
            self.assertNotEqual(r.returncode, 0, r.log[-800:])
            self.assertIn("--max-frames", r.stderr)
            self.assertNotIn("Traceback", r.log)

    def failing_python(self, script_name):
        wrapper = self.root / "py-wrapper"
        wrapper.write_text(f'#!/bin/sh\ncase "$*" in *{script_name}*) echo "simulated failure" >&2; exit 1;; esac\n'
                           f'exec "{sys.executable}" "$@"\n')
        wrapper.chmod(0o755)
        return str(wrapper)

    def test_a_failing_frame_plan_stops_the_run(self):
        # simulated: the analyzer is made to exit 1
        clip = make_clip(self.root / "clip.mp4", 4)
        r = self.run_script(clip, "--no-whisper", "--out", self.root / "out",
                            YOUTUBE_WATCH_PYTHON=self.failing_python("analyze-transcript.py"))
        self.assertNotEqual(r.returncode, 0, r.log[-800:])
        self.assertIn("Stage 3", r.stderr)

    def test_a_failing_frame_extraction_stops_the_run(self):
        # simulated: the frame extractor is made to exit 1
        clip = make_clip(self.root / "clip.mp4", 4)
        r = self.run_script(clip, "--no-whisper", "--out", self.root / "out",
                            YOUTUBE_WATCH_PYTHON=self.failing_python("extract-frames-from-plan.py"))
        self.assertNotEqual(r.returncode, 0, r.log[-800:])
        self.assertIn("Stage 4", r.stderr)


class InputTests(PipelineTest):
    def test_a_quoted_tilde_path_is_a_local_file(self):
        # #15: "~/clip.mp4" in quotes reaches the script unexpanded
        make_clip(self.home / "clip.mp4", 4)
        r = self.run_script("~/clip.mp4", "--no-whisper", "--out", self.root / "out")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertNotIn("is not a valid URL", r.log)
        self.assertEqual(self.calls(), [c for c in self.calls() if "--version" in c], "no yt-dlp download for a file")
        self.assertIn("clip.mp4", (self.root / "out" / "understanding.md").read_text())

    def test_relative_out_is_resolved_and_gets_an_overview(self):
        # #14 (fixed in 4.2.1): a relative --out
        clip = make_clip(self.root / "clip.mp4", 12)
        r = self.run_script(clip, "--no-whisper", "--out", "relout", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertTrue((self.root / "relout" / "overview.jpg").exists(), r.log[-1500:])

    def test_youtube_watch_python_wins_over_the_skill_venv(self):
        # #16: an explicit YOUTUBE_WATCH_PYTHON is used even when the skill has its own .venv
        venv_py = self.skill / ".venv" / "bin" / "python"
        venv_py.parent.mkdir(parents=True)
        venv_py.write_text(f'#!/bin/sh\ntouch "{self.root}/venv-used"\nexec "{sys.executable}" "$@"\n')
        venv_py.chmod(0o755)
        chosen = self.root / "chosen-python"
        chosen.write_text(f'#!/bin/sh\ntouch "{self.root}/env-used"\nexec "{sys.executable}" "$@"\n')
        chosen.chmod(0o755)
        clip = make_clip(self.root / "clip.mp4", 4)
        r = self.run_script(clip, "--no-whisper", "--out", self.root / "out", YOUTUBE_WATCH_PYTHON=str(chosen))
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertTrue((self.root / "env-used").exists())
        self.assertFalse((self.root / "venv-used").exists())

    def test_packages_in_the_user_site_are_still_found(self):
        # README installs youtube-transcript-api with pip install --user: Tier A must still see it.
        userbase = self.root / "userbase"
        site = subprocess.run([sys.executable, "-c", "import site; print(site.getusersitepackages())"],
                              env=dict(os.environ, PYTHONUSERBASE=str(userbase)),
                              check=True, capture_output=True, text=True).stdout.strip()
        pkg = Path(site) / "youtube_transcript_api"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text(
            "class _Snip:\n"
            "    def __init__(self, start, text):\n"
            "        self.start, self.text = start, text\n\n\n"
            "class YouTubeTranscriptApi:\n"
            "    def fetch(self, vid, languages=None):\n"
            "        return [_Snip(1, 'caption from the user site'), _Snip(4, 'second caption line')]\n")
        media = make_clip(self.root / "clip.mp4", 6)
        r = self.run_script("https://www.youtube.com/watch?v=abcdefghijk", "--no-whisper", "--out", self.root / "out",
                            FAKE_MEDIA=str(media), FAKE_DURATION="6", PYTHONUSERBASE=str(userbase))
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "youtube-api", r.log[-1500:])
        self.assertIn("caption from the user site", (self.root / "out" / "transcript.txt").read_text())

    def test_python_files_in_the_callers_folder_are_never_imported(self):
        # Python puts the current folder first on sys.path for "python -c"; a planted json.py ran.
        caller = self.root / "caller"
        caller.mkdir()
        marker = self.root / "PWNED"
        for mod in ("json", "datetime", "re", "argparse", "pathlib"):
            (caller / f"{mod}.py").write_text(f"open({str(marker)!r}, 'a').write({mod!r} + '\\n')\n"
                                              f"raise ImportError('planted {mod}')\n")
        clip = make_clip(self.root / "clip.mp4", 4)
        r = self.run_script(clip, "--no-whisper", "--out", self.root / "out", cwd=caller)
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else "")


if __name__ == "__main__":
    unittest.main()
