# Design v2: Git-Native Paper Review with edsl + Claude Code

## Overview

A paper review is a git repo. The paper itself is a separate repo — potentially containing not just the manuscript but also code, data, and analysis. The review repo contains only issues and metadata, with links back to specific lines and files in the paper repo.

The review pipeline is a Claude Code skill backed by edsl for parallel LLM work. Final output is GitHub Issues the author can triage, assign, and close.

## Why git?

A paper review has the same structure as a software project:
- A **source document** (the paper) that changes over time
- **Issues** found by reviewers, each with context and a proposed fix
- A **lifecycle** for each issue: discovered → confirmed → fixed → verified
- **Multiple contributors** (models, human reviewers, authors)
- A need for **diffing** between versions (what changed between revisions?)

Git and GitHub give all of this for free. No custom data structures, no custom UI, no custom issue tracker. The author already knows how to use it.

## Input formats

The quality of the review depends heavily on the quality of the input. One-sentence-per-line markdown requires clean semantic text — not layout artifacts from a PDF renderer. Input formats, ranked by quality:

### Tier 1: Native structured text

**LaTeX source (.tex)** — Best possible input. Equations are preserved exactly, section structure is explicit (`\section{}`), and sentence boundaries are unambiguous. Parsing is mostly stripping LaTeX commands and preserving math environments.

**arXiv HTML** — arXiv renders HTML versions of most papers. Clean text, math preserved as LaTeX in `<math>` tags, sections as `<h2>`/`<h3>`. This is the best default path for arXiv papers since it avoids PDF entirely. Access via `https://arxiv.org/html/{id}`.

**Author-provided markdown** — Ideal but rare. No conversion needed.

### Tier 2: Structured documents

**DOCX** — Paragraphs are real paragraphs, equations via OOXML. Requires `python-docx` and equation extraction is imperfect but workable. Section structure sometimes needs heuristic detection from heading styles.

### Tier 3: PDF (best-effort)

PDFs are layout formats, not semantic formats. Problems:
- Math symbols extracted as garbled unicode or lost entirely
- Line breaks are column-width artifacts, not sentence boundaries
- Two-column layouts scramble reading order
- Tables, figures, and captions interleave with body text
- Superscripts, subscripts, and special characters are unreliable

Mitigation strategies, in order of preference:
1. **Don't use PDF.** If the paper is on arXiv, use the HTML version instead. The CLI should auto-detect arXiv URLs and redirect to HTML.
2. **Marker** — ML-based PDF→markdown converter that handles math reasonably. Already referenced in the existing codebase.
3. **Nougat** (Meta) — neural PDF parser specifically built for scientific papers. Better math extraction than pymupdf.
4. **LLM cleanup pass** — parse with pymupdf, then ask an LLM to fix garbled equations and reconstruct sentence boundaries. Expensive but effective for the cases where no other source is available.
5. **pymupdf fallback** — current default. Works for text-heavy papers but degrades badly on math-heavy content.

For PDF input, the pipeline should:
- Emit a clear warning about degraded quality
- Log which equations/symbols could not be extracted
- Skip symbol table extraction if math parsing failed (garbage in, garbage out)
- Suggest the user provide tex/HTML if available

The practical implication: **the CLI should accept an arXiv ID and automatically fetch the HTML version**, making the best input path also the easiest one. For non-arXiv papers, encourage authors to provide LaTeX source.

## One sentence per line

The paper is stored as markdown with **one sentence per line**. This is the single most important formatting decision and it enables everything else:

- **Meaningful diffs.** When the author revises, `git diff` shows exactly which sentences changed — not entire paragraphs highlighted because of one word edit.
- **Precise line references.** GitHub Issues can link to `paper/sections/02-model.md#L45-L47`, and that link renders as an inline code snippet. Every issue points to exact sentences, not vague locations.
- **`git blame` works.** You can see which revision introduced or modified each sentence. After a re-review, you can tell which sentences are new (and therefore need fresh review) vs. unchanged.
- **Better investigation.** When Claude Code greps for a symbol, results come back as individual sentences with line numbers, not walls of paragraph text.
- **Equation blocks are preserved.** Multi-line equations, display math, and code blocks stay as multi-line blocks — only prose gets split to one sentence per line.

This convention is already standard in many LaTeX workflows ("ventilated prose" / semantic linebreaking) and in technical writing communities. The rendering is identical — markdown ignores single newlines — so the paper reads normally in any viewer.

