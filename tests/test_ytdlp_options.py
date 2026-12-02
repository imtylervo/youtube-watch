"""Cookies, --yt-dlp-arg pass-through and the yt-dlp preflight (4.3.0).

Runs the whole extract-v3.sh with a fake yt-dlp that records every call. No network, no cookie is read.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from test_correctness import PipelineTest, make_clip

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "extract-v3.sh"

# Like test_correctness's fake, plus: --dump-single-json prints FAKE_DUMP when set.
FAKE_YTDLP = r'''#!/usr/bin/env python3
import json, os, shutil, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
if "--cookies" in args:
    jar = args[args.index("--cookies") + 1]
    if os.environ.get("FAKE_JAR_MODES"):
        with open(os.environ["FAKE_JAR_MODES"], "a") as m:
            m.write("%o %o\n" % (os.stat(jar).st_mode & 0o777, os.stat(os.path.dirname(jar)).st_mode & 0o777)
                    if os.path.exists(jar) else "missing\n")
    if os.environ.get("FAKE_JAR_SNAPSHOT") and not os.path.exists(os.environ["FAKE_JAR_SNAPSHOT"]):
        shutil.copyfile(jar, os.environ["FAKE_JAR_SNAPSHOT"])
    if os.environ.get("FAKE_REWRITE_COOKIES"):   # what yt-dlp does with the file it is given
        with open(jar, "a") as f:
            f.write("# rewritten by yt-dlp\n")
    pid_file = os.path.join(os.path.dirname(jar), "pid")
    if os.environ.get("FAKE_JAR_PIDS") and os.path.exists(pid_file):
        shutil.copyfile(pid_file, os.environ["FAKE_JAR_PIDS"])
    if "--cookies-from-browser" in args and os.environ.get("FAKE_BROWSER_FAIL"):
        print("ERROR: could not find firefox cookies database in '/nope'", file=sys.stderr); sys.exit(1)
    if "--cookies-from-browser" in args:
        with open(jar, "a") as f:
            f.write(".example.com\tTRUE\t/\tTRUE\t2147483647\tYWSYNTH\tywsynthvalue987\n")
if "--version" in args:
    print("2099.01.01"); sys.exit(0)
if "--print" in args:
    print("fakeid|NA|" + os.environ.get("FAKE_DURATION", "NA")); sys.exit(0)
if "--dump-single-json" in args:
    if os.environ.get("FAKE_DUMP_FAIL"):
        print("ERROR: Sign in to confirm your age", file=sys.stderr); sys.exit(1)
    print(os.environ.get("FAKE_DUMP", '{"title": "fake"}')); sys.exit(0)
out = args[args.index("-o") + 1] if "-o" in args else None
if "--write-subs" in args:
    sys.exit(0)
need = os.environ.get("FAKE_AUDIO_NEEDS")
if out and out.endswith("audio.m4a") and need and "youtube:player_client=" + need not in args:
    print("ERROR: HTTP Error 403: Forbidden", file=sys.stderr); sys.exit(1)
if out:
    shutil.copy(os.environ["FAKE_MEDIA"], out.replace("%(ext)s", "mp4"))
    sys.exit(0)
sys.exit(1)
'''

# A stand-in faster_whisper whose model writes the options it was given to FAKE_KWARGS.
FAKE_FASTER_WHISPER = r'''import json, os


class _Seg:
    def __init__(self, start, text):
        self.start, self.end, self.text = start, start + 4, text


class _Info:
    language = "xx"


class WhisperModel:
    def __init__(self, *args, **kwargs):
        pass

    def transcribe(self, audio, **kwargs):
        with open(os.environ["FAKE_KWARGS"], "w") as f:
            json.dump({k: v for k, v in kwargs.items() if isinstance(v, (str, int, float, bool, type(None)))}, f)

        def segments():
            yield _Seg(0, "this is the first spoken line of the clip")
            yield _Seg(4, "and this is the second spoken line")
        return segments(), _Info()
'''

SYNTH_VALUE = "ywsynthvalue987"


class OptionsTest(PipelineTest):
    def setUp(self):
        super().setUp()
        (self.root / "fakebin" / "yt-dlp").write_text(FAKE_YTDLP)
        self.media = make_clip(self.root / "clip.mp4", 8)
        self.env["FAKE_MEDIA"] = str(self.media)
        self.env["FAKE_DURATION"] = "8"
        self.cookies = self.root / "cookies.txt"
        self.cookies.write_text("# Netscape HTTP Cookie File\n"
                                f".example.com\tTRUE\t/\tTRUE\t2147483647\tYWSYNTH\t{SYNTH_VALUE}\n")

    def whisper_python(self):
        venv = self.root / "whisper-venv"
        if not venv.exists():
            import sys
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(venv)],
                           check=True)
            site = subprocess.run([str(venv / "bin" / "python"), "-c",
                                   "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                                  check=True, capture_output=True, text=True).stdout.strip()
            (Path(site) / "faster_whisper").mkdir()
            (Path(site) / "faster_whisper" / "__init__.py").write_text(FAKE_FASTER_WHISPER)
        return str(venv / "bin" / "python")

    def url_calls(self):
        return [c for c in self.calls() if "--" in c]

    def failing_python(self, script_name):
        """A python that fails (simulated) when asked to run script_name."""
        import sys
        wrapper = self.root / "py-wrapper"
        wrapper.write_text(f'#!/bin/sh\ncase "$*" in *{script_name}*) echo "simulated failure" >&2; exit 1;; esac\n'
                           f'exec "{sys.executable}" "$@"\n')
        wrapper.chmod(0o755)
        return str(wrapper)


class CookiesAndPassThroughTests(OptionsTest):
    EXTRA = ["--socket-timeout", "20", "-S", "res:1080", "--retries", "3", "--user-agent", "UA",
             "--no-update", "-4", "--extractor-args", "youtube:player_client=web"]

    def test_cookies_and_extra_args_reach_every_call_for_the_video(self):
        url = "https://example.com/v/clip"
        args = ["--cookies", "cookies.txt"]
        for extra in self.EXTRA:
            args += ["--yt-dlp-arg", extra]
        r = self.run_script(url, "--out", self.root / "out", *args, cwd=self.root,
                            YOUTUBE_WATCH_PYTHON=self.whisper_python(), FAKE_KWARGS=str(self.root / "kw"))
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        calls = self.url_calls()
        # metadata (--print), meta.json (--dump-single-json), subtitles, audio, video
        kinds = ["--print", "--dump-single-json", "--write-subs", "139/140/bestaudio[ext=m4a]/bestaudio", "--merge-output-format"]
        for kind in kinds:
            self.assertTrue([c for c in calls if kind in c], f"no call with {kind}: {calls}")
        self.assertEqual(len(calls), 5, calls)
        for call in calls:
            self.assertEqual(call[-2:], ["--", url], call)
            tail = call[-2 - len(self.EXTRA) - 2:-2]
            # cookies, then the user's own args in order, right before "--"
            self.assertEqual(tail[0], "--cookies", call)
            # the user's file is copied into a private jar and only the jar is passed (4.5.1)
            self.assertNotEqual(os.path.realpath(tail[1]), os.path.realpath(self.cookies), call)
            self.assertEqual(Path(tail[1]).resolve().parent.parent, (self.home / ".cache" / "yt-watch").resolve(), call)
            self.assertTrue(os.path.isabs(tail[1]), call)  # yt-dlp runs from the cache folder
            self.assertEqual(tail[2:], self.EXTRA, call)
            self.assertEqual(call[0], "--no-playlist", call)
        # calls that are not about the video (version, preflight) never get cookies
        for call in self.calls():
            if "--" not in call:
                self.assertNotIn("--cookies", call)
        # the cookies never reach the output folder or the log; the jar is gone after the run
        self.assertEqual(self.jar_dirs(), [])
        self.assertNotIn(SYNTH_VALUE, r.log)
        for p in (self.root / "out").rglob("*"):
            if p.is_file():
                self.assertNotIn(SYNTH_VALUE.encode(), p.read_bytes(), p)

    def jar_dirs(self):
        cache = self.home / ".cache" / "yt-watch"
        return sorted(p.name for p in cache.glob(".cookies*")) if cache.exists() else []

    def test_the_browser_is_read_once_into_a_private_jar_used_by_every_later_call(self):
        url = "https://example.com/v/clip"
        modes = self.root / "modes"
        r = self.run_script(url, "--out", self.root / "out", "--no-whisper",
                            "--cookies-from-browser", "firefox:Profile 1", FAKE_JAR_MODES=str(modes))
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        calls = self.url_calls()
        self.assertGreaterEqual(len(calls), 4, calls)
        with_browser = [c for c in calls if "--cookies-from-browser" in c]
        self.assertEqual(len(with_browser), 1, calls)
        self.assertIs(with_browser[0], calls[0])  # the metadata call
        self.assertEqual(with_browser[0][-6:], ["--cookies-from-browser", "firefox:Profile 1", "--cookies",
                                                 with_browser[0][-3], "--", url])
        jar = with_browser[0][-3]
        cache = (self.home / ".cache" / "yt-watch").resolve()
        self.assertEqual(Path(jar).resolve().parent.parent, cache)
        for call in calls[1:]:
            self.assertEqual(call[-4:], ["--cookies", jar, "--", url], call)
        # the jar exists, private, for every call (it must survive the first call's $(...) subshell)
        self.assertEqual(modes.read_text().splitlines(), ["600 700"] * len(calls))
        self.assertEqual(self.jar_dirs(), [], "the temporary jar must be deleted")
        self.assertNotIn(SYNTH_VALUE, r.log)

    def test_the_jar_is_deleted_when_a_later_stage_fails(self):
        r = self.run_script("https://example.com/v/clip", "--out", self.root / "out", "--no-whisper",
                            "--cookies-from-browser", "chrome",
                            YOUTUBE_WATCH_PYTHON=self.failing_python("extract-frames-from-plan.py"))
        self.assertNotEqual(r.returncode, 0, r.log[-800:])
        self.assertIn("Stage 4", r.stderr)
        self.assertTrue([c for c in self.url_calls() if "--cookies-from-browser" in c])
        self.assertEqual(self.jar_dirs(), [])

    def test_a_jar_left_by_a_killed_run_is_removed_and_a_live_one_kept(self):
        cache = self.home / ".cache" / "yt-watch"
        dead = cache / ".cookies.dead01"
        live = cache / ".cookies.live01"
        for d, pid in ((dead, "2147480000"), (live, str(os.getpid()))):
            d.mkdir(parents=True)
            (d / "cookies.txt").write_text("# Netscape HTTP Cookie File\n")
            (d / "pid").write_text(pid + "\n")
        r = self.run_script("https://example.com/v/clip", "--out", self.root / "out", "--no-whisper")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertFalse(dead.exists(), "a jar whose run is gone must be deleted")
        self.assertTrue(live.exists(), "a jar of a run still going must be kept")

    def test_the_jar_records_its_runs_pid(self):
        pids = self.root / "pids"
        r = self.run_script("https://example.com/v/clip", "--out", self.root / "out", "--no-whisper",
                            "--cookies-from-browser", "chrome", FAKE_JAR_PIDS=str(pids))
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertTrue(pids.exists() and pids.read_text().strip(), "no pid file in the jar folder")

    def test_a_failed_browser_read_is_reported(self):
        r = self.run_script("https://example.com/v/clip", "--out", self.root / "out", "--no-whisper",
                            "--cookies-from-browser", "firefox:/nope", FAKE_BROWSER_FAIL="1")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertIn("could not read cookies from firefox:/nope", r.stderr)
        self.assertIn("could not find firefox cookies database", r.stderr)
        self.assertEqual(len([c for c in self.url_calls() if "--cookies-from-browser" in c]), 1)
        self.assertEqual(self.jar_dirs(), [])

    def test_cookies_and_cookies_from_browser_together_are_refused(self):
        r = self.run_script("https://example.com/v/clip", "--no-whisper", "--cookies", self.cookies,
                            "--cookies-from-browser", "chrome")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("either --cookies or --cookies-from-browser", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_bad_cookie_options_are_refused_before_yt_dlp_runs(self):
        cases = [
            ["--cookies", "missing.txt"],
            ["--cookies", str(self.root)],               # a folder, not a file
            ["--cookies", ""],
            ["--cookies-from-browser", ""],
            ["--cookies-from-browser", "-x"],
            ["--cookies-from-browser", "netscape"],       # not a browser yt-dlp reads
            ["--cookies-from-browser", "chrome --exec x"],
        ]
        for case in cases:
            with self.subTest(case=case):
                self.log.unlink(missing_ok=True)
                r = self.run_script("https://example.com/v/clip", "--no-whisper", "--out", self.root / "out",
                                    *case, cwd=self.root)
                self.assertNotEqual(r.returncode, 0, r.log[-800:])
                self.assertIn(case[0], r.stderr)
                self.assertNotIn("unknown arg", r.stderr)
                self.assertEqual(self.calls(), [])

    def test_valid_browser_specs_are_accepted(self):
        for spec in ("chrome", "firefox:Profile 1", "chrome+gnomekeyring:Default", "brave", "safari"):
            with self.subTest(spec=spec):
                self.log.unlink(missing_ok=True)
                r = self.run_script("https://example.com/v/clip", "--no-whisper", "--out", self.root / "out",
                                    "--cookies-from-browser", spec)
                self.assertEqual(r.returncode, 0, r.log[-800:])

    def test_cookie_values_never_reach_meta_json(self):
        # yt-dlp copies cookies for a format's own domain into formats[].cookies in --dump-single-json
        dump = {"title": "t", "formats": [{"format_id": "18", "cookies": f"YWSYNTH={SYNTH_VALUE}; Domain=.example.com",
                                           "http_headers": {"Cookie": f"YWSYNTH={SYNTH_VALUE}", "Accept": "*/*"}}],
                "requested_formats": [{"cookies": SYNTH_VALUE}]}
        r = self.run_script("https://example.com/v/clip", "--no-whisper", "--out", self.root / "out",
                            "--cookies", self.cookies, FAKE_DUMP=json.dumps(dump))
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        meta = (self.root / "out" / "meta.json").read_text(encoding="utf-8")
        self.assertNotIn(SYNTH_VALUE, meta)
        data = json.loads(meta)
        self.assertEqual(data["title"], "t")
        self.assertNotIn("http_headers", meta)   # headers can hold other secrets: dropped at any depth

    def test_header_values_from_add_headers_never_reach_the_output_or_the_log(self):
        secret = "secretvalue"
        hdr = {"X-Token": secret, "Accept": "*/*"}
        dump = {"title": "t", "http_headers": hdr,
                "formats": [{"format_id": "18", "http_headers": hdr, "nested": {"deep": [{"http_headers": hdr}]}}],
                "requested_downloads": [{"http_headers": hdr}],
                "comments": [{"id": "c1", "parent": "root", "text": "hi", "like_count": 1, "author": "a",
                              "http_headers": hdr}]}
        r = self.run_script("https://example.com/v/clip", "--no-whisper", "--out", self.root / "out",
                            "--yt-dlp-arg", "--add-headers", "--yt-dlp-arg", f"X-Token:{secret}",
                            "--comments", FAKE_DUMP=json.dumps(dump))
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertNotIn(secret, r.log)
        self.assertEqual(json.loads((self.root / "out" / "meta.json").read_text())["title"], "t")
        for base in (self.root / "out", self.home):
            for p in base.rglob("*"):
                if p.is_file() and not p.is_symlink():
                    self.assertNotIn(secret.encode(), p.read_bytes(), p)

    def test_the_users_cookies_file_is_copied_into_a_private_jar_and_never_changed(self):
        before = self.cookies.read_bytes()
        modes, snap = self.root / "modes", self.root / "snap"
        r = self.run_script("https://example.com/v/clip", "--no-whisper", "--out", self.root / "out",
                            "--cookies", self.cookies, FAKE_JAR_MODES=str(modes), FAKE_JAR_SNAPSHOT=str(snap),
                            FAKE_REWRITE_COOKIES="1")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        calls = self.url_calls()
        self.assertGreaterEqual(len(calls), 4, calls)
        self.assertEqual(self.cookies.read_bytes(), before, "yt-dlp rewrote the user's own cookies file")
        self.assertEqual(snap.read_bytes(), before, "the jar is not a copy of the user's file")
        self.assertEqual(modes.read_text().splitlines(), ["600 700"] * len(calls))
        self.assertEqual(self.jar_dirs(), [], "the temporary jar must be deleted")
        self.assertFalse([c for c in calls if "--cookies-from-browser" in c])

    def test_the_jar_of_a_cookies_file_is_deleted_when_a_later_stage_fails(self):
        r = self.run_script("https://example.com/v/clip", "--out", self.root / "out", "--no-whisper",
                            "--cookies", self.cookies,
                            YOUTUBE_WATCH_PYTHON=self.failing_python("extract-frames-from-plan.py"))
        self.assertNotEqual(r.returncode, 0, r.log[-800:])
        self.assertEqual(self.jar_dirs(), [])

    def test_a_jar_over_a_day_old_is_removed_even_when_its_pid_is_alive(self):
        cache = self.home / ".cache" / "yt-watch"
        old, young = cache / ".cookies.old001", cache / ".cookies.new001"
        for d in (old, young):
            d.mkdir(parents=True)
            (d / "cookies.txt").write_text("# Netscape HTTP Cookie File\n")
            (d / "pid").write_text(str(os.getpid()) + "\n")   # a live process (pid reuse)
        two_days_ago = time.time() - 2 * 86400
        os.utime(old, (two_days_ago, two_days_ago))
        r = self.run_script("https://example.com/v/clip", "--out", self.root / "out", "--no-whisper")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertFalse(old.exists(), "a jar over a day old must go whatever its pid says")
        self.assertTrue(young.exists())

    def test_a_failed_metadata_fetch_leaves_no_meta_json_and_no_traceback(self):
        r = self.run_script("https://example.com/v/clip", "--no-whisper", "--out", self.root / "out",
                            "--cookies", self.cookies, FAKE_DUMP_FAIL="1")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertNotIn("Traceback", r.log)
        self.assertFalse((self.root / "out" / "meta.json").exists())

    def test_a_local_file_ignores_cookies_without_calling_yt_dlp(self):
        clip = make_clip(self.root / "local.mp4", 4)
        r = self.run_script(clip, "--no-whisper", "--out", self.root / "out", "--cookies", self.cookies)
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        self.assertEqual(self.url_calls(), [])


class AudioFallbackTests(OptionsTest):
    def test_youtube_audio_403_goes_straight_to_the_android_stream(self):
        # checked 2026-12-02: web_embedded offers no audio-only stream, so it is not tried for audio
        url = "https://www.youtube.com/watch?v=abcdefghijk"
        r = self.run_script(url, "--prefer-whisper", "--out", self.root / "out",
                            YOUTUBE_WATCH_PYTHON=self.whisper_python(), FAKE_KWARGS=str(self.root / "kw"),
                            FAKE_AUDIO_NEEDS="android")
        self.assertEqual(r.returncode, 0, r.log[-1500:])
        audio = [c for c in self.url_calls() if any(a.endswith("audio.m4a") for a in c)]
        self.assertEqual(len(audio), 2, audio)
        self.assertNotIn("--extractor-args", audio[0])
        self.assertIn("youtube:player_client=android", audio[1])
        self.assertEqual(audio[1][audio[1].index("-f") + 1], "18")
        self.assertTrue(r.results.get("TRANSCRIPT_TIER", "").startswith("faster-whisper"), r.log[-1500:])


class AllowlistTests(OptionsTest):
    """--yt-dlp-arg accepts only the options below, by exact name (4.5.1): every other yt-dlp option can
    print or copy values the skill keeps out of its files, write outside the output folder, or run things."""

    # option -> takes a value (checked against yt-dlp 2026.11.23's own parser)
    ALLOWED = [
        ("--extractor-args", "youtube:player_client=web"), ("--remote-components", "ejs:github"),
        ("-S", "res:1080"), ("--format-sort", "res:720"), ("--format-sort-force",), ("--S-force",),
        ("--socket-timeout", "5"), ("-R", "3"), ("--retries", "3"), ("--fragment-retries", "3"),
        ("--extractor-retries", "3"), ("--retry-sleep", "exp=1:20"), ("--sleep-requests", "1"),
        ("--sleep-interval", "1"), ("--max-sleep-interval", "5"), ("--limit-rate", "1M"), ("-r", "1M"),
        ("--throttled-rate", "100K"), ("--proxy", "http://127.0.0.1:9"), ("--geo-verification-proxy", "http://127.0.0.1:9"),
        ("--xff", "default"), ("--source-address", "127.0.0.1"), ("-4",), ("--force-ipv4",), ("-6",),
        ("--force-ipv6",), ("--impersonate", "chrome"), ("--user-agent", "UA"), ("--referer", "https://example.com/"),
        ("--add-headers", "X-A:b"), ("--no-check-certificates",), ("--legacy-server-connect",),
        ("--concurrent-fragments", "4"), ("-N", "4"), ("--http-chunk-size", "10M"), ("--no-update",),
    ]
    REFUSED = [
        # copy or print values the skill keeps out of its files (cookies, headers, info)
        "--parse-metadata", "--replace-in-metadata", "--metadata-from-title", "--progress-template",
        "--print", "--print=%(formats)j", "-O", "--print-to-file", "--print-traffic", "-v", "--verbose",
        "--dump-json", "-j", "-J", "--dump-single-json", "--dump-pages", "--write-pages",
        # write outside the output folder, or change what the skill's own calls do
        "--no-simulate", "--simulate", "-s", "--download-archive", "--force-write-archive", "--cache-dir",
        "--enable-file-urls", "-o", "--output", "-P", "--paths", "--write-info-json", "--write-description",
        "--write-comments", "--download-sections", "-f", "--format", "--ignore-config", "--no-exec",
        # run programs, load other configs/plugins/links
        "--exec", "--exec=touch x", "--exec-before-download", "--alias", "--use-postprocessor",
        "--external-downloader", "--downloader", "--ffmpeg-location", "--postprocessor-args",
        "--config-location", "--config-locations", "--plugin-dirs", "--batch-file", "-a", "--load-info-json",
        "--update", "-U", "--update-to", "--netrc", "-n", "--netrc-cmd", "--js-runtimes",
        # cookies only through the skill's own flags
        "--cookies", "--cookies=x", "--cookies-from-browser", "--cookies-from-browser=chrome", "--cookies-f",
        # abbreviations, short clusters and attached values: exact option names only
        "--extractor-arg", "--extractor", "--remote-comp", "--format-sor", "--no-upd", "--retrie", "--proxy-",
        "-xo", "-Sres:1080", "-S=res", "-4x", "-R3", "--S-forc",
        # not an option name
        "--", "--=x", "https://other.example/v", "res:1080", "", "--proxy x", "--no-update=1", "--force-ipv4=1",
        "--S-force=1",
    ]

    def flat(self, form):
        out = []
        for item in self.ALLOWED:
            if form == "equals" and len(item) == 2 and item[0].startswith("--"):
                out.append(f"{item[0]}={item[1]}")
            else:
                out.extend(item)
        return out

    def run_with(self, args):
        argv = []
        for a in args:
            argv += ["--yt-dlp-arg", a]
        return self.run_script("https://example.com/v/clip", "--no-whisper", "--out", self.root / "out", *argv)

    def test_every_allowed_option_is_accepted_and_passed_in_order(self):
        for form in ("space", "equals"):
            with self.subTest(form=form):
                self.log.unlink(missing_ok=True)
                args = self.flat(form)
                r = self.run_with(args)
                self.assertEqual(r.returncode, 0, r.log[-1500:])
                calls = self.url_calls()
                self.assertGreaterEqual(len(calls), 4, calls)
                for call in calls:
                    self.assertEqual(call[-2 - len(args):-2], args, call)

    def test_a_value_that_starts_with_a_single_dash_is_a_value(self):
        # -S "-res" sorts by lowest resolution; the value is not an option name
        r = self.run_with(["-S", "-res", "--retries", "-1"])
        self.assertEqual(r.returncode, 0, r.log[-1500:])

    def test_each_other_option_is_refused_before_yt_dlp_runs(self):
        for bad in self.REFUSED:
            with self.subTest(arg=bad):
                self.log.unlink(missing_ok=True)
                r = self.run_with([bad])
                self.assertNotEqual(r.returncode, 0, r.log[-800:])
                self.assertIn("--yt-dlp-arg", r.stderr)
                self.assertIn("not allowed", r.stderr)
                self.assertEqual(self.calls(), [])

    def test_the_message_says_how_to_get_an_option_added(self):
        for bad in ("--parse-metadata", "--exec", "-f", "--extractor-arg", "-xo"):
            with self.subTest(arg=bad):
                self.assertIn("ask for the option to be added", self.run_with([bad]).stderr.lower())

    def test_the_message_names_the_option(self):
        r = self.run_with(["--parse-metadata"])
        self.assertIn("'--parse-metadata'", r.stderr)

    def test_an_option_that_needs_a_value_cannot_be_left_without_one(self):
        for args in (["-S"], ["--retries"], ["--no-update", "--proxy"]):
            with self.subTest(args=args):
                r = self.run_with(args)
                self.assertNotEqual(r.returncode, 0, r.log[-800:])
                self.assertIn("not allowed", r.stderr)
                self.assertEqual(self.calls(), [])

    def test_a_value_cannot_be_another_long_option(self):
        for args in (["-S", "--exec"], ["--user-agent", "--"], ["--proxy", "--cookies"]):
            with self.subTest(args=args):
                r = self.run_with(args)
                self.assertNotEqual(r.returncode, 0, r.log[-800:])
                self.assertEqual(self.calls(), [])

    def test_a_missing_value_is_refused(self):
        r = self.run_script("https://example.com/v/clip", "--no-whisper", "--yt-dlp-arg")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--yt-dlp-arg needs a value", r.stderr)
        self.assertEqual(self.calls(), [])


class PreflightTests(unittest.TestCase):
    """The preflight block on its own, under /bin/bash, with a fake yt-dlp printing a chosen -v header."""

    HEADER_OK = ("[debug] Optional libraries: certifi-1, curl_cffi-0.16.3, yt_dlp_ejs-0.8.0\n"
                 "[debug] JS runtimes: deno-2.9.8\n[debug] Plugin directories: none\n")

    def run_preflight(self, header, exit_code=0, js=True, url="https://www.youtube.com/watch?v=abcdefghijk",
                      plugin_file=None):
        source = SCRIPT.read_text()
        start = source.index("ytdlp_preflight() {")
        end = source.index("\n}\n", start) + 3
        fn_start = source.index("is_youtube_url()")
        fn_end = source.index("\n}\n", fn_start) + 3
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "bin").mkdir()
            if plugin_file:
                (root / "plugins" / "extractor").mkdir(parents=True)
                (root / "plugins" / "extractor" / plugin_file).write_text("")
                header = header.replace("Plugin directories: none", f"Plugin directories: {root / 'plugins'}")
            (root / "header").write_text(header)
            (root / "bin" / "yt-dlp").write_text(f'#!/bin/sh\ncat "{root / "header"}" >&2\nexit {exit_code}\n')
            (root / "bin" / "yt-dlp").chmod(0o755)
            for tool in (["deno"] if js else []):
                (root / "bin" / tool).write_text("#!/bin/sh\nexit 0\n")
                (root / "bin" / tool).chmod(0o755)
            script = ("set -uo pipefail\n" + source[fn_start:fn_end] + source[start:end] +
                      f'URL="{url}"\nytdlp_preflight\necho PREFLIGHT_DONE\n')
            r = subprocess.run(["/bin/bash", "-c", script], text=True, capture_output=True, timeout=20,
                               env=dict(os.environ, PATH=f"{root / 'bin'}:/usr/bin:/bin"))
            self.assertIn("PREFLIGHT_DONE", r.stdout, r.stderr)
            return r.stdout + r.stderr

    def test_all_present_prints_no_warning(self):
        out = self.run_preflight(self.HEADER_OK)
        self.assertNotIn("⚠", out)

    def test_missing_curl_cffi_says_how_to_install_it(self):
        out = self.run_preflight(self.HEADER_OK.replace("curl_cffi-0.16.3, ", ""))
        self.assertIn("curl_cffi", out)
        self.assertIn("pip install", out)

    def test_missing_js_runtime_says_how_to_install_deno(self):
        out = self.run_preflight(self.HEADER_OK, js=False)
        self.assertIn("brew install deno", out)

    def test_js_runtime_is_not_mentioned_for_other_sites(self):
        out = self.run_preflight(self.HEADER_OK, js=False, url="https://example.com/v/clip")
        self.assertNotIn("deno", out.lower())

    def test_an_unreadable_header_is_not_reported_as_missing(self):
        out = self.run_preflight("", exit_code=1)
        self.assertNotIn("curl_cffi", out)

    def test_an_installed_bgutil_provider_is_named(self):
        out = self.run_preflight(self.HEADER_OK, plugin_file="getpot_bgutil_http.py")
        self.assertIn("bgutil", out)
        self.assertNotIn("bgutil", self.run_preflight(self.HEADER_OK))


if __name__ == "__main__":
    unittest.main()
