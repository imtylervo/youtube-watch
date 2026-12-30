#!/usr/bin/env bash
# Build tinyasr-txt and install it with its language packs for youtube-watch's Tier C.
#   tinyasr-txt/install.sh [PACK...]     default: vi en-ru-uk
# PACK is a file name in https://github.com/dkaraush/tinyasr/tree/main/models without .tzf.gz
# (ja, ko, zh, fr-de, …; about 35 MB each). Needs git, gzip and cargo (Rust 1.88+).
set -euo pipefail

COMMIT="c2e03f26442ab2e4b9e14c3919a85eede2f86d84"   # pinned: the version tested here, models included
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="${YTW_TINYASR_DIR:-$HOME/.local/share/youtube-watch/tinyasr}"
PACKS=("$@"); [[ $# -gt 0 ]] || PACKS=(vi en-ru-uk)

SRC="$HERE/tinyasr"   # Cargo.toml's path dependency; git-ignored
if [[ ! -d "$SRC/.git" ]]; then
  # The full repository is about 2 GB of model history: fetch only the files used here.
  git clone -q --filter=blob:none --no-checkout https://github.com/dkaraush/tinyasr.git "$SRC"
fi
PATTERNS=(/Cargo.toml /LICENSE /src/ /models/silero_vad.onnx.gz /models/tinylid.bin.gz)
for pack in "${PACKS[@]}"; do PATTERNS+=("/models/$pack.tzf.gz"); done
git -C "$SRC" sparse-checkout set --no-cone "${PATTERNS[@]}"
git -C "$SRC" checkout -q "$COMMIT"
for pack in "${PACKS[@]}"; do
  [[ -f "$SRC/models/$pack.tzf.gz" ]] || { echo "no such language pack: $pack" >&2; exit 1; }
done

cargo install --quiet --locked --path "$HERE" --root "$DEST"
for file in "$SRC"/models/*.gz; do
  name="$(basename "${file%.gz}")"
  gzip -dc "$file" > "$DEST/$name.part" && mv "$DEST/$name.part" "$DEST/$name"
done
"$DEST/bin/tinyasr-txt" --check --models "$DEST"
echo "installed in $DEST: ${PACKS[*]}"
