#!/usr/bin/env python3
"""Phase 1: Broad sweep — find candidate issues using edsl parallel review.

Runs the cross-product of (chunks × issue_spotters) as an edsl survey.
Each (chunk, spotter) pair produces either issue.json or no_issue.json.

Usage:
    python broad_sweep.py \
        --parsed-dir .review/parsed/ \
        --symbol-table .review/symbol_table.json \
        --spotters-dir .review/issue_spotters/ \
        --output-dir .review/chunks/ \
        --config .review/config.json
"""

import argparse
import ast
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from textwrap import dedent

from edsl import (
    Model,
    QuestionFreeText,
    Scenario,
    ScenarioList,
)

_MODEL = Model("claude-opus-4-6", service_name="anthropic")

CHUNK_SIZE = 800  # words
CHUNK_OVERLAP = 200  # words

# Preamble for pandoc-converted text (markdown from LaTeX/HTML/docx)
CONVERSION_PREAMBLE_PANDOC = """\
**Important context**: This text was automatically converted from LaTeX to markdown.
As a result, you should IGNORE the following artifacts — they are NOT real issues:
- Missing numerical values (e.g., "% more", "%-%" ranges) — these are LaTeX macros
  like \\PctBaselineBarLambda that were stripped during conversion
- Broken cross-references (e.g., `{reference-type="ref" reference="tab:foo"}`,
  `[\\[eq:bar\\]]`) — these are pandoc rendering of \\ref{} and \\cite{} commands
- HTML comments (`<!-- -->`) embedded in text — pandoc artifacts
- Standard mathematical notation ($\\in$, $\\Theta$, $\\frac{2}{3}$, $\\varepsilon$,
  etc.) used without explicit definition — these are universally understood
- Dollar amounts like $5, $20 appearing as symbols — these are currency, not math
- Table formatting issues (missing headers, broken pipes) — LaTeX table conversion artifacts
- Citation format issues ([@Author2024] syntax) — pandoc citation rendering

Focus ONLY on substantive issues in the dimension you are asked about.
Do NOT flag formatting, undefined standard notation, or conversion artifacts.\n"""

# Preamble for native LaTeX (no conversion artifacts, but still guide the reviewer)
CONVERSION_PREAMBLE_LATEX = """\
**Important context**: This is raw LaTeX source from an academic paper.
LaTeX macros defined via \\newcommand (e.g., \\PctBaselineBarLambda) may appear
as commands rather than values — this is normal, not an error.
\\ref{}, \\cite{}, and \\label{} commands are standard LaTeX cross-references.

Focus ONLY on substantive issues in the dimension you are asked about.
Do NOT flag: LaTeX formatting choices, undefined macros, standard notation,
or stylistic concerns.\n"""


def get_preamble(parsed_dir):
    """Choose the right preamble based on whether sections are .tex or .md."""
    tex_files = list(parsed_dir.glob("*.tex"))
    if tex_files:
        return CONVERSION_PREAMBLE_LATEX
    return CONVERSION_PREAMBLE_PANDOC


def load_sections(parsed_dir: Path) -> list[dict]:
    """Load parsed section files (.md or .tex)."""
    sections = []
    for f in sorted(list(parsed_dir.glob("*.md")) + list(parsed_dir.glob("*.tex"))):
        sections.append({
            "filename": f.name,
            "content": f.read_text(encoding="utf-8"),
        })
    return sections


def make_chunks(sections: list[dict]) -> list[dict]:
    """Split sections into overlapping word-based chunks."""
    chunks = []
    for section in sections:
        words = section["content"].split()
        if len(words) <= CHUNK_SIZE:
            chunks.append({
                "source_section": section["filename"],
                "content": section["content"],
                "chunk_index": 0,
            })
            continue

        start = 0
        idx = 0
        while start < len(words):
            end = min(start + CHUNK_SIZE, len(words))
            chunk_words = words[start:end]
            chunks.append({
                "source_section": section["filename"],
                "content": " ".join(chunk_words),
                "chunk_index": idx,
            })
            start += CHUNK_SIZE - CHUNK_OVERLAP
            idx += 1

    return chunks


def chunk_id(chunk: dict) -> str:
    """Generate a stable ID for a chunk based on its source and index."""
    raw = f"{chunk['source_section']}:{chunk['chunk_index']}"
    h = hashlib.sha256(raw.encode()).hexdigest()[:8]
    # Strip extension and non-alnum from section name for readability
    section_slug = re.sub(r"[^a-z0-9]+", "-", chunk["source_section"].lower()).strip("-")
    section_slug = re.sub(r"^\d+-", "", section_slug)  # drop leading number prefix
    return f"{section_slug}-{chunk['chunk_index']:02d}-{h}"


def load_spotters(spotters_dir: Path) -> list[dict]:
    """Load issue spotter definitions from markdown files."""
    spotters = []
    for f in sorted(spotters_dir.glob("*.md")):
        content = f.read_text(encoding="utf-8")
        spotters.append({
            "name": f.stem,  # e.g., "undefined_symbols"
            "content": content,
        })
    return spotters


def parse_json_or_literal(text) -> list:
    """Parse a JSON array from text, falling back to ast.literal_eval."""
    if isinstance(text, list):
        return text
    if not isinstance(text, str):
        return []
    json_match = re.search(r"\[.*\]", text, re.DOTALL)
    if not json_match:
        return []
    raw = json_match.group()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    try:
        return ast.literal_eval(raw)
    except (ValueError, SyntaxError):
        pass
    return []


