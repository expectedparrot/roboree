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


def collect_pipeline_stats(review_dir: Path) -> dict:
    """Walk the tree and collect statistics about all work done during the review."""
    stats = {
        "sections_parsed": 0,
        "issue_spotters": [],
        "chunks_analyzed": 0,
        "total_checks": 0,
        "issues_flagged": 0,
        "no_issues": 0,
        "investigated": 0,
        "confirmed": 0,
        "rejected": 0,
        "uncertain": 0,
        "holistic_issues": 0,
        "dedup_clusters": 0,
        "duplicates_removed": 0,
        "voted_not_an_issue": 0,
    }

    # Count parsed sections
    parsed_dir = review_dir / "parsed"
    if parsed_dir.exists():
        stats["sections_parsed"] = len(list(parsed_dir.iterdir()))

    # Count issue spotters
    spotters_dir = review_dir / "issue_spotters"
    if spotters_dir.exists():
        stats["issue_spotters"] = sorted(
            p.stem for p in spotters_dir.glob("*.md")
        )

    # Walk chunks/
    chunks_dir = review_dir / "chunks"
    chunk_ids = set()
    if chunks_dir.exists():
        for issue_json in chunks_dir.rglob("issue.json"):
            stats["issues_flagged"] += 1
            stats["total_checks"] += 1
            chunk_ids.add(issue_json.parent.parent.name)
            inv_path = issue_json.parent / "investigation.json"
            if inv_path.exists():
                stats["investigated"] += 1
                inv = json.loads(inv_path.read_text())
                verdict = inv.get("verdict", "")
                if verdict == "confirmed":
                    stats["confirmed"] += 1
                elif verdict == "rejected":
                    stats["rejected"] += 1
                else:
                    stats["uncertain"] += 1

        for _ in chunks_dir.rglob("no_issue.json"):
            stats["no_issues"] += 1
            stats["total_checks"] += 1

    stats["chunks_analyzed"] = len(chunk_ids)

    # Walk holistic/
    holistic_dir = review_dir / "holistic"
    if holistic_dir.exists():
        for issue_json in holistic_dir.rglob("issue.json"):
            stats["holistic_issues"] += 1
            inv_path = issue_json.parent / "investigation.json"
            if inv_path.exists():
                stats["investigated"] += 1
                inv = json.loads(inv_path.read_text())
                verdict = inv.get("verdict", "")
                if verdict == "confirmed":
                    stats["confirmed"] += 1
                elif verdict == "rejected":
                    stats["rejected"] += 1
                else:
                    stats["uncertain"] += 1

    # Dedup stats
    dedup_path = review_dir / "dedup.json"
    if dedup_path.exists():
        dedup = json.loads(dedup_path.read_text())
        clusters = dedup.get("clusters", [])
        stats["dedup_clusters"] = len(clusters)
        total_members = sum(len(c.get("members", [])) for c in clusters)
        stats["duplicates_removed"] = total_members - len(clusters)

    # Severity voting: count voted_not_an_issue
    severity_path = review_dir / "severity.json"
    if severity_path.exists():
        severity = json.loads(severity_path.read_text())
        stats["voted_not_an_issue"] = len(severity.get("voted_not_an_issue", []))

    return stats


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


def build_report(issues: list[dict], config: dict, stats: dict) -> str:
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
    ]

    # Overview (if available)
    lines.extend([
        "## Issue Summary",
        "",
        "| Severity | Count |",
        "|----------|-------|",
        f"| Major    | {len(by_severity['major'])} |",
        f"| Moderate | {len(by_severity['moderate'])} |",
        f"| Minor    | {len(by_severity['minor'])} |",
        f"| **Total** | **{total}** |",
        "",
    ])

    # Pipeline work summary
    lines.extend([
        "## Review Pipeline Summary",
        "",
        "| Stage | Metric | Value |",
        "|-------|--------|-------|",
        f"| Setup | Sections parsed | {stats['sections_parsed']} |",
        f"| Setup | Issue spotters | {len(stats['issue_spotters'])} |",
        f"| Broad sweep | Chunks analyzed | {stats['chunks_analyzed']} |",
        f"| Broad sweep | Total checks (chunks x spotters) | {stats['total_checks']} |",
        f"| Broad sweep | Issues flagged | {stats['issues_flagged']} |",
        f"| Broad sweep | No issue found | {stats['no_issues']} |",
        f"| Holistic review | Holistic issues | {stats['holistic_issues']} |",
        f"| Investigation | Total investigated | {stats['investigated']} |",
        f"| Investigation | Confirmed | {stats['confirmed']} |",
        f"| Investigation | Rejected | {stats['rejected']} |",
        f"| Investigation | Uncertain | {stats['uncertain']} |",
        f"| Deduplication | Clusters | {stats['dedup_clusters']} |",
        f"| Deduplication | Duplicates removed | {stats['duplicates_removed']} |",
        f"| Severity voting | Voted not-an-issue | {stats['voted_not_an_issue']} |",
        f"| **Final** | **Confirmed issues** | **{total}** |",
        "",
    ])

    # Issue spotters used
    if stats["issue_spotters"]:
        lines.extend([
            "### Issue Spotters Used",
            "",
        ])
        for spotter in stats["issue_spotters"]:
            lines.append(f"- {spotter.replace('_', ' ').title()}")
        lines.append("")

    # Issues by severity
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
        "## Pipeline Metadata",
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
    stats = collect_pipeline_stats(review_dir)

    report = build_report(issues, config, stats)
    output_path.write_text(report, encoding="utf-8")
    print(f"Wrote {output_path} ({len(issues)} issues)")


if __name__ == "__main__":
    main()
