"""Tier C with tinyasr: used when installed for the language, with Whisper behind it.

The whole extract-v3.sh runs with a stand-in tinyasr-txt (the real one has its own Rust tests).
"""
import json
import subprocess
import sys
import unittest

from test_correctness import PipelineTest, make_clip

# Logs its arguments; FAKE_TINYASR picks what it does with the audio.
FAKE_TINYASR = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
mode = os.environ.get("FAKE_TINYASR", "ok")
if "--check" in args:
    sys.exit(1 if mode == "no-pack" else 0)
with open(os.environ["FAKE_TINYASR_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
if mode == "crash":
    sys.exit("simulated crash")
text = "" if mode == "silent" else "00:01  Mình dùng Claude Code để viết một cái agent.\n00:06  Bạn mở terminal rồi gõ claude là xong.\n"
open(args[args.index("--out") + 1], "w", encoding="utf-8").write(text)
'''


class TinyasrTests(PipelineTest):
    def setUp(self):
        super().setUp()
        tool = self.home / ".local/share/youtube-watch/tinyasr/bin/tinyasr-txt"
        tool.parent.mkdir(parents=True)
        tool.write_text(FAKE_TINYASR, encoding="utf-8")
        tool.chmod(0o755)
        self.tool_log = self.root / "tinyasr-calls"
        self.out = self.root / "out"
        # no faster_whisper here, unless a test passes whisper_python()
        venv = self.root / "plain-venv"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
        self.plain_python = str(venv / "bin" / "python")

    def watch(self, mode="ok", *args, python=None):
        clip = make_clip(self.root / "talk.mp4", 12)
        return self.run_script(clip, "--out", self.out, *args, FAKE_TINYASR=mode,
                               FAKE_TINYASR_LOG=str(self.tool_log),
                               YOUTUBE_WATCH_PYTHON=python or self.plain_python)

    def tool_calls(self):
        return [json.loads(line) for line in self.tool_log.read_text().splitlines()] if self.tool_log.exists() else []

    def test_it_makes_the_transcript_without_whisper_installed(self):
        r = self.watch()
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "tinyasr", r.log[-1500:])
        self.assertEqual((self.out / "transcript.source").read_text().strip(), "tinyasr")
        self.assertIn("Claude Code", (self.out / "transcript.txt").read_text(encoding="utf-8"))

    def test_the_vocabulary_hint_reaches_it(self):
        r = self.watch("ok", "--vocab", "Godot, Huế")
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "tinyasr+vocab", r.log[-1500:])
        call = self.tool_calls()[0]
        self.assertEqual(call[call.index("--prompt") + 1], "Godot, Huế")

    def test_a_crash_without_whisper_is_a_failure_not_silence(self):
        r = self.watch("crash")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "whisper-failed")
        self.assertNotIn("found no speech", r.log)
        self.assertFalse((self.out / "transcript.whisper-rejected.txt").exists())

    def test_no_speech_is_reported_as_music_or_sound_only(self):
        r = self.watch("silent")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertIn("tinyasr found no speech", r.log)
        self.assertTrue((self.out / "transcript.whisper-rejected.txt").exists())

    def test_whisper_takes_over_after_a_crash(self):
        r = self.watch("crash", python=self.whisper_python())
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "faster-whisper-large-v3-turbo", r.log[-1500:])
        self.assertEqual(len(self.tool_calls()), 1)

    def test_whisper_is_used_for_a_language_without_a_pack(self):
        r = self.watch("no-pack", python=self.whisper_python())
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "faster-whisper-large-v3-turbo", r.log[-1500:])
        self.assertEqual(self.tool_calls(), [])

    def test_an_explicit_whisper_model_means_whisper(self):
        r = self.watch("ok", "--whisper-model", "small", python=self.whisper_python())
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "faster-whisper-small", r.log[-1500:])
        self.assertEqual(self.tool_calls(), [])


if __name__ == "__main__":
    unittest.main()
