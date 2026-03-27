#!/usr/bin/env python3
"""roboree CLI — install skills/agents and launch Claude Code for paper review."""

import importlib.resources
import os
import shutil
import sys
from pathlib import Path


def find_claude() -> str | None:
    """Find the claude binary in PATH."""
    return shutil.which("claude")


def get_package_dir(subdir: str) -> Path:
    """Resolve a package data directory (skills/, agents/, scripts/)."""
    return Path(importlib.resources.files("roboree")) / subdir


def install_skills_and_agents(project_dir: Path):
    """Copy bundled skills/, agents/, and issue_spotters/ into the project."""
    claude_dir = project_dir / ".claude"

    # Copy skills
    src_skills = get_package_dir("skills")
    dst_skills = claude_dir / "skills"
    if src_skills.is_dir():
        shutil.copytree(src_skills, dst_skills, dirs_exist_ok=True)

    # Copy agents
    src_agents = get_package_dir("agents")
    dst_agents = claude_dir / "agents"
    if src_agents.is_dir():
        shutil.copytree(src_agents, dst_agents, dirs_exist_ok=True)

    # Copy default issue spotters (users can customize before running broad sweep)
    src_spotters = get_package_dir("issue_spotters")
    dst_spotters = project_dir / ".review" / "issue_spotters"
    if src_spotters.is_dir() and not dst_spotters.exists():
        shutil.copytree(src_spotters, dst_spotters)
    elif src_spotters.is_dir():
        # Don't overwrite user-customized spotters, but add any new defaults
        shutil.copytree(src_spotters, dst_spotters, dirs_exist_ok=True)


def has_ep_api_key(project_dir: Path) -> bool:
    """Check if EXPECTED_PARROT_API_KEY is available (env var or .env file)."""
    if os.environ.get("EXPECTED_PARROT_API_KEY"):
        return True
    env_file = project_dir / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line.startswith("EXPECTED_PARROT_API_KEY") and "=" in line:
                value = line.split("=", 1)[1].strip().strip("'\"")
                if value:
                    return True
    return False


def ensure_login(project_dir: Path):
    """If no EP API key is found, run edsl auth login."""
    if has_ep_api_key(project_dir):
        return
    print("No Expected Parrot API key found. Starting login...\n", file=sys.stderr)
    edsl_bin = shutil.which("edsl")
    if edsl_bin is None:
        print(
            "Error: edsl not found. Install with: pip install edsl",
            file=sys.stderr,
        )
        sys.exit(1)
    import subprocess
    subprocess.run([edsl_bin, "auth", "login"], check=False)


def spotters_dir() -> Path:
    """Return the project's issue spotters directory."""
    return Path.cwd() / ".review" / "issue_spotters"


def cmd_add_spotter(args: list[str]):
    """Add a custom issue spotter from a name and optional description."""
    if not args:
        print(
            "Usage: roboree add-spotter <name> [description]\n"
            "\n"
            "Examples:\n"
            '  roboree add-spotter p-hacking\n'
            '  roboree add-spotter "selection bias" "Look for sample selection issues"',
            file=sys.stderr,
        )
        sys.exit(1)

    name = args[0]
    description = args[1] if len(args) > 1 else None

    # Derive slug
    slug = name.lower().replace("-", "_").replace(" ", "_")
    slug = "".join(c for c in slug if c.isalnum() or c == "_")

    # Ensure spotters dir exists (copy defaults first if needed)
    dst = spotters_dir()
    if not dst.exists():
        src = get_package_dir("issue_spotters")
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            dst.mkdir(parents=True)

    filepath = dst / f"{slug}.md"
    if filepath.exists():
        print(f"Spotter already exists: {filepath}", file=sys.stderr)
        print("Edit it directly or remove it first.", file=sys.stderr)
        sys.exit(1)

    # Build the title from the name
    title = name.replace("_", " ").replace("-", " ").title()

    if description:
        content = f"# {title}\n\n{description}\n"
    else:
        content = (
            f"# {title}\n"
            f"\n"
            f"Look for issues related to {name.lower()}.\n"
            f"\n"
            f"Pay special attention to:\n"
            f"- \n"
            f"- \n"
            f"- \n"
        )

    filepath.write_text(content)
    print(f"Created: {filepath}", file=sys.stderr)

    if not description:
        print(f"Edit the file to fill in the details.", file=sys.stderr)


