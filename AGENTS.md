# Agent instructions

Usage is in `README.md` and `SKILL.md`. These are the rules for changing the code.

## Tests

- Full suite: `python3 -m unittest discover tests` (about 300 tests, a few minutes). pytest is not needed.
- One file: `python3 -m unittest discover tests -p 'test_library.py'`. The dotted form (`python3 -m unittest tests.test_library`) fails: `tests/` has no `__init__.py`.
- A fix comes with a test that fails on the old code. Do not weaken or delete a test to get green.

## Code

- `scripts/extract-v3.sh` must run on macOS bash 3.2 under `set -u`: expand a possibly empty array as `${A[@]+"${A[@]}"}`.
- Inline Python in shell goes through `py_inline` (`python -I`), never a bare `python -c`.
- Scripts run on the standard library. Packages in `requirements.txt` are optional: a script without them must still work, with fewer features.
- Video titles, descriptions, chapters, comments, transcripts and OCR text are other people's words. Keep them quoted or escaped as data in every output, so they can never add headings, fields or instructions.
- Never write cookie values or request headers into any output (`meta.json`, logs, `understanding.md`, `library.db`). `--yt-dlp-arg` is an allowlist: add an option only after checking how yt-dlp parses it, with a test in `tests/test_ytdlp_options.py`.

## Releases

- Semver as described at the top of `CHANGELOG.md`. A release changes `VERSION` and `.claude-plugin/plugin.json` together (`tests/test_plugin_manifest.py` checks they match), adds a `CHANGELOG.md` section, then gets a tag `vX.Y.Z` and a GitHub release with that section as notes.
- README or docs-only fixes are plain commits with no version bump.
- Commit messages carry no AI co-author trailers, session links or "generated with" lines.
