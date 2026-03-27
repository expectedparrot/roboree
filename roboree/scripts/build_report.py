#!/usr/bin/env python3
"""Phase 6: Build REVIEW.md report by walking the append-only review tree.

Usage:
    python build_report.py \
        --review-dir .review/ \
        --config .review/config.json \
        --output REVIEW.md
"""

import argparse
import json
import sys
from pathlib import Path


def collect_issues(review_dir: Path) -> list[dict]:
    """Walk the tree and collect all confirmed, canonical issues with their data."""
    issues = []

    # Load dedup mapping
    dedup_path = review_dir / "dedup.json"
    canonical_ids = None
    if dedup_path.exists():
        dedup = json.loads(dedup_path.read_text())
        canonical_ids = set()
        for cluster in dedup.get("clusters", []):
            canonical_ids.add(cluster["canonical"])

    # Collect from chunks/
    chunks_dir = review_dir / "chunks"
    if chunks_dir.exists():
        for issue_json in sorted(chunks_dir.rglob("issue.json")):
            issue_dir = issue_json.parent
            _maybe_add(issue_dir, review_dir, canonical_ids, issues)

    # Collect from holistic/
    holistic_dir = review_dir / "holistic"
    if holistic_dir.exists():
        for issue_json in sorted(holistic_dir.rglob("issue.json")):
            issue_dir = issue_json.parent
            _maybe_add(issue_dir, review_dir, canonical_ids, issues)

    return issues


def _maybe_add(issue_dir: Path, review_dir: Path, canonical_ids: set | None, issues: list):
    """Add an issue to the list if it's confirmed and canonical."""
    issue_json = issue_dir / "issue.json"
    inv_json = issue_dir / "investigation.json"

    if not inv_json.exists():
        return
    inv = json.loads(inv_json.read_text())
    if inv.get("verdict") != "confirmed":
        return

    rel_path = str(issue_dir.relative_to(review_dir))
    if canonical_ids is not None and rel_path not in canonical_ids:
        return

    issue = json.loads(issue_json.read_text())

    # Load optional files
    votes = None
    votes_path = issue_dir / "votes.json"
    if votes_path.exists():
        votes = json.loads(votes_path.read_text())

    response = None
    response_path = issue_dir / "response.json"
    if response_path.exists():
        response = json.loads(response_path.read_text())

    severity = "unrated"
    agreement = None
    if votes:
        severity = votes.get("consensus", "unrated")
        agreement = votes.get("agreement")

    issues.append({
        "path": rel_path,
        "title": issue.get("title", "Untitled"),
        "spotter": issue.get("spotter", "unknown"),
        "description": issue.get("description", ""),
        "quoted_text": issue.get("quoted_text", ""),
        "severity": severity,
        "agreement": agreement,
        "location": inv.get("location", {}),
        "category": inv.get("category", ""),
        "suggested_fix": inv.get("suggested_fix", ""),
        "evidence": inv.get("evidence", []),
        "response": response,
        "votes": votes,
    })


def build_report(issues: list[dict], config: dict) -> str:
    """Generate the REVIEW.md content."""
    paper_repo = config.get("paper_repo", "unknown")
    paper_commit = config.get("paper_commit", "unknown")
    reviewed_at = config.get("reviewed_at", "unknown")
    models = config.get("models", [])

    # Group by severity
    by_severity = {"major": [], "moderate": [], "minor": [], "unrated": []}
    for issue in issues:
        sev = issue["severity"]
        if sev in by_severity:
            by_severity[sev].append(issue)
        else:
            by_severity["unrated"].append(issue)

    total = sum(len(v) for v in by_severity.values())

    lines = [
        "# Paper Review",
        "",
        f"**Paper repo**: [{paper_repo}]({paper_repo})",
        f"**Reviewed commit**: `{paper_commit}`",
        f"**Reviewed at**: {reviewed_at}",
        f"**Models**: {', '.join(models)}",
        "",
        "## Summary",
        "",
        "| Severity | Count |",
        "|----------|-------|",
        f"| Major    | {len(by_severity['major'])} |",
        f"| Moderate | {len(by_severity['moderate'])} |",
        f"| Minor    | {len(by_severity['minor'])} |",
        f"| **Total** | **{total}** |",
        "",
    ]

    for severity in ["major", "moderate", "minor"]:
        issue_list = by_severity[severity]
        if not issue_list:
            continue
        lines.append(f"## {severity.capitalize()} Issues")
        lines.append("")
        for issue in issue_list:
            agreement_str = f" ({issue['agreement']:.0%} agreement)" if issue["agreement"] else ""
            lines.append(f"### {issue['title']}")
            lines.append("")
            lines.append(f"**Spotter**: {issue['spotter']} | **Severity**: {severity}{agreement_str}")
            if issue.get("location", {}).get("file"):
                loc = issue["location"]
                loc_str = loc["file"]
                if loc.get("lines"):
                    loc_str += f"#L{loc['lines'][0]}-L{loc['lines'][1]}"
                lines.append(f"**Location**: `{loc_str}`")
            lines.append("")
            if issue["quoted_text"]:
                lines.append(f"> {issue['quoted_text']}")
                lines.append("")
            lines.append(issue["description"])
            lines.append("")
            if issue["suggested_fix"]:
                lines.append(f"**Suggested fix**: {issue['suggested_fix']}")
                lines.append("")
            if issue.get("response"):
                resp = issue["response"]
                action = resp.get("recommended_action", "")
                lines.append(f"**Draft response** ({action}): {resp.get('response_draft', '')}")
                lines.append("")
            lines.append("---")
            lines.append("")

    # Pipeline metadata
    lines.extend([
        "## Pipeline metadata",
        "",
        f"- Models: {', '.join(models)}",
        f"- Reviewed commit: `{paper_commit}`",
        f"- Total confirmed issues: {total}",
        "",
    ])

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Build review report from append-only tree")
    parser.add_argument("--review-dir", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    review_dir = Path(args.review_dir)
    config_path = Path(args.config)
    output_path = Path(args.output)

    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    issues = collect_issues(review_dir)

    report = build_report(issues, config)
    output_path.write_text(report, encoding="utf-8")
    print(f"Wrote {output_path} ({len(issues)} issues)")


if __name__ == "__main__":
    main()
