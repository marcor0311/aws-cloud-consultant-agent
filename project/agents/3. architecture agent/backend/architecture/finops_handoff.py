"""Deterministic GitHub handoff from Architecture (stage 3) to FinOps (stage 4).

After the architect approves, Agent 3 integrates the approved revision into main
through a pull request, closes the architecture issue and opens the FinOps issue
(issues.md, diagram 3). No LLM is involved: every step is a git or gh command, and
each one is skipped when GitHub already shows it done, so the handoff can resume.
"""

import json
import subprocess
import tempfile
from pathlib import Path

DOCS_DIR = "docs/03-architecture"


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


def _issue_body(package, state, pr, issue, previous_issue_url):
    baselines = "\n".join(
        f"- `{item['module_id']}` {item['candidate_version']} "
        f"({item['profile']}) @ `{item['commit'][:12]}`"
        for item in package.get("baselines", [])
    )
    resources = "\n".join(
        f"- `{item['resource_id']}`: {item['aws_service']}"
        for item in package.get("resources", [])
    )
    budget = (package.get("economic_contract") or {}).get("budget") or {}
    amount = (
        f"{budget.get('amount')} {budget.get('currency')} / {budget.get('period')}"
        if budget.get("status") == "known"
        else "pendiente"
    )
    folder = f"{DOCS_DIR}/versions/v{state['revision']:03d}"
    return (
        "## Diseño aprobado por el arquitecto\n\n"
        f"- Revisión: {state['revision']} (SHA-256 `{state['artifact_sha256']}`)\n"
        f"- PR de arquitectura: {pr['url']}\n"
        f"- Commit integrado en main: `{pr['merge_commit']}`\n"
        f"- Documentos: `{folder}/` (diagrama, recursos, ADRs, políticas, "
        "`pricing-inputs.json`)\n"
        f"- Región: `{package.get('region')}`\n"
        f"- Presupuesto de consumo AWS: {amount}\n"
        f"- Issue de arquitectura cerrado: {previous_issue_url}\n\n"
        f"## Recursos\n\n{resources}\n\n"
        f"## Versiones de baselines\n\n{baselines}\n\n"
        "## Tarea de FinOps\n\n"
        "Estimar el costo mensual en AWS Pricing Calculator con las cantidades de "
        "`pricing-inputs.json`, comparar con el presupuesto aprobado y publicar el "
        "Excel en `docs/04-finops/`.\n"
    )


def handoff_to_finops(
    *, state, documents, repository, issue_number, assignee, record=None
):
    """Run the stage 3 → 4 handoff. Returns the (possibly resumed) record."""
    record = dict(record or {})
    revision = state["revision"]
    package = state["package"]
    branch = f"architecture/v{revision:03d}"
    issue_url = f"https://github.com/{repository}/issues/{issue_number}"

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
            "number,url,state,mergeCommit",
        )
        pr = existing[0] if existing else None
        if not pr:
            with tempfile.TemporaryDirectory() as tmp:
                clone = Path(tmp) / "repo"
                _run(
                    "gh", "repo", "clone", repository, str(clone), "--", "--depth", "1"
                )
                _run("git", "checkout", "-b", branch, cwd=clone)
                _write(clone / DOCS_DIR / "versions" / f"v{revision:03d}", documents)
                _run("git", "add", DOCS_DIR, cwd=clone)
                _run(
                    "git",
                    "commit",
                    "-m",
                    f"docs(arquitectura): revisión {revision} aprobada",
                    cwd=clone,
                )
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
                f"Arquitectura AWS: revisión {revision} aprobada",
                "--body",
                f"Diseño aprobado por el arquitecto (SHA-256 "
                f"`{state['artifact_sha256']}`).\n\nCloses #{issue_number}",
            )
            pr = _gh_json(
                "pr",
                "view",
                branch,
                "-R",
                repository,
                "--json",
                "number,url,state,mergeCommit",
            )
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
                "pr",
                "view",
                str(pr["number"]),
                "-R",
                repository,
                "--json",
                "number,url,state,mergeCommit",
            )
        record["pull_request"] = {
            "number": pr["number"],
            "url": pr["url"],
            "merge_commit": (pr.get("mergeCommit") or {}).get("oid", ""),
        }

    issue = _gh_json(
        "issue", "view", str(issue_number), "-R", repository, "--json", "state"
    )
    if issue["state"] != "CLOSED":
        _run(
            "gh",
            "issue",
            "close",
            str(issue_number),
            "-R",
            repository,
            "--comment",
            f"Arquitectura aprobada e integrada en main con {record['pull_request']['url']}.",
        )
    record["architecture_issue_closed"] = issue_url

    if not record.get("finops_issue"):
        title = f"[FinOps] Costos de la arquitectura v{revision:03d}"
        found = _gh_json(
            "issue",
            "list",
            "-R",
            repository,
            "--state",
            "all",
            "--search",
            f'in:title "{title}"',
            "--json",
            "number,url,title",
        )
        match = next((item for item in found or [] if item["title"] == title), None)
        if not match:
            body = _issue_body(
                package, state, record["pull_request"], issue_number, issue_url
            )
            command = [
                "gh",
                "issue",
                "create",
                "-R",
                repository,
                "--title",
                title,
                "--body",
                body,
            ]
            url = _run(*command, *(["--assignee", assignee] if assignee else []))
            match = {"number": int(url.rstrip("/").rsplit("/", 1)[-1]), "url": url}
        record["finops_issue"] = {
            "number": match["number"],
            "url": match["url"],
            "assignee": assignee,
        }
    record["status"] = "delivered"
    return record
