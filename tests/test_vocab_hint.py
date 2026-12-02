"""Whisper vocabulary hint (4.3.0): built from --vocab / --vocab-file / meta.json, capped, and passed to Whisper."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

from test_correctness import make_clip
from test_ytdlp_options import OptionsTest

REPO = Path(__file__).resolve().parents[1]
HINT = REPO / "scripts" / "vocab-hint.py"
MLX = REPO / "scripts" / "mlx-whisper-txt.py"


def hint(*args, cwd=None):
    r = subprocess.run([sys.executable, "-I", str(HINT), *map(str, args)], capture_output=True, text=True,
                       cwd=cwd, timeout=20)
    return r


class BuildHintTests(unittest.TestCase):
    def test_vocab_text_is_kept_as_a_list_of_terms(self):
        r = hint("--vocab", "Claude, Godot , Nguyễn Phú Trọng")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "Claude, Godot, Nguyễn Phú Trọng")

    def test_vocab_flags_and_file_are_combined(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "words.txt").write_text("Đà Nẵng\nHồ Chí Minh\n\n", encoding="utf-8")
            r = hint("--vocab", "Godot", "--vocab", "Claude", "--vocab-file", "words.txt", cwd=d)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "Godot, Claude, Đà Nẵng, Hồ Chí Minh")

    def test_duplicate_words_are_dropped(self):
        r = hint("--vocab", "Godot, godot, Godot engine, Claude Code, Claude")
        self.assertEqual(r.stdout.strip(), "Godot, engine, Claude Code")

    def test_length_is_capped_at_word_boundaries(self):
        words = [f"Name{i:03d}" for i in range(200)]
        r = hint("--vocab", ", ".join(words))
        out = r.stdout.strip()
        self.assertLessEqual(len(out.encode("utf-8")), 340)
        self.assertTrue(out.startswith("Name000, Name001"))
        for term in out.split(", "):
            self.assertIn(term, words)

    def test_a_long_vietnamese_title_is_cut_by_bytes_not_characters(self):
        title = " ".join(f"Nguyễn{i}" for i in range(100))
        out = hint("--vocab", title).stdout.strip()
        self.assertLessEqual(len(out.encode("utf-8")), 340)
        self.assertTrue(out.startswith("Nguyễn0 Nguyễn1"))

    def test_text_without_spaces_is_cut_by_characters_not_dropped(self):
        # Chinese/Japanese titles have no spaces: one "word" longer than the cap must not empty the hint
        out = hint("--vocab", "東京大阪京都" * 40).stdout.strip()
        self.assertTrue(out.startswith("東京大阪京都東京"), out)
        self.assertLessEqual(len(out.encode("utf-8")), 340)

    def test_cjk_commas_separate_terms(self):
        out = hint("--vocab", "東京、大阪，京都；東京").stdout.strip()
        self.assertEqual(out, "東京, 大阪, 京都")

    def test_meta_gives_title_channel_and_chapters(self):
        meta = {"title": "Godot 4 tutorial | Học Godot với Nguyễn Văn An", "channel": "Kênh Lập Trình",
                "uploader": "ignored when channel exists",
                "chapters": [{"title": "Cài Godot"}, {"title": "Scene và Node"}]}
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
            out = hint("--meta", Path(d) / "meta.json").stdout.strip()
        self.assertEqual(out, "Godot 4 tutorial, Học với Nguyễn Văn An, Kênh Lập Trình, Cài, Scene và Node")

    def test_meta_without_channel_uses_the_uploader(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "meta.json").write_text(json.dumps({"title": "Clip", "uploader": "Sơn Tùng"}), encoding="utf-8")
            self.assertEqual(hint("--meta", Path(d) / "meta.json").stdout.strip(), "Clip, Sơn Tùng")

    def test_unreadable_meta_gives_no_hint(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "meta.json").write_text("{not json", encoding="utf-8")
            r = hint("--meta", Path(d) / "meta.json")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip(), "")
            r = hint("--meta", Path(d) / "absent.json")
            self.assertEqual((r.returncode, r.stdout.strip()), (0, ""))

    def test_a_missing_vocab_file_is_an_error(self):
        r = hint("--vocab-file", "/nonexistent/words.txt")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--vocab-file", r.stderr)


def write_wav(path, seconds=2):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000 * seconds)


class MlxPromptTests(unittest.TestCase):
    """mlx-whisper-txt.py hands --prompt to mlx_whisper.transcribe as initial_prompt (stand-in module)."""

    def run_mlx(self, *extra):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "fake" / "mlx_whisper").mkdir(parents=True)
            (root / "fake" / "mlx_whisper" / "__init__.py").write_text(
                "import json, os\n"
                "def transcribe(audio, **kw):\n"
                "    json.dump({k: v for k, v in kw.items() if isinstance(v, (str, type(None)))},"
                " open(os.environ['FAKE_KWARGS'], 'w'))\n"
                "    return {'segments': [{'start': 0, 'end': 2, 'text': 'hello there'}], 'language': 'en'}\n")
            (root / "hub" / "models--mlx-community--whisper-large-v3-turbo" / "snapshots").mkdir(parents=True)
            write_wav(root / "a.wav")
            env = dict(os.environ, PYTHONPATH=str(root / "fake"), HF_HUB_CACHE=str(root / "hub"),
                       FAKE_KWARGS=str(root / "kw.json"))
            r = subprocess.run([sys.executable, str(MLX), str(root / "a.wav"), "--out", str(root / "out.txt"), *extra],
                               env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            return json.loads((root / "kw.json").read_text())

    def test_prompt_is_passed_as_initial_prompt(self):
        self.assertEqual(self.run_mlx("--prompt", "Godot, Nguyễn")["initial_prompt"], "Godot, Nguyễn")

    def test_no_prompt_means_none(self):
        self.assertIsNone(self.run_mlx().get("initial_prompt"))


class PipelineVocabTests(OptionsTest):
    """extract-v3.sh end to end with a stand-in faster_whisper that records its options."""

    def watch(self, *args, source=None, **env):
        source = source or make_clip(self.root / "talk.mp4", 8)
        return self.run_script(source, "--out", self.root / "out", *args, cwd=self.root,
                               YOUTUBE_WATCH_PYTHON=self.whisper_python(), FAKE_KWARGS=str(self.root / "kw"), **env)

    def kwargs(self):
        return json.loads((self.root / "kw").read_text())

    def test_vocab_reaches_faster_whisper_as_hotwords_and_is_recorded(self):
        r = self.watch("--vocab", "Godot, Nguyễn Phú Trọng")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(self.kwargs().get("hotwords"), "Godot, Nguyễn Phú Trọng")
        # not also initial_prompt: the first window would get the hint twice (see faster-whisper-txt.py)
        self.assertIsNone(self.kwargs().get("initial_prompt"))
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "faster-whisper-large-v3-turbo+vocab")
        self.assertEqual((self.root / "out" / "transcript.source").read_text().strip(),
                         "faster-whisper-large-v3-turbo+vocab")

    def test_vocab_file_is_read_from_the_callers_folder(self):
        (self.root / "names.txt").write_text("Đà Nẵng\nGodot\n", encoding="utf-8")
        r = self.watch("--vocab-file", "names.txt")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(self.kwargs().get("hotwords"), "Đà Nẵng, Godot")

    def test_a_missing_vocab_file_is_refused_up_front(self):
        r = self.watch("--vocab-file", "nope.txt")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--vocab-file", r.stderr)
        self.assertFalse((self.root / "kw").exists())

    def test_no_vocab_sends_no_hint(self):
        r = self.watch()
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertIsNone(self.kwargs().get("hotwords"))
        self.assertIsNone(self.kwargs().get("initial_prompt"))
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "faster-whisper-large-v3-turbo")

    def test_auto_vocab_uses_the_videos_title_and_channel(self):
        dump = json.dumps({"title": "Học Godot với Nguyễn Văn An", "channel": "Kênh Lập Trình"})
        r = self.watch("--auto-vocab", source="https://example.com/v/clip", FAKE_DUMP=dump)
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(self.kwargs().get("hotwords"), "Học Godot với Nguyễn Văn An, Kênh Lập Trình")
        self.assertEqual(r.results.get("TRANSCRIPT_TIER"), "faster-whisper-large-v3-turbo+auto-vocab")

    def test_no_auto_vocab_turns_it_off(self):
        dump = json.dumps({"title": "Học Godot với Nguyễn Văn An"})
        r = self.watch("--auto-vocab", "--no-auto-vocab", source="https://example.com/v/clip", FAKE_DUMP=dump)
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertIsNone(self.kwargs().get("hotwords"))

    def test_user_vocab_wins_over_the_automatic_hint(self):
        dump = json.dumps({"title": "Học Godot"})
        r = self.watch("--auto-vocab", "--vocab", "Claude", source="https://example.com/v/clip", FAKE_DUMP=dump)
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(self.kwargs().get("hotwords"), "Claude")

    def test_a_local_files_name_is_not_used_as_a_hint(self):
        r = self.watch("--auto-vocab", source=make_clip(self.root / "IMG_1234 final.mp4", 8))
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertIsNone(self.kwargs().get("hotwords"))


if __name__ == "__main__":
    unittest.main()
