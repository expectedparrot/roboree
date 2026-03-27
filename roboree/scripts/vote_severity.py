#!/usr/bin/env python3
"""Phase 4: Multi-model severity voting using edsl (append-only).

Walks the .review/ tree to find confirmed issues, runs severity voting,
and writes votes.json next to each issue. Also writes a top-level severity.json.

Usage:
    python vote_severity.py \
        --review-dir .review/ \
        --config .review/config.json
"""

import argparse
import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from textwrap import dedent

from edsl import (
    QuestionMultipleChoice,
    QuestionFreeText,
    Scenario,
    ScenarioList,
    Survey,
    Model,
    ModelList,
)


def find_confirmed_issues(review_dir: Path) -> list[dict]:
    """Walk the tree to find all confirmed, canonical issues.

    An issue is confirmed if:
    - issue.json exists in its directory
    - investigation.json exists with verdict == "confirmed"

    Uses dedup.json (if present) to only include canonical issues.
    """
    issues = []

    # Load dedup mapping if it exists
    dedup_path = review_dir / "dedup.json"
    canonical_ids = None
    if dedup_path.exists():
        dedup = json.loads(dedup_path.read_text())
        canonical_ids = set()
        for cluster in dedup.get("clusters", []):
            canonical_ids.add(cluster["canonical"])

    # Walk chunks/ for chunk-based issues
    chunks_dir = review_dir / "chunks"
    if chunks_dir.exists():
        for issue_json in chunks_dir.rglob("issue.json"):
            spotter_dir = issue_json.parent
            inv_path = spotter_dir / "investigation.json"

            # Must have investigation with confirmed verdict
            if not inv_path.exists():
                continue
            inv = json.loads(inv_path.read_text())
            if inv.get("verdict") != "confirmed":
                continue

            # Check canonical if dedup exists
            issue_path = str(spotter_dir.relative_to(review_dir))
            if canonical_ids is not None and issue_path not in canonical_ids:
                continue

            # Already voted?
            if (spotter_dir / "votes.json").exists():
                continue

            issue = json.loads(issue_json.read_text())
            issues.append({
                "path": str(spotter_dir),
                "issue": issue,
                "investigation": inv,
            })

    # Walk holistic/ for holistic issues
    holistic_dir = review_dir / "holistic"
    if holistic_dir.exists():
        for issue_json in holistic_dir.rglob("issue.json"):
            issue_dir = issue_json.parent
            inv_path = issue_dir / "investigation.json"

            if not inv_path.exists():
                continue
            inv = json.loads(inv_path.read_text())
            if inv.get("verdict") != "confirmed":
                continue

            issue_path = str(issue_dir.relative_to(review_dir))
            if canonical_ids is not None and issue_path not in canonical_ids:
                continue

            if (issue_dir / "votes.json").exists():
                continue

            issue = json.loads(issue_json.read_text())
            issues.append({
                "path": str(issue_dir),
                "issue": issue,
                "investigation": inv,
            })

    return issues


