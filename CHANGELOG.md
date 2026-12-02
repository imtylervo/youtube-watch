# Changelog

Versions follow [semver](https://semver.org): major = breaking CLI or output change, minor = new feature, patch = fix. The current version is in `VERSION`; each release has a git tag `vX.Y.Z`.

## 4.2.2 (2026-12-02)

Correctness fixes: every run now gives a correct result, marks what failed, or stops with an error that names the stage.

- Fix: a Whisper crash (out of memory, Ctrl-C, any error) was reported as "found no speech" and wrote `transcript.whisper-rejected.txt`, so the video was described as having no voice-over; a crash part-way kept the cut transcript as if complete. Both Whisper scripts now write their file only after a complete run (to a `.part` file, then renamed), and the script checks Whisper's exit status. A crash prints "⚠ Whisper failed (…, exit N) — no transcript" and writes no `transcript.whisper-rejected.txt`. The run keeps the subtitles if there are any; else it still makes the frames (sampled as for a video without speech), sets `transcript.source` / `TRANSCRIPT_TIER` to `whisper-failed`, says in the header of `understanding.md` that the transcript failed, and exits 0.
- Fix: Chinese, Japanese and Thai speech failed the 15 words/minute check (words were counted by spaces), so real transcripts were thrown away as music-only and good captions were called unreliable. In scripts written without spaces (Chinese, Japanese kana, Thai, Lao, Khmer, Burmese) every 2 characters now count as one word. mlx-whisper's filter for lines invented over music counted the same way and dropped long Chinese segments; it now uses the same count.
- Fix: a link copied from a playlist (`watch?v=X&list=...`) made yt-dlp walk the whole playlist, and the folder, length and frames could come from the playlist's first video while the transcript came from X. Every yt-dlp call now passes `--no-playlist`.
- Fix: local files were named by file name only, so `Tết clip.mp4` and `Tốt clip.mp4` (both `T_t_clip`), or two `video.mp4` from different folders, shared one output folder. A local file's folder is now its cleaned name plus a checksum of its full path (`Tết clip-1a2b3c4d`); the same file keeps the same folder. Results of local files watched with 4.2.1 or older stay in the old folder and are not reused.
- Fix: ids from other sites that had to be cleaned (since 4.2.1 odd characters become `_` and ids are cut at 80) could collide (`clip.v1` and `clip v1`). Such ids now get a checksum of the original id. Ids that were already safe, including every YouTube id, are unchanged, so existing caches keep working.
- Fix: a run reused `audio.wav` / `audio.m4a`, Whisper output and subtitle files an earlier run left in the folder (with `--no-cleanup`, an interrupted run, or a reused `--out`), so a video could get another video's transcript. They are removed at the start of each run.
- Fix: when the length was unknown before the download (direct links, some streams) and there was no transcript, the plan held no frames and the run exited 0 with 0 frames; with a transcript the frames stopped at the last spoken line. The downloaded file is now measured and the frames planned again over its real length.
- Fix: clips with 5 or fewer caption lines (Shorts, TikTok) lost their captions. Any non-empty subtitle file is now accepted and judged by `transcript-quality.py`.
- Fix: a site that serves only webm (or another container without merging) failed with "video file not found". The script now uses `video.webm`, `video.mkv`, `video.mov`, `video.m4v`, `video.flv` or `video.3gp` as it comes, and cleanup removes those exact names.
- Fix: Windows with Python 3.14 or older crashed on Vietnamese or Chinese text (the console uses the ANSI code page). Python now runs in UTF-8 mode (`-X utf8`), and the scripts that print text set their output to UTF-8 and name the encoding on every file they open. Tested by simulating a cp1252 console on macOS, not on Windows.
- Fix: `--max-frames 0` crashed the planner and the run still exited 0 with no frames. `--max-frames` must now be a whole number of 1 or more, and a failing frame plan (Stage 3) or frame extraction (Stage 4) stops the run with exit 1 and the stage name.
- Fix: a quoted `"~/clip.mp4"` was treated as a link. A leading `~/` is now expanded.
- Fix: an explicit `YOUTUBE_WATCH_PYTHON` was ignored when the skill had its own `.venv`. It now always wins. `get-transcript.py` also reads `youtube.com/live/<id>` links.
- Fix: inline Python (`python -c`) ran with the caller's folder first on its import path, so a `json.py` or `datetime.py` there was imported and run. Inline code (standard library only) now runs isolated (`-I`), and the package checks for youtube-transcript-api and faster-whisper run from the skill's own folder. Script calls (`python script.py`) already looked in the script's folder, not the caller's, and are unchanged, so packages installed with `pip install --user` keep working.
- Confirmed with a test: a relative `--out` gets its `overview.jpg` (fixed in 4.2.1).

## 4.2.1 (2026-12-02)

Safety fixes. Output paths are unchanged.

- Fix: `--out` pointing at a folder of the user's own files deleted them. Cleanup removed every `video*.mp4` and `video*.m4a` there (a local `video-final.mp4` watched with `--out` set to its own folder was deleted, along with any `video_backup.mp4` beside it), and a local source named `video.mp4` was replaced by a link to itself, even with `--no-cleanup`. Now `--out` is refused when the folder already holds files and was not made by youtube-watch, and when the local video is inside it. Every output folder gets a hidden `.yt-watch-run` file; folders in `~/.cache/yt-watch` keep working without it. A folder made with `--out` by an earlier version has no such file, so a rerun into it is refused: use a new folder. A real `video.mp4` is never replaced by a link.
- Fix: cleanup deletes exact names only: `video.mp4`, `video.m4a`, `audio.m4a`, `audio.wav`, `whisper-out.*`, and yt-dlp's leftover parts (`video.f*.mp4`, `video.f*.m4a`, `video.*.part`, `video.*.ytdl`, `audio.m4a.part`, `audio.m4a.ytdl`). Reruns no longer delete the whole `sheets/` and `sections/` folders or every `frame_*.jpg`; only `sheet_NN.jpg` + `index.txt`, `section_NN.md` and `frame_NNNN.jpg`.
- Fix: a crafted link could make the output folder land outside the cache, where cleanup then deleted files. The video id from yt-dlp now keeps only `A-Z a-z 0-9 _ -` (at most 80 characters; an id with no letter or digit becomes `url-<checksum of the link>`), and the default folder must resolve inside `~/.cache/yt-watch`. YouTube ids are unchanged; ids from other sites that held other characters get `_` in their place.
- Fix: a "link" starting with `-` reached yt-dlp as an option, so a crafted argument could make it run a command. Such arguments are now refused before yt-dlp runs, and every yt-dlp call puts `--` before the link.
- Fix: yt-dlp read a `yt-dlp.conf` from the folder the script was started in, so a file there could add options (including commands to run). yt-dlp now runs from the skill's cache folder. Your global yt-dlp config (`~/.config/yt-dlp/config`, e.g. proxy settings) is still used.
- Fix (Whisper slot limit from 4.2.0): the lock files sat in shared `/tmp` and were opened in a way another local user could abuse; `YTW_WHISPER_SLOTS=0` waited forever; with Homebrew's `flock` under macOS's bash 3.2 the run died. The locks now live in a folder only you can open (`$XDG_RUNTIME_DIR/yt-watch-whisper`, else `~/.cache/yt-watch/.locks`), slots are at least 1, the lock no longer uses syntax that bash 3.2 lacks (tested with a stand-in `flock`, not the real one), and after 30 minutes of waiting Whisper runs anyway with a warning.
- A relative `--out` is turned into an absolute path at the start, which also gives such runs their `overview.jpg` again.

## 4.2.0 (2026-11-04)

- At most 2 faster-whisper transcriptions run at once (`YTW_WHISPER_SLOTS`, default 2); others print "waiting for a free Whisper slot" and continue when one frees. Each large model holds about 2 GB of RAM: twelve parallel runs (several agents watching videos at once) used 16 GB of a 24 GB machine and the out-of-memory killer took down the whole user session. Uses `flock` (Linux); the Mac mlx-whisper path is unchanged.
- Clips up to 3 minutes (Shorts, Reddit, TikTok) are sampled at least every 5 s, whatever their type. A 62 s narrated map animation was planned as `talking-head` (1 frame / 30 s) and got 3 frames; it now gets 13.
- Sites other than YouTube: when no format matches the default `<=720p mp4 + m4a` (e.g. Reddit's v.redd.it HLS, where video and audio are separate and vertical videos are 1280 px tall), retry once with the best video+audio sorted by the shorter side (`-S res:<height>`), so a 720x1280 vertical video downloads at 720p. YouTube's download path is unchanged.
- Fix: every Reddit video (`v.redd.it/<id>/HLSPlaylist.m3u8`) got the same output folder `HLSPlaylist`, so a second one overwrote the first. The default folder is now `vreddit-<id>`.
- Fix: when YouTube blocked the metadata request, every run used the folder `video/`, so videos extracted at the same time overwrote each other. The folder now takes the 11-character id from the URL (`watch?v=`, `youtu.be/`, `shorts/`, `live/`, `embed/`).

## 4.1.1 (2026-10-30)

- Fix (Windows, from PR #1 by @tuanmcd): `extract-v3.sh` embedded the `plan.json` path inside a `python -c` string, which Git Bash does not convert, so the plan values came back as `?` and the run died on the hour arithmetic. The path is now passed as `sys.argv[1]`.
- Fix (Windows): ffmpeg builds on Windows crash in fontconfig when `drawtext` names no font, so no contact sheets were made. `make-sheets.py` now names `C:/Windows/Fonts/arial.ttf` on Windows only; macOS and Linux run the same filter as before.

## 4.1.0 (2026-10-26)

- Gradual scene changes: ffmpeg's scene score compares neighbouring frames, so a fade or a motion graphic that builds up over a second was never a scene change, and a video made of them got only the plan's sparse frames. `extract-frames-from-plan.py` now also counts a picture as changed when it differs from the one 1.5 s earlier far more than from the one 1 s later (it changed, then it holds), from the same ffmpeg decode. A moving camera changes about as much before as after, so handheld footage and slow pans do not count. Gradual changes are written as `scene` and feed the visual-heavy check; one within 2 s of a hard cut is that cut and is skipped; over the frame budget they come after the transcript's dense frames (a 1-hour test with dense zones keeps all 117 dense frames). Measured old → new, frames: a 1:55 talking-head video with fading motion graphics 15 → 27 (nearly every graphic now has one); a 4:55 animated short film 10 → 65 (0 → 39 scene changes; total time 16 → 25 s); a 19 s handheld clip 1 → 1; a 5:22 screen tutorial 61 → 75; a 1:42 editing-app tutorial 16 → 34; a 5:34 edited talk to camera 93 → 108. Scene detection on a 1-hour video: 22.3 → 22.4 s. (The "12 frames in 16 s" figure in earlier notes was recorded with 4.0.2.)
- Install as a Claude Code plugin: `/plugin marketplace add imtylervo/youtube-watch`, then `/plugin install youtube-watch@youtube-watch`. The repo root is the plugin (`.claude-plugin/plugin.json`, `marketplace.json`, `icon.png`); git-clone installs work as before. SKILL.md calls the script through `${CLAUDE_SKILL_DIR}`, so it works from either location. For plugin installs, `extract-v3.sh` also finds a Whisper venv at `~/.local/share/youtube-watch/.venv`, outside the plugin folder that updates replace.
- README: demo video, plugin install, and how the skill compares with claude-real-video.

## 4.0.2 (2026-10-26)

- Fix: a local video file (`extract-v3.sh ~/clip.mp4`) failed with "is not a valid URL", although SKILL.md says local `.mp4`/`.mov` work. Local files now skip the caption tiers, get their transcript from Whisper on the file's audio and their frames from the file itself; the file is linked, never copied or deleted. Tested on a 4 min 55 s film: 90 transcript lines and 12 frames in 16 s.

## 4.0.1 (2026-10-26)

- Cleanup before going public: removed links to a private repo, personal examples and notes, the comparison with the removed v1/v2 extractors and an unmeasured "~95% understanding" claim; proxy providers are examples, not recommendations; `transcript-quality.py` reasons are in English; README file layout and output list match the current scripts.

## 4.0.0 (2026-10-26)

- Removed the legacy extractors `extract.sh` (v1, scene changes only) and `extract-v2.sh` (fixed sampling + OCR on every frame). `extract-v3.sh` covers both: it adds a frame at every scene change, and `--ocr` reads on-screen text. Callers of `extract.sh` should call `extract-v3.sh` (same `transcript.txt` and `frames/` outputs; it has no `--scene`/`--range` options).

## 3.5.0 (2026-10-26)

- Removed the whisper.cpp tier (and its `~/.cache/whisper/ggml-*.bin` models). Tier C is now mlx-whisper on Apple Silicon, else faster-whisper. whisper.cpp scored 43.4% word error on the Vietnamese vlog test (mlx-whisper 13.3%, faster-whisper 13.9%) and invented lines over music. Without either Python package, Tier C is skipped with a message. The legacy `extract.sh` / `extract-v2.sh` are unchanged.

## 3.4.0 (2026-10-26)

- Tier C tries **mlx-whisper** first on Apple Silicon (`scripts/mlx-whisper-txt.py`), only when the model is already in the HuggingFace cache (exit 3 otherwise, then faster-whisper, then whisper.cpp). It reuses faster-whisper's Silero VAD and drops a segment that spans a whole ~30 s window with under 1 word/s (a stock line made up over music). On 5 min of a Vietnamese vlog against YouTube's captions: mlx-whisper large-v3-turbo 13.3% word error in 11 s, faster-whisper large-v3 13.9% in 274 s, whisper.cpp large-v3-turbo 43.4% in 13 s (it repeated "Hãy subscribe cho kênh ..." 8 times).
- When VAD finds no speech at all, the video is marked music/sound only (`transcript.whisper-rejected.txt`) instead of "no transcript".
- Sheet labels are drawn with Pillow when ffmpeg has no `drawtext` (Homebrew's ffmpeg), so every cell shows its frame number and time.
- Fix: with no known video language, Tier C crashed on macOS's bash 3.2 (`FW_LANG[@]: unbound variable`) and was skipped (since 3.2.0).
- `requirements.txt` lists the optional packages for the skill's `.venv` (Python 3.11).

## 3.3.1 (2026-10-26)

- Whisper output is checked like subtitles (`transcript-quality.py`). On a music-only video whisper.cpp wrote `*music*` tags and invented "We'll be right back"; that text is now rejected (kept as `transcript.whisper-rejected.txt`) and the video is planned as `no-speech`. `*music*` counts as a tag.
- Audio fallback: when every audio-only format 403s, the audio is taken from the 360p progressive stream (format 18), which still downloaded in that case.
- Warns when yt-dlp is more than 60 days old: an old yt-dlp was the cause of the 403s above (2026.03.17 failed, 2026.10.21 worked).
- `SKILL.md`: a "When something fails" section (update yt-dlp before trying a VPN; rerun the script instead of downloading by hand, and delete anything fetched by hand).

## 3.3.0 (2026-10-19)

- New `sheets/sheet_NN.jpg` (made by `scripts/make-sheets.py`): **every** kept frame, 16 per picture (4x4, 640x360 cells), each labelled with its frame number and time; `sheets/index.txt` lists the frames of each sheet. A 15-minute video fits in about 8 pictures.
- `SKILL.md` and `understanding.md` now say to open every sheet before watching or summarizing a video, and to report how many frames were looked at. Before, the skill only said to look at `overview.jpg` (~20 frames) and then "the frames you need", so a "watch this carefully" request could be answered from 3 pictures out of 131. Only a narrow question about one moment may skip the rest.
- If ffmpeg has no `drawtext` filter, the sheets are built without labels (the order is still in `index.txt`).

## 3.2.1 (2026-10-15)

- Videos with no speech (e.g. a screen recording with music only) no longer end up with 0 frames and a 0 s duration. The `(no transcript available)` placeholder is no longer read as speech, and the planner gets the video's real length from yt-dlp (`--duration`): with no transcript it samples a frame every 3 s over the whole video (`video_type: no-speech`); with a transcript that ends early it still covers the full length.

## 3.2.0 (2026-10-14)

- Audio fallback (Tier C) uses faster-whisper with Silero VAD when it is installed in the skill's `.venv`, and passes the video's language; whisper.cpp stays as the fallback. On a Vietnamese test clip, whisper.cpp running `large-v3-turbo` replaced real speech with an invented line; faster-whisper with the same model transcribed it correctly (4.7% off YouTube's captions on a 4.7-min vlog).
- yt-dlp gets `--js-runtimes node` when deno is missing (newer yt-dlp needs a JS runtime for YouTube; without it downloads 403).
- `transcript.source` can now be `faster-whisper-<model>`.

## 3.1.0 (2026-09-29)

- 720p frames by default, 403 retry with the embedded-player client before the 360p fallback.
- Scene-change frames, near-duplicate frames dropped, denser sampling when the picture keeps changing.
- Subtitles in the video's own language; unreliable subtitles fall back to Whisper (`large-v3-turbo` default).
- `understanding.md` with *About this video* and a frame-by-frame timeline; `sections/` for long videos; `overview.jpg`.
- Linux VPS support: portable Whisper lookup and on-demand proxy.

## 3.0.0 (2026-05-07)

- First release as its own repo: content-aware `extract-v3.sh`, 3-tier transcript (captions API, yt-dlp subtitles, whisper.cpp).
