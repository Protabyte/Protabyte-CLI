# SPDX-FileCopyrightText: 2026 Protabyte, LLC
# SPDX-License-Identifier: Apache-2.0

"""Fast checkout checks. Run the separate verification harness for CLI behavior."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]


def digest(relative_path):
    return hashlib.sha256((ROOT / relative_path).read_bytes()).hexdigest()


class RepositoryTests(unittest.TestCase):
    def test_release_version_and_draft_pin(self):
        from protabyte_cli import __version__
        from protabyte_cli.cli import DRAFT_MANIFEST_SHA256

        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        verification = ROOT / "verification"
        oracle = json.loads((verification / "oracle.json").read_bytes())
        draft = json.loads((verification / "provenance.json").read_bytes())["draft"]
        results = json.loads((verification / "results.json").read_bytes())
        self.assertEqual(project["version"], __version__)
        self.assertEqual(results["version"], __version__)
        self.assertEqual(oracle["draft_commit"], draft["commit"])
        self.assertEqual(oracle["manifest_sha256"], draft["manifest_sha256"])
        self.assertEqual(DRAFT_MANIFEST_SHA256, draft["manifest_sha256"])
        for name in ("README.md", "specification/CONTRACT.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn(draft["commit"], text)
            self.assertIn(DRAFT_MANIFEST_SHA256, text)

    def test_fixture_expectations_follow_published_names(self):
        oracle = json.loads((ROOT / "verification/oracle.json").read_bytes())
        for fixture in oracle["official_fixture_cases"]:
            with self.subTest(path=fixture["path"]):
                path = Path(fixture["path"])
                self.assertEqual(path.parent.as_posix(), "schemas/examples")
                kind, _, example = path.name.partition(".")
                self.assertEqual(fixture["kind"], kind)
                self.assertRegex(example, r"^(valid|invalid)-.+\.json$")
                valid = example.startswith("valid-")
                self.assertEqual(fixture["expected_exit"], 0 if valid else 1)
                self.assertEqual(fixture["expected_status"], "schema-valid" if valid else "schema-invalid")

    def test_manifest_covers_all_tracked_files_once(self):
        if (ROOT / ".git").exists():
            names = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
            tracked = set(names.decode().split("\0")) - {"", "manifest.sha256"}
        else:
            # A source archive need not be in a Git repository.
            tracked = {
                path.relative_to(ROOT).as_posix()
                for path in ROOT.rglob("*")
                if path.is_file() and path != ROOT / "manifest.sha256"
                and not {".venv", "__pycache__"}.intersection(path.relative_to(ROOT).parts)
            }
            # A setuptools source distribution adds packaging metadata.
            if "PKG-INFO" in tracked:
                tracked -= {"PKG-INFO", "setup.cfg"}
                tracked -= {
                    f"protabyte_cli.egg-info/{name}"
                    for name in (
                        "PKG-INFO", "SOURCES.txt", "dependency_links.txt",
                        "entry_points.txt", "requires.txt", "top_level.txt",
                    )
                }
        rows = (ROOT / "manifest.sha256").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(rows), len(tracked))
        self.assertEqual(rows, [f"{digest(name)}  {name}" for name in sorted(tracked)])

    def test_recorded_verification_inputs_and_outputs(self):
        path = ROOT / "verification/provenance.json"
        provenance = json.loads(path.read_bytes())
        for key in ("contract", "oracle"):
            item = provenance[key]
            self.assertEqual(item["sha256"], digest(item["path"]), item["path"])
        for key in ("subject_sha256", "harness_sha256", "result_sha256"):
            for name, expected in provenance[key].items():
                with self.subTest(path=name):
                    self.assertEqual(digest(name), expected, f"Review evidence for {name}")

    def test_verification_records_are_portable(self):
        def check(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    check(key)
                    check(item)
            elif isinstance(value, list):
                for item in value:
                    check(item)
            elif isinstance(value, str):
                self.assertFalse(value.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:[/\\]", value))

        root = ROOT / "verification"
        files = sorted(path.relative_to(root).as_posix() for path in root.rglob("*.json"))
        self.assertEqual(files, ["oracle.json", "provenance.json", "results.json"])
        for name in files:
            with self.subTest(name=name):
                check(json.loads((root / name).read_bytes()))

    def test_candidate_summary_matches_oracle(self):
        root = ROOT / "verification"
        oracle = json.loads((root / "oracle.json").read_bytes())
        results = json.loads((root / "results.json").read_bytes())
        self.assertEqual(digest("verification/oracle.json"), (root / "oracle.sha256").read_text().split()[0])
        self.assertEqual(oracle["contract_sha256"], digest("specification/CONTRACT.md"))
        expected = {}
        for item in oracle["official_fixture_cases"]:
            counts = expected.setdefault(item["kind"], {"schema-valid": 0, "schema-invalid": 0})
            counts[item["expected_status"]] += 1
        self.assertEqual(results["records_by_schema"], expected)
        self.assertEqual(results["summary"]["official_matched"], len(oracle["official_fixture_cases"]))
        self.assertEqual(results["summary"]["local_matched"], len(oracle["local_probes"]))
        self.assertEqual(len(results["negative_controls"]), 2)
        self.assertTrue(all(control["detected"] for control in results["negative_controls"]))
        self.assertFalse(results["conformance_assessed"])

    def test_license_files_and_package_metadata(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        self.assertEqual(project["license"], "Apache-2.0")
        self.assertEqual(project["license-files"], ["LICENSE", "NOTICE.md"])
        # Digest of the unmodified text from https://www.apache.org/licenses/LICENSE-2.0.txt
        self.assertEqual(
            digest("LICENSE"),
            "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
        )
        for name in ("README.md", "NOTICE.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("Apache-2.0", text)
            self.assertIn("CC BY 4.0", text)
        for directory in ("protabyte_cli", "tests", "verification"):
            for source in (ROOT / directory).glob("*.py"):
                with self.subTest(source=source.name):
                    lines = source.read_text(encoding="utf-8").splitlines()
                    self.assertIn("# SPDX-License-Identifier: Apache-2.0", lines[:3])

    def test_runtime_pins_match_project_and_verification(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        pins = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        runtime = json.loads((ROOT / "verification/provenance.json").read_bytes())["runtime"]
        for requirement in project["project"]["dependencies"]:
            self.assertIn(requirement, pins)
        for name in ("jsonschema", "referencing"):
            self.assertIn(f"{name}=={runtime[name]}", pins)
