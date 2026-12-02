#!/usr/bin/env python3
"""Write frames.json: a run's frames, speech and on-screen text as data, for tools and agents.

Built from the same files, and the same code, as understanding.md (build-understanding.py):
frame_index.txt, transcript.txt, ocr.tsv, sheets/index.txt and sections/section_NN.md. Run it after
the sheets, OCR and sections exist. One entry per frame whose file exists:

  {"file": "frames/frame_0001.jpg", "t": 12.5, "label": "normal|dense|scene",
   "sheet": "sheets/sheet_01.jpg" | null, "section": "sections/section_01.md" | null,
   "speech": "what was said from this frame until the next", "ocr": "on-screen text or empty"}

t is seconds of the full video (also in a --from/--to run). Top level: schema_version (1), video
(id, title, channel, url, duration_sec, window), transcript_source, settings, frames.
Only the fields named here are copied: nothing else from meta.json (so no cookies), and of the
run's settings only the ones in SETTING_TYPES (no vocabulary, links, file paths or checksums).
Written to a temporary file, then renamed; exits 1 and writes nothing when there are no frames.

Usage: make-frames-json.py <workdir> --video-id ID --duration SEC [--resolution WxH] [KEY=VALUE ...]
       (KEY=VALUE: the run's settings, as given to run-state.py)
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

SCHEMA_VERSION = 1


def load_understanding():
    path = Path(__file__).resolve().with_name("build-understanding.py")
    spec = importlib.util.spec_from_file_location("ytw_build_understanding", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BU = load_understanding()


def as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def as_number(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else f


def as_flag(v):
    return v == "1"


# settings key -> (name in frames.json, converter)
SETTING_TYPES = {
    "quality": ("quality", str), "max_frames": ("max_frames", as_int), "from": ("from_sec", as_int),
    "to": ("to_sec", as_int), "dense": ("dense", as_number), "ocr": ("ocr", as_flag),
    "whisper": ("whisper", as_flag), "whisper_model": ("whisper_model", str),
    "prefer_whisper": ("prefer_whisper", as_flag), "skill_version": ("skill_version", str),
}


def settings_block(pairs: list[str], resolution: str) -> dict:
    given = dict(p.partition("=")[::2] for p in pairs if "=" in p)
    out = {}
    for key, (name, conv) in SETTING_TYPES.items():
        if key in given:
            out[name] = conv(given[key]) if conv is as_flag or given[key] != "" else None
    out["resolution"] = resolution
    return out


def text_of(meta: dict, key: str):
    v = meta.get(key)
    return " ".join(v.split()) if isinstance(v, str) and v.strip() else None


def section_of_frames(work: Path) -> dict[str, str]:
    """frame name -> the sections/section_NN.md that holds it (the long-video split)."""
    out = {}
    folder = work / "sections"
    if not folder.is_dir():
        return out
    for p in sorted(folder.iterdir()):
        if re.fullmatch(r"section_\d+\.md", p.name) and p.is_file() and not p.is_symlink():
            for m in re.finditer(r"^### \[[^\]\n]*\] (frame_\d+\.jpg)", BU.read(p), re.M):
                out.setdefault(m.group(1), f"sections/{p.name}")
    return out


def sheet_spans(work: Path) -> dict[tuple[int, int], str]:
    """(first, last frame number) -> the sheets/sheet_NN.jpg that holds those frames."""
    out = {}
    for name, span, _ in BU.sheet_rows(work):
        first, last = (int(x) for x in span.split("-"))
        out[(first, last)] = f"sheets/{name}"
    return out


def build(work: Path, video_id: str, duration: int | None, resolution: str, pairs: list[str]) -> dict:
    index = [f for f in BU.parse_index(BU.read(work / "frame_index.txt"))
             if re.fullmatch(r"frame_\d+\.jpg", f[0]) and (work / "frames" / f[0]).is_file()]
    if not index:
        raise SystemExit("make-frames-json.py: no frames to list")
    lines = BU.parse_transcript(BU.read(work / "transcript.txt"))
    ocr = {}
    for row in BU.read(work / "ocr.tsv").splitlines():
        name, _, text = row.partition("\t")
        if text.strip():
            ocr[name] = text.strip()
    blocks = BU.make_blocks(index, lines, ocr)
    sheets = sheet_spans(work)
    sections = section_of_frames(work)
    frames = []
    for block, (name, t, label) in zip(blocks, index):
        number = BU.frame_number(name)
        frames.append({
            "file": f"frames/{name}", "t": t, "label": label or "normal",
            "sheet": next((s for (lo, hi), s in sheets.items() if lo <= number <= hi), None),
            "section": sections.get(name),
            "speech": " ".join(text for _, text in block.spoken),
            "ocr": block.ocr,
        })
    meta = BU.load_meta(str(work / "meta.json")) or {}
    settings = settings_block(pairs, resolution)
    window = None
    if settings.get("from_sec") is not None and settings.get("to_sec") is not None:
        window = {"from_sec": settings["from_sec"], "to_sec": settings["to_sec"]}
    url = meta.get("webpage_url")
    source = BU.read(work / "transcript.source").strip().splitlines()
    return {
        "schema_version": SCHEMA_VERSION,
        "video": {"id": video_id, "title": text_of(meta, "title"),
                  "channel": text_of(meta, "channel") or text_of(meta, "uploader"),
                  "url": url if isinstance(url, str) and url.startswith(("http://", "https://")) else None,
                  "duration_sec": duration, "window": window},
        "transcript_source": source[0] if source else "none",
        "settings": settings,
        "frames": frames,
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("workdir")
    p.add_argument("--video-id", required=True)
    p.add_argument("--duration", type=int)
    p.add_argument("--resolution", default="unknown")
    p.add_argument("pairs", nargs="*")
    args = p.parse_intermixed_args()
    work = Path(args.workdir)
    data = build(work, args.video_id, args.duration, args.resolution, args.pairs)
    part = work / "frames.json.part"
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, work / "frames.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
