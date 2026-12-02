#!/usr/bin/env python3
"""Keep the transcript lines of a time window, in the full video's time.

Reads "MM:SS  text", "M:SS  text" or "HH:MM:SS  text" lines (a line without a time belongs
to the line before it). --shift S first adds S seconds to every time: Whisper run on the cut
audio of a window writes times from 00:00, and they become the full video's times. Then only
lines with FROM <= time < TO are kept. Times are written as MM:SS, or HH:MM:SS from one hour on.

Usage: window-transcript.py <transcript.txt> --from SEC --to SEC [--shift SEC]   (text on stdout)
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

STAMP = re.compile(r"^(?:(\d+):)?(\d+):(\d{2})\s+(.*)$")


def stamp(sec: int) -> str:
    h, rest = divmod(sec, 3600)
    return f"{h:02d}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60:02d}:{rest % 60:02d}"


def window(text: str, start: int, end: int, shift: int = 0) -> list[str]:
    out: list[str] = []
    ts = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        m = STAMP.match(line)
        if m:
            ts = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + shift
            body = m.group(4)
        else:
            body = line.strip()
        if ts is not None and start <= ts < end:
            out.append(f"{stamp(ts)}  {body}")
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("transcript")
    p.add_argument("--from", dest="start", type=int, required=True)
    p.add_argument("--to", dest="end", type=int, required=True)
    p.add_argument("--shift", type=int, default=0)
    args = p.parse_args()
    text = Path(args.transcript).read_text(encoding="utf-8", errors="replace")
    lines = window(text, args.start, args.end, args.shift)
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to the ANSI code page
    sys.stdout.write("".join(l + "\n" for l in lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