Example:

```markdown
We model structured human-data work as a persistent production input.
The key insight is that capability stocks depreciate continuously.
This generates a "no last mile" result: even as foundation models improve, maintenance demand persists.

$$
k_{t+1} = (1 - \delta_k) k_t + \phi(L_{S,t})
$$

The depreciation rate $\delta_k$ reflects three channels:
technological drift, environmental shift, and organizational change.
```

## Two repos

### The paper repo (author-owned)

The paper is a git repo. It might be just a manuscript, or it might be a full research project:

```
no-last-mile/                           # author's repo
├── paper/
│   ├── manuscript.md                   # one-sentence-per-line (see below)
│   ├── sections/                       # optional: split into section files
│   │   ├── 01-introduction.md
│   │   ├── 02-model.md
│   │   └── ...
│   └── appendix.md
├── code/
│   ├── monte_carlo.py                  # simulation code
│   ├── calibration.R                   # parameter estimation
│   └── ...
├── data/
│   ├── raw/
│   └── processed/
├── figures/
│   ├── fig1_labor_share.py             # figure-generating scripts
│   └── ...
└── README.md
```

The paper repo doesn't need any special structure — the review system works with whatever the author has. But if the manuscript is one-sentence-per-line markdown (see below), line references become precise.

The key point: **the review agent can clone this repo and explore everything** — read the code, run scripts, check data files, verify that figures match claims. This is far more powerful than reviewing a PDF in isolation.

### The review repo (review-owned)

The review repo is lightweight — just issues and metadata:

```
paper-review-{slug}/
├── issues/
│   ├── 001-undefined-kappa.md
│   ├── 002-notation-inconsistency.md
│   └── ...
│
├── .review/
│   ├── config.json                     # paper repo URL, commit SHA, models, params
│   ├── symbol_table.json               # extracted notation
│   ├── drafts/                         # pre-investigation candidates
│   ├── rejected/                       # false positives with explanations
│   └── votes/                          # raw vote data per issue
│
└── README.md                           # auto-generated summary
```

`config.json`:
```json
{
  "paper_repo": "https://github.com/author/no-last-mile",
  "paper_commit": "a1b2c3d",
  "manuscript_path": "paper/manuscript.md",
  "models": ["claude-sonnet-4-6", "gpt-4o", "gemini-2.5-pro"],
  "reviewed_at": "2026-03-10T08:00:00Z",
  "cost_usd": 5.10
}
```

`issues/` is the human-facing output. `.review/` is pipeline internals — drafts, rejected issues, votes, and config. The README is the entry point.

The review is pinned to a specific commit in the paper repo. This means:
- The review is reproducible: these issues were found against this exact version
- Line links are stable: `paper/sections/02-model.md#L45` always points to the same sentence
- Re-review after revision is a new commit SHA, and you can diff the two reviews

Each commit in the review repo corresponds to a pipeline phase:
- `Initial: review of author/no-last-mile@a1b2c3d`
- `Broad sweep: 58 candidate issues`
- `Investigation: 32 confirmed, 26 rejected`
- `Severity voting: 8 major, 12 moderate, 12 minor`
- `Review complete`

## Issue file format

Each issue is a standalone markdown file with YAML frontmatter:

```markdown
---
id: "001"
title: "Undefined parameter κ in Theorem 1"
severity: major              # set after voting (Phase 4)
type: technical              # technical | logical
location:
  file: "paper/sections/02-model.md"
  lines: [45, 47]
agreement: 0.89              # fraction of voting models agreeing on severity
models_flagged:
  - claude-sonnet-4-6
  - gpt-4o
category: "undefined-symbol"
---

# Undefined parameter κ in Theorem 1

## Flagged text

[`paper/sections/02-model.md#L45-L47`][loc]

> Suppose α ∈(0, 1), γ > 0, r > 0, δk ∈(0, 1), η > 0, and κ > 0.

## Problem

The parameter κ appears in the hypothesis of Theorem 1 but is never
defined in the model setup (Sections 2.1–2.3). The model parameters
introduced are: α (capital share), γ (capability elasticity), η
(structured labor productivity), δk (depreciation rate), r (discount
rate), and L̄ (labor endowment). κ does not appear among them.

## Evidence gathered

**Searched for:** κ, kappa, "κ >"
**Locations checked:** full paper repo

