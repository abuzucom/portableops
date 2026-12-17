"""Behavioral tests for scripts/check_policy_size.py."""
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "check_policy_size.py"


def load_checker() -> ModuleType:
    """Load the checker module from its file path."""
    spec = importlib.util.spec_from_file_location("check_policy_size", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_policy_size = load_checker()


def write_policy_files(root: Path, agents_bytes: int, portable_bytes: int,
                       compact_bytes: int | None = None) -> None:
    """Write ASCII policy files of the given sizes under root."""
    (root / "AGENTS.md").write_bytes(b"a" * agents_bytes)
    (root / "PORTABLE-5000.md").write_bytes(b"p" * portable_bytes)
    if compact_bytes is not None:
        (root / "PORTABLE-2000.md").write_bytes(b"c" * compact_bytes)


def run_script(*args: str) -> subprocess.CompletedProcess:
    """Run the checker as CI does and capture its output."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True, text=True, check=False,
    )


class TestLimits(unittest.TestCase):
    def test_limits_match_policy(self):
        self.assertEqual(check_policy_size.POLICY_LIMITS["AGENTS.md"], 32768)
        self.assertEqual(check_policy_size.POLICY_LIMITS["PORTABLE-5000.md"], 5000)
        self.assertEqual(check_policy_size.POLICY_LIMITS["PORTABLE-2000.md"], 2000)


class TestCheckMode(unittest.TestCase):
    def test_passes_at_exact_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_policy_files(Path(tmp), 32768, 5000, 2000)
            result = run_script("--root", tmp)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_fails_one_byte_over_compact_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_policy_files(Path(tmp), 100, 100, 2001)
            result = run_script("--root", tmp)
        self.assertEqual(result.returncode, 1)
        self.assertIn("PORTABLE-2000.md is 2,001 bytes", result.stdout)
        self.assertIn("AGENT DIRECTIVE", result.stdout)

    def test_fails_when_compact_policy_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_policy_files(Path(tmp), 100, 100)
            result = run_script("--root", tmp)
        self.assertEqual(result.returncode, 1)
        self.assertIn("PORTABLE-2000.md is missing", result.stdout)

    def test_fails_one_byte_over_portable_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_policy_files(Path(tmp), 100, 5001)
            result = run_script("--root", tmp)
        self.assertEqual(result.returncode, 1)
        self.assertIn("PORTABLE-5000.md", result.stdout)
        self.assertIn("AGENT DIRECTIVE", result.stdout)

    def test_fails_one_byte_over_agents_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_policy_files(Path(tmp), 32769, 100)
            result = run_script("--root", tmp)
        self.assertEqual(result.returncode, 1)
        self.assertIn("AGENTS.md", result.stdout)

    def test_fails_when_policy_file_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "AGENTS.md").write_bytes(b"a")
            result = run_script("--root", tmp)
        self.assertEqual(result.returncode, 1)
        self.assertIn("PORTABLE-5000.md", result.stdout)

    def test_repository_policy_files_pass(self):
        result = run_script("--root", str(REPO_ROOT))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class TestJsonReport(unittest.TestCase):
    def test_report_lists_each_present_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_policy_files(Path(tmp), 1234, 4321)
            result = run_script("--json", tmp)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["schema"], 1)
        self.assertEqual(report["targets"], [
            {"name": "AGENTS.md", "bytes": 1234, "limit": 32768},
            {"name": "PORTABLE-5000.md", "bytes": 4321, "limit": 5000},
        ])

    def test_report_includes_compact_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_policy_files(Path(tmp), 1, 2, 3)
            result = run_script("--json", tmp)
        report = json.loads(result.stdout)
        self.assertIn({"name": "PORTABLE-2000.md", "bytes": 3, "limit": 2000}, report["targets"])

    def test_report_skips_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "PORTABLE-5000.md").write_bytes(b"p" * 10)
            result = run_script("--json", tmp)
        report = json.loads(result.stdout)
        self.assertEqual([t["name"] for t in report["targets"]], ["PORTABLE-5000.md"])


class TestRenderMarkdown(unittest.TestCase):
    def render_report(self, report: object) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.json"
            report_path.write_text(json.dumps(report))
            return run_script("--render-markdown", str(report_path))

    def test_comment_shows_headroom_and_status(self):
        result = self.render_report({"schema": 1, "targets": [
            {"name": "AGENTS.md", "bytes": 13694, "limit": 32768},
            {"name": "PORTABLE-5000.md", "bytes": 4995, "limit": 5000},
        ]})
        self.assertEqual(result.returncode, 0, result.stderr)
        body = result.stdout
        self.assertTrue(body.startswith("<!-- policy-size-report -->\n"))
        self.assertIn("| `AGENTS.md` | 13,694 | 32,768 | 19,074 | 41.8% |", body)
        self.assertIn("| `PORTABLE-5000.md` | 4,995 | 5,000 | 5 | 99.9% |", body)
        self.assertIn("**Status:** Within limits.", body)
        self.assertIn("AGENT DIRECTIVE", body)

    def test_comment_shows_compact_file_row(self):
        result = self.render_report({"schema": 1, "targets": [
            {"name": "PORTABLE-2000.md", "bytes": 1990, "limit": 2000},
        ]})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("| `PORTABLE-2000.md` | 1,990 | 2,000 | 10 | 99.5% |", result.stdout)

    def test_comment_flags_over_limit_with_negative_headroom(self):
        result = self.render_report({"schema": 1, "targets": [
            {"name": "PORTABLE-5000.md", "bytes": 5010, "limit": 5000},
        ]})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("| `PORTABLE-5000.md` | 5,010 | 5,000 | -10 | 100.2% |", result.stdout)
        self.assertIn("**Status:** Over limit: `PORTABLE-5000.md`.", result.stdout)

    def test_rejects_unknown_target_name(self):
        result = self.render_report({"schema": 1, "targets": [
            {"name": "evil` | injected", "bytes": 1, "limit": 5000},
        ]})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_rejects_limit_that_differs_from_policy(self):
        result = self.render_report({"schema": 1, "targets": [
            {"name": "PORTABLE-5000.md", "bytes": 1, "limit": 0},
        ]})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")

    def test_rejects_non_integer_bytes(self):
        for bad_bytes in ("12", 1.5, True, -1, 10 ** 12):
            with self.subTest(bad_bytes=bad_bytes):
                result = self.render_report({"schema": 1, "targets": [
                    {"name": "AGENTS.md", "bytes": bad_bytes, "limit": 32768},
                ]})
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")

    def test_rejects_wrong_schema_and_extra_fields(self):
        bad_reports = [
            {"schema": 2, "targets": []},
            {"schema": 1, "targets": [], "extra": 1},
            {"schema": 1, "targets": [{"name": "AGENTS.md", "bytes": 1, "limit": 32768, "x": 1}]},
            {"schema": 1, "targets": [
                {"name": "AGENTS.md", "bytes": 1, "limit": 32768},
                {"name": "AGENTS.md", "bytes": 1, "limit": 32768},
            ]},
            [],
        ]
        for report in bad_reports:
            with self.subTest(report=report):
                result = self.render_report(report)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")

    def test_rejects_oversized_report_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.json"
            report_path.write_text(" " * (check_policy_size.MAX_REPORT_FILE_BYTES + 1))
            result = run_script("--render-markdown", str(report_path))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


class TestInProcessRender(unittest.TestCase):
    def test_main_renders_through_entry_point(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.json"
            report_path.write_text(json.dumps({"schema": 1, "targets": [
                {"name": "PORTABLE-5000.md", "bytes": 0, "limit": 5000},
            ]}))
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                exit_code = check_policy_size.main(["--render-markdown", str(report_path)])
        self.assertEqual(exit_code, 0)
        self.assertIn("| `PORTABLE-5000.md` | 0 | 5,000 | 5,000 | 0.0% |", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
