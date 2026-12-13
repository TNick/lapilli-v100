# Swift v0.14 Four-Slot Prefill Optimization

## Scope

This bounded comparison used Swift Qwen4 v0.14, the existing external-MTP
pack, both V100 GPUs in split mode, INT8 KV, `max-context=262144`, four
slots, and the same four persisted independent histories. No model, context,
GPU placement, or KV format changed.

The change under test was the existing engine's safe chunk-boundary scheduling
path with `prefill=auto:8192`, instead of the incumbent automatic prefill
quantum. The unsafe `beside_` path was not enabled.

## Candidate result

The candidate passed the four-session semantic, cache, overlap, output-length,
and controller restoration gates.

| Measurement | Result |
| --- | ---: |
| Common simultaneous interval | 15.646 s |
| Aggregate decode throughput | 159.592 tok/s |
| Slot 1 throughput | 39.626 tok/s |
| Slot 2 throughput | 40.649 tok/s |
| Slot 3 throughput | 39.690 tok/s |
| Slot 4 throughput | 39.626 tok/s |
| Fairness, minimum/maximum | 0.975 |
| Completion per slot | 640 tokens |
| Cached history per slot | 240,063–240,137 tokens |

The candidate also passed the mixed workload in which three agents decode
while the fourth appends a substantial tool result:

- decode wall time fell from approximately 83.5 s to 74.6 s;
- mean decode TTFT fell from approximately 52.1 s to 46.7 s;
- maximum observed starvation fell from approximately 16.27 s to 12.90 s;
- tool-prefill wall time fell from approximately 17.9 s to 14.9 s;
- semantic isolation and cache reuse remained valid.

The sustained decode result is effectively equal to the incumbent cached
result of approximately 160.0 tok/s, so the improvement is primarily bounded
prefill responsiveness rather than raw decode throughput.

## Operational state

The candidate was run through the host controller and restored successfully.
The live mode is `lapilli-swift`, the authenticated API is healthy, and the
incumbent production configuration remains active for immediate rollback.

The selectable candidate configuration is:

```text
tmp/swift-v014-4slot-240k-pf8192.json
```

The benchmark and maintenance scripts are in `tmp/`. The source branch and
all changes are published at:

```text
codex/swift-v014-four-slot-optimization
```

Latest operational-branch commit: `29c1407e`.

## Limitations

This was one bounded candidate run, not a three-repetition release campaign.
The target workload gate passed, but the candidate has not been promoted over
the incumbent production profile. The remaining architectural limitation is
exclusive layer-split prefill; `prefill=auto:8192` bounds its interference at
safe synchronized chunk boundaries without making the unsafe concurrent path
active.

## Cooperative candidate validation

The separate branch `codex/swift-v014-cooperative-prefill` was built without
rebuilding CUDA objects. The changed serving translation unit was compiled in
an overlay, then the serving archive and `basalt` were relinked. The candidate
binary SHA-256 was:

```text
b40fda3b9758bbf9ce0c7ea1066bee4f369bf374d67a8d7c2f448c0622c572a
```

The candidate was run through the host controller using the previously
validated four-history cache namespace. It passed semantic validation,
four-way decoder completion, tool-result retrieval, cache-hit validation and
controller restoration:

| Session | Cached tokens | Completion | TTFT (s) | Wall (s) | Max starvation (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 240,063 | 640 | 49.290 | 75.463 | 12.892 |
| 2 | 240,063 | 640 | 48.870 | 75.233 | 12.892 |
| 3 | 240,137 | 640 | 44.190 | 74.309 | 12.894 |

The fourth session appended the tool result with 240,137 cached tokens,
generated 66 tokens, completed in 20.639 seconds and retrieved its unique
fact. The result file reported both `semantic_validated=true` and
`tool_cache_validated=true`. Production was restored with `lapilli-swift`
healthy after the run.

This bounded run confirms correctness and safe scheduling handoff, but it does
not establish a raw decode-throughput improvement over the 159.592 tok/s
baseline. The candidate therefore remains a separately published validation
branch; the operational profile stays on the validated `auto:8192`
configuration.

## Single-agent 240K comparison

Using the existing `resumed.json` history and the warmed cache, one normal
continuation was measured without rebuilding the conversation. On the
operational four-slot profile (`max-running=4`, `prefill=auto:8192`), the
request used 240,341 cached tokens and generated 640 tokens. The client
observed 0.284 s TTFT and 93.45 tok/s; the engine's decode interval reported
97.2 tok/s. The engine ran the request as a solo window, with no other active
slot in that request's batch.

The exact installed dedicated profile (`max-running=1`) was then run through
the controller against the same cache and history. It used 240,341 cached
tokens and generated 640 tokens. Its engine decode interval reported 97.3
tok/s. Both profiles reported the same speculative telemetry:

```text
accepted drafts: 70%
average draft length (dl): 1.7
```

The four-slot profile allocates state for four 262,144-token slots, while the
dedicated profile allocates one. Despite that extra idle-slot capacity, the
steady single-agent decode difference was 0.1 tok/s, below measurement noise.
Idle slot allocation therefore does not measurably reduce single-agent
generation throughput in this configuration.

The dedicated client's end-to-end wall measurement included service-start
queueing and was not used for the throughput comparison; engine-timed decode
telemetry is the comparable measure. Both controller runs restored the
operational `lapilli-swift` service successfully.
