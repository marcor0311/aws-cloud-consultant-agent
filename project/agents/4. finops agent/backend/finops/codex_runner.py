"""Agent 4 works as a Codex session once Architecture approves a revision.

Codex completes the stage 3 -> 4 handoff through the architecture MCP, receives it
in the FinOps MCP, operates AWS Pricing Calculator for each billable resource and
persists evidence, analysis and forecast.xlsx. It never approves: the FinOps
Analyst decides afterwards from the dashboard.
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from app.core.config import BACKEND_DIR

PROMPT = """Eres el Cloud FinOps Agent (agente 4) de la consultora.
El expediente es {case_id}. Arquitectura aprobó la revisión {revision}
(SHA-256 {artifact_sha256}) del repositorio {repository}, clonado en el directorio
actual.

Usa el servidor MCP aws_architecture solo para la entrega hacia FinOps y el servidor
MCP aws_finops para tu trabajo. Los MCP no se llaman entre sí: transporta los
payloads sin reinterpretarlos.
1. Llama obtener_handoff_finops(expediente_id={case_id}, revision={revision}). Si
   indica que falta el PR o el issue FinOps, complétalos con preparar_publicacion_github,
   `gh`, registrar_pull_request_github, preparar_issue_finops y
   registrar_issue_finops_github. Si espera una aprobación humana en GitHub, informa
   el bloqueo y termina.
2. Pasa el handoff tal cual a recibir_handoff_arquitectura y registra la aceptación
   con registrar_aceptacion_handoff_finops.
3. Llama preparar_plan_calculadora y después generar_estimacion_aws.
4. Para cada recurso listo, opera AWS Pricing Calculator (https://calculator.aws)
   con Playwright usando `{python}`. Configura una estimación por recurso, guarda el
   enlace y descarga el JSON y un CSV o PDF. Importa la evidencia con
   generar_estimacion_aws y exportacion_aws. No inventes precios ni consumos: si una
   dimensión no es representable, deja el recurso pendiente.
5. Llama ejecutar_analisis_finops y generar_excel_costos.

No emitas decisiones FinOps, no apruebes, no abras el PR de FinOps y no modifiques la
arquitectura. Ejecuta las comprobaciones largas en primer plano y limita la salida a
las últimas 40 líneas. Si una operación falla dos veces por la misma causa, deja el
recurso pendiente y sigue con los demás.
Resume en 3–5 líneas la cobertura, el subtotal mensual y el resultado presupuestario.
"""


def _launcher(module):
    # Codex starts each MCP server from the backend so app.* imports resolve.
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


class CodexFinOps:
    def __init__(
        self, store, workspace: Path, database_url: str, finops, data_dir=None
    ):
        self.store = store
        self.workspace = Path(workspace)
        self.database_url = database_url
        self.finops = finops
        self.data_dir = str(data_dir or "")
        self.executable = os.getenv("FINOPS_CODEX_BIN") or "codex"
        self.model = os.getenv("FINOPS_CODEX_MODEL") or "gpt-6.2-sol"
        self.effort = os.getenv("FINOPS_CODEX_EFFORT") or "low"

    @staticmethod
    def _key(case_id):
        return f"finops-run:{case_id}"

    def _analyzed(self, case_id, revision):
        try:
            self.finops.result(case_id, revision)
            return True
        except ValueError:
            return False

    def status(self, case_id):
        run = self.store.get(self._key(case_id))
        if (
            run
            and run["status"] == "done"
            and not self._analyzed(case_id, run["revision"])
        ):
            return {
                **run,
                "status": "failed",
                "error": "Codex terminó sin registrar un análisis FinOps.",
            }
        return run

    def failure_message(self, run):
        error = run.get("error") or "Codex no completó la estimación."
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

    def start(self, case_id, repository, revision, artifact_sha256):
        """Start a run, or retry a failed one, without duplicating active work."""
        key = self._key(case_id)
        with self.store.lock(key):
            current = self.status(case_id)
            if (
                current
                and current["status"] in {"running", "done"}
                and current["revision"] == revision
            ):
                return current
            run = {
                "case_id": case_id,
                "repository": repository,
                "revision": revision,
                "artifact_sha256": artifact_sha256,
                "model": self.model,
                "effort": self.effort,
                "status": "running",
                "started_at": self.store.clock(),
            }
            self.store.put(key, "finops_run", run)
        threading.Thread(target=self._run, args=(run,), daemon=True).start()
        return run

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
                "ARCHITECTURE_DATABASE_URL": self.database_url,
                "FINOPS_DATABASE_URL": self.database_url,
            }
            if self.data_dir:
                env["FINOPS_DATA_DIR"] = self.data_dir
            servers = []
            for name, module in (
                ("aws_architecture", "app.architecture.mcp_server"),
                ("aws_finops", "app.finops.mcp_server"),
            ):
                command, *args = _launcher(module)
                servers += [
                    "-c",
                    f"mcp_servers.{name}.command={_toml(command)}",
                    "-c",
                    f"mcp_servers.{name}.args={_toml(args)}",
                    "-c",
                    f"mcp_servers.{name}.env={_inline_table(env)}",
                ]
            prompt = PROMPT.format(
                case_id=case_id,
                revision=run["revision"],
                artifact_sha256=run["artifact_sha256"],
                repository=run["repository"],
                python=sys.executable,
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
                        *servers,
                        "-s",
                        # Playwright (AWS Pricing Calculator) and gh need the browser
                        # and network the workspace sandbox blocks.
                        os.getenv("FINOPS_CODEX_SANDBOX") or "danger-full-access",
                        "-C",
                        str(folder),
                        "-o",
                        str(folder.with_suffix(".last.txt")),
                        prompt,
                    ],
                    check=False,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                )
            status = "done" if result.returncode == 0 else "failed"
            error = (
                None
                if status == "done"
                else f"Codex terminó con código {result.returncode}."
            )
            if status == "done" and not self._analyzed(case_id, run["revision"]):
                status = "failed"
                error = (
                    _last_message(folder)
                    or "Codex terminó sin registrar un análisis FinOps."
                )
        except (OSError, subprocess.CalledProcessError, ValueError) as failure:
            status, error = "failed", str(failure)
        self.store.put(
            self._key(case_id),
            "finops_run",
            {
                **run,
                "status": status,
                "error": error,
                "log": str(log),
                "finished_at": self.store.clock(),
            },
        )


def _last_message(folder):
    # When Codex stops on a blocker (e.g. a pending GitHub approval) its summary says why.
    try:
        text = folder.with_suffix(".last.txt").read_text().strip()
    except OSError:
        return ""
    return text[:600]