def cmd_list_spotters():
    """List all issue spotters in the project."""
    dst = spotters_dir()
    if not dst.exists():
        print("No spotters directory yet. Run `roboree` first or `roboree add-spotter`.", file=sys.stderr)
        return

    spotters = sorted(dst.glob("*.md"))
    if not spotters:
        print("No spotters found.", file=sys.stderr)
        return

    print(f"Issue spotters in {dst}/:\n", file=sys.stderr)
    for s in spotters:
        # Read first non-empty non-heading line as description
        desc = ""
        for line in s.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                desc = line
                break
        print(f"  {s.stem:30s}  {desc}", file=sys.stderr)


def cmd_remove_spotter(args: list[str]):
    """Remove an issue spotter."""
    if not args:
        print("Usage: roboree remove-spotter <name>", file=sys.stderr)
        sys.exit(1)

    slug = args[0].lower().replace("-", "_").replace(" ", "_")
    filepath = spotters_dir() / f"{slug}.md"

    if not filepath.exists():
        print(f"Spotter not found: {filepath}", file=sys.stderr)
        sys.exit(1)

    filepath.unlink()
    print(f"Removed: {filepath}", file=sys.stderr)


def cmd_review(extra_args: list[str]):
    """Main entry: install skills and launch Claude Code."""
    claude_bin = find_claude()
    if not claude_bin:
        print(
            "Error: Claude Code not found.\n"
            "Install with: npm install -g @anthropic-ai/claude-code",
            file=sys.stderr,
        )
        sys.exit(1)

    project_dir = Path.cwd()

    # Ensure the user is logged in to Expected Parrot
    ensure_login(project_dir)

    # Install skills and agents into the project's .claude/
    install_skills_and_agents(project_dir)

    # Resolve scripts path for the system prompt
    scripts_dir = get_package_dir("scripts")

    issue_spotters = project_dir / ".review" / "issue_spotters"

    system_prompt_extra = (
        f"roboree scripts are at: {scripts_dir}\n"
        f"Issue spotters are at: {issue_spotters}\n"
        f"Use these paths when invoking scripts.\n"
        f"Example: python {scripts_dir}/broad_sweep.py --parsed-dir .review/parsed/ "
        f"--spotters-dir .review/issue_spotters/ --output-dir .review/chunks/ ...\n"
        f"\n"
        f"IMPORTANT: When the session starts, greet the user with a welcome message. "
        f"Tell them you are roboree, a paper review tool. Briefly explore the repo to find "
        f"the manuscript, then ask if they'd like you to review it. Mention they can "
        f"run /review-paper for the full pipeline, or individual phases like "
        f"/setup-review, /broad-sweep, etc."
    )

    # Build command
    cmd = [
        claude_bin,
        "--append-system-prompt",
        system_prompt_extra,
        "--permission-mode",
        "bypassPermissions",
    ]
    cmd.extend(extra_args)

    # Banner
    print("roboree — paper review with Claude Code + edsl", file=sys.stderr)
    print(f"Skills and agents installed to {project_dir / '.claude'}", file=sys.stderr)
    print(f"Scripts at: {scripts_dir}", file=sys.stderr)
    print(file=sys.stderr)

    # Launch claude, replacing this process
    os.execvp(claude_bin, cmd)


def main():
    args = sys.argv[1:]

    if args and args[0] == "add-spotter":
        cmd_add_spotter(args[1:])
    elif args and args[0] == "list-spotters":
        cmd_list_spotters()
    elif args and args[0] == "remove-spotter":
        cmd_remove_spotter(args[1:])
    else:
        cmd_review(args)


if __name__ == "__main__":
    main()
