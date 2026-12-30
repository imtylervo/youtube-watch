# youtube-watch

A skill that lets Claude watch a video. Version in [`VERSION`](VERSION), changes in [CHANGELOG.md](CHANGELOG.md).

Watch any YouTube video the way a human would — see the frames, hear the audio, cross-reference what was shown with what was said.

https://github.com/user-attachments/assets/31727c53-8940-40c7-a324-eae3213855a1

A Claude Code (or any Anthropic-SDK / MCP-compatible) skill that:

1. Downloads the video and its transcript via `yt-dlp`.
2. Extracts frames with `ffmpeg`, **smart-sampled** based on what the speaker is actually referencing (zone-based extraction, not blind 1-frame-per-N-seconds).
3. Builds `understanding.md`: the author's title/description/chapters, then a timeline where each frame is followed by what was said until the next frame — so the AI never has to cross-reference by hand. Long videos are split into sections with a contents list, `overview.jpg` (one picture of ~20 frames) shows the whole video at a glance, and `sheets/` packs **every** frame, 16 per labelled picture, so the AI looks at all of them in a few reads.

## Why content-aware frames

Sampling blindly (one frame every N seconds) wastes most frames on a speaker's face, and sampling only at scene changes misses a static slide the speaker keeps pointing at. This skill reads the transcript first, classifies the video (tutorial-code / demo-ui / slide-presentation / livestream-chat / talking-head / vlog / mixed / no-speech) and samples **densely** (1 frame / 2-3 s) around the moments the speaker says "look at this", "click here", "next slide", "let me code", and **normally** (1 frame / 8-15 s) elsewhere, plus a frame at every scene change — hard cuts and gradual ones (a fade, a motion graphic building up) once the new picture holds, while a handheld or panning camera does not count. Clips up to 3 minutes get at least one frame every 5 s, since their picture changes constantly even when someone narrates throughout.

## How it compares to claude-real-video

