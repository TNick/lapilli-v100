#!/usr/bin/env bash
set -euo pipefail

source=/opt/llm-v100-alternatives/persist/worktrees/swift-v014-cooperative-prefill
build=/opt/llm-v100-alternatives/persist/build/lapilli-swift-v014-cooperative
cuda=/opt/llm-v100-alternatives/toolchains/cuda-12.9/bin/nvcc
ffmpeg=/usr/include/x86_64-linux-gnu

mkdir -p "$build"
cmake -S "$source" -B "$build" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CUDA_COMPILER="$cuda" \
  -DCMAKE_CUDA_ARCHITECTURES=70 \
  -DBASALT_BUILD_BENCH=ON \
  -DBASALT_MODELS=qwen4exp \
  -DBASALT_NVTX=ON \
  -DBASALT_FFMPEG_HEADERS="$ffmpeg"
ninja -C "$build" -j2 basalt
