"""Measure three cached decodes while one session appends a tool result."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from four_history_240k_campaign import BASE_FACTS, stream_one


def call(url: str, key: str, body: dict, session: str) -> dict:
    """Send one authenticated non-streaming request."""
    request = urllib.request.Request(
        url.rstrip("/") + "/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json",
                 "x-session-id": session,
                 "x-session-conversations": "1"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=1800) as response:
        return json.load(response)


def main() -> None:
    """Run the mixed cached workload and write machine-readable evidence."""
    root = Path(os.environ["ROOT"])
    histories = json.loads(Path(os.environ["HISTORIES"]).read_text())["histories"]
    url = os.environ["URL"]
    key = Path("/etc/llm-lapilli/api-key").read_text().strip()
    tool_fact = "MIXED_TOOL_FACT_47"
    tool_result = "\n".join(
        "tool_result row %04d: repository inspection completed" % i
        for i in range(1400)
    ) + "\nUnique tool fact: " + tool_fact
    tool_history = histories[3]
    tool_messages = tool_history["messages"] + [
        {"role": "user", "content": "Tool result follows. Summarize it and "
         "repeat the unique tool fact exactly.\n" + tool_result},
    ]
    body = {"model": os.environ["MODEL"], "messages": tool_messages,
            "max_tokens": 96, "temperature": 0, "reasoning_effort": "off",
            "stream": False}

    def run_tool() -> dict:
        started = time.monotonic_ns()
        result = call(url, key, body, tool_history["session"])
        ended = time.monotonic_ns()
        usage = result.get("usage", {})
        details = usage.get("prompt_tokens_details", {}) or {}
        content = result["choices"][0]["message"].get("content", "")
        prior_prompt_tokens = int(
            tool_history.get("continuation", {}).get("usage", {}).get(
                "prompt_tokens", 0))
        expected_cached = int(prior_prompt_tokens * 0.99)
        row = {"session": tool_history["session"],
               "prompt_tokens": usage.get("prompt_tokens", 0),
               "cached_tokens": details.get("cached_tokens", 0),
               "completion_tokens": usage.get("completion_tokens", 0),
               "wall_s": (ended - started) / 1e9,
               "expected_cached_tokens": expected_cached,
               "tool_fact": tool_fact in content,
               "content": content}
        if (row["prompt_tokens"] >= 262144 or
                row["cached_tokens"] < expected_cached):
            raise RuntimeError(json.dumps(row))
        if not row["tool_fact"]:
            raise RuntimeError(json.dumps(row))
        return row

    decode_histories = histories[:3]
    ready_events = [threading.Event() for _ in decode_histories]
    launch_barrier = threading.Barrier(len(decode_histories))
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(
            stream_one,
            {**os.environ, "KEY": key, "SUSTAINED": str(root / "unused")},
            history, launch_barrier, ready_event)
                   for history, ready_event in zip(decode_histories,
                                                   ready_events)]
        deadline = time.monotonic() + 180
        while not all(event.is_set() for event in ready_events):
            for future in futures:
                if future.done():
                    future.result()
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "three decoder sessions did not reach 64 tokens")
            time.sleep(0.1)
        tool_future = executor.submit(run_tool)
        rows = [future.result() for future in futures]
        tool = tool_future.result()
    result = {"semantic_validated": all(
                  row["completion_tokens"] >= 512 for row in rows) and
              tool["tool_fact"],
              "decode_sessions": rows, "tool_session": tool,
              "tool_prompt_tokens": tool["prompt_tokens"],
              "tool_cache_validated": tool["cached_tokens"] >= tool[
                  "expected_cached_tokens"],
              "launch_barrier": "three-decoders-before-tool"}
    Path(os.environ["OUT"]).write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