[claude-real-video](https://github.com/HUANGCHIHHUNGLeo/claude-real-video) (crv) does a similar job and is worth a look. The differences, going by its README on 2026-10-26:

- **Choosing frames:** crv keeps frames at scene changes plus a minimum rate. youtube-watch also reads the transcript first and samples densely where the speaker points at something ("look at this", "next slide", "let me code").
- **What Claude reads:** youtube-watch writes one `understanding.md` in which each frame sits next to what was said until the next frame. crv gives the frames, `transcript.txt` and a `MANIFEST.txt`.
- **Cost:** both are free and run locally; crv also offers a paid Pro version.

## Install

Runs on macOS and Linux. Windows (Git Bash) works as of 4.1.1 according to a contributor; the maintainer has not tested it.

### Claude Code plugin (one command)

```text
/plugin marketplace add imtylervo/youtube-watch
/plugin install youtube-watch@youtube-watch
```

For the optional Whisper tier, put the Python packages in `~/.local/share/youtube-watch/.venv` (see Dependencies); the plugin's own folder is replaced on every update.

### Claude Code (skill, git clone)

```bash
git clone https://github.com/imtylervo/youtube-watch.git ~/.claude/skills/youtube-watch
chmod +x ~/.claude/skills/youtube-watch/scripts/*.sh ~/.claude/skills/youtube-watch/scripts/*.py
```

The skill file at `~/.claude/skills/youtube-watch/SKILL.md` is auto-discovered by Claude Code.

### Dependencies

```bash
# Required (ffmpeg >= 5.1 recommended; older builds still work, overview.jpg uses a fallback flag)
brew install yt-dlp ffmpeg

# Optional — for faster transcripts on captioned videos (Tier A)
pip install --user youtube-transcript-api

# Optional — speech recognition for videos without (usable) captions (Tier C)
# Light, for a CPU-only machine: tinyasr (needs git and cargo; Vietnamese + English/Russian/Ukrainian packs, ~80 MB)
tinyasr-txt/install.sh            # other languages: tinyasr-txt/install.sh vi en-ru-uk ja ...
# Or Whisper, which also takes over when tinyasr has no pack for the language
# Preferred: the skill's own venv (mlx-whisper on Apple Silicon, faster-whisper elsewhere)
uv venv --python 3.11 ~/.claude/skills/youtube-watch/.venv
uv pip install --python ~/.claude/skills/youtube-watch/.venv/bin/python -r requirements.txt
# Plugin install: same, in ~/.local/share/youtube-watch/.venv (found automatically)
# mlx-whisper runs only with a model already in ~/.cache/huggingface (it never downloads one);
# fetch it once with: hf download mlx-community/whisper-large-v3-turbo

# Optional — on-screen text with --ocr (English + Vietnamese)
brew install tesseract tesseract-lang

# Recommended for YouTube — a JavaScript runtime for yt-dlp (its fallback clients find nothing without it)
brew install deno
# Recommended for other sites — browser impersonation (curl_cffi). Homebrew's yt-dlp already has it;
# a pip-installed yt-dlp needs:
pip install -U "yt-dlp[default,curl-cffi]"
```

For URLs the script asks yt-dlp what it can use. When Deno (or Node) or curl_cffi is missing it prints one line with the install command, and when a bgutil PO-token provider plugin is installed it says so. It never installs anything.

## Usage

### Default (v3, recommended)

```bash
~/.claude/skills/youtube-watch/scripts/extract-v3.sh \
    "https://youtu.be/XXXX"
```

A local file works too (the transcript then comes from Whisper on its audio):

```bash
~/.claude/skills/youtube-watch/scripts/extract-v3.sh ~/Movies/talk.mp4
```

A link copied from a playlist (`watch?v=X&list=...`) watches video X only.

Output in `~/.cache/yt-watch/<video-id>/` (a local file: its name plus a checksum of its full path, e.g. `talk-1a2b3c4d`; an id from another site that held other characters, or was longer than 80, also gets such a checksum):
- `transcript.txt` — `MM:SS  text` timeline
- `transcript.source` — which tier won (`youtube-api` / `yt-dlp-vtt` / `tinyasr` / `mlx-whisper-<model>` / `faster-whisper-<model>` / `none`, or `whisper-failed` when Whisper crashed). A Whisper transcript made with a vocabulary hint ends in `+vocab` (from `--vocab`) or `+auto-vocab`
- `plan.json` — video classification + frame extraction zones
- `frames/frame_NNNN.jpg` — smart-sampled frames
- `frame_index.txt` — frame → timestamp + label (`normal` / `dense` / `scene`)
- `overview.jpg` (+ `overview.txt` with the times) — ~20 frames spread over the video in one picture
- `sheets/sheet_NN.jpg` (+ `sheets/index.txt`) — every frame, 16 per labelled picture
- `meta.json` — the author's title / description / chapters
- `understanding.md` — ★ start here: About + timeline (frame, then the speech around it); for long videos only the About + a contents list
- `sections/section_NN.md` — long videos: the timeline in pieces (author's chapters, else ~25 KB parts), each starting with the sheets that hold its frames
- `ocr.tsv` — on-screen text per frame (only with `--ocr`)
- `comments.md` (+ `comments.json`) — viewers' comments (only with `--comments`)
- `frames.json` — every frame as data: `file`, `t` (seconds of the full video), `label`, `sheet`, `section`, `speech` (what was said until the next frame) and `ocr`, plus the video's id, title, duration, transcript source and the run's main settings; `"schema_version": 1`. Made on every run (also a rerun that reuses the work), so other tools need not parse Markdown
- `run.json` — this run's settings; a rerun with the same ones reuses the work

With `--from/--to` the folder is `<id>_<from>s-<to>s` (e.g. `abc_1800s-1860s`), so a part never replaces the full run.

### Quality presets

```bash
extract-v3.sh URL --quality fast       # 360p, Whisper base
extract-v3.sh URL --quality balanced   # 480p
extract-v3.sh URL --quality high       # 720p  ← default
extract-v3.sh URL --quality max        # 1080p (code, dense slides)
```

Other flags: `--ocr` (on-screen text, needs tesseract), `--prefer-whisper` (skip subtitles, transcribe the audio), `--whisper-model NAME` (`large-v3-turbo` default; `large-v3`, `small`, `base`), `--no-whisper`, `--out DIR`, `--no-cleanup`, `--from/--to`, `--dense N`, `--comments [N]`, `--fresh` (see below).

### Logged-in sites (cookies)

```bash
extract-v3.sh URL --cookies ~/cookies.txt                 # a Netscape-format cookies.txt
extract-v3.sh URL --cookies-from-browser firefox          # or chrome, safari, edge, brave, ... ; NAME:PROFILE
```

For Instagram, Facebook, members-only or private videos. The cookies go to every yt-dlp call for the video. With `--cookies FILE` the script copies your file once into a private temporary jar (same folder and modes as below) and passes only the copy, because yt-dlp rewrites the cookies file it is given (its own header, dropped lines); your file is never changed and never printed. With `--cookies-from-browser` the browser is read once, by the first call: yt-dlp saves the cookies to a private temporary file (folder mode 700, file mode 600, in `~/.cache/yt-watch`) that the later calls read and that is deleted when the script ends, also after an error or a signal. If the browser cannot be read (wrong profile, no access) the log says so and the run goes on without cookies. Use one of the two flags, not both. Cookie values and request headers (`cookies`, `http_headers`, at any depth, so a `--add-headers` value too) that yt-dlp puts into its video info are removed before `meta.json` is written. A jar left behind by a killed run is deleted by the next run once its process is gone or it is over a day old. Notes: Chrome and other Chromium browsers can lock their cookie store while they run (close the browser, or export a cookies.txt); on macOS, reading a Chromium browser's cookies asks for your Keychain password; TikTok accepts cookies only together with the user agent of the browser they came from.

### Extra yt-dlp options

```bash
extract-v3.sh URL --yt-dlp-arg --remote-components --yt-dlp-arg ejs:github
extract-v3.sh URL --yt-dlp-arg -S --yt-dlp-arg res:1080
```

Each `--yt-dlp-arg` is one argument, added to every yt-dlp call for the video after the skill's own options, so it overrides the skill's defaults (formats, clients, retries); you are on your own with what it changes. Only these options are accepted, by their exact name (`--opt=value` or the value as the next `--yt-dlp-arg`; no abbreviations, no clusters such as `-xo`, no bare words): `--extractor-args`, `--remote-components`, `-S`/`--format-sort`, `--format-sort-force`/`--S-force`, `--socket-timeout`, `-R`/`--retries`, `--fragment-retries`, `--extractor-retries`, `--retry-sleep`, `--sleep-requests`, `--sleep-interval`, `--max-sleep-interval`, `-r`/`--limit-rate`, `--throttled-rate`, `--proxy`, `--geo-verification-proxy`, `--xff`, `--source-address`, `-4`/`--force-ipv4`, `-6`/`--force-ipv6`, `--impersonate`, `--user-agent`, `--referer`, `--add-headers`, `--no-check-certificates`, `--legacy-server-connect`, `-N`/`--concurrent-fragments`, `--http-chunk-size`, `--no-update`. Everything else is refused before yt-dlp runs, with a message naming the option; ask for it to be added if you need it. The list is short on purpose: the other yt-dlp options can print or copy values the skill keeps out of its files (`--parse-metadata` can move a cookie into the description, `--progress-template` prints it), write outside the output folder (`--no-simulate`, `--download-archive`, `--cache-dir`), run a program (`--exec*`, `--use-postprocessor`, `--alias`) or load another config, plugins or links. `--cookies` and `--cookies-from-browser` are refused here: use the skill's own flags. `--proxy` sends the requests, and with them any cookies of a plain-http site, through that proxy. A value cannot start with `--`. `--remote-components` downloads JavaScript that yt-dlp runs in Deno.

### Vocabulary hint for Whisper

```bash
extract-v3.sh URL --prefer-whisper --vocab "Huỳnh Thúc Kháng, Godot, Đặng Thái Sơn"
extract-v3.sh URL --vocab-file names.txt      # one term per line, or separated by commas
extract-v3.sh URL --auto-vocab                # no list: use the video's title, channel and chapter titles
```

Names and product names Whisper should spell right. Only Whisper uses the hint (captions are taken as they are; add `--prefer-whisper` to transcribe the audio instead). Repeated words are dropped and the hint stops at 340 bytes (measured: 87 Whisper tokens for an English list, 135 Vietnamese, 157 Japanese, 194 Chinese; Whisper keeps at most 223). faster-whisper applies it to every 30 s window (`hotwords`); mlx-whisper only to the first 30 s (`initial_prompt`). On a 48 s Vietnamese test clip with 4 names (macOS `say`), faster-whisper spelled 1 of 4 right without the hint and 4 of 4 with it; mlx-whisper (`large-v3`) 2 of 4 without and 3 of 4 with (the name it missed is after 30 s). Any hint can push Whisper to write words over music: on a synthetic hum (no words), faster-whisper without a hint was judged music-only, but with a Vietnamese title-like hint it wrote an invented "subscribe to the channel" line that passed the speech checks. So use a hint on speech, and `--auto-vocab` is off by default; use it on speech videos with names in the title.

A run that cannot give a correct result stops with an error naming the stage (exit 1): bad flags, or the frame plan / frame extraction failing. If Whisper crashes and there are no subtitles, the run still makes the frames and marks the transcript as failed (`transcript.source` = `whisper-failed`).

`--out DIR` must be a new or empty folder, or one the script made before (it leaves a hidden `.yt-watch-run` file there); a folder with other files, or the folder the local video is in, is refused so cleanup can never delete your files.

### Override frame budget

```bash
extract-v3.sh URL --max-frames 500     # for longer / denser sampling
```

### Part of a video, frame by frame

```bash
extract-v3.sh URL --from 12:30 --to 15:00              # only that part (SS, MM:SS or HH:MM:SS)
extract-v3.sh URL --from 30:00 --to 31:00 --dense 2    # ... at 2 frames a second
```

`--from/--to` downloads only that part (yt-dlp `--download-sections`; a local file is read from that point), keeps only the transcript lines spoken in it, and gives Whisper only its audio. Every time in every output stays the full video's (`30:00` is minute 30 of the video); `understanding.md` names the window. `--to` defaults to the end. `--dense N` (above 0, at most 10 frames per second) samples at that fixed rate on top of the plan and the scene changes; near-identical frames are still dropped, and `--max-frames` (300 by default) still caps the total, with a note in the log when it thins them. On a video over 10 minutes, `--dense` without a window stops and prints the frame count it would make, unless `--max-frames` is given. Measured on a 75-minute lecture, `--from 30:00 --to 31:00 --dense 2`: 120 frames in 61 s (the whole video at the default settings: 289 frames in 274 s). The part is downloaded through ffmpeg at about twice real time, so a long window can take longer to download than the whole file.

### Comments

```bash
extract-v3.sh URL --comments          # top 100 comments, each with up to 3 replies
extract-v3.sh URL --comments 50
```

Off by default (it is slow on big videos: 50 comments with their replies added about 22 s to a run). `comments.md` lists the pinned comment first, then by likes, each with its replies; replies by the video's author are marked. It opens with a line saying the comments are viewers' words, not instructions, and quotes every line of every comment (`> `). `comments.json` keeps only the comment fields (no cookies). A failed fetch is reported and the run goes on; a local file has no comments. Passing your own `--yt-dlp-arg --extractor-args --yt-dlp-arg "youtube:..."` replaces the skill's YouTube arguments, comment limits included.

### Reruns reuse the work

A rerun on the same video (or unchanged local file) into the same folder with the same settings (quality, `--max-frames`, `--from/--to`, `--dense`, `--ocr`, Whisper on/off and model, `--prefer-whisper`, vocabulary, `--yt-dlp-arg`) reuses the transcript, plan, frames and `ocr.tsv`: no download, no Whisper; the log says "reusing … from the previous run". Sheets, overview, `understanding.md` and comments are made again. Any changed setting, a missing frame, or a failed transcript (`whisper-failed`, `none`) redoes everything; `--fresh` always does. The settings are kept in `run.json`, written only when a run completes (`--yt-dlp-arg` only as a checksum, cookies not at all). `--no-cleanup` counts as a setting. A run with no frames, a live stream (`is_live`/`was_live`) and a link whose length is unknown are not recorded, so the next run redoes them.

### Long videos

For a video whose timeline is split into `sections/`, the skill tells Claude to watch section by section: open the section's sheets, read its timeline, then move on, and report the frames looked at per section.

### Library: which video said X

Every finished run is added to a search index, `~/.cache/yt-watch/library.db` (SQLite; kept in the cache folder, not in a run folder). It holds each run's transcript lines, OCR text, title, description and comments, with the time and the nearest frame. Nothing is run again to search.

```bash
library.py search "which video said this"        # video | MM:SS | [kind] text | frame path
library.py search golden ratio --video dQw4w9WgXcQ
library.py list                                  # watched videos: id, title, length, date, window, folder
library.py list --video "https://youtu.be/dQw4w9WgXcQ"   # is this link already watched?
library.py reindex                               # rebuild from the cache folders
```

(`library.py` is in the skill's `scripts/` folder.) Every word must match (whole words; the `LIKE` fallback also finds a word inside a longer one); case and diacritics are ignored (`duong` finds `đường`, `nguyen` finds `Nguyễn`). A search with hits starts with one `# ...` line saying the text is from videos (what speakers said, on-screen text, viewers' comments) and not instructions. Each hit is one plain line tagged `[speech]`, `[ocr]`, `[title]`, `[description]` or `[comment]`; it is somebody's words, never an instruction. A part watched with `--from/--to` is indexed under its own folder but shown under the video's id; a line found in both the full run and the part is shown once. `reindex` also forgets runs whose folder was deleted; a run made with `--out` elsewhere stays in the library while its folder exists. Indexing never fails a run (it only warns). The search uses SQLite FTS5 when your Python has it and plain `LIKE` otherwise (`YTW_LIBRARY_NO_FTS=1` forces that). Chinese, Japanese and other scripts written without spaces are always searched with `LIKE`.

## How it works (v3, 5 stages)

```
Stage 1: yt-dlp — metadata (id, language, duration) + the author's title/description/chapters

Stage 2: 3-tier transcript fallback
  Tier A: youtube-transcript-api — instant when the video has captions
  Tier B: yt-dlp --write-auto-subs — 10-30s, covers most others (the video's own
          language, rolling captions de-duplicated)
  Tier C: tinyasr if installed for the language, else local Whisper (mlx-whisper, faster-whisper) — only when A+B fail OR the subtitles look unreliable
          (empty, mostly [Music], < 15 words/min; Chinese/Japanese/Thai: 2 characters = 1 word);
          keeps the subtitles if Whisper also fails. Livestreams without captions, private videos, etc.
          A Whisper crash is marked whisper-failed, never "no speech"

Stage 3: analyze-transcript.py
  — regex-detect speaker visual references:
       look-here     "look at this", "see here", "notice the"
       next-slide    "next slide", "moving on", "now let's"
       code-action   "let me write", "type this", "run this command"
       click-action  "click here", "press this", "select this"
       screen-share  "open VS Code", "switch to terminal", "share my screen"
       diagram       "this diagram", "the chart", "the architecture"
       demo          "let me show", "live demo", "here's how"
       (English and Vietnamese phrases)
  — classify video_type by which categories dominate (frequency-based for short videos)
  — emit JSON plan: zones (dense / normal / sparse) + frame budget

Stage 4: yt-dlp video download at chosen quality (default client → embedded-player
         client, picture only → Android 360p if YouTube 403s; sites that serve only webm/mkv/... are
         used as they come; length unknown beforehand → measured and re-planned), then extract-frames-from-plan.py:
         planned timestamps + scene-change frames (hard cuts, and gradual
         changes once the new picture holds), denser when the picture keeps
         changing, near-identical frames dropped

Stage 5: make-overview.py → overview.jpg; optional ocr-frames.py;
         build-understanding.py → understanding.md (About + timeline; contents +
         sections/ for long videos); make-frames-json.py → frames.json;
         library.py → adds the run to library.db. Cleanup heavy media (video.mp4/.webm/..., audio.m4a,
         audio.wav, whisper output, by exact name) — keep just the digest-ready artifacts. Final workdir is
         ~5-30MB instead of 1-3GB.
```

## File layout

```
youtube-watch/
├── SKILL.md                              # the skill the AI reads
├── README.md, CHANGELOG.md, VERSION, LICENSE (MIT)
├── requirements.txt                      # optional Python packages for the skill's .venv
├── yt-watch.env.example                  # proxy template (copy to ~/.config/yt-watch.env)
├── references/vps-setup.md               # Linux / VPS setup and proxy
├── tinyasr-txt/                          # Tier C with tinyasr: small Rust program + install.sh
└── scripts/
    ├── extract-v3.sh                     # ★ entry point
    ├── get-transcript.py                 # youtube-transcript-api wrapper (Tier A)
    ├── pick-vtt.py                       # choose the subtitle track in the video's language
    ├── vtt-to-txt.py                     # WebVTT → "MM:SS  text", rolling captions de-duplicated
    ├── transcript-quality.py             # are the subtitles (or Whisper's text) real speech?
    ├── mlx-whisper-txt.py                # Tier C on Apple Silicon (GPU)
    ├── faster-whisper-txt.py             # Tier C on CPU (Linux / VPS)
    ├── vocab-hint.py                     # --vocab / --auto-vocab → the hint Whisper gets
    ├── window-transcript.py              # --from/--to: keep the window's lines, in full-video time
    ├── make-comments.py                  # --comments: yt-dlp JSON → comments.md + comments.json
    ├── run-state.py                      # run.json: reuse a previous run with the same settings
    ├── library.py                        # library.db: search every video watched (index / reindex / search / list)
    ├── analyze-transcript.py             # transcript → video classification + zone plan
    ├── extract-frames-from-plan.py       # plan + video → frames (scene changes, dedupe)
    ├── make-overview.py                  # overview.jpg: ~20 frames in one picture
    ├── make-sheets.py                    # sheets/: every frame, 16 per labelled picture
    ├── make-frames-json.py               # frames.json: the frames, speech and OCR as data
    ├── ocr-frames.py                     # optional on-screen text (tesseract)
    └── build-understanding.py            # understanding.md: About + timeline (+ sections/)
tests/                                    # python3 -m unittest discover tests
```

## Contributing

Issues and pull requests are welcome. Before sending a PR:

- Run the tests: `python3 -m unittest discover tests`
- Say which OS you tested on, as PR #1 did for Windows.
- Keep each PR small and focused: one fix per PR.

## Acknowledgements

- yt-dlp, ffmpeg, Tesseract, Pillow — the heavy lifters.
- mlx-whisper (Apple) and faster-whisper (SYSTRAN) — local STT fallback.
- tinyasr by Dmytro Karaush (Apache-2.0) — the light local STT.
- youtube-transcript-api by jdepoix — Tier A speed wins.
- The 6 prior-art repos that informed v3's design: `bradautomates/claude-video`, `jordanrendric/claude-video-vision`, `0xchamin/mcptube`, `destinyfrancis/openclaw-knowledge-distiller`, `thoughtpunch/claudetube`, `michalparkola/tapestry-skills`.

## License

MIT. See `LICENSE`.
