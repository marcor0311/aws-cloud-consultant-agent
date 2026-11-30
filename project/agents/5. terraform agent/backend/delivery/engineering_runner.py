"""Agent 5 works as a Codex session once FinOps approves the cost estimate.

Codex completes the stage 4 -> 5 handoff through the FinOps MCP, receives it in the
engineering MCP, implements Terraform with the pinned baselines, runs the local AWS
emulator and CI, imports the evidence and publishes the PR. It never approves or
integrates: the architect decides afterwards from the dashboard.
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from app.core.config import BACKEND_DIR

BASELINES = BACKEND_DIR.parents[2] / "aws-cloud-consultant-baseline-modules"

PROMPT = """Eres el Cloud Infrastructure Engineer Agent (agente 5) de la consultora.
El expediente es {case_id}. FinOps aprobó la revisión {revision} de la arquitectura
del repositorio {repository}, clonado en el directorio actual.{feedback}

Usa el MCP aws_finops solo para la entrega hacia Ingeniería y el MCP engineering para
tu trabajo. Los MCP no se llaman entre sí: transporta los payloads sin reinterpretarlos.
1. Llama obtener_handoff_ingenieria(expediente_id={case_id}, revision={revision}).
   Si falta el PR de FinOps o el issue de Ingeniería, complétalos con
   preparar_publicacion_finops_github, `gh`, registrar_pr_finops_github,
   preparar_issue_ingenieria y registrar_issue_ingenieria. Si espera una aprobación
   humana en GitHub, informa el bloqueo y termina.
2. Llama recibir_entrega_finops con la recepción y registra la aceptación con
   registrar_aceptacion_handoff_ingenieria.
3. Implementa Terraform en una rama engineering/... reutilizando solo los módulos y
   perfiles baseline fijados en {baselines}. No agregues recursos fuera de la
   arquitectura aprobada.
   Nunca conectes una cola del módulo baseline sqs con el perfil lambda
   sqs-standard: esa composición está excluida del catálogo (AWS Emulator la
   rechaza con la política TLS activa).
4. Ejecuta el ciclo local con el emulador AWS (terraform fmt, validate, plan, apply,
   pruebas, trivy, políticas y destroy) usando `{python}`. Registra la corrida con
   registrar_evidencias_ingenieria, incluidas las comprobaciones no ejecutadas.
5. Publica con publicar_pr_ingenieria y espera la corrida de CI del PR. Registra su
   evidencia también.

