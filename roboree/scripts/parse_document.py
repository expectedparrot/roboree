#!/usr/bin/env python3
"""Phase 0: Parse manuscript into one-sentence-per-line markdown and extract symbol table.

Usage:
    python parse_document.py --input <manuscript-path> --output-dir <dir> --symbol-table <path>

Supports: .tex, .md, .html, .docx, .pdf
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone


def detect_format(path: Path) -> str:
    suffix = path.suffix.lower()
    format_map = {
        ".tex": "tex",
        ".latex": "tex",
        ".md": "markdown",
        ".markdown": "markdown",
        ".html": "html",
        ".htm": "html",
        ".docx": "docx",
        ".pdf": "pdf",
    }
    fmt = format_map.get(suffix)
    if fmt is None:
        print(f"Warning: unknown format '{suffix}', treating as markdown", file=sys.stderr)
        return "markdown"
    return fmt


def resolve_latex_inputs(text: str, base_dir: Path) -> str:
    """Resolve \\input{} commands by inlining the referenced files."""
    def replace_input(match):
        filepath = match.group(1)
        # Add .tex extension if missing
        if not filepath.endswith(".tex"):
            filepath += ".tex"
        full_path = base_dir / filepath
        if full_path.exists():
            content = full_path.read_text(encoding="utf-8")
            # Recursively resolve nested inputs
            content = resolve_latex_inputs(content, full_path.parent)
            return f"% --- begin \\input{{{match.group(1)}}} ---\n{content}\n% --- end \\input{{{match.group(1)}}} ---"
        else:
            return match.group(0)  # Leave unresolved if file not found

    return re.sub(r"\\input\{([^}]+)\}", replace_input, text)


def split_latex_into_sections(text: str) -> list[dict]:
    """Split LaTeX into sections based on \\section, \\subsection commands."""
    sections = []
    current_title = "preamble"
    current_lines = []

    for line in text.split("\n"):
        # Match \section{...}, \subsection{...}, \subsubsection{...}
        sec_match = re.match(r"\\(section|subsection|subsubsection)\*?\{(.+?)\}", line)
        if sec_match:
            if current_lines:
                sections.append({
                    "title": current_title,
                    "content": "\n".join(current_lines),
                })
            current_title = sec_match.group(2).strip()
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        sections.append({
            "title": current_title,
            "content": "\n".join(current_lines),
        })

    return sections


def parse_latex_native(input_path: Path) -> tuple[list[dict], str]:
    """Parse LaTeX natively: resolve inputs, split on sections, keep raw LaTeX.

    Returns (sections, format_label) where format_label is 'tex-native'.
    LLMs handle LaTeX well — no need to degrade via pandoc conversion.
    """
    text = input_path.read_text(encoding="utf-8")
    base_dir = input_path.parent

    # Resolve \input{} commands (parameters, tables, etc.)
    text = resolve_latex_inputs(text, base_dir)

    # Strip the preamble (everything before \begin{document})
    doc_match = re.search(r"\\begin\{document\}", text)
    if doc_match:
        # Keep preamble \newcommand definitions for context
        preamble = text[:doc_match.start()]
        body = text[doc_match.end():]
        # Extract \newcommand definitions
        newcommands = re.findall(r"(\\(?:new|renew)command\{[^}]+\}(?:\[[^\]]*\])?\{[^}]*\})", preamble)
        macro_context = "\n".join(newcommands) if newcommands else ""
    else:
        body = text
        macro_context = ""

    # Strip \end{document}
    body = re.sub(r"\\end\{document\}.*$", "", body, flags=re.DOTALL)

    # Split into sections
    sections = split_latex_into_sections(body)

    # Prepend macro definitions to first section so reviewers can see them
    if macro_context and sections:
        sections[0]["content"] = (
            f"% === Macro definitions from preamble ===\n{macro_context}\n"
            f"% === End macro definitions ===\n\n{sections[0]['content']}"
        )

    print(f"  LaTeX native: resolved \\input commands, {len(sections)} sections, "
          f"{len(newcommands) if 'newcommands' in dir() else 0} macros preserved")

    return sections, "tex-native"


def convert_to_markdown(input_path: Path, fmt: str) -> str:
    """Convert non-LaTeX formats to markdown text. LaTeX is handled separately."""
    if fmt == "markdown":
        return input_path.read_text(encoding="utf-8")

    if fmt == "tex":
        # Fallback: only used if --force-pandoc is passed
        result = subprocess.run(
            ["pandoc", "--from=latex", "--to=markdown", "--wrap=none", str(input_path)],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            print(f"pandoc failed: {result.stderr}", file=sys.stderr)
            sys.exit(1)
        return result.stdout

    if fmt == "html":
        result = subprocess.run(
            ["pandoc", "--from=html", "--to=markdown", "--wrap=none", str(input_path)],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            print(f"pandoc failed: {result.stderr}", file=sys.stderr)
            sys.exit(1)
        return result.stdout

    if fmt == "docx":
        result = subprocess.run(
            ["pandoc", "--from=docx", "--to=markdown", "--wrap=none", str(input_path)],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            print(f"pandoc failed: {result.stderr}", file=sys.stderr)
            sys.exit(1)
        return result.stdout

    if fmt == "pdf":
        print("Warning: PDF input produces degraded quality. Prefer LaTeX or HTML.", file=sys.stderr)
        # Try marker first
        try:
            result = subprocess.run(
                ["marker_single", str(input_path), "--output_format", "markdown"],
                capture_output=True, text=True,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout
        except FileNotFoundError:
            pass
        # Fallback: pymupdf
        try:
            import pymupdf
            doc = pymupdf.open(str(input_path))
            text = ""
            for page in doc:
                text += page.get_text("text") + "\n"
            doc.close()
            return text
        except ImportError:
            print("Error: neither marker nor pymupdf available for PDF parsing", file=sys.stderr)
            sys.exit(1)

    print(f"Error: unsupported format '{fmt}'", file=sys.stderr)
    sys.exit(1)


def split_into_sections(markdown_text: str) -> list[dict]:
    """Split markdown into sections based on headings."""
    sections = []
    current_title = "preamble"
    current_lines = []

    for line in markdown_text.split("\n"):
        heading_match = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading_match:
            if current_lines:
                sections.append({
                    "title": current_title,
                    "content": "\n".join(current_lines),
                })
            current_title = heading_match.group(2).strip()
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        sections.append({
            "title": current_title,
            "content": "\n".join(current_lines),
        })

    return sections


def sentence_split(text: str) -> str:
    """Split prose into one sentence per line, preserving block elements."""
    lines = text.split("\n")
    result = []
    in_block = False

    for line in lines:
        stripped = line.strip()

        # Detect block boundaries (math, code, tables, lists)
        if stripped.startswith("$$") or stripped.startswith("```"):
            in_block = not in_block
            result.append(line)
            continue

        if in_block:
            result.append(line)
            continue

        # Preserve blank lines, headings, list items, blockquotes, tables
        if (
            stripped == ""
            or stripped.startswith("#")
            or stripped.startswith("-")
            or stripped.startswith("*")
            or stripped.startswith(">")
            or stripped.startswith("|")
            or re.match(r"^\d+\.", stripped)
        ):
            result.append(line)
            continue

        # Split prose sentences
        # Regex splits on sentence-ending punctuation followed by space
        # Avoids splitting on abbreviations like "e.g.", "i.e.", "Fig.", "Eq."
        sentences = re.split(
            r'(?<=[.!?])\s+(?=[A-Z])'
            r'(?<!e\.g\.)'
            r'(?<!i\.e\.)'
            r'(?<!Fig\.)'
            r'(?<!Eq\.)'
            r'(?<!Dr\.)'
            r'(?<!Mr\.)'
            r'(?<!Mrs\.)'
            r'(?<!Prof\.)',
            stripped,
        )
        for s in sentences:
            if s.strip():
                result.append(s.strip())

    return "\n".join(result)


def extract_symbols_edsl(sections: list[dict], output_path: Path):
    """Extract symbol table using edsl for parallel LLM calls."""
    try:
        from edsl import QuestionFreeText, ScenarioList, Scenario, Model

        scenarios = ScenarioList([
            Scenario({
                "section_title": s["title"],
                "section_content": s["content"][:4000],  # truncate for token limits
            })
            for s in sections
            if len(s["content"].strip()) > 50
        ])

        q = QuestionFreeText(
            question_name="symbols",
            question_text=(
                "List every mathematical symbol, variable, or parameter defined or used "
                "in this section of an academic paper. For each symbol, provide:\n"
                "- The symbol (e.g., α, δ_k, L̄)\n"
                "- Its meaning/definition\n"
                "- Whether it is defined here or just referenced\n\n"
                "Section: {{ section_title }}\n\n"
                "{{ section_content }}\n\n"
                "Return a JSON array of objects with keys: symbol, meaning, defined_here (boolean)."
            ),
        )

        m = Model("claude-opus-4-6", service_name="anthropic")
        results = q.by(scenarios).by(m).run()

        # Parse and merge symbol tables
        all_symbols = {}
        for r in results:
            text = r["answer"]["symbols"]
            try:
                # Try to parse JSON from the response
                json_match = re.search(r"\[.*\]", text, re.DOTALL)
                if json_match:
                    symbols = json.loads(json_match.group())
                    for sym in symbols:
                        key = sym.get("symbol", "")
                        if key and key not in all_symbols:
                            all_symbols[key] = {
                                "symbol": key,
                                "meaning": sym.get("meaning", ""),
                                "defined_in": r["scenario"]["section_title"],
                            }
            except (json.JSONDecodeError, KeyError):
                continue

        symbol_table = list(all_symbols.values())
        output_path.write_text(json.dumps(symbol_table, indent=2, ensure_ascii=False))
        print(f"Extracted {len(symbol_table)} symbols → {output_path}")
        return symbol_table

    except ImportError:
        print("Warning: edsl not available, skipping symbol extraction", file=sys.stderr)
        # Write empty symbol table
        output_path.write_text("[]")
        return []


def extract_symbols_manual(sections: list[dict], output_path: Path):
    """Fallback: extract symbols with regex patterns (no LLM)."""
    symbols = {}

    # Common math symbol patterns
    patterns = [
        r"\$([^$]+)\$",           # inline math
        r"\\\(([^)]+)\\\)",       # \( ... \)
        r"\\([a-zA-Z]+)",         # LaTeX commands like \alpha, \delta
    ]

    for section in sections:
        for pattern in patterns:
            matches = re.findall(pattern, section["content"])
            for m in matches:
                clean = m.strip()
                if len(clean) <= 20 and clean not in symbols:
                    symbols[clean] = {
                        "symbol": clean,
                        "meaning": "",
                        "defined_in": section["title"],
                    }

    symbol_table = list(symbols.values())
    output_path.write_text(json.dumps(symbol_table, indent=2, ensure_ascii=False))
    print(f"Extracted {len(symbol_table)} symbols (regex) → {output_path}")
    return symbol_table


def main():
    parser = argparse.ArgumentParser(description="Parse manuscript to one-sentence-per-line markdown")
    parser.add_argument("--input", required=True, help="Path to manuscript file")
    parser.add_argument("--output-dir", required=True, help="Output directory for parsed sections")
    parser.add_argument("--symbol-table", required=True, help="Output path for symbol_table.json")
    parser.add_argument("--no-edsl", action="store_true", help="Skip edsl symbol extraction, use regex only")
    parser.add_argument("--force-pandoc", action="store_true",
                        help="Force pandoc conversion even for LaTeX (not recommended)")
    args = parser.parse_args()

    input_path = Path(args.input)
    output_dir = Path(args.output_dir)
    symbol_path = Path(args.symbol_table)

    if not input_path.exists():
        print(f"Error: input file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    output_dir.mkdir(parents=True, exist_ok=True)
    symbol_path.parent.mkdir(parents=True, exist_ok=True)

    fmt = detect_format(input_path)
    print(f"Detected format: {fmt}")

    # LaTeX: use native parsing (no pandoc) unless --force-pandoc
    if fmt == "tex" and not args.force_pandoc:
        print("Using native LaTeX parsing (no pandoc conversion)")
        sections, _ = parse_latex_native(input_path)

        # Write sections as .tex files (not .md — they're raw LaTeX)
        for i, section in enumerate(sections):
            slug = re.sub(r"[^a-z0-9]+", "-", section["title"].lower()).strip("-")
            if not slug:
                slug = "preamble"
            filename = f"{i:02d}-{slug}.tex"
            (output_dir / filename).write_text(section["content"], encoding="utf-8")
            print(f"  → {filename} ({len(section['content'].splitlines())} lines)")

    else:
        # Non-LaTeX: convert to markdown, split, sentence-split
        markdown_text = convert_to_markdown(input_path, fmt)
        sections = split_into_sections(markdown_text)
        print(f"Found {len(sections)} sections")

        for i, section in enumerate(sections):
            section["content"] = sentence_split(section["content"])
            slug = re.sub(r"[^a-z0-9]+", "-", section["title"].lower()).strip("-")
            filename = f"{i:02d}-{slug}.md"
            (output_dir / filename).write_text(section["content"], encoding="utf-8")
            print(f"  → {filename} ({len(section['content'].splitlines())} lines)")

    # Extract symbol table
    if args.no_edsl:
        extract_symbols_manual(sections, symbol_path)
    else:
        try:
            extract_symbols_edsl(sections, symbol_path)
        except Exception as e:
            print(f"edsl symbol extraction failed ({e}), falling back to regex", file=sys.stderr)
            extract_symbols_manual(sections, symbol_path)

    print(f"\nDone. Parsed sections in {output_dir}, symbols in {symbol_path}")


if __name__ == "__main__":
    main()