def run_sweep(chunks: list[dict], spotters: list[dict], preamble: str, output_dir: Path):
    """Run the chunks × spotters cross-product as an edsl survey."""
    now = datetime.now(timezone.utc).isoformat()

    # Build scenarios: one per (chunk, spotter) pair
    scenarios = []
    scenario_keys = []  # track (chunk_id, spotter_name) for each scenario

    for c in chunks:
        cid = chunk_id(c)
        for s in spotters:
            # Check if output already exists (resumability)
            spotter_dir = output_dir / cid / s["name"]
            if (spotter_dir / "issue.json").exists() or (spotter_dir / "no_issue.json").exists():
                continue

            scenarios.append(Scenario({
                "chunk_content": c["content"][:3000],
                "source_section": c["source_section"],
                "chunk_index": c["chunk_index"],
                "spotter_name": s["name"],
                "spotter_instructions": s["content"],
            }))
            scenario_keys.append((cid, s["name"]))

    if not scenarios:
        print("All (chunk, spotter) pairs already processed. Nothing to do.")
        return

    print(f"Running {len(scenarios)} (chunk × spotter) pairs...")

    q = QuestionFreeText(
        question_name="spotter_result",
        question_text=preamble + dedent("""\
            You are reviewing a chunk of an academic paper. Your task is to look
            for ONE specific type of issue, described below.

            **Issue spotter instructions**:
            {{ spotter_instructions }}

            **Paper chunk** (from {{ source_section }}, chunk {{ chunk_index }}):
            {{ chunk_content }}

            Apply the issue spotter instructions to this chunk.
            If you find an issue, return a JSON object with keys:
              title, quoted_text, description
            If you find NO issue of this type, return exactly: null

            Return ONLY the JSON object or null. No other text.
        """),
    )

    results = q.by(ScenarioList(scenarios)).by(_MODEL).run()

    # Write results
    issues_found = 0
    for i, r in enumerate(results):
        cid, spotter_name = scenario_keys[i]
        spotter_dir = output_dir / cid / spotter_name
        spotter_dir.mkdir(parents=True, exist_ok=True)

        text = r["answer"]["spotter_result"]

        # Parse: null means no issue, otherwise expect a JSON object
        issue_data = None
        if isinstance(text, str):
            stripped = text.strip()
            if stripped.lower() != "null":
                # Try to parse as JSON object
                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, dict):
                        issue_data = parsed
                    elif isinstance(parsed, list) and len(parsed) > 0:
                        issue_data = parsed[0] if isinstance(parsed[0], dict) else None
                except json.JSONDecodeError:
                    # Try extracting JSON from text
                    obj_match = re.search(r"\{.*\}", stripped, re.DOTALL)
                    if obj_match:
                        try:
                            issue_data = json.loads(obj_match.group())
                        except json.JSONDecodeError:
                            pass
        elif isinstance(text, dict):
            issue_data = text

        if issue_data and isinstance(issue_data, dict) and issue_data.get("title"):
            issue_data["spotter"] = spotter_name
            issue_data["source_section"] = r["scenario"]["source_section"]
            issue_data["chunk_index"] = r["scenario"]["chunk_index"]
            issue_data["created_at"] = now
            (spotter_dir / "issue.json").write_text(
                json.dumps(issue_data, indent=2, ensure_ascii=False)
            )
            issues_found += 1
        else:
            no_issue = {
                "spotter": spotter_name,
                "result": "no_issue",
                "created_at": now,
            }
            (spotter_dir / "no_issue.json").write_text(
                json.dumps(no_issue, indent=2, ensure_ascii=False)
            )

    print(f"  Found {issues_found} issues across {len(scenarios)} pairs")


def write_chunks(chunks: list[dict], output_dir: Path):
    """Write chunk.md files into their directories."""
    for c in chunks:
        cid = chunk_id(c)
        chunk_dir = output_dir / cid
        chunk_file = chunk_dir / "chunk.md"
        if not chunk_file.exists():
            chunk_dir.mkdir(parents=True, exist_ok=True)
            chunk_file.write_text(c["content"], encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Broad sweep: chunks × spotters")
    parser.add_argument("--parsed-dir", required=True)
    parser.add_argument("--symbol-table", required=True)
    parser.add_argument("--spotters-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()

    parsed_dir = Path(args.parsed_dir)
    spotters_dir = Path(args.spotters_dir)
    output_dir = Path(args.output_dir)

    sections = load_sections(parsed_dir)
    if not sections:
        print("Error: no parsed sections found", file=sys.stderr)
        sys.exit(1)

    spotters = load_spotters(spotters_dir)
    if not spotters:
        print("Error: no issue spotters found", file=sys.stderr)
        sys.exit(1)

    preamble = get_preamble(parsed_dir)
    is_native_latex = any(parsed_dir.glob("*.tex"))
    if is_native_latex:
        print("Detected native LaTeX sections\n")
    else:
        print("Detected pandoc-converted markdown sections\n")

    chunks = make_chunks(sections)
    print(f"Prepared {len(chunks)} chunks from {len(sections)} sections")
    print(f"Loaded {len(spotters)} issue spotters: {', '.join(s['name'] for s in spotters)}")
    print(f"Total matrix: {len(chunks)} × {len(spotters)} = {len(chunks) * len(spotters)} pairs\n")

    # Write chunk files
    write_chunks(chunks, output_dir)

    # Run the cross-product
    run_sweep(chunks, spotters, preamble, output_dir)


if __name__ == "__main__":
    main()
