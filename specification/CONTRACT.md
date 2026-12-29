# Protabyte CLI command contract

This experimental CLI reads local files. It checks draft integrity and record structure. It does not run a specification, determine conformance, grant authority or accept evidence. The [public specification](https://github.com/Protabyte/Specification-for-Autonomous-Systems/tree/858bae646a8e144967701f936f91577b6096cd83) defines the rules. This document describes the tool.

## Inputs and outputs

Use Python 3.12 on a POSIX host with descriptor-relative filesystem access. Run `python -B -m protabyte_cli` from the source root with the arguments below. The CLI leaves the supplied draft and records untouched. It does not download schemas or resolve external references.

The schema commands use public draft 2 at commit `858bae646a8e144967701f936f91577b6096cd83`. Its `MANIFEST.sha256` has SHA-256 `d19cca0102bc2601c5be89cd6f999a96e9719bd0170a3ce6518e32a263f95e80`.

Both schema commands require this exact manifest. They return exit code `2` if the manifest differs or the selected schema fails its digest check. This includes exports of Draft 1 and revisions with an updated manifest on `main`. The optional digest on `draft check` applies only to that command.

A structured response is one JSON document followed by a newline. Each response includes `scope`, `status` and `conformance_assessed` set to `false`. Runtime errors have status `error` and a nonempty `message`. Argument errors may instead produce usage text on standard error.

| Exit | Meaning |
| --- | --- |
| 0 | The requested check or inspection succeeded. |
| 1 | The record failed the selected schema or the draft files did not match the manifest. |
| 2 | The command could not complete safely. Causes include invalid arguments, malformed input, I/O errors, unsupported schemas, pin mismatches and unavailable dependencies. |

## `draft check --draft DIR [--expected-manifest-sha256 HEX]`

Scope is `draft-integrity-only`. Supply an exported tree with a manifest and its regular files. Every row consists of a lowercase SHA-256 digest, two spaces and a relative POSIX path. The manifest cannot list itself. Reject unsafe paths, duplicate entries, malformed rows, symlinks and special files. There is no exception for Git metadata. Empty directories do not affect the inventory.

The optional pin must be 64 lowercase hexadecimal characters. A pin mismatch returns 2. Without the pin this is only a local consistency check. A digest does not authenticate the publisher.

Return `intact` or `mismatch` with `manifest_sha256`, the number of files hashed in `checked_files`, and sorted `missing`, `extra` and `changed` lists.

## `spec validate --draft DIR --schema KIND RECORD`

Scope is `schema-structure-only`. Allowed kinds are `specification`, `case`, `suite`, `result`, `decision-record`, `resolution-request` and `run-event`. Check the pinned manifest and the selected schema's digest, identifier and Draft 2020-12 dialect. The command does not check the rest of the inventory.

Require strict UTF-8 JSON. Reject duplicate members, non-finite numbers and trailing garbage. Use `jsonschema` 4.26.0 with format checks and no external retrieval. Respect the selected schema's handling of additional properties.

Return `schema-valid` or `schema-invalid` with `schema`, `schema_id`, `schema_sha256`, `record_sha256` and `errors`. Each error has a JSON pointer and message. A valid record has an empty error list.

## `spec inspect --draft DIR RECORD`

Validate against the specification schema first. On failure return the validation response. On success return scope `specification-record-inspection-only` and status `inspected`, retaining the schema and record identifiers and hashes. Project `id`, `version`, `clauses`, `observationPoints`, `assumptions` and `exclusions` directly from the input. Return `effects` and `resolutionPoints` from the record, defaulting to empty arrays when absent.

Inspection preserves the stated clauses. It does not resolve semantic references, infer coverage or assign verdicts.
