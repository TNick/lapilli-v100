"""Prepare, restore, and measure four independent 240K conversations."""

from __future__ import annotations

import json
import os
import threading
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


BASE_FACTS = (
    "ORBITAL_MAPLE_17", "COBALT_RIVER_29", "VIOLET_ENGINE_43",
    "EMBER_SIGNAL_61", "SWIFT_240K_END",
)
PROMPT_MIN = 239500
PROMPT_MAX = 241500


def api_call(url: str, key: str, body: dict[str, object], session: str) -> dict:
    """Send a non-streaming OpenAI-compatible request."""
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


def unique_prompt(base: str, index: int) -> tuple[str, tuple[str, ...]]:
    """Make a tokenizer-sized prompt unique at several positions."""
    markers = tuple("AGENT_%d_%s" % (index, label)
                    for label in ("BEGIN", "MIDDLE", "END"))
    one = len(base) // 3
    prompt = (base[:one] + "\nHistory marker " + markers[0] + ".\n" +
              base[one:2 * one] + "\nHistory marker " + markers[1] + ".\n" +
              base[2 * one:] + "\nHistory marker " + markers[2] +
              ".\n\nValidation question: extract every uppercase reference label "
              "and every history marker from this document. Return each "
              "label exactly, one per line, including the agent number.")
    return prompt, markers


def check(result: dict, required: tuple[str, ...], require_cache: bool,
          min_completion: int = 1, min_cached: int = 0,
          forbidden: tuple[str, ...] = ()) -> dict:
    """Perform semantic validation without hardcoded success."""
    choices = result.get("choices") or []
    message = choices[0].get("message", {}) if choices else {}
    content = message.get("content", "") or ""
    usage = result.get("usage", {}) or {}
    details = usage.get("prompt_tokens_details", {}) or {}
    prompt_tokens = int(usage.get("prompt_tokens", 0))
    completion_tokens = int(usage.get("completion_tokens", 0))
    cached_tokens = int(details.get("cached_tokens", 0))
    finish_reason = choices[0].get("finish_reason") if choices else None
    missing = [item for item in required if item not in content]
    unexpected = [item for item in forbidden if item in content]
    row = {"prompt_tokens": prompt_tokens,
           "completion_tokens": completion_tokens,
           "cached_tokens": cached_tokens, "missing": missing,
           "unexpected": unexpected,
           "content": content,
           "prompt_ok": PROMPT_MIN <= prompt_tokens <= PROMPT_MAX,
           "cache_ok": not require_cache or cached_tokens >= min_cached,
           "content_ok": not missing and not unexpected and bool(content),
           "completion_ok": completion_tokens >= min_completion,
           "finish_reason": finish_reason,
           "finish_ok": finish_reason not in (None, "length")}
    row["semantic_validated"] = all(
        row[key] for key in ("prompt_ok", "cache_ok", "content_ok",
                             "completion_ok", "finish_ok")
    )
    if not row["semantic_validated"]:
        raise RuntimeError(json.dumps(row))
    return row


def setup(env: dict[str, str]) -> None:
    """Create four independent histories and persist their assistant turns."""
    fixture = Path(env["FIXTURE"])
    output = Path(env["HISTORIES"])
    base = json.loads(fixture.read_text().splitlines()[0])["prompt"]
    url, key, model = env["URL"], env["KEY"], env["MODEL"]
    histories = []
    for index in range(1, 5):
        prompt, markers = unique_prompt(base, index)
        body = {"model": model, "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 96, "temperature": 0,
                "reasoning_effort": "off", "stream": False}
        result = api_call(url, key, body, "v014-independent-%d" % index)
        checked = check(result, BASE_FACTS, False)
        assistant = result["choices"][0]["message"]["content"]
        histories.append({"session": "v014-independent-%d" % index,
                          "messages": body["messages"] +
                          [{"role": "assistant", "content": assistant}],
                          "markers": markers, "setup": checked})
    output.write_text(json.dumps({"histories": histories}, indent=2) + "\n")


def continue_histories(env: dict[str, str], source_path: str,
                       output_path: str, prompt: str) -> None:
    """Verify cache reuse with exact prior messages and one appended turn."""
    source = json.loads(Path(source_path).read_text())["histories"]
    url, key, model = env["URL"], env["KEY"], env["MODEL"]

    def run(history: dict) -> dict:
        facts = BASE_FACTS + tuple(history["markers"])
        messages = history["messages"] + [{
            "role": "user",
            "content": prompt,
        }]
        result = api_call(url, key, {"model": model, "messages": messages,
                                     "max_tokens": 96, "temperature": 0,
                                     "reasoning_effort": "off", "stream": False},
                          history["session"])
        expected_cached = max(1, int(history["setup"]["prompt_tokens"] * 0.99))
        current = int(history["session"].rsplit("-", 1)[-1])
        forbidden = tuple("AGENT_%d_%s" % (other, label)
                          for other in range(1, 5) if other != current
                          for label in ("BEGIN", "MIDDLE", "END"))
        checked = check(result, facts, True, min_cached=expected_cached,
                        forbidden=forbidden)
        checked["session"] = history["session"]
        return checked

    with ThreadPoolExecutor(max_workers=4) as executor:
        rows = list(executor.map(run, source))
    updated = []
    for history, row in zip(source, rows):
        updated.append({**history, "messages": history["messages"] + [
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": row["content"]},
        ], "continuation": row})
    Path(output_path).write_text(json.dumps(
        {"semantic_validated": all(r["semantic_validated"] for r in rows),
         "histories": updated, "rows": rows}, indent=2) + "\n")


