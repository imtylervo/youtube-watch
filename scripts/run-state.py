#!/usr/bin/env python3
"""run.json: the settings of the last complete run in an output folder, to reuse its work.

  run-state.py check <workdir> [--local FILE] KEY=VALUE...
      exit 0 when the previous run had exactly these settings (and, with --local, the same file:
      path, size and modification time) and its transcript, plan and every frame are still there;
      prints the resolution it recorded (a run with no frames is never reused). Exit 1 otherwise. A transcript that failed
      (whisper-failed) or is missing (none) is never reused: a rerun should try again.
  run-state.py write <workdir> --resolution WxH [--local FILE] KEY=VALUE...
      records the settings (written to a temporary file, then renamed).

Values must not hold secrets: the caller passes a checksum for anything sensitive.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

NOT_REUSED = {"whisper-failed", "none", ""}


def settings_of(pairs: list[str], local: str | None) -> dict[str, str]:
    out = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise SystemExit(f"run-state.py: expected KEY=VALUE, not {pair!r}")
        out[key] = value
    if local:
        st = os.stat(local)
        out["local_file"] = f"{os.path.abspath(local)}|{st.st_size}|{st.st_mtime_ns}"
    return out


def intact(work: Path, settings: dict[str, str]) -> bool:
    try:
        source = (work / "transcript.source").read_text(encoding="utf-8").strip()
        plan = json.loads((work / "plan.json").read_text(encoding="utf-8"))
        index = (work / "frame_index.txt").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    if source in NOT_REUSED or not isinstance(plan, dict) or not (work / "transcript.txt").is_file():
        return False
    if settings.get("ocr") == "1" and not (work / "ocr.tsv").is_file():
        return False
    names = [l.split("\t")[0] for l in index.splitlines() if l.strip()]
    if not names:   # "every listed frame exists" is true of an empty list: a run without frames is never reused
        return False
    return all(re.fullmatch(r"frame_\d+\.jpg", n) and (work / "frames" / n).is_file() for n in names)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=("check", "write"))
    p.add_argument("workdir")
    p.add_argument("--local")
    p.add_argument("--resolution", default="unknown")
    p.add_argument("pairs", nargs="*")
    args = p.parse_intermixed_args()   # options may sit between the positionals (Python < 3.12 needs this)
    work = Path(args.workdir)
    try:
        settings = settings_of(args.pairs, args.local)
    except OSError as e:
        sys.stderr.write(f"run-state.py: cannot read {args.local}: {e}\n")
        return 1
    path = work / "run.json"
    if args.action == "write":
        part = work / "run.json.part"
        part.write_text(json.dumps({"settings": settings, "resolution": args.resolution},
                                   ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(part, path)
        return 0
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 1
    if not isinstance(stored, dict) or stored.get("settings") != settings or not intact(work, settings):
        return 1
    print(str(stored.get("resolution") or "unknown"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
