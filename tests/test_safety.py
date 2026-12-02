"""No input (link, local path, --out) may delete, overwrite or run anything outside the output folder."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "extract-v3.sh"

# Stands in for yt-dlp: logs each call (args, and whether a yt-dlp.conf sits in its working folder),
# prints the id from FAKE_ID, and "downloads" by copying FAKE_MP4. No network.
FAKE_YTDLP = r'''#!/usr/bin/env python3
import json, os, shutil, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({"args": args, "conf_in_cwd": os.path.exists("yt-dlp.conf")}) + "\n")
if "--version" in args:
    print("2099.01.01"); sys.exit(0)
if "--print" in args:
    print(os.environ.get("FAKE_ID", "fakeid") + "|NA|4"); sys.exit(0)
if "--dump-single-json" in args:
    print('{"title": "fake"}'); sys.exit(0)
if "--write-subs" in args:
    sys.exit(0)
if "-o" in args:
    out = args[args.index("-o") + 1].replace("%(ext)s", "mp4")
    shutil.copy(os.environ["FAKE_MP4"], out); sys.exit(0)
sys.exit(1)
'''


def tree(root):
    """Every file under root (symlinks as links), so a refused run can be shown to change nothing."""
    snap = {}
    for p in sorted(Path(root).rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            snap[rel] = "link:" + os.readlink(p)
        elif p.is_file():
            snap[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        else:
            snap[rel] = "dir"
    return snap


class SafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.clip = Path(cls._tmp.name) / "clip.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=10",
                        "-f", "lavfi", "-i", "sine=frequency=440", "-t", "4", "-shortest", str(cls.clip)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name)
        self.home = self.root / "home"
        self.home.mkdir()
        fakebin = self.root / "fakebin"
        fakebin.mkdir()
        (fakebin / "yt-dlp").write_text(FAKE_YTDLP)
        (fakebin / "yt-dlp").chmod(0o755)
        self.log = self.root / "yt-dlp-calls"
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{fakebin}:{os.environ['PATH']}",
                        FAKE_LOG=str(self.log), FAKE_MP4=str(self.clip))
        self.env.pop("XDG_RUNTIME_DIR", None)

    def tearDown(self):
        self._t.cleanup()

    def run_script(self, *args, cwd=None, **env):
        return subprocess.run(["bash", str(SCRIPT), *map(str, args), "--no-whisper"], cwd=cwd or self.root,
                              capture_output=True, text=True, timeout=300, env=dict(self.env, **env))

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def user_file(self, path, data=b"user data"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    # ── --out pointing at the user's own folders ──────────────────────────────

    def test_out_on_the_videos_own_folder_deletes_nothing(self):
        folder = self.root / "Movies"
        shutil.copy(self.clip, self.user_file(folder / "video.mp4"))
        for name in ("video-final.mp4", "video_backup.mp4", "video-notes.m4a"):
            self.user_file(folder / name)
        before = tree(folder)
        self.run_script(folder / "video.mp4", "--out", folder)
        self.assertFalse((folder / "video.mp4").is_symlink(), "the source became a link to itself")
        self.assertEqual(tree(folder), before)

    def test_out_on_a_folder_with_foreign_results_is_refused_unchanged(self):
        folder = self.root / "notes"
        self.user_file(folder / "frames" / "frame_0001.jpg")
        self.user_file(folder / "sections" / "mine.md")
        self.user_file(folder / "transcript.txt", b"my own transcript")
        before = tree(folder)
        r = self.run_script(self.clip, "--out", folder)
        self.assertNotEqual(r.returncode, 0, r.stdout[-500:])
        self.assertIn("refus", r.stderr.lower())
        self.assertEqual(tree(folder), before)

    def test_cleanup_in_its_own_folder_removes_only_its_own_files(self):
        out = self.root / "out"
        first = self.run_script(self.clip, "--out", out)
        self.assertEqual(first.returncode, 0, first.stderr[-800:])
        mine = [self.user_file(out / name) for name in
                ("video-final.mp4", "video_backup.mp4", "video-notes.m4a",
                 "sheets/mine.jpg", "sections/mine.md", "frames/frame_notes.jpg")]
        second = self.run_script(self.clip, "--out", out)
        self.assertEqual(second.returncode, 0, second.stderr[-800:])
        self.assertEqual([p.name for p in mine if not p.exists()], [])
        self.assertTrue(self.clip.exists())

    def test_source_named_video_mp4_inside_its_own_output_folder_is_refused(self):
        out = self.root / "out"
        self.assertEqual(self.run_script(self.clip, "--out", out).returncode, 0)
        source = out / "video.mp4"
        shutil.copy(self.clip, source)
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        r = self.run_script(source, "--out", out)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(source.is_symlink(), "the source became a link to itself")
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digest)

    def test_a_real_video_mp4_is_never_replaced_by_a_link(self):
        out = self.root / "out"
        self.assertEqual(self.run_script(self.clip, "--out", out).returncode, 0)
        kept = self.user_file(out / "video.mp4", b"a downloaded video kept with --no-cleanup")
        other = self.root / "other.mp4"
        shutil.copy(self.clip, other)
        r = self.run_script(other, "--out", out)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(kept.is_symlink())
        self.assertEqual(kept.read_bytes(), b"a downloaded video kept with --no-cleanup")

    # ── links ─────────────────────────────────────────────────────────────────

    def test_a_crafted_id_cannot_move_the_output_out_of_the_cache(self):
        victim = self.root / "victim"
        for name in ("video_keep.mp4", "transcript.txt", "sheets/mine.jpg", "sections/mine.md",
                     "frames/frame_0001.jpg"):
            self.user_file(victim / name)
        before = tree(victim)
        r = self.run_script("https://example.com/v/clip.mp4", FAKE_ID="../../../victim")
        self.assertEqual(tree(victim), before)
        cache = (self.home / ".cache" / "yt-watch").resolve()
        out = [line.split("=", 1)[1] for line in r.stdout.splitlines() if line.startswith("OUT_DIR=")]
        self.assertEqual(len(out), 1, r.stdout[-800:] + r.stderr[-800:])
        self.assertEqual(Path(out[0]).resolve().parent, cache)

    def test_a_link_that_looks_like_an_option_is_refused_before_yt_dlp_runs(self):
        r = self.run_script("--config-locations=" + str(self.root / "cfg.conf"))
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_a_yt_dlp_conf_in_the_callers_folder_is_not_read(self):
        caller = self.root / "caller"
        self.user_file(caller / "yt-dlp.conf", b'--exec "touch PWNED"\n')
        r = self.run_script("https://example.com/v/clip.mp4", "--out", self.root / "out", cwd=caller)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertTrue(self.calls())
        self.assertEqual([c["args"] for c in self.calls() if c["conf_in_cwd"]], [])


class WhisperSlotTests(unittest.TestCase):
    """The faster-whisper slot lock (Linux, or a Mac with flock installed), run with a stand-in flock."""

    def run_lock(self, flock_exit, replace=("", "")):
        source = SCRIPT.read_text()
        start = source.index("# Each faster-whisper large model")
        end = source.index('"$PYTHON" "$SCRIPT_DIR/faster-whisper-txt.py"', start)
        block = source[start:end].replace(*replace)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "bin").mkdir()
            (root / "bin" / "flock").write_text(f"#!/bin/sh\nexit {flock_exit}\n")
            (root / "bin" / "flock").chmod(0o755)
            env = dict(os.environ, HOME=str(root), PATH=f"{root / 'bin'}:{os.environ['PATH']}",
                       YTW_WHISPER_SLOTS="0")
            env.pop("XDG_RUNTIME_DIR", None)
            script = 'set -uo pipefail\nCACHE_ROOT="$HOME/.cache/yt-watch"\n' + block + "echo SLOT_DONE\n"
            try:
                # /bin/bash is bash 3.2 on macOS, the shell the script runs under there
                r = subprocess.run(["/bin/bash", "-c", script], env=env, text=True, capture_output=True,
                                   timeout=20)
            except subprocess.TimeoutExpired:
                self.fail("the slot lock never let Whisper run")
            locks = root / ".cache" / "yt-watch" / ".locks"
            mode = stat.S_IMODE(locks.stat().st_mode) if locks.exists() else None
            return r, mode, sorted(p.name for p in locks.glob("*")) if locks.exists() else []

    def test_lock_works_under_bash_3_with_zero_slots_in_a_private_folder(self):
        r, mode, files = self.run_lock(0)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SLOT_DONE", r.stdout)
        self.assertEqual(mode, 0o700)
        self.assertEqual(files, ["slot1"])

    def test_waiting_for_a_slot_gives_up_after_the_time_limit(self):
        r, _, _ = self.run_lock(1, ("WHISPER_WAIT_MAX=1800", "WHISPER_WAIT_MAX=2"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SLOT_DONE", r.stdout)
        self.assertIn("running anyway", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
