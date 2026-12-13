"""Measure one cached 240K continuation without rebuilding its history."""

from __future__ import annotations

import json
import os
from pathlib import Path

from four_history_240k_campaign import stream_one


def main() -> None:
    """Stream one existing 240K history and write timing evidence."""
    source = json.loads(Path(os.environ["SOURCE"]).read_text())
    history = source["histories"][0]
    row = stream_one(dict(os.environ), history)
    usage = row["usage"]
    row["generation_tps"] = row["completion_tokens"] / row["wall_s"]
    row["arrival_tps"] = row["arrival_token_count"] / row["wall_s"]
    row["prompt_tokens"] = int(usage.get("prompt_tokens", 0))
    row["cached_tokens"] = int(row.get("cached_tokens", 0))
    Path(os.environ["OUT"]).write_text(json.dumps(row, indent=2) + "\n")
    if row["completion_tokens"] < 512 or row["cached_tokens"] < 239000:
        raise RuntimeError(json.dumps(row))


if __name__ == "__main__":
    main()