def run_voting(issues: list[dict], models: list[str]) -> dict:
    """Run severity voting: issues x models cross-product."""
    scenarios = ScenarioList([
        Scenario({
            "issue_path": item["path"],
            "issue_title": item["issue"].get("title", ""),
            "issue_description": item["issue"].get("description", "")[:2000],
            "evidence": json.dumps(item["investigation"].get("evidence", []))[:1000],
            "suggested_fix": item["investigation"].get("suggested_fix", ""),
        })
        for item in issues
    ])

    q_severity = QuestionMultipleChoice(
        question_name="severity",
        question_text=dedent("""\
            Read this issue found during review of an academic paper.

            **{{ issue_title }}**

            {{ issue_description }}

            **Evidence gathered:**
            {{ evidence }}

            **Suggested fix:** {{ suggested_fix }}

            Rate the severity of this issue:
        """),
        question_options=["major", "moderate", "minor", "not_an_issue"],
    )

    q_reasoning = QuestionFreeText(
        question_name="reasoning",
        question_text=dedent("""\
            You rated the severity of this paper review issue.

            **{{ issue_title }}**

            {{ issue_description }}

            Briefly explain your severity rating (1-2 sentences).
        """),
    )

    survey = Survey([q_severity, q_reasoning])

    def _make_model(name):
        if "claude" in name or "anthropic" in name:
            return Model(name, service_name="anthropic")
        elif "gpt" in name or "o1" in name or "o3" in name:
            return Model(name, service_name="openai")
        elif "gemini" in name:
            return Model(name, service_name="google")
        return Model(name)

    model_list = ModelList([_make_model(m) for m in models])

    print(f"Running severity voting: {len(issues)} issues x {len(models)} models...")
    results = survey.by(scenarios).by(model_list).run()

    # Organize votes by issue path
    votes_by_path = {}
    for r in results:
        path = r["scenario"]["issue_path"]
        model_name = r["model"]["model"]
        severity = r["answer"]["severity"]
        reasoning = r["answer"]["reasoning"]

        if path not in votes_by_path:
            votes_by_path[path] = []

        votes_by_path[path].append({
            "model": model_name,
            "severity": severity,
            "reasoning": reasoning,
        })

    return votes_by_path


def compute_consensus(votes: list[dict]) -> tuple[str, float]:
    """Compute consensus severity (mode) and agreement score."""
    severity_counts = {}
    for v in votes:
        s = v["severity"]
        severity_counts[s] = severity_counts.get(s, 0) + 1

    consensus = max(severity_counts, key=severity_counts.get)
    agreement = severity_counts[consensus] / len(votes)
    return consensus, agreement


def main():
    parser = argparse.ArgumentParser(description="Multi-model severity voting (append-only)")
    parser.add_argument("--review-dir", required=True)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    review_dir = Path(args.review_dir)
    config_path = Path(args.config)
    now = datetime.now(timezone.utc).isoformat()

    # Load config for model list
    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    models = config.get("models", ["claude-opus-4-6", "gpt-5.4", "gemini-3.5-pro"])

    # Find confirmed issues that haven't been voted on yet
    issues = find_confirmed_issues(review_dir)
    if not issues:
        print("No unvoted confirmed issues found.")
        return

    print(f"Found {len(issues)} confirmed issues to vote on")

    # Run voting
    votes_by_path = run_voting(issues, models)

    # Write results — append only
    severity_summary = {}
    voted_not_an_issue = []
    severity_counts = {"major": 0, "moderate": 0, "minor": 0}

    for item in issues:
        path = item["path"]
        votes = votes_by_path.get(path, [])
        if not votes:
            continue

        consensus, agreement = compute_consensus(votes)

        # Write votes.json next to issue.json
        votes_data = {
            "votes": votes,
            "consensus": consensus,
            "agreement": round(agreement, 2),
            "voted_at": now,
        }
        votes_path = Path(path) / "votes.json"
        votes_path.write_text(json.dumps(votes_data, indent=2, ensure_ascii=False))

        # Track for summary
        rel_path = str(Path(path).relative_to(review_dir)) if str(path).startswith(str(review_dir)) else path
        if consensus == "not_an_issue":
            voted_not_an_issue.append(rel_path)
            print(f"  {rel_path}: not_an_issue (agreement={agreement:.0%})")
        else:
            severity_summary[rel_path] = {
                "severity": consensus,
                "agreement": round(agreement, 2),
            }
            severity_counts[consensus] = severity_counts.get(consensus, 0) + 1
            print(f"  {rel_path}: {consensus} (agreement={agreement:.0%})")

    # Write top-level severity.json
    severity_json = {
        "issues": severity_summary,
        "summary": severity_counts,
        "voted_not_an_issue": voted_not_an_issue,
        "created_at": now,
    }
    severity_path = review_dir / "severity.json"
    severity_path.write_text(json.dumps(severity_json, indent=2, ensure_ascii=False))

    print(f"\nResults: {severity_counts['major']} major, {severity_counts['moderate']} moderate, "
          f"{severity_counts['minor']} minor, {len(voted_not_an_issue)} not_an_issue")


if __name__ == "__main__":
    main()
