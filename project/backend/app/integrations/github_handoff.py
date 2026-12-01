"""Deterministic GitHub handoff between stages (issues.md).

A stage hands off by integrating its documents into main through a pull request,
closing its issue and opening the next stage's issue. Every step is a git or gh
command and is skipped when GitHub already shows it done, so it can resume.
"""

import json
import subprocess
import tempfile
from pathlib import Path


def _run(*command, cwd=None):
    result = subprocess.run(
        command, cwd=cwd, check=False, capture_output=True, text=True
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()[-1:]
        raise ValueError(
            f"Falló `{' '.join(command[:3])}`: {detail[0] if detail else 'sin detalle'}"
        )
    return result.stdout.strip()


def _gh_json(*command):
    output = _run("gh", *command)
    return json.loads(output) if output else None


def _write(folder: Path, documents: dict):
    for name, content in documents.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")


def deliver_stage(
    *,
    repository,
    branch,
    folder,
    documents,
    commit_message,
    pr_title,
    pr_body,
    close_issue,
    close_comment,
    next_title,
    next_body,
    assignee="",
    record=None,
):
    """PR with `documents` under `folder` merged into main, `close_issue` closed and
    a new issue `next_title` opened. Returns the record of finished steps."""
    record = dict(record or {})
    fields = "number,url,state,mergeCommit"
    if not record.get("pull_request"):
        existing = _gh_json(
            "pr",
            "list",
            "-R",
            repository,
            "--head",
            branch,
            "--state",
            "all",
            "--json",
            fields,
        )
        pr = existing[0] if existing else None
        if not pr:
            with tempfile.TemporaryDirectory() as tmp:
                clone = Path(tmp) / "repo"
                _run(
                    "gh", "repo", "clone", repository, str(clone), "--", "--depth", "1"
                )
                _run("git", "checkout", "-b", branch, cwd=clone)
                _write(clone / folder, documents)
                _run("git", "add", folder, cwd=clone)
                _run("git", "commit", "-m", commit_message, cwd=clone)
                _run("git", "push", "-u", "origin", branch, cwd=clone)
            _run(
                "gh",
                "pr",
                "create",
                "-R",
                repository,
                "--base",
                "main",
                "--head",
                branch,
                "--title",
                pr_title,
                "--body",
                pr_body,
            )
            pr = _gh_json("pr", "view", branch, "-R", repository, "--json", fields)
        if pr["state"] != "MERGED":
            try:
                _run(
                    "gh",
                    "pr",
                    "merge",
                    str(pr["number"]),
                    "-R",
                    repository,
                    "--merge",
                    "--admin",
                )
            except ValueError:
                _run(
                    "gh", "pr", "merge", str(pr["number"]), "-R", repository, "--merge"
                )
            pr = _gh_json(
                "pr", "view", str(pr["number"]), "-R", repository, "--json", fields
            )
        record["pull_request"] = {
            "number": pr["number"],
            "url": pr["url"],
            "merge_commit": (pr.get("mergeCommit") or {}).get("oid", ""),
        }

    if close_issue:
        issue = _gh_json(
            "issue", "view", str(close_issue), "-R", repository, "--json", "state"
        )
        if issue["state"] != "CLOSED":
            _run(
                "gh",
                "issue",
                "close",
                str(close_issue),
                "-R",
                repository,
                "--comment",
                close_comment.format(pr=record["pull_request"]["url"]),
            )
        record["closed_issue"] = close_issue

    if next_title and not record.get("next_issue"):
        found = _gh_json(
            "issue",
            "list",
            "-R",
            repository,
            "--state",
            "all",
            "--search",
            f'in:title "{next_title}"',
            "--json",
            "number,url,title",
        )
        match = next(
            (item for item in found or [] if item["title"] == next_title), None
        )
        if not match:
            body = next_body.format(
                pr=record["pull_request"]["url"],
                commit=record["pull_request"]["merge_commit"],
            )
            url = _run(
                "gh",
                "issue",
                "create",
                "-R",
                repository,
                "--title",
                next_title,
                "--body",
                body,
                *(["--assignee", assignee] if assignee else []),
            )
            match = {"number": int(url.rstrip("/").rsplit("/", 1)[-1]), "url": url}
        record["next_issue"] = {
            "number": match["number"],
            "url": match["url"],
            "assignee": assignee,
        }
    record["status"] = "delivered"
    return record
