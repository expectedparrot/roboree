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


def main():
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

    issue_spotters_dir = project_dir / ".review" / "issue_spotters"

    system_prompt_extra = (
        f"roboree scripts are at: {scripts_dir}\n"
        f"Issue spotters are at: {issue_spotters_dir}\n"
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
    # Pass through any extra args (e.g., --model, --verbose, or an initial prompt)
    cmd.extend(sys.argv[1:])

    # Banner
    print("roboree — paper review with Claude Code + edsl", file=sys.stderr)
    print(f"Skills and agents installed to {project_dir / '.claude'}", file=sys.stderr)
    print(f"Scripts at: {scripts_dir}", file=sys.stderr)
    print(file=sys.stderr)

    # Launch claude, replacing this process
    os.execvp(claude_bin, cmd)


if __name__ == "__main__":
    main()
