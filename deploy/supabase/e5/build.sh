#!/usr/bin/env bash
# Build outside the checkout. Never put model files in Git.
set -euo pipefail
out="$1"
work="$2"
mkdir -p "$out" "$work"
python3 deploy/supabase/e5/pack.py "$work"
python3 -m ziglang cc -target wasm32-freestanding -O3 -nostdlib -msimd128 -ffreestanding \
  -Wl,--no-entry -Wl,--export-memory -Wl,--strip-all deploy/supabase/e5/encoder.c -o "$out/encoder.wasm"
cp "$work/core.bin" "$work/vocab.bin" "$out/"
python3 deploy/supabase/e5/check.py prepare "$out" "$work"
