#!/usr/bin/env python3
"""Build the vocabulary hint Whisper gets, so names and product names come out spelled right.

  vocab-hint.py --vocab "Claude, Godot" [--vocab "Nguyễn"] [--vocab-file words.txt]
  vocab-hint.py --meta meta.json            # the video's title, channel and chapter titles

Prints one line ("Claude, Godot, Nguyễn") or nothing. Terms are split on commas, semicolons, new lines
and title separators (" | ", " - ", "、", ...); a word already used earlier is dropped, and the hint stops
at MAX_BYTES of UTF-8 at a word boundary. Whisper keeps at most 223 prompt tokens, and the prompt shares
the 448-token window with the transcript. Hints cut at 340 bytes measured 87 (English), 135 (Vietnamese),
157 (Japanese) and 194 (Chinese) tokens with Whisper's large-v3-turbo tokenizer.
Exit 1 only when --vocab-file cannot be read; an unreadable meta.json gives no hint.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

MAX_BYTES = 340
SPLIT = re.compile(r"[,;\n|•·，、；｜。]+|\s[-–—:]\s")
PUNCT = ".,!?\"'()[]{}“”‘’«»"


def terms_from_meta(path: str) -> list[str]:
    try:
        with open(path, encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(meta, dict):
        return []
    out = [meta.get("title"), meta.get("channel") or meta.get("uploader")]
    for chapter in meta.get("chapters") or []:
        if isinstance(chapter, dict):
            out.append(chapter.get("title"))
    return [t for t in out if isinstance(t, str) and t.strip()]


def build(texts: list[str], max_bytes: int = MAX_BYTES) -> str:
    seen: set[str] = set()
    kept: list[str] = []
    size = 0
    for text in texts:
        for term in SPLIT.split(text):
            words = []
            for word in term.split():
                key = word.strip(PUNCT).casefold()
                if not key or key in seen:
                    continue
                sep = 1 if words else (2 if kept else 0)
                cost = len(word.encode("utf-8")) + sep
                if size + cost > max_bytes:
                    # A run longer than the whole cap (a Chinese or Japanese title has no spaces) is cut
                    # at a character boundary; any other word that does not fit ends the hint.
                    if len(word.encode("utf-8")) > max_bytes:
                        room = max_bytes - size - sep
                        cut = word.encode("utf-8")[:max(room, 0)].decode("utf-8", "ignore")
                        if cut:
                            words.append(cut)
                    if words:
                        kept.append(" ".join(words))
                    return ", ".join(kept)
                seen.add(key)
                words.append(word)
                size += cost
            if words:
                kept.append(" ".join(words))
    return ", ".join(kept)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--vocab", action="append", default=[], help="terms, separated by commas")
    ap.add_argument("--vocab-file", help="a text file of terms (one per line, or separated by commas)")
    ap.add_argument("--meta", help="meta.json from yt-dlp: title, channel and chapter titles")
    args = ap.parse_args()

    texts = list(args.vocab)
    if args.vocab_file:
        try:
            with open(args.vocab_file, encoding="utf-8") as f:
                texts.append(f.read())
        except (OSError, UnicodeDecodeError) as e:
            sys.exit(f"error: --vocab-file {args.vocab_file}: {e}")
    if args.meta:
        texts += terms_from_meta(args.meta)
    hint = build(texts)
    if hint:
        print(hint)


if __name__ == "__main__":
    main()
