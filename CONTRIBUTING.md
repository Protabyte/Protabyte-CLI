# Working on Protabyte CLI

External contributions are not open yet. Keep examples synthetic and suitable for public review. Keep draft exports, credentials, private records and new verification reports outside the repository.

## Check a checkout

Follow the [README](README.md) to activate the Python 3.12 environment and set `DRAFT` to an exact export of public draft 1. From the source root, run the quick checks first.

```sh
python -m pip check
python -B -m unittest discover -s tests -v
```

The repository checks compare the tracked file inventory with `manifest.sha256`, the candidate verification inputs and summary with [provenance.json](verification/provenance.json), and the checkout dependencies with the project and verification pins. They do not run the CLI against the draft.

## Reproduce the behavior checks

Use fresh output paths for each run. On macOS, the default temporary directory often includes a symlink. The CLI refuses symlinks in input paths. Resolve the temporary directory with `pwd -P` and pass it to the harness so its temporary test inputs use physical paths too.

```sh
RUN=$(mktemp -d)
RUN=$(cd "$RUN" && pwd -P)
TMPDIR="$RUN" python -B verification/verify.py --draft "$DRAFT" --output "$RUN/results.json"
TMPDIR="$RUN" python -B verification/run_controls.py --draft "$DRAFT" --output-dir "$RUN/controls"
printf 'Local reports in %s\n' "$RUN"
```

Compare the summary with the [recorded results](verification/README.md). The baseline covers 193 official examples, 39 local probe groups, three inspection projections and two deliberately introduced faults. Check the network-attempt count and the unchanged draft snapshot. A successful replay is local evidence with the limits described by the verifier.

## Change a file

- Preserve the [command contract](specification/CONTRACT.md). Document any proposed change to input handling, output, exit codes or scope.
- Keep recorded results and provenance tied to the exact files tested. When changing a verified input, create a new evidence revision and identify its source. Never generate expected outcomes from implementation output.
- In a Git checkout, for documentation or example changes, stage only the intended files. Review the staged paths, then refresh the root manifest from the tracked files. Use an otherwise clean working tree. The following commands require a POSIX shell and `shasum`.

```sh
git diff --cached --stat
git ls-files -z -- ':!manifest.sha256' | xargs -0 shasum -a 256 > manifest.sha256
git add manifest.sha256
git diff --cached --check
python -B -m unittest discover -s tests -v
```

Review changes to the manifest before committing. The CLI inventory is distinct from the public draft manifest and the frozen verification oracle.
