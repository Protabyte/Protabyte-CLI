# SPDX-FileCopyrightText: 2026 Protabyte, LLC
# SPDX-License-Identifier: Apache-2.0

"""Read-only draft integrity, schema-structure, and record inspection commands.

The public draft's bytes are always supplied locally. No code executes
record instructions, assesses conformance, or resolves external references.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
from typing import BinaryIO, Iterator

# The manifest binds all seven schema digests to public draft 2 (858bae6).
DRAFT_MANIFEST_SHA256 = "d19cca0102bc2601c5be89cd6f999a96e9719bd0170a3ce6518e32a263f95e80"
MANIFEST = "MANIFEST.sha256"
SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
SCHEMA_PREFIX = "urn:protabyte:specification:release:0.1:schema:"
SCHEMA_IDS = {
    "specification": SCHEMA_PREFIX + "specification",
    "case": SCHEMA_PREFIX + "case",
    "suite": SCHEMA_PREFIX + "suite",
    "result": SCHEMA_PREFIX + "result",
    "decision-record": SCHEMA_PREFIX + "decision-record:0.1",
    "resolution-request": SCHEMA_PREFIX + "resolution-request:0.1",
    "run-event": SCHEMA_PREFIX + "run-event:0.1",
}
DRAFT_SCOPE = "draft-integrity-only"
VALIDATE_SCOPE = "schema-structure-only"
INSPECT_SCOPE = "specification-record-inspection-only"
HEX = re.compile(r"[0-9a-f]{64}")
ROW = re.compile(r"([0-9a-f]{64})  (.+)")


class CLIError(Exception):
    """A command could not safely complete; not a validation finding."""


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_response(scope: str, status: str, **fields: object) -> dict:
    return {"scope": scope, "status": status, "conformance_assessed": False, **fields}


def _platform_flags() -> tuple[int, int]:
    # Refuse rather than silently follow symlinks on an unsupported platform.
    if (
        not hasattr(os, "O_NOFOLLOW")
        or not hasattr(os, "O_DIRECTORY")
        or os.open not in os.supports_dir_fd
        or os.stat not in os.supports_dir_fd
        or os.scandir not in os.supports_fd
    ):
        raise CLIError("safe descriptor-relative read-only filesystem access unavailable on this platform")
    common = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    return common | os.O_DIRECTORY, common | getattr(os, "O_NONBLOCK", 0)


@contextmanager
def _absolute_dir(path: str | Path) -> Iterator[int]:
    """Hold a directory descriptor, refusing links in each path component."""
    dir_flags, _ = _platform_flags()
    absolute = Path(os.path.abspath(path))
    fd = os.open(absolute.anchor, dir_flags)
    try:
        for name in absolute.parts[1:]:
            next_fd = os.open(name, dir_flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _relative_dir(root_fd: int, parts: list[str]) -> Iterator[int]:
    dir_flags, _ = _platform_flags()
    fd = os.dup(root_fd)
    try:
        for part in parts:
            next_fd = os.open(part, dir_flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _regular_file(root_fd: int, parts: list[str]) -> Iterator[BinaryIO]:
    """Read a named regular file without following links or opening a FIFO."""
    _, file_flags = _platform_flags()
    with _relative_dir(root_fd, parts[:-1]) as parent_fd:
        name = parts[-1]
        mode = os.stat(name, dir_fd=parent_fd, follow_symlinks=False).st_mode
        if not stat.S_ISREG(mode):
            raise CLIError(f"not a regular non-symlink file: {'/'.join(parts)}")
        fd = os.open(name, file_flags, dir_fd=parent_fd)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise CLIError(f"not a regular non-symlink file: {'/'.join(parts)}")
            with os.fdopen(fd, "rb", closefd=False) as file:
                yield file
        finally:
            os.close(fd)


def _read_relative(root_fd: int, rel: str) -> bytes:
    with _regular_file(root_fd, rel.split("/")) as stream:
        return stream.read()


def _read_record(path: str) -> bytes:
    absolute = Path(os.path.abspath(path))
    if not absolute.name:
        raise CLIError("record must be a regular file")
    with _absolute_dir(absolute.parent) as parent_fd:
        return _read_relative(parent_fd, absolute.name)


def _hash_relative(root_fd: int, rel: str) -> str:
    h = hashlib.sha256()
    with _regular_file(root_fd, rel.split("/")) as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _manifest_path(path: str) -> list[str]:
    parts = path.split("/")
    if (
        not path
        or path != path.strip()
        or "\\" in path
        or any(part in ("", ".", "..") for part in parts)
        or re.match(r"^[A-Za-z]:", path)
        or any(ord(c) < 32 or ord(c) == 127 for c in path)
    ):
        raise CLIError("unsafe or malformed manifest path")
    if path == MANIFEST or parts[0] == MANIFEST:
        raise CLIError("manifest must not list itself or a path beneath itself")
    return parts


def _parse_manifest(data: bytes) -> dict[str, str]:
    text = data.decode("utf-8", errors="strict")
    rows = text.split("\n")
    if rows[-1] == "":
        rows.pop()
    if not rows:
        raise CLIError("empty manifest")
    entries: dict[str, str] = {}
    for index, row in enumerate(rows, 1):
        match = ROW.fullmatch(row)
        if not match:
            raise CLIError(f"malformed manifest row {index}")
        digest, rel = match.groups()
        _manifest_path(rel)
        if rel in entries:
            raise CLIError(f"duplicate manifest path at row {index}")
        entries[rel] = digest
    for rel in entries:
        parts = rel.split("/")
        for i in range(1, len(parts)):
            if "/".join(parts[:i]) in entries:
                raise CLIError("manifest lists a file and a path beneath that file")
    return entries


def _read_manifest(root_fd: int, expected: str | None = None) -> tuple[str, dict[str, str]]:
    if expected is not None and not HEX.fullmatch(expected):
        raise CLIError("expected manifest SHA-256 must be 64 lower-case hex characters")
    data = _read_relative(root_fd, MANIFEST)
    digest = _hash(data)
    if expected is not None and digest != expected:
        raise CLIError("manifest SHA-256 does not match the expected pin")
    return digest, _parse_manifest(data)


def _inventory(root_fd: int) -> set[str]:
    """Enumerate all regular files; reject symlinks and special entries."""
    dir_flags, _ = _platform_flags()
    result: set[str] = set()

    def walk(fd: int, prefix: str = "") -> None:
        with os.scandir(fd) as entries:
            for entry in entries:
                rel = f"{prefix}/{entry.name}" if prefix else entry.name
                mode = entry.stat(follow_symlinks=False).st_mode
                if stat.S_ISDIR(mode):
                    child = os.open(entry.name, dir_flags, dir_fd=fd)
                    try:
                        walk(child, rel)
                    finally:
                        os.close(child)
                elif stat.S_ISREG(mode):
                    result.add(rel)
                else:
                    raise CLIError(f"symlink or unsupported entry in draft: {rel}")

    walk(root_fd)
    return result


def _draft_check(draft: str, expected: str | None) -> tuple[int, dict]:
    with _absolute_dir(draft) as root_fd:
        manifest_sha256, entries = _read_manifest(root_fd, expected)
        inventory = _inventory(root_fd)
        expected_files = entries.keys()
        actual = inventory - {MANIFEST}
        missing = sorted(expected_files - actual)
        extra = sorted(actual - expected_files)
        common = sorted(expected_files & actual)
        changed = []
        for rel in common:
            if _hash_relative(root_fd, rel) != entries[rel]:
                changed.append(rel)
    mismatch = bool(missing or extra or changed)
    return int(mismatch), _json_response(
        DRAFT_SCOPE,
        "mismatch" if mismatch else "intact",
        manifest_sha256=manifest_sha256,
        checked_files=len(common),
        missing=missing,
        extra=extra,
        changed=changed,
    )


def _strict_json(data: bytes) -> object:
    def pairs(values: list[tuple[str, object]]) -> dict:
        result: dict[str, object] = {}
        for name, value in values:
            if name in result:
                raise CLIError("duplicate JSON object member")
            result[name] = value
        return result

    def nonfinite(_value: str) -> object:
        raise CLIError("non-finite JSON number")

    def finite_float(value: str) -> float:
        number = float(value)
        if not math.isfinite(number):
            raise CLIError("JSON number outside finite supported range")
        return number

    # Decode explicitly: json.loads(bytes) also accepts UTF-16/32,
    # which is outside the strict UTF-8 input contract.
    return json.loads(
        data.decode("utf-8", errors="strict"),
        object_pairs_hook=pairs,
        parse_constant=nonfinite,
        parse_float=finite_float,
    )


def _schema_format_names(schema: object) -> set[str]:
    # All public draft format keywords are inspected for availability. No
    # silent acceptance merely because an optional format checker is absent.
    names: set[str] = set()
    if isinstance(schema, dict):
        if isinstance(schema.get("format"), str):
            names.add(schema["format"])
        for value in schema.values():
            names.update(_schema_format_names(value))
    elif isinstance(schema, list):
        for value in schema:
            names.update(_schema_format_names(value))
    return names


def _load_schema(draft: str, kind: str) -> tuple[dict, str]:
    if kind not in SCHEMA_IDS:
        raise CLIError("unsupported schema")
    path = f"schemas/{kind}.schema.json"
    with _absolute_dir(draft) as root_fd:
        _, entries = _read_manifest(root_fd, DRAFT_MANIFEST_SHA256)
        if path not in entries:
            raise CLIError("selected schema missing from pinned manifest")
        raw = _read_relative(root_fd, path)
    digest = _hash(raw)
    if digest != entries[path]:
        raise CLIError("selected schema SHA-256 differs from pinned manifest")
    schema = _strict_json(raw)
    if not isinstance(schema, dict) or schema.get("$schema") != SCHEMA_DIALECT or schema.get("$id") != SCHEMA_IDS[kind]:
        raise CLIError("selected schema identifier or JSON Schema dialect mismatch")
    return schema, digest


def _pointer(parts: object) -> str:
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def _validate(draft: str, kind: str, record: str) -> tuple[int, dict, object]:
    from importlib.metadata import version

    # The dependency is intentionally not downloaded, installed, or bundled.
    from jsonschema import Draft202012Validator, FormatChecker
    from referencing import Registry
    from referencing.exceptions import NoSuchResource

    if version("jsonschema") != "4.26.0":
        raise CLIError("prototype requires existing jsonschema 4.26.0")
    schema, schema_hash = _load_schema(draft, kind)
    raw = _read_record(record)
    value = _strict_json(raw)
    Draft202012Validator.check_schema(schema)
    checker = FormatChecker()
    absent_formats = _schema_format_names(schema) - checker.checkers.keys()
    if absent_formats:
        raise CLIError("required format checker unavailable: " + ", ".join(sorted(absent_formats)))

    def deny_retrieval(uri: str) -> object:
        raise NoSuchResource(ref=uri)

    validator = Draft202012Validator(
        schema, registry=Registry(retrieve=deny_retrieval), format_checker=checker
    )
    errors = [
        {"path": _pointer(error.absolute_path), "message": error.message}
        for error in validator.iter_errors(value)
    ]
    errors.sort(key=lambda row: (row["path"], row["message"]))
    invalid = bool(errors)
    return int(invalid), _json_response(
        VALIDATE_SCOPE,
        "schema-invalid" if invalid else "schema-valid",
        schema=kind,
        schema_id=SCHEMA_IDS[kind],
        schema_sha256=schema_hash,
        record_sha256=_hash(raw),
        errors=errors,
    ), value


def _spec_inspect(draft: str, record: str) -> tuple[int, dict]:
    exit_code, validation, value = _validate(draft, "specification", record)
    if exit_code:
        return exit_code, validation
    # The verified schema requires an object and these fields.
    assert isinstance(value, dict)
    autonomy = value.get("autonomy", {})
    return 0, _json_response(
        INSPECT_SCOPE,
        "inspected",
        **{k: validation[k] for k in ("schema", "schema_id", "schema_sha256", "record_sha256")},
        id=value["id"],
        version=value["version"],
        clauses=value["clauses"],
        observationPoints=value["observationPoints"],
        assumptions=value["assumptions"],
        exclusions=value["exclusions"],
        effects=value.get("effects", []),
        resolutionPoints=autonomy.get("resolutionPoints", []),
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="protabyte",
        description="Check a local draft, validate a record or inspect a specification.",
    )
    commands = parser.add_subparsers(dest="group", required=True)
    draft = commands.add_parser("draft")
    draft_commands = draft.add_subparsers(dest="action", required=True)
    check = draft_commands.add_parser("check")
    check.add_argument("--draft", required=True, metavar="DIR")
    check.add_argument("--expected-manifest-sha256", metavar="HEX")
    spec = commands.add_parser("spec")
    spec_commands = spec.add_subparsers(dest="action", required=True)
    validate = spec_commands.add_parser("validate")
    validate.add_argument("--draft", required=True, metavar="DIR")
    validate.add_argument("--schema", required=True, choices=tuple(SCHEMA_IDS), metavar="KIND")
    validate.add_argument("record", metavar="RECORD")
    inspect = spec_commands.add_parser("inspect")
    inspect.add_argument("--draft", required=True, metavar="DIR")
    inspect.add_argument("record", metavar="RECORD")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    scope = {
        "check": DRAFT_SCOPE,
        "validate": VALIDATE_SCOPE,
        "inspect": INSPECT_SCOPE,
    }[args.action]
    try:
        if args.action == "check":
            status, response = _draft_check(args.draft, args.expected_manifest_sha256)
        elif args.action == "validate":
            status, response, _ = _validate(args.draft, args.schema, args.record)
        else:
            status, response = _spec_inspect(args.draft, args.record)
        output = json.dumps(response, ensure_ascii=True, allow_nan=False)
    except Exception as exc:
        # Failure to safely complete is distinct from a data mismatch.
        status = 2
        response = _json_response(scope, "error", message=str(exc) or type(exc).__name__)
        output = json.dumps(response, ensure_ascii=True, allow_nan=False)
    print(output)
    return status
