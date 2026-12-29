# Verifying the source candidate

The [results](results.json) summarize a local run of 0.1.0rc2 against [public draft 2](https://github.com/Protabyte/Specification-for-Autonomous-Systems/tree/858bae646a8e144967701f936f91577b6096cd83) on macOS with Python 3.12. The [provenance record](provenance.json) identifies the exact CLI, contract, verifier, expected outcomes and summary by SHA-256. Raw subprocess logs and historical reports are excluded.

| Check | Observed result |
| --- | ---: |
| Pinned draft files checked against the manifest | 217 |
| Official records matching their expected outcome | 193 of 193 |
| Local probe groups matching their expected outcome | 39 of 39 |
| Inspection projections matching the source fields | 3 of 3 |
| Deliberate defects detected on disposable copies | 2 of 2 |
| Python socket and DNS attempts observed by the harness | 0 |
| Draft snapshot after the run | Unchanged |

## How the checks work

The [oracle](oracle.json) lists the expected outcomes derived from the published filenames. It expects 69 valid and 124 invalid records. Draft 2 adds `nothing-judged` to five result examples. Their digests, the draft commit, manifest digest and contract digest have been updated. The filenames, expected outcomes and 39 local probe definitions are unchanged. Before running the CLI, the verifier matches the full example list and each recorded digest to the pinned export.

The verifier starts the CLI in a subprocess and compares its response, exit code and file digests with the expected values. For inspection it compares projected fields with the source record. The local probes cover malformed input, unsupported schemas, symlinks, manifest integrity and changes to the selected schema. The controls disable the schema digest check or force a valid result on temporary copies. Each must produce an observed mismatch.

## Replay

Follow the [setup and replay instructions](../CONTRIBUTING.md#reproduce-the-behavior-checks). Use fresh output paths and Python with assertions enabled. The verifier records source digests in place of the execution directory. Keep fresh raw reports local because diagnostics can include input data.

A focused run accepts `--fixture` followed by a draft-relative example name or `--probe` followed by a probe identifier from the oracle. A focused run covers only the requested items.

## Limits

These are structural and integrity checks. They do not assess conformance or authorize a release. The candidate was replayed by its preparer using pre-existing expectations. This is not an independent external audit. The socket trap covers instrumented Python calls. The snapshot checks names, content, modes and modification times, excluding access times. These observations do not cover all system calls, concurrent filesystem attacks, resource exhaustion, numeric precision boundaries, other platforms or installed packages.
