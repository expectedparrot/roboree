#!/usr/bin/env python3
"""Build a styled HTML review report by walking the append-only review tree.

Usage:
    python build_html_report.py \
        --review-dir .review/ \
        --config .review/config.json \
        --output REVIEW.html
"""

import argparse
import json
from html import escape
from pathlib import Path

from build_report import collect_issues, collect_pipeline_stats


SEVERITY_COLORS = {
    "major": {"bg": "#fde8e8", "border": "#f56565", "badge": "#c53030", "text": "#742a2a"},
    "moderate": {"bg": "#fefcbf", "border": "#ecc94b", "badge": "#b7791f", "text": "#744210"},
    "minor": {"bg": "#e6fffa", "border": "#38b2ac", "badge": "#2c7a7b", "text": "#234e52"},
    "unrated": {"bg": "#edf2f7", "border": "#a0aec0", "badge": "#718096", "text": "#2d3748"},
}

HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Paper Review</title>
<style>
  :root {{
    --bg: #f7fafc;
    --card-bg: #fff;
    --text: #1a202c;
    --text-muted: #718096;
    --border: #e2e8f0;
    --accent: #3182ce;
  }}
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.6;
    padding: 2rem 1rem;
  }}
  .container {{ max-width: 900px; margin: 0 auto; }}

  /* Header */
  .header {{
    text-align: center;
    margin-bottom: 2rem;
    padding-bottom: 1.5rem;
    border-bottom: 2px solid var(--border);
  }}
  .header h1 {{ font-size: 2rem; margin-bottom: 0.5rem; }}
  .header .meta {{ color: var(--text-muted); font-size: 0.9rem; }}
  .header .meta span {{ margin: 0 0.5rem; }}

  /* Summary cards */
  .summary {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: 1rem;
    margin-bottom: 2.5rem;
  }}
  .summary-card {{
    background: var(--card-bg);
    border-radius: 10px;
    padding: 1.2rem;
    text-align: center;
    box-shadow: 0 1px 3px rgba(0,0,0,0.08);
    border-left: 4px solid var(--border);
  }}
  .summary-card .count {{ font-size: 2rem; font-weight: 700; }}
  .summary-card .label {{ font-size: 0.85rem; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.05em; }}

  /* Severity sections */
  .severity-section {{ margin-bottom: 2rem; }}
  .severity-section h2 {{
    font-size: 1.3rem;
    margin-bottom: 1rem;
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }}
  .severity-badge {{
    display: inline-block;
    padding: 0.15rem 0.6rem;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
    color: #fff;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }}

  /* Issue cards */
  .issue-card {{
    background: var(--card-bg);
    border-radius: 10px;
    margin-bottom: 1rem;
    box-shadow: 0 1px 3px rgba(0,0,0,0.08);
    overflow: hidden;
  }}
  .issue-card-header {{
    padding: 1rem 1.25rem;
    cursor: pointer;
    display: flex;
    justify-content: space-between;
    align-items: center;
    border-left: 4px solid var(--border);
  }}
  .issue-card-header:hover {{ background: #f8fafc; }}
  .issue-card-header h3 {{ font-size: 1rem; margin: 0; flex: 1; }}
  .issue-card-header .tags {{ display: flex; gap: 0.4rem; align-items: center; margin-left: 1rem; flex-shrink: 0; }}
  .issue-card-header .tag {{
    font-size: 0.7rem;
    padding: 0.15rem 0.5rem;
    border-radius: 999px;
    background: #edf2f7;
    color: var(--text-muted);
    white-space: nowrap;
  }}
  .issue-card-header .chevron {{
    transition: transform 0.2s;
    color: var(--text-muted);
    font-size: 1.2rem;
    margin-left: 0.5rem;
  }}
  .issue-card.open .chevron {{ transform: rotate(90deg); }}

  .issue-card-body {{
    display: none;
    padding: 0 1.25rem 1.25rem 1.25rem;
    border-top: 1px solid var(--border);
  }}
  .issue-card.open .issue-card-body {{ display: block; }}

  .issue-field {{ margin-top: 0.8rem; }}
  .issue-field-label {{ font-size: 0.8rem; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.03em; margin-bottom: 0.2rem; }}
  .issue-field-value {{ font-size: 0.95rem; }}

  blockquote {{
    border-left: 3px solid var(--border);
    padding: 0.5rem 1rem;
    margin: 0.5rem 0;
    background: #f8fafc;
    border-radius: 0 6px 6px 0;
    color: var(--text-muted);
    font-style: italic;
  }}

  .agreement-bar {{
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
  }}
  .agreement-bar .bar {{
    width: 60px;
    height: 6px;
    background: #e2e8f0;
    border-radius: 3px;
    overflow: hidden;
  }}
  .agreement-bar .bar-fill {{
    height: 100%;
    border-radius: 3px;
  }}

  .votes-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: 0.5rem;
    margin-top: 0.4rem;
  }}
  .vote-chip {{
    font-size: 0.8rem;
    padding: 0.4rem 0.6rem;
    border-radius: 6px;
    background: #f7fafc;
    border: 1px solid var(--border);
  }}
  .vote-chip .model {{ font-weight: 600; }}

  .response-box {{
    background: #f0fff4;
    border: 1px solid #c6f6d5;
    border-radius: 6px;
    padding: 0.8rem;
    margin-top: 0.4rem;
  }}
  .response-box .action {{
    font-size: 0.75rem;
    font-weight: 600;
    text-transform: uppercase;
    color: #276749;
    margin-bottom: 0.3rem;
  }}

  .location-link {{ font-family: monospace; font-size: 0.85rem; color: var(--accent); }}

  /* Footer */
  .footer {{
    margin-top: 3rem;
    padding-top: 1.5rem;
    border-top: 2px solid var(--border);
    color: var(--text-muted);
    font-size: 0.85rem;
    text-align: center;
  }}
  .footer .models {{ margin-top: 0.3rem; }}

  /* Print */
  @media print {{
    body {{ padding: 0; background: #fff; }}
    .issue-card-body {{ display: block !important; }}
    .chevron {{ display: none; }}
  }}
</style>
</head>
<body>
<div class="container">
{content}
</div>
<script>
document.querySelectorAll('.issue-card-header').forEach(h => {{
  h.addEventListener('click', () => {{
    h.parentElement.classList.toggle('open');
  }});
}});
</script>
</body>
</html>
"""


def _e(text: str) -> str:
    """HTML-escape text."""
    return escape(str(text)) if text else ""


def _severity_style(severity: str) -> dict:
    return SEVERITY_COLORS.get(severity, SEVERITY_COLORS["unrated"])


def _render_agreement(agreement: float | None) -> str:
    if agreement is None:
        return ""
    pct = int(agreement * 100)
    color = "#48bb78" if agreement >= 0.8 else "#ecc94b" if agreement >= 0.5 else "#f56565"
    return (
        f'<span class="agreement-bar">'
        f'<span class="bar"><span class="bar-fill" style="width:{pct}%;background:{color}"></span></span>'
        f'<span style="font-size:0.8rem;color:#718096">{pct}%</span>'
        f'</span>'
    )


def _render_issue(issue: dict) -> str:
    sev = issue["severity"]
    style = _severity_style(sev)
    parts = []

    # Header
    tags = f'<span class="tag">{_e(issue["spotter"])}</span>'
    tags += f'<span class="severity-badge" style="background:{style["badge"]}">{_e(sev)}</span>'
    agreement_html = _render_agreement(issue["agreement"])
    if agreement_html:
        tags += agreement_html

    parts.append(
        f'<div class="issue-card">'
        f'<div class="issue-card-header" style="border-left-color:{style["border"]}">'
        f'<h3>{_e(issue["title"])}</h3>'
        f'<div class="tags">{tags}</div>'
        f'<span class="chevron">&#9654;</span>'
        f'</div>'
        f'<div class="issue-card-body">'
    )

    # Location
    loc = issue.get("location", {})
    if loc.get("file"):
        loc_str = loc["file"]
        if loc.get("lines"):
            loc_str += f"#L{loc['lines'][0]}-L{loc['lines'][1]}"
        parts.append(
            f'<div class="issue-field">'
            f'<div class="issue-field-label">Location</div>'
            f'<div class="issue-field-value"><span class="location-link">{_e(loc_str)}</span></div>'
            f'</div>'
        )

    # Quoted text
    if issue.get("quoted_text"):
        parts.append(
            f'<div class="issue-field">'
            f'<div class="issue-field-label">Quoted Text</div>'
            f'<blockquote>{_e(issue["quoted_text"])}</blockquote>'
            f'</div>'
        )

    # Description
    if issue.get("description"):
        parts.append(
            f'<div class="issue-field">'
            f'<div class="issue-field-label">Description</div>'
            f'<div class="issue-field-value">{_e(issue["description"])}</div>'
            f'</div>'
        )

    # Suggested fix
    if issue.get("suggested_fix"):
        parts.append(
            f'<div class="issue-field">'
            f'<div class="issue-field-label">Suggested Fix</div>'
            f'<div class="issue-field-value">{_e(issue["suggested_fix"])}</div>'
            f'</div>'
        )

    # Individual votes
    votes = issue.get("votes")
    if votes and votes.get("votes"):
        chips = ""
        for v in votes["votes"]:
            v_sev = v.get("severity", "?")
            v_style = _severity_style(v_sev)
            chips += (
                f'<div class="vote-chip" style="border-color:{v_style["border"]}">'
                f'<span class="model">{_e(v.get("model", "?"))}</span>: '
                f'<span style="color:{v_style["badge"]}">{_e(v_sev)}</span>'
                f'</div>'
            )
        parts.append(
            f'<div class="issue-field">'
            f'<div class="issue-field-label">Model Votes</div>'
            f'<div class="votes-grid">{chips}</div>'
            f'</div>'
        )

    # Author response
    resp = issue.get("response")
    if resp:
        action = resp.get("recommended_action", "")
        draft = resp.get("response_draft", "")
        parts.append(
            f'<div class="issue-field">'
            f'<div class="issue-field-label">Draft Response</div>'
            f'<div class="response-box">'
            f'<div class="action">{_e(action)}</div>'
            f'<div>{_e(draft)}</div>'
            f'</div>'
            f'</div>'
        )

    parts.append('</div></div>')
    return "\n".join(parts)


def build_html(issues: list[dict], config: dict, stats: dict | None = None) -> str:
    """Generate self-contained HTML report."""
    paper_repo = config.get("paper_repo", "unknown")
    paper_commit = config.get("paper_commit", "unknown")[:12]
    reviewed_at = config.get("reviewed_at", "unknown")
    models = config.get("models", [])

    by_severity = {"major": [], "moderate": [], "minor": [], "unrated": []}
    for issue in issues:
        sev = issue["severity"]
        by_severity.setdefault(sev, by_severity["unrated"]).append(issue)

    total = sum(len(v) for v in by_severity.values())

    parts = []

    # Header
    parts.append(
        f'<div class="header">'
        f'<h1>Paper Review</h1>'
        f'<div class="meta">'
        f'<span>Commit <code>{_e(paper_commit)}</code></span>'
        f'<span>&middot;</span>'
        f'<span>{_e(reviewed_at)}</span>'
        f'</div>'
        f'</div>'
    )

    # Summary cards
    parts.append('<div class="summary">')
    for sev_name, label in [("major", "Major"), ("moderate", "Moderate"), ("minor", "Minor")]:
        style = _severity_style(sev_name)
        count = len(by_severity[sev_name])
        parts.append(
            f'<div class="summary-card" style="border-left-color:{style["border"]}">'
            f'<div class="count" style="color:{style["badge"]}">{count}</div>'
            f'<div class="label">{label}</div>'
            f'</div>'
        )
    parts.append(
        f'<div class="summary-card" style="border-left-color:var(--accent)">'
        f'<div class="count" style="color:var(--accent)">{total}</div>'
        f'<div class="label">Total</div>'
        f'</div>'
    )
    parts.append('</div>')

    # Pipeline summary
    if stats:
        parts.append(
            '<div class="severity-section">'
            '<h2>Review Pipeline Summary</h2>'
            '<table style="width:100%;border-collapse:collapse;font-size:0.9rem;margin-bottom:1rem">'
            '<thead><tr style="border-bottom:2px solid var(--border);text-align:left">'
            '<th style="padding:0.5rem">Stage</th>'
            '<th style="padding:0.5rem">Metric</th>'
            '<th style="padding:0.5rem;text-align:right">Value</th>'
            '</tr></thead><tbody>'
        )
        pipeline_rows = [
            ("Setup", "Sections parsed", stats["sections_parsed"]),
            ("Setup", "Issue spotters", len(stats["issue_spotters"])),
            ("Broad sweep", "Chunks analyzed", stats["chunks_analyzed"]),
            ("Broad sweep", "Total checks (chunks &times; spotters)", stats["total_checks"]),
            ("Broad sweep", "Issues flagged", stats["issues_flagged"]),
            ("Broad sweep", "No issue found", stats["no_issues"]),
            ("Holistic review", "Holistic issues", stats["holistic_issues"]),
            ("Investigation", "Confirmed", stats["confirmed"]),
            ("Investigation", "Rejected", stats["rejected"]),
            ("Investigation", "Uncertain", stats["uncertain"]),
            ("Deduplication", "Clusters", stats["dedup_clusters"]),
            ("Deduplication", "Duplicates removed", stats["duplicates_removed"]),
            ("Severity voting", "Voted not-an-issue", stats["voted_not_an_issue"]),
        ]
        for stage, metric, value in pipeline_rows:
            parts.append(
                f'<tr style="border-bottom:1px solid var(--border)">'
                f'<td style="padding:0.4rem 0.5rem">{_e(stage)}</td>'
                f'<td style="padding:0.4rem 0.5rem">{metric}</td>'
                f'<td style="padding:0.4rem 0.5rem;text-align:right"><strong>{value}</strong></td>'
                f'</tr>'
            )
        parts.append('</tbody></table>')

        # Issue spotters list
        if stats["issue_spotters"]:
            spotter_tags = " ".join(
                f'<span class="tag" style="margin:0.15rem">{_e(s.replace("_", " ").title())}</span>'
                for s in stats["issue_spotters"]
            )
            parts.append(
                f'<div style="margin-top:0.5rem">'
                f'<span style="font-size:0.8rem;font-weight:600;color:var(--text-muted)">SPOTTERS USED:</span> '
                f'{spotter_tags}'
                f'</div>'
            )

        parts.append('</div>')

    # Issues by severity
    for sev_name, label in [("major", "Major Issues"), ("moderate", "Moderate Issues"), ("minor", "Minor Issues")]:
        issue_list = by_severity[sev_name]
        if not issue_list:
            continue
        style = _severity_style(sev_name)
        parts.append(f'<div class="severity-section">')
        parts.append(
            f'<h2>'
            f'<span class="severity-badge" style="background:{style["badge"]}">{sev_name}</span> '
            f'{label} ({len(issue_list)})'
            f'</h2>'
        )
        for issue in issue_list:
            parts.append(_render_issue(issue))
        parts.append('</div>')

    # Footer
    parts.append(
        f'<div class="footer">'
        f'<div>{total} confirmed issues &middot; {_e(paper_commit)}</div>'
        f'<div class="models">Models: {_e(", ".join(models))}</div>'
        f'<div style="margin-top:0.3rem">Generated by <strong>roboree</strong></div>'
        f'</div>'
    )

    content = "\n".join(parts)
    return HTML_TEMPLATE.format(content=content)


def main():
    parser = argparse.ArgumentParser(description="Build styled HTML review report")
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

    html = build_html(issues, config, stats)
    output_path.write_text(html, encoding="utf-8")
    print(f"Wrote {output_path} ({len(issues)} issues)")


if __name__ == "__main__":
    main()
