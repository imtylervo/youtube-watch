"""Single scripts: Whisper output on a crash (#3), UTF-8 on a non-UTF-8 console (#10), /live/ links (#16)."""
import ast
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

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

        def segments():
            yield _Seg(0, "first line")
            if mode == "crash-after-one":
                raise MemoryError("simulated OOM during decoding")
            yield _Seg(5, "second line")
        return segments(), _Info()
'''

FAKE_MLX_WHISPER = r'''import os


def transcribe(audio, **kwargs):
    if os.environ.get("FAKE_WHISPER") == "crash":
        raise MemoryError("simulated OOM")
    return {"language": "xx", "segments": [{"start": 0.0, "end": 3.0, "text": "first line"},
                                           {"start": 4.0, "end": 7.0, "text": "second line"}]}
'''

FAKE_VAD = r'''class VadOptions:
    def __init__(self, **kwargs):
        pass


def get_speech_timestamps(audio, options):
    return [{"start": 0, "end": len(audio)}]
'''


def write_wav(path, seconds=1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000 * seconds)


class WhisperOutputTests(unittest.TestCase):
    """The output file appears only when the whole transcription finished."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name)
        stubs = self.root / "stubs"
        (stubs / "faster_whisper").mkdir(parents=True)
        (stubs / "faster_whisper" / "__init__.py").write_text(FAKE_FASTER_WHISPER)
        (stubs / "faster_whisper" / "vad.py").write_text(FAKE_VAD)
        (stubs / "mlx_whisper").mkdir()
        (stubs / "mlx_whisper" / "__init__.py").write_text(FAKE_MLX_WHISPER)
        hub = self.root / "hub"
        (hub / "models--mlx-community--whisper-large-v3-turbo" / "snapshots").mkdir(parents=True)
        self.env = dict(os.environ, PYTHONPATH=str(stubs), HF_HUB_CACHE=str(hub))
        self.wav = self.root / "audio.wav"
        write_wav(self.wav)
        self.out = self.root / "whisper-out.fw.txt"

    def tearDown(self):
        self._t.cleanup()

    def run_whisper(self, script, mode):
        return subprocess.run([sys.executable, str(SCRIPTS / script), str(self.wav), "--out", str(self.out)],
                              capture_output=True, text=True, timeout=60, env=dict(self.env, FAKE_WHISPER=mode))

    def test_faster_whisper_crash_mid_way_exits_non_zero_and_leaves_no_output(self):
        r = self.run_whisper("faster-whisper-txt.py", "crash-after-one")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.out.exists(), "a cut transcript must not look like a finished one")
        self.assertEqual([p.name for p in self.root.glob("whisper-out*")], [])

    def test_faster_whisper_success_writes_every_line(self):
        r = self.run_whisper("faster-whisper-txt.py", "ok")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "00:00  first line\n00:05  second line\n")

    def test_mlx_whisper_crash_exits_non_zero_and_leaves_no_output(self):
        r = self.run_whisper("mlx-whisper-txt.py", "crash")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.out.exists())

    def test_mlx_whisper_success_writes_every_line(self):
        r = self.run_whisper("mlx-whisper-txt.py", "ok")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "00:00  first line\n00:04  second line\n")


class NonUtf8ConsoleTests(unittest.TestCase):
    """Windows with Python <= 3.14 writes stdout in the ANSI code page (simulated here with cp1252)."""

    def run_cp1252(self, *args):
        env = dict(os.environ, PYTHONIOENCODING="cp1252")
        return subprocess.run([sys.executable, *map(str, args)], capture_output=True, env=env, timeout=60)

    def test_vtt_to_txt_prints_vietnamese(self):
        with tempfile.TemporaryDirectory() as tmp:
            vtt = Path(tmp) / "t.vtt"
            vtt.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nchào mọi người 大家好\n", encoding="utf-8")
            r = self.run_cp1252(SCRIPTS / "vtt-to-txt.py", vtt)
            self.assertEqual(r.returncode, 0, r.stderr.decode(errors="replace"))
            self.assertIn("chào mọi người 大家好", r.stdout.decode("utf-8"))

    def test_build_understanding_prints_vietnamese(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "frame_index.txt").write_text("frame_0001.jpg\t00:00\tnormal", encoding="utf-8")
            (d / "transcript.txt").write_text("00:01  chào mọi người", encoding="utf-8")
            (d / "header.md").write_text("# Tết 讲座\n", encoding="utf-8")
            r = self.run_cp1252(SCRIPTS / "build-understanding.py", d, "--header", d / "header.md")
            self.assertEqual(r.returncode, 0, r.stderr.decode(errors="replace"))
            self.assertIn("chào mọi người", r.stdout.decode("utf-8"))

    def test_analyze_transcript_prints_a_vietnamese_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "transcript.txt"
            src.write_text("00:01  nhìn vào đây các bạn\n00:30  bấm vào nút này", encoding="utf-8")
            r = self.run_cp1252(SCRIPTS / "analyze-transcript.py", src, "--duration", "60")
            self.assertEqual(r.returncode, 0, r.stderr.decode(errors="replace"))
            self.assertIn("video_type", json.loads(r.stdout.decode("utf-8")))

    def test_pick_vtt_prints_a_vietnamese_folder_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "Tết"
            d.mkdir()
            (d / "transcript.vi.vtt").write_text("WEBVTT\n", encoding="utf-8")
            r = self.run_cp1252(SCRIPTS / "pick-vtt.py", d, "vi")
            self.assertEqual(r.returncode, 0, r.stderr.decode(errors="replace"))
            self.assertEqual(r.stdout.decode("utf-8").strip(), str(d / "transcript.vi.vtt"))

    def test_every_text_file_open_names_its_encoding(self):
        # Source check (simulated: this Mac cannot switch Python's locale encoding away from UTF-8).
        missing = []
        for path in sorted(SCRIPTS.glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                kwargs = {k.arg for k in node.keywords}
                if name in ("read_text", "write_text") and "encoding" not in kwargs:
                    missing.append(f"{path.name}:{node.lineno} {name}")
                elif name == "open" and getattr(node.func, "id", "") == "open" and "encoding" not in kwargs:
                    mode = node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else "r"
                    if "b" not in mode:
                        missing.append(f"{path.name}:{node.lineno} open")
        self.assertEqual(missing, [])


class GetTranscriptIdTests(unittest.TestCase):
    def test_live_links_give_the_video_id(self):
        spec = importlib.util.spec_from_file_location("get_transcript", SCRIPTS / "get-transcript.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.extract_video_id("https://www.youtube.com/live/14Vm0CiyUVE?si=x"), "14Vm0CiyUVE")
        self.assertEqual(mod.extract_video_id("https://youtu.be/OINK1lURm4w"), "OINK1lURm4w")


if __name__ == "__main__":
    unittest.main()
