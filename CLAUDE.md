# roboree: Git-Native Paper Review (Append-Only)

A pip-installable paper review system that uses Claude Code skills, edsl for parallel LLM work, and GitHub Issues as output. The review state is an **append-only file tree** — each pipeline phase writes new files, never modifying existing ones.

## Installation

```bash
pip install -e .
```

Then `cd` into any git repo with a paper and run `roboree` to launch Claude Code with all review skills pre-loaded.

## How it works

1. `roboree` copies bundled `skills/`, `agents/`, and `issue_spotters/` into the project
2. Injects the scripts path via `--append-system-prompt`
3. Launches `claude` with passthrough args

The user then invokes `/review-paper` (or individual phase skills) from within Claude Code.

## Package structure

```
roboree/
├── pyproject.toml          # Package config, entry point: roboree = roboree.cli:main
├── CLAUDE.md               # This file (developer guide)
└── roboree/
    ├── __init__.py          # __version__
    ├── cli.py               # Entry point: install skills/spotters, launch claude
    ├── skills/              # SKILL.md files copied to .claude/skills/ at launch
    ├── agents/              # Agent definitions copied to .claude/agents/ at launch
    ├── issue_spotters/      # Default spotter .md files copied to .review/issue_spotters/
    └── scripts/             # Python scripts invoked by skills (edsl jobs)
```

## Append-only architecture

The `.review/` directory is the state of the review. Each phase writes new files — nothing is ever moved, modified, or deleted.

```
.review/
  config.json                           # Phase 0
  symbol_table.json                     # Phase 0
  overview.json                         # Phase 0
  parsed/                               # Phase 0: one-sentence-per-line sections
  issue_spotters/                       # Phase 0: review criteria (customizable)

  chunks/                               # Phase 1: broad sweep output
    <chunk-id>/
      chunk.md
      <spotter_name>/
        issue.json  OR  no_issue.json   # Phase 1: spotter result
        investigation.json              # Phase 2: evidence + verdict
        votes.json                      # Phase 4: severity votes
        response.json                   # Phase 5: author response

  holistic/                             # Phase 1b: holistic review issues
    <issue-slug>/
      issue.json
      investigation.json
      votes.json
      response.json

  holistic_report.md                    # Phase 1b: full referee report
  dedup.json                            # Phase 3: cluster mapping (overlay)
  severity.json                         # Phase 4: summary table
  report.md                             # Phase 6: final REVIEW.md
  REVIEW.html                           # Phase 6: styled HTML report
```

### State reconstruction via file presence

- `issue.json` exists → spotter found something
- `no_issue.json` exists → spotter checked, found nothing
- `investigation.json` with `"verdict": "confirmed"` → confirmed issue
- `investigation.json` with `"verdict": "rejected"` → rejected (no further files)
- `votes.json` exists → severity rated
- `response.json` exists → author response drafted

### Issue spotters

Issue spotters are markdown files describing what to look for. The broad sweep runs the cross-product: **chunks x issue_spotters**. Default spotters include:
- `mathematical_errors.md`, `undefined_symbols.md`, `logical_gaps.md`
- `overclaiming.md`, `methodology_errors.md`, `identification_strategy.md`
- `internal_contradictions.md`, `threats_to_validity.md`

Users can add, remove, or edit spotters in `.review/issue_spotters/` before running `/broad-sweep`.

## Pipeline phases

| Phase | Skill | Writes |
|-------|-------|--------|
| 0. Setup | `/setup-review` | `config.json`, `parsed/`, `symbol_table.json`, `overview.json`, `issue_spotters/` |
| 1a. Broad sweep | `/broad-sweep` | `chunks/<id>/chunk.md`, `chunks/<id>/<spotter>/issue.json` or `no_issue.json` |
| 1b. Holistic review | `/holistic-review` | `holistic_report.md`, `holistic/<slug>/issue.json` |
| 2. Investigation | `/investigate` | `investigation.json` next to each `issue.json` |
| 3. Deduplication | `/deduplicate` | `dedup.json` |
| 4. Severity voting | `/vote-severity` | `votes.json` per issue + `severity.json` |
| 5. Draft responses | `/draft-responses` | `response.json` per issue |
| 6. Publish | `/publish-review` | `report.md` (REVIEW.md), `REVIEW.html` |

## Adding/modifying skills

- Edit files in `roboree/skills/<skill-name>/SKILL.md`
- Skills reference scripts via the path injected in the system prompt
- After editing, `pip install -e .` and re-run `roboree` to pick up changes

## Adding/modifying issue spotters

- Edit files in `roboree/issue_spotters/<name>.md`
- Each spotter is a markdown file describing what to look for
- Spotters are copied to `.review/issue_spotters/` at launch (won't overwrite existing)
- Users can customize per-project by editing `.review/issue_spotters/` directly

## Scripts

Scripts in `roboree/scripts/` are invoked by skills and use edsl for parallel LLM calls:
- `parse_document.py` — Convert manuscript to one-sentence-per-line markdown + extract symbol table
- `broad_sweep.py` — Run chunks x spotters cross-product, write `issue.json`/`no_issue.json`
- `vote_severity.py` — Multi-model severity voting, write `votes.json` per issue + `severity.json`
- `build_report.py` — Walk the tree and generate REVIEW.md
- `build_html_report.py` — Walk the tree and generate a styled, self-contained REVIEW.html
