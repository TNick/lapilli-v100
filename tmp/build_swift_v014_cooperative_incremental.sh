#!/usr/bin/env bash
set -euo pipefail

base=/opt/llm-v100-alternatives/persist/build/lapilli-v014-upgrade
source=/opt/llm-v100-alternatives/persist/worktrees/lapilli-v014-upgrade
candidate=/opt/llm-v100-alternatives/persist/worktrees/swift-v014-cooperative-prefill
out=/opt/llm-v100-alternatives/persist/worktrees/swift-v014-cooperative-prefill/bin/basalt
overlay=/opt/llm-v100-alternatives/persist/build/lapilli-swift-v014-cooperative-incremental

mkdir -p "$overlay" "$(dirname "$out")"

compile=$(ninja -C "$base" -t commands \
  CMakeFiles/serve_shared.dir/src/program/serve/session_engine.cpp.o \
  | grep -- ' -c ' | tail -1)
compile=$(printf '%s\n' "$compile" | sed \
  -e "s|CMakeFiles/serve_shared.dir/src/program/serve/session_engine.cpp.o.d|$overlay/session_engine.cpp.o.d|g" \
  -e "s|CMakeFiles/serve_shared.dir/src/program/serve/session_engine.cpp.o|$overlay/session_engine.cpp.o|g" \
  -e "s|$source/src/program/serve/session_engine.cpp|$candidate/src/program/serve/session_engine.cpp|g")
eval "$compile"

# Run generated archive and link commands from the original build directory.
# Ninja emits their object paths relative to that directory.
cd "$base"

archive=$(ninja -C "$base" -t commands libserve_shared.a \
  | grep 'rm -f libserve_shared.a' | tail -1)
archive=$(printf '%s\n' "$archive" | sed \
  -e "s|CMakeFiles/serve_shared.dir/src/program/serve/session_engine.cpp.o|$overlay/session_engine.cpp.o|g" \
  -e "s|libserve_shared.a|$overlay/libserve_shared.a|g")
eval "$archive"

link=$(ninja -C "$base" -t commands basalt \
  | grep ' -o ' | tail -1)
link=$(printf '%s\n' "$link" | sed \
  -e "s|/opt/llm-v100-alternatives/persist/worktrees/lapilli-v014-upgrade/bin/basalt|$out|g" \
  -e "s|libserve_shared.a|$overlay/libserve_shared.a|g")
eval "$link"

sha256sum "$out"