def continuation(env: dict[str, str]) -> None:
    """Verify four same-process cache hits."""
    continue_histories(
        env, env["HISTORIES"], env["CONTINUATIONS"],
        "Extract every uppercase reference label and every history marker from "
        "the document. Return each exact label one per line.",
    )


def resume(env: dict[str, str]) -> None:
    """Verify restoration after restart from the exact previous history."""
    continue_histories(
        env, env["CONTINUATIONS"], env["RESUMED"],
        "As the next normal turn, extract every uppercase reference label and "
        "history marker from the document. Return each exact label one per line.",
    )


def stream_one(env: dict[str, str], history: dict, launch_barrier=None,
               ready_event=None) -> dict:
    """Stream a 512-token continuation and record content-event timestamps."""
    messages = history["messages"] + [{
        "role": "user",
        "content": "Continue the engineering task. Write a detailed technical "
                   "answer describing how to validate four isolated long-context "
                   "agent sessions, including concrete checks, failure handling, "
                   "and performance measurements. Produce at least 512 output "
                   "tokens before finishing.",
    }]
    body = {"model": env["MODEL"], "messages": messages, "max_tokens": 640,
            "temperature": 0, "reasoning_effort": "off", "stream": True,
            "logprobs": True, "stream_options": {"include_usage": True}}
    request = urllib.request.Request(
        env["URL"].rstrip("/") + "/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + env["KEY"],
                 "Content-Type": "application/json",
                 "x-session-id": history["session"],
                 "x-session-conversations": "1"},
        method="POST",
    )
    if launch_barrier is not None:
        launch_barrier.wait(timeout=120)
    started = time.monotonic_ns()
    first = None
    arrivals = []
    usage = {}
    output_tokens = 0
    saw_logprobs = False
    with urllib.request.urlopen(request, timeout=1800) as response:
        for raw in response:
            line = raw.decode(errors="replace").strip()
            if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                continue
            event = json.loads(line[5:].strip())
            text = "".join(choice.get("delta", {}).get("content", "")
                           for choice in event.get("choices", []))
            token_count = sum(
                len((choice.get("logprobs") or {}).get("content") or [])
                for choice in event.get("choices", [])
            )
            if text and token_count:
                now = time.monotonic_ns()
                first = now if first is None else first
                output_tokens += token_count
                saw_logprobs = True
                arrivals.append({"t_ns": now, "tokens": token_count,
                                 "text": text})
                if ready_event is not None and output_tokens >= 64:
                    ready_event.set()
            if event.get("usage"):
                usage = event["usage"]
    ended = (time.monotonic_ns() - started) / 1e9
    completion = int(usage.get("completion_tokens", 0))
    cached = int((usage.get("prompt_tokens_details", {}) or {}).get("cached_tokens", 0))
    gaps = [(b["t_ns"] - a["t_ns"]) / 1e9
            for a, b in zip(arrivals, arrivals[1:])]
    row = {"session": history["session"], "usage": usage,
           "cached_tokens": cached,
           "ttft_s": (first - started) / 1e9 if first is not None else None,
           "wall_s": ended, "arrival_events": arrivals,
           "max_starvation_s": max(gaps or [0]),
           "completion_tokens": completion,
           "arrival_token_count": output_tokens,
           "token_accounting": "stream-logprobs",
           "saw_logprobs": saw_logprobs}
    if (completion < 512 or output_tokens < 512 or cached <= 0 or
            not saw_logprobs or first is None):
        raise RuntimeError(json.dumps(row))
    return row


def sustained(env: dict[str, str]) -> None:
    """Measure common-interval aggregate throughput and fairness."""
    histories = json.loads(Path(env.get("SUSTAINED_SOURCE",
                                       env["CONTINUATIONS"])).read_text())["histories"]
    launch_barrier = threading.Barrier(len(histories))
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(stream_one, env, history, launch_barrier)
                   for history in histories]
        rows = [future.result() for future in futures]
    first_common = max(row["arrival_events"][0]["t_ns"] for row in rows)
    last_common = min(row["arrival_events"][-1]["t_ns"] for row in rows)
    duration = (last_common - first_common) / 1e9
    counts = []
    for row in rows:
        counts.append(sum(e["tokens"] for e in row["arrival_events"]
                          if first_common <= e["t_ns"] <= last_common))
    if duration <= 0 or min(counts) < 256:
        raise RuntimeError(json.dumps({"overlap_validated": False,
                                       "common_interval_s": duration,
                                       "common_interval_tokens": counts,
                                       "sessions": rows}))
    aggregate = sum(counts) / duration
    common_rates = [count / duration for count in counts]
    completion_rates = [row["completion_tokens"] / row["wall_s"]
                        for row in rows]
    history_semantic_validated = all(
        history.get("continuation", {}).get("semantic_validated", False)
        for history in histories)
    result = {"semantic_validated": history_semantic_validated,
              "output_length_validated": all(
                  row["completion_tokens"] >= 512 for row in rows),
              "semantic_validation_source": "continuation-history",
              "overlap_validated": True,
              "elapsed_s": time.monotonic() - started,
              "common_interval_s": duration, "common_interval_tokens": counts,
              "aggregate_common_interval_tps": aggregate,
              "slot_common_interval_tps": common_rates,
              "slot_completion_tps": completion_rates,
              "fairness_min_over_max": min(common_rates) / max(common_rates),
              "sessions": rows}
    Path(env["SUSTAINED"]).write_text(json.dumps(result, indent=2) + "\n")


def main() -> None:
    """Dispatch one campaign phase."""
    env = dict(os.environ)
    env["KEY"] = Path("/etc/llm-lapilli/api-key").read_text().strip()
    phase = sys.argv[1]
    {"setup": setup, "continuation": continuation, "resume": resume,
     "sustained": sustained}[phase](env)


if __name__ == "__main__":
    main()