No apruebes ni integres el PR. Si una comprobación falla dos veces por la misma
causa, regístrala como fallida y sigue con lo independiente. Ejecuta lo largo en
primer plano y limita la salida a las últimas 40 líneas.
Resume en 3–5 líneas las corridas, el commit probado y el PR.
"""


def _launcher(module):
    code = (
        "import os, runpy, sys; "
        f"os.chdir({str(BACKEND_DIR)!r}); sys.path.insert(0, {str(BACKEND_DIR)!r}); "
        f"runpy.run_module({module!r}, run_name='__main__')"
    )
    return [sys.executable, "-c", code]


def _toml(value):
    return json.dumps(value, ensure_ascii=False)


def _inline_table(values):
    return (
        "{"
        + ", ".join(f"{key} = {_toml(value)}" for key, value in values.items())
        + "}"
    )


class CodexEngineer:
    def __init__(self, store, workspace: Path, database_url: str, engineering):
        self.store = store
        self.workspace = Path(workspace)
        self.database_url = database_url
        self.engineering = engineering
        self.executable = os.getenv("ENGINEERING_CODEX_BIN") or "codex"
        self.model = os.getenv("ENGINEERING_CODEX_MODEL") or "gpt-6.2-sol"
        self.effort = os.getenv("ENGINEERING_CODEX_EFFORT") or "high"

    @staticmethod
    def _key(case_id):
        return f"engineering-run:{case_id}"

    def _published(self, case_id):
        intake = self.engineering.case_intake(case_id)
        return bool(
            intake and self.store.get(f"engineering-publication:{intake['intake_id']}")
        )

    def status(self, case_id):
        run = self.store.get(self._key(case_id))
        if run and run["status"] == "done" and not self._published(case_id):
            return {
                **run,
                "status": "failed",
                "error": "Codex terminó sin publicar el PR de ingeniería.",
            }
        return run

    def failure_message(self, run):
        error = run.get("error") or "Codex no completó la implementación."
        if not error.startswith("Codex terminó con código"):
            return error
        log = (self.workspace / run["case_id"]).with_suffix(".log")
        try:
            with log.open("rb") as output:
                output.seek(max(0, log.stat().st_size - 16384))
                if b"model_not_in_accessible_catalog" in output.read():
                    return f"El CLI de Codex rechazó el modelo {run['model']} en ese intento."
        except OSError:
            pass
        return error

    def start(self, case_id, repository, revision, feedback=""):
        """Start a run, or retry a failed or rejected one, without duplicating work."""
        key = self._key(case_id)
        with self.store.lock(key):
            current = self.status(case_id)
            if (
                current
                and current["status"] in {"running", "done"}
                and current["revision"] == revision
                and not feedback
            ):
                return current
            run = {
                "case_id": case_id,
                "repository": repository,
                "revision": revision,
                "feedback": feedback,
                "model": self.model,
                "effort": self.effort,
                "status": "running",
                "started_at": self.store.clock(),
            }
            self.store.put(key, "engineering_run", run)
        threading.Thread(target=self._run, args=(run,), daemon=True).start()
        return run

    def reject(self, case_id, feedback):
        run = self.store.get(self._key(case_id))
        if run:
            self.store.put(
                self._key(case_id),
                "engineering_run",
                {**run, "status": "changes_requested", "error": feedback},
            )

    def _codex_home(self):
        """Same spend governance as Agent 3: only the login and a minimal config,
        no personal plugins, MCP servers or skills, no web search or sub-agents."""
        home = self.workspace.parent / "codex-home-engineering"
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.toml").write_text(
            "# Gobernanza de gasto del agente 5 (igual que el agente 3).\n"
            'web_search = "disabled"\n\n[features]\nmulti_agent = false\n'
            "js_repl = false\n"
        )
        auth = home / "auth.json"
        personal = (
            Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "auth.json"
        )
        if personal.is_file() and not auth.exists():
            auth.symlink_to(personal)
        return home

    def _run(self, run):
        case_id = run["case_id"]
        folder = self.workspace / case_id
        log = folder.with_suffix(".log")
        try:
            folder.parent.mkdir(parents=True, exist_ok=True)
            if not (folder / ".git").is_dir():
                subprocess.run(
                    ["gh", "repo", "clone", run["repository"], str(folder)],
                    check=True,
                    capture_output=True,
                )
            env = {
                "WORKFLOW_DATABASE_URL": self.database_url,
                "FINOPS_DATABASE_URL": self.database_url,
            }
            for name in (
                "ENGINEERING_OPERATOR",
                "ENGINEERING_ARTIFACTS_DIR",
                "FINOPS_DATA_DIR",
                "GITHUB_TOKEN",
            ):
                if os.getenv(name):
                    env[name] = os.environ[name]
            servers = []
            for name, module in (
                ("aws_finops", "app.finops.mcp_server"),
                ("engineering", "app.delivery.engineering_mcp"),
            ):
                command, *args = _launcher(module)
                servers += [
                    "-c",
                    f"mcp_servers.{name}.command={_toml(command)}",
                    "-c",
                    f"mcp_servers.{name}.args={_toml(args)}",
                    "-c",
                    f"mcp_servers.{name}.env={_inline_table(env)}",
                    # Only this project's own MCP servers run unattended in exec.
                    "-c",
                    f'mcp_servers.{name}.default_tools_approval_mode="approve"',
                ]
            feedback = (
                f"\nEl arquitecto pidió cambios a la entrega anterior: {run['feedback']}"
                if run.get("feedback")
                else ""
            )
            prompt = PROMPT.format(
                case_id=case_id,
                revision=run["revision"],
                repository=run["repository"],
                baselines=BASELINES,
                python=sys.executable,
                feedback=feedback,
            )
            with log.open("w") as output:
                result = subprocess.run(
                    [
                        self.executable,
                        "exec",
                        "-m",
                        run["model"],
                        "-c",
                        f"model_reasoning_effort={_toml(run['effort'])}",
                        "--disable",
                        "multi_agent",
                        "--disable",
                        "multi_agent_v2",
                        "-c",
                        'web_search="disabled"',
                        *servers,
                        "-s",
                        # Set ENGINEERING_CODEX_SANDBOX=danger-full-access to allow the
                        # Docker AWS emulator, git writes and gh network access.
                        os.getenv("ENGINEERING_CODEX_SANDBOX") or "workspace-write",
                        "-C",
                        str(folder),
                        "--add-dir",
                        str(BASELINES),
                        "-o",
                        str(folder.with_suffix(".last.txt")),
                        prompt,
                    ],
                    check=False,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    env={**os.environ, "CODEX_HOME": str(self._codex_home())},
                )
            status = "done" if result.returncode == 0 else "failed"
            error = (
                None
                if status == "done"
                else f"Codex terminó con código {result.returncode}."
            )
            if status == "done" and not self._published(case_id):
                status = "failed"
                error = (
                    _last_message(folder)
                    or "Codex terminó sin publicar el PR de ingeniería."
                )
        except (OSError, subprocess.CalledProcessError, ValueError) as failure:
            status, error = "failed", str(failure)
        self.store.put(
            self._key(case_id),
            "engineering_run",
            {
                **run,
                "status": status,
                "error": error,
                "log": str(log),
                "finished_at": self.store.clock(),
            },
        )


def _last_message(folder):
    try:
        text = folder.with_suffix(".last.txt").read_text().strip()
    except OSError:
        return ""
    return text[:600]