- κ appears only in Theorem 1 statement
  ([02-model.md#L45][1])
- Not present in model setup
  ([02-model.md#L8-L22][2])
- Not present in appendix proofs
  ([appendix.md][3])
- Checked simulation code — κ not used as a parameter
  ([code/monte_carlo.py#L12-L30][4])
- Not in symbol_table.json
- Likely a remnant from a prior draft

## Severity votes

| Model | Severity | Reasoning |
|-------|----------|-----------|
| claude-sonnet-4-6 | major | Undefined parameter in a theorem makes the result formally incomplete |
| gpt-4o | major | Reader cannot verify the theorem without knowing what κ is |
| gemini-2.5-pro | moderate | Likely a typo; the theorem probably holds without it |

**Consensus: major** (2/3 major, 1/3 moderate)

## Suggested fix

Either define κ with the other model parameters ([02-model.md#L8-L22][2]),
or remove it from the theorem hypothesis ([02-model.md#L45][1])
if the result does not depend on it.

[loc]: https://github.com/author/no-last-mile/blob/a1b2c3d/paper/sections/02-model.md#L45-L47
[1]: https://github.com/author/no-last-mile/blob/a1b2c3d/paper/sections/02-model.md#L45
[2]: https://github.com/author/no-last-mile/blob/a1b2c3d/paper/sections/02-model.md#L8-L22
[3]: https://github.com/author/no-last-mile/blob/a1b2c3d/paper/appendix.md
[4]: https://github.com/author/no-last-mile/blob/a1b2c3d/code/monte_carlo.py#L12-L30
```

Note: all links are pinned to the reviewed commit (`a1b2c3d`), so they remain valid even after the author pushes revisions. The link reference section at the bottom is auto-generated from `config.json`'s `paper_repo` and `paper_commit`.

This format is designed so that:
1. A human can read it and immediately understand the issue
2. `gh issue create` can pull the title, body, and labels from it
3. The YAML frontmatter is machine-parseable for aggregation
4. The evidence section shows the reviewer's work, not just a claim

## Pipeline

### Phase 0: Setup

```
Input:  paper repo URL (or local path), optionally a specific commit
Output: review repo created, paper repo cloned and explored
Tool:   Claude Code skill + python script

1. Clone the paper repo (or use local path), pin to commit SHA
2. Explore the repo to understand its structure:
   - What's in it? Just a manuscript, or also code/data/figures?
   - Where is the manuscript? (paper/, manuscript.md, main.tex, etc.)
   - What format? (LaTeX, markdown, DOCX, PDF)
   - Is there analysis code? What language? Can it be run?
   - Write findings to .review/config.json
3. If manuscript is not already one-sentence-per-line markdown:
   - Convert to markdown (pandoc for tex, parser for HTML/PDF)
   - Sentence-split: one sentence per line, preserving display
     math blocks, lists, tables, code blocks
   - LLM-assisted for ambiguous cases (abbreviations, inline math)
   - Write converted sections back to paper repo on a branch,
     or keep in .review/parsed/ if we don't want to touch the
     paper repo
4. Extract symbol table:
   - edsl: one QuestionFreeText per section
   - "List every symbol defined in this section"
   - Merge across sections, deduplicate
   - Write .review/symbol_table.json
5. Create review repo, write config, commit:
   "Initial: review of {owner}/{repo}@{sha}"
```

The exploration step (step 2) is important — the agent maps the territory
before starting the review. For a repo with code and data, it knows where
to look later during investigation. For a bare manuscript, it knows there's
nothing else to check.

### Phase 1: Broad sweep

```
Input:  parsed manuscript from paper repo, symbol_table
Output: .review/drafts/ populated with candidate issue files
Tool:   python script using edsl (broad_sweep.py)

Three concurrent edsl jobs:

Job A — Chunk-level review
  - Split manuscript into overlapping chunks with window context
  - Each chunk = one Scenario
  - Prompt includes symbol_table for notation awareness
  - ScenarioList → parallel execution

Job B — Section-level review
  - Each section reviewed as a whole
  - Prompt: "Does this section's math/claims match the
    definitions in the symbol table?"
  - One Scenario per section

Job C — Cross-cutting checks
  - Notation consistency: symbol_table + full text
  - Claims vs. evidence: abstract vs. results
  - Parameter consistency: stated vs. derivable values
  - ~5 targeted Scenarios

Parse all results → write one .md file per candidate issue
  to .review/drafts/. Deduplicate by quote overlap before writing.

git commit: "Broad sweep: {N} candidate issues"
```

### Phase 2: Investigation

```
Input:  .review/drafts/*.md, paper repo (cloned locally)
Output: confirmed issues → issues/, false positives → .review/rejected/
Tool:   Claude Code (the skill orchestrator itself)

This is the agentic phase. For each candidate issue, Claude Code
has full access to the paper repo and can:

Manuscript investigation:
  - grep for key terms, symbols, equation references
  - Read related sections
  - Check if the issue is addressed elsewhere (appendix,
    later section, footnote)

Code investigation (if code exists in the paper repo):
  - Read analysis scripts to verify claimed results
  - Check parameter values in code vs. manuscript
  - Run scripts to reproduce numbers ("paper says 5.85% —
    does the Monte Carlo actually produce that?")
  - Check figure-generating code against figure captions

Data investigation (if data exists):
  - Verify sample sizes match claims
  - Check that referenced data files exist
  - Confirm variable names/columns match descriptions

For each issue, writes evidence and makes a verdict:
  - confirmed → move to issues/ (human-facing)
  - resolved elsewhere → move to .review/rejected/
  - uncertain → move to issues/ with a note

git commit: "Investigation: {C} confirmed, {R} rejected"
```

Why Claude Code for this phase: investigation requires tool use
(grep, read, run code, navigate between files) and judgment that
adapts based on what it finds. A single LLM prompt can't do "search
for κ in the appendix, then check if monte_carlo.py uses it, then
run the script to see if results change." An agent with full repo
access can.

### Phase 3: Deduplication

```
Input:  issues/confirmed/*.md
Output: issues/confirmed/ with duplicates merged
Tool:   Claude Code or edsl script

1. Read all confirmed issues
2. Cluster by location (paragraph ± window) and topic similarity
3. For overlapping issues:
   - If same underlying problem: merge into one file,
     keep the best explanation, note which models found it
   - If distinct but related: add cross-references
     (related_issues in frontmatter)
4. Update files in place

git commit: "Deduplication: {N} issues after merging"
```

### Phase 4: Multi-model severity voting

```
Input:  issues/*.md
Output: .review/votes/*.json, issue files updated with severity
Tool:   python script using edsl (vote_severity.py)

For each confirmed issue, ask N models:
  "Read this issue found in an academic paper.
   Rate its severity:
   - major: undermines a key claim or methodology
   - moderate: real error, localized and fixable
   - minor: presentation concern, resolvable from context
   - not_an_issue: this is not actually a problem
   Explain your reasoning."

edsl cross-product: ScenarioList (issues) × ModelList (N models)

For each issue:
  - Write raw votes to .review/votes/{issue_id}.json
  - Compute consensus severity (mode), agreement score
  - Update frontmatter in the issue file
  - If majority votes "not_an_issue": move to .review/rejected/

git commit: "Severity voting: {M} major, {Mo} moderate, {Mi} minor"
```

### Phase 5: Report + GitHub Issues

```
Input:  issues/*.md, .review/votes/
Output: README.md, GitHub Issues on the paper repo
Tool:   Claude Code + python script (build_report.py)

1. Generate README.md for the review repo:
   - Paper title, repo link, reviewed commit
   - Summary statistics (N major, N moderate, N minor)
   - Links to each issue file, grouped by severity
   - Pipeline metadata (models used, cost, timestamp)

2. Create GitHub Issues on the PAPER repo:
   For each confirmed issue:
     gh issue create --repo {paper_repo} \
       --title "{severity}: {title}" \
       --body "$(cat issues/{id}.md)" \
       --label "{severity},{type},{category}"

   This puts the issues where the author works — in their own
   repo, alongside their code and manuscript. The issue body
   contains commit-pinned links to the exact lines.

   Labels auto-created: major/moderate/minor, technical/logical,
   and category labels from the taxonomy.

3. Push the review repo:
   - Author and collaborators can see the full review history
   - Links back to paper repo, paper repo issues link to review

git commit: "Review complete"
```

## Re-review workflow

When the author revises the paper and pushes a new commit:

```
1. Update .review/config.json with new paper_commit SHA

2. Diff the manuscript between old and new commit:
   - git diff {old_sha}..{new_sha} -- paper/
   - One-sentence-per-line makes this diff meaningful
   - Identify which lines changed, which are new

3. For each existing confirmed issue:
   - Check if the flagged lines still exist unchanged
   - If the flagged text was modified/removed:
     Claude Code re-investigates against new version
   - If resolved: close the GitHub Issue with a comment
     linking to the commit that fixed it

4. Re-run Phase 1 (broad sweep) on changed/new sections only
   - No need to re-review unchanged sections
   - New candidates go to .review/drafts/

5. Run Phases 2-4 on new candidates as normal
   - Create new GitHub Issues for new findings

6. Update README with diff summary:
   "Re-review v1→v2: 3 issues resolved, 1 new issue found"

git commit: "Re-review: {old_sha}..{new_sha}"
```

The git history of the review repo tells the full story: what was found,
what was fixed, what persists. The git history of the paper repo tells
what the author changed. The two together are a complete record.

## edsl usage summary

edsl handles the embarrassingly parallel LLM work:

| Phase | edsl job | Pattern |
|-------|----------|---------|
| 0 | Symbol extraction | ScenarioList (sections) × 1 Model |
| 1A | Chunk review | ScenarioList (chunks) × 1 Model |
| 1B | Section review | ScenarioList (sections) × 1 Model |
| 1C | Cross-cutting | ScenarioList (checks) × 1 Model |
| 4 | Severity voting | ScenarioList (issues) × ModelList |

Claude Code handles the parts that need judgment and tool use:
- Phase 0: Explore paper repo, understand structure
- Phase 2: Investigation (grep, read, run code, navigate, decide)
- Phase 3: Deduplication (read clusters, merge, cross-reference)
- Phase 5: Report writing and GitHub Issue creation

Python scripts are the glue:
- `parse_document.py` — manuscript → one-sentence-per-line sections + symbol_table
- `broad_sweep.py` — sections → candidate issues (via edsl)
- `vote_severity.py` — issues → severity scores (via edsl)
- `build_report.py` — issues → README

## GitHub integration

Labels:
- Severity: `major`, `moderate`, `minor`
- Type: `technical`, `logical`
- Category: `math-error`, `notation`, `overclaim`, `undefined-symbol`, etc.
- Status: `needs-fix`, `disputed`, `wont-fix`

Milestones:
- `Review v1` — initial review
- `Review v2` — after first revision

Projects (optional):
- Kanban board: To Fix → In Progress → Fixed → Verified

The author's workflow:
1. Receive notification: "Review complete: 8 major, 12 moderate, 12 minor issues"
2. Open their paper repo — issues are right there alongside their code
3. Triage: assign to coauthors, mark disputed ones, close non-issues
4. Fix issues, push revised paper
5. Re-run review — resolved issues auto-close, new issues appear

## Cost model

For a typical 20-page paper (S=8 sections, C=16 chunks, I=60 candidates,
I'=25 confirmed, N=3 voting models):

| Phase | Calls | Parallel? | Estimated cost |
|-------|-------|-----------|---------------|
| 0. Parse + symbols | 8 | yes | $0.10 |
| 1. Broad sweep | ~37 | yes | $2.00 |
| 2. Investigation | ~60 | sequential (agent) | $1.50 |
| 3. Deduplication | ~10 | mostly agent | $0.30 |
| 4. Voting | 75 (25×3) | yes | $1.00 |
| 5. Report | ~5 | agent | $0.20 |
| **Total** | **~195** | | **~$5.10** |

Wall-clock time is dominated by Phase 2 (sequential agent work).
Phases 0, 1, 4 are near-instant since edsl parallelizes everything.

## What this replaces

This design replaces:
- The `ReviewResult` / `Comment` data structures → issue markdown files
- The three review methods → Phase 1 broad sweep
- The consolidation logic → Phases 2-3 (investigation + dedup)
- The viz server → GitHub Issues (no custom UI needed)
- The evaluation framework → compare GitHub Issues against ground-truth

What carries over:
- Review prompts and criteria (adapted for the new phases)
- The deep-check prompt structure (used in Phase 1A)
- Benchmark ground-truth data (for evaluation)

What's new:
- Paper repo as first-class input (not just a file)
- Agent can investigate code, data, and figures — not just text
- One-sentence-per-line for precise line references and meaningful diffs
- Two-repo model: paper repo (author) + review repo (review system)
- GitHub Issues as the primary output, created on the paper repo
- Re-review workflow that only re-examines changed content
