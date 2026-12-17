#!/usr/bin/env python3
"""Check policy file sizes and render the pull request size report.

With --root the checker fails when a policy file is missing or exceeds its
limit. --json prints a size report for CI. --render-markdown turns such a
report into the pull request comment body. The renderer treats the report as
untrusted data because CI measures files from the pull request head.
"""
import argparse
import json
import sys
from pathlib import Path

# The portable policies target instruction fields capped at 5000 and 2000
# characters. The full policy limit matches the abuzucom/agents canonical
# policy limit.
POLICY_LIMITS = {
    "AGENTS.md": 32 * 1024,
    "PORTABLE-5000.md": 5000,
    "PORTABLE-2000.md": 2000,
}
REPORT_SCHEMA = 1
REPORT_KEYS = frozenset(("schema", "targets"))
TARGET_KEYS = frozenset(("name", "bytes", "limit"))
# Bounds keep a hostile report from producing absurd comment text.
MAX_REPORT_FILE_BYTES = 4096
MAX_REPORTED_BYTES = 16 * 1024 * 1024
PERCENT = 100
COMMENT_MARKER = "<!-- policy-size-report -->"
# Low headroom tempts an agent to cut policy text on its own. The directive
# appears in every failure and every report to keep the decision human.
AGENT_DIRECTIVE = (
    "AGENT DIRECTIVE: Agents must not reduce, trim, condense, reword, move,\n"
    "or remove policy text to meet this limit.\n"
    "Agents must not make an independent decision about policy reduction.\n"
    "Any reduction requires an itemized proposal and explicit active-human\n"
    "approval.\n"
    "Stop work. Report these numbers to the active human. Wait for a decision."
)


class ReportError(ValueError):
    """Raised when a size report fails validation."""


def measure_policy(root: Path) -> list[dict]:
    """Return one size entry per policy file present under root."""
    targets = []
    for name, limit in POLICY_LIMITS.items():
        path = root / name
        if not path.is_file():
            continue
        targets.append({"name": name, "bytes": path.stat().st_size, "limit": limit})
    return targets


def find_violations(root: Path) -> list[str]:
    """Return a message for each missing or oversized policy file."""
    present = {target["name"]: target for target in measure_policy(root)}
    violations = []
    for name, limit in POLICY_LIMITS.items():
        target = present.get(name)
        if target is None:
            violations.append(f"{name} is missing. Restore the file.")
            continue
        size = target["bytes"]
        if size > limit:
            violations.append(
                f"{name} is {size:,} bytes. The limit is {limit:,} bytes."
                f" The file is {size - limit:,} bytes over."
            )
    return violations


def validate_count(value: object, field: str) -> int:
    """Return value when it is a bounded non-negative integer."""
    # bool subclasses int. A JSON true must not pass as a byte count.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReportError(f"{field} must be an integer")
    if value < 0 or value > MAX_REPORTED_BYTES:
        raise ReportError(f"{field} is out of range")
    return value


def validate_target(entry: object) -> tuple[str, int, int]:
    """Return a validated (name, bytes, limit) row for one report entry."""
    if not isinstance(entry, dict) or set(entry) != TARGET_KEYS:
        raise ReportError("each target must hold exactly name, bytes, and limit")
    name = entry["name"]
    if name not in POLICY_LIMITS:
        raise ReportError("target name is not a known policy file")
    size = validate_count(entry["bytes"], "bytes")
    limit = entry["limit"]
    if limit != POLICY_LIMITS[name]:
        raise ReportError(f"{name} limit does not match the policy limit")
    return name, size, limit


def validate_report(report: object) -> list[tuple[str, int, int]]:
    """Return validated rows for an untrusted size report."""
    if not isinstance(report, dict) or set(report) != REPORT_KEYS:
        raise ReportError("report must hold exactly schema and targets")
    if report["schema"] != REPORT_SCHEMA:
        raise ReportError("report schema is not supported")
    targets = report["targets"]
    if not isinstance(targets, list) or len(targets) > len(POLICY_LIMITS):
        raise ReportError("targets must be a list of known policy files")
    rows = [validate_target(entry) for entry in targets]
    names = [name for name, _size, _limit in rows]
    if len(names) != len(set(names)):
        raise ReportError("targets must not repeat a policy file")
    return rows


def render_markdown(rows: list[tuple[str, int, int]]) -> str:
    """Return the pull request comment body for validated rows."""
    lines = [
        COMMENT_MARKER,
        "## Policy size report",
        "",
        "| File | Bytes | Limit | Headroom | Used |",
        "|---|---:|---:|---:|---:|",
    ]
    over_limit = []
    for name, size, limit in rows:
        # validate_report pins every limit to a positive POLICY_LIMITS value.
        used = size * PERCENT / limit
        label = f"`{name}`"
        lines.append(f"| {label} | {size:,} | {limit:,} | {limit - size:,} | {used:.1f}% |")
        if size > limit:
            over_limit.append(label)
    status = f"Over limit: {', '.join(over_limit)}." if over_limit else "Within limits."
    lines.extend(["", f"**Status:** {status}", "", "```text", AGENT_DIRECTIVE, "```", ""])
    return "\n".join(lines)


def read_report(report_path: Path) -> object:
    """Return the parsed JSON report after a size bound check."""
    if report_path.stat().st_size > MAX_REPORT_FILE_BYTES:
        raise ReportError("report file exceeds the size bound")
    try:
        return json.loads(report_path.read_text(encoding="ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ReportError(f"report is not ASCII JSON: {error}") from error


def print_rendered_report(report_path: Path) -> int:
    """Print the comment body for an untrusted report file."""
    try:
        rows = validate_report(read_report(report_path))
    except (OSError, ReportError) as error:
        print(f"Cannot render the policy size report: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(render_markdown(rows))
    return 0


def check_limits(root: Path) -> int:
    """Print violations with the agent directive and return the exit code."""
    violations = find_violations(root)
    if not violations:
        print("Policy files are within their size limits.")
        return 0
    for message in violations:
        print(f"::error::{message}")
    print(AGENT_DIRECTIVE)
    return 1


def main(argv: list[str] | None = None) -> int:
    """Run the requested mode and return the process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--root", type=Path, help="fail when a policy file under ROOT breaks its limit")
    mode.add_argument("--json", type=Path, metavar="ROOT", help="print the size report for files under ROOT")
    mode.add_argument("--render-markdown", type=Path, metavar="REPORT",
                      help="print the pull request comment for a JSON report")
    args = parser.parse_args(argv)
    if args.render_markdown is not None:
        return print_rendered_report(args.render_markdown)
    if args.json is not None:
        report = {"schema": REPORT_SCHEMA, "targets": measure_policy(args.json)}
        print(json.dumps(report))
        return 0
    return check_limits(args.root)


if __name__ == "__main__":
    sys.exit(main())
