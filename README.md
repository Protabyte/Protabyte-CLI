# Protabyte CLI

Check a local copy of the [Protabyte Specification for Autonomous Systems](https://github.com/Protabyte/Specification-for-Autonomous-Systems/tree/796b977cbb2a98748a2205a909eee4e9adcaa6d9), validate a JSON record against one of its seven schemas, or inspect the clauses of a specification.

**[Source prerelease 0.1.0rc1](https://github.com/Protabyte/Protabyte-CLI/releases/tag/0.1.0rc1) · Python 3.12 · POSIX.** Run it from source. The commands read local files, produce JSON and make no network requests. They never execute a specification. Every structured response includes `"conformance_assessed": false`.

## Download and verify the source archive

Save the [source archive](https://github.com/Protabyte/Protabyte-CLI/releases/download/0.1.0rc1/Protabyte-CLI-0.1.0rc1.tar.gz) and [SHA-256 checksum](https://github.com/Protabyte/Protabyte-CLI/releases/download/0.1.0rc1/Protabyte-CLI-0.1.0rc1.tar.gz.sha256) in the same empty directory, or run these commands there. GitHub’s automatic “Source code” downloads have different checksums.

```sh
base=https://github.com/Protabyte/Protabyte-CLI/releases/download/0.1.0rc1
curl -fLO "$base/Protabyte-CLI-0.1.0rc1.tar.gz" &&
  curl -fLO "$base/Protabyte-CLI-0.1.0rc1.tar.gz.sha256"
```

The expected archive SHA-256 is `db5d4fd0d915086f077fd3a95ff0f293c123b14088b64894c354a618a816f4be`.

From that directory, check the archive before extracting it, then verify the files against the included manifest.

```sh
shasum -a 256 -c Protabyte-CLI-0.1.0rc1.tar.gz.sha256 &&
  tar -xzf Protabyte-CLI-0.1.0rc1.tar.gz &&
  cd Protabyte-CLI-0.1.0rc1 &&
  shasum -a 256 -c manifest.sha256
```

Expect `Protabyte-CLI-0.1.0rc1.tar.gz: OK` followed by `OK` for all 23 manifest entries. If any check fails, stop and download both files again. On success, continue below from the extracted directory.

## Try it with a greeting

The [example](examples/greeting.json) describes a program that must print `Hello` when invoked without arguments. The walkthrough checks the draft, validates the record and shows the clause. Whether any program prints `Hello` remains untested.

### 1. Prepare the environment

From the CLI repository root, use Python 3.12, Git, `tar` and a POSIX shell. The CLI needs descriptor-relative filesystem access and refuses symlinks in input paths. Use a physical working directory. Dependency installation and obtaining the public draft are separate setup steps that may require network access.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: -r requirements.txt
python -m pip check
python -B -m protabyte_cli --help
```

### 2. Export public draft 1

Run the remaining commands in the same shell. The draft must contain only its manifest and 217 listed files. A Git checkout contains extra files, so export the exact commit into an empty directory. If you already have that export, set `DRAFT` to its physical path and skip this block.

```sh
WORK=$(mktemp -d)
WORK=$(cd "$WORK" && pwd -P)
DRAFT="$WORK/draft"
PIN=796b977cbb2a98748a2205a909eee4e9adcaa6d9
git clone --no-checkout https://github.com/Protabyte/Specification-for-Autonomous-Systems.git "$WORK/source"
git -C "$WORK/source" archive --format=tar --output="$WORK/draft.tar" "$PIN"
mkdir "$DRAFT"
tar -xf "$WORK/draft.tar" -C "$DRAFT"
```

### 3. Check, validate and inspect

```sh
python -B -m protabyte_cli draft check --draft "$DRAFT" \
  --expected-manifest-sha256 3bb335a2f2566ff5b022b6b45cec91766bab1bb81b79936c06ef75714abe3be8
python -B -m protabyte_cli spec validate --draft "$DRAFT" \
  --schema specification examples/greeting.json
python -B -m protabyte_cli spec inspect --draft "$DRAFT" examples/greeting.json
```

| Command | Expected result | What it checks |
| --- | --- | --- |
| `draft check` | `intact`, 217 files checked | The manifest digest, file inventory and content digests. Omitting the expected digest checks local consistency only. |
| `spec validate` | `schema-valid`, empty `errors` | The pinned manifest, the selected schema's identity and digest, and the record's structure. Other draft files are outside this check. |
| `spec inspect` | `inspected`, ID `greeting`, clause `G-1` | The specification schema first, then the recorded clauses, observation points, assumptions, exclusions, effects and resolution points. |

Try a record with an unexpected `status` property from the draft's own examples.

```sh
python -B -m protabyte_cli spec validate --draft "$DRAFT" \
  --schema specification "$DRAFT/schemas/examples/specification.invalid-status-inside-the-artifact.json"
```

Expect `schema-invalid` and exit code `1`. The `errors` array identifies the unexpected property. A command that cannot finish safely returns `2` instead.

## Reading the results

`--schema` accepts `specification`, `case`, `suite`, `result`, `decision-record`, `resolution-request` and `run-event`. The CLI uses the pinned JSON Schema Draft 2020-12 validator with format checks. It refuses external reference retrieval. Supply UTF-8 JSON with unique object keys and finite numbers.

| Exit | Meaning |
| --- | --- |
| `0` | The requested local check or inspection succeeded. |
| `1` | The record failed the selected schema or the draft inventory differs from its manifest. |
| `2` | Invalid arguments, unreadable or unsafe input, malformed JSON, a pin failure or another error prevented the check. |

Runtime responses are one JSON document on standard output. Argument errors can produce usage text on standard error. A matching digest does not authenticate the publisher. A schema match says nothing about behavior, evidence sufficiency, approval or authority. Inspection can display full clauses and other input values. Review output before sharing it.

## Project map

| Path | Purpose |
| --- | --- |
| [protabyte_cli/](protabyte_cli/) | Python module, command parser and local checks |
| [specification/CONTRACT.md](specification/CONTRACT.md) | Command contract and limits for this prototype |
| [examples/](examples/) | Synthetic input for the walkthrough |
| [tests/](tests/) | Fast checks of the repository inventory, evidence and dependency pins |
| [verification/](verification/README.md) | Subprocess checks, fixed expectations, negative controls and a summary of the candidate run |
| [manifest.sha256](manifest.sha256) | Checksums of the CLI repository files, separate from the draft's `MANIFEST.sha256` |

## Development and release status

Run `python -B -m unittest discover -s tests -v` in a clean checkout or source export. See [Contributing](CONTRIBUTING.md) for the full verification commands, including the physical temporary directory setting for macOS.

Use the source module on POSIX for this preview. No package has been published. See the [verification summary](verification/README.md) for the checks performed and the limits of the results.

For vulnerability reports, follow the [security reporting guidance](SECURITY.md).

## License

Copyright © 2026 Protabyte, LLC. Protabyte CLI is licensed under the [Apache License, Version 2.0](LICENSE) (`Apache-2.0`). The referenced specification and its materials remain under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See [NOTICE.md](NOTICE.md) for attribution and scope.
