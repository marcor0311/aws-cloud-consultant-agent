"""Agent 5 in one focused Codex task: Terraform from the pinned baseline modules.

The backend prepares everything deterministic (the approved architecture, the
pinned modules, the topology) and checks the result with terraform fmt, init and
validate; Codex only writes the IaC that composes those modules. Publishing the PR,
closing the issue and opening the next one happen when the architect approves.
"""

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

from app.core.config import BACKEND_DIR
from app.integrations.github_handoff import deliver_stage

BASELINES = BACKEND_DIR.parents[2] / "aws-cloud-consultant-baseline-modules"
BASELINE_REPO = (
    "https://github.com/marcor0311/aws-cloud-consultant-baseline-modules.git"
)

PROMPT = """Eres el Cloud Infrastructure Engineer (agente 5). En el directorio actual
crea solo la carpeta infra/ con el Terraform (IaC) de la arquitectura aprobada que
describe {context}. No programes la aplicación; solo infraestructura.

Reglas:
- Usa únicamente los módulos de {context} con
  source = "git::{repo}//aws/<module_id>?ref=<commit>" y su perfil. Lee sus
  entradas requeridas en {baselines}/aws/<module_id>/ (README.md, variables.tf).
- Conecta salidas y entradas según la topología y las dependencias de {context}.
  Región us-east-1, provider hashicorp/aws ~> 6.0, variables con valores de ejemplo
  en terraform.tfvars, y outputs útiles.
- Nunca conectes una cola del módulo sqs con el perfil lambda sqs-standard.
- Archivos: infra/versions.tf, infra/providers.tf, infra/main.tf, infra/variables.tf,
  infra/outputs.tf, infra/terraform.tfvars, infra/README.md.
- Ejecuta en infra/: terraform fmt, terraform init -backend=false y terraform
  validate. Corrige hasta que validate pase (máximo 3 intentos).
No hagas commit, push ni PR. Resume en 2 líneas el resultado de validate.
"""

CODEX_CONFIG = (
    "# Gobernanza de gasto del agente 5 (igual que el agente 3).\n"
    'web_search = "disabled"\n\n[features]\nmulti_agent = false\njs_repl = false\n'
)


def _run(*command, cwd, timeout=600):
    try:
        result = subprocess.run(
            command, cwd=cwd, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return False, "tiempo agotado"
    output = (result.stdout + result.stderr).strip().splitlines()[-12:]
    return result.returncode == 0, "\n".join(output)


class FastEngineering:
    def __init__(self, store, workspace):
        self.store = store
        self.workspace = Path(workspace)
        self.executable = os.getenv("ENGINEERING_CODEX_BIN") or "codex"
        self.model = os.getenv("ENGINEERING_CODEX_MODEL") or "gpt-6.2-sol"
        self.effort = os.getenv("ENGINEERING_FAST_EFFORT") or "medium"

    @staticmethod
    def key(case_id, revision):
        return f"engineering-fast:{case_id}:{revision}"

    def status(self, case_id, revision):
        return self.store.get(self.key(case_id, revision))

    def start(self, case_id, revision, repository, package):
        run = {
            "case_id": case_id,
            "revision": revision,
            "repository": repository,
            "status": "running",
            "model": self.model,
            "effort": self.effort,
            "started_at": self.store.clock(),
        }
        self.store.phase(case_id, "stage-5", os.getenv("WORKFLOW_MANAGER_ID", ""))
        run["session_id"] = self.store.start_work(
            case_id, "stage-5", "engineering-agent", "agent"
        )
        self.store.put(self.key(case_id, revision), "engineering_fast", run)
        threading.Thread(target=self._work, args=(run, package), daemon=True).start()
        return run

    def _codex_home(self):
        home = self.workspace.parent / "codex-home-engineering"
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.toml").write_text(CODEX_CONFIG)
        auth = home / "auth.json"
        personal = (
            Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "auth.json"
        )
        if personal.is_file() and not auth.exists():
            auth.symlink_to(personal)
        return home

    def _work(self, run, package):
        case_id, revision = run["case_id"], run["revision"]
        folder = self.workspace / f"{case_id}-fast"
        log = folder.with_suffix(".log")
        try:
            shutil.rmtree(folder, ignore_errors=True)
            folder.parent.mkdir(parents=True, exist_ok=True)
            ok, detail = _run(
                "gh",
                "repo",
                "clone",
                run["repository"],
                str(folder),
                "--",
                "--depth",
                "1",
                cwd=folder.parent,
                timeout=120,
            )
            if not ok:
                raise ValueError(f"No se pudo clonar el repositorio: {detail}")
            context = folder.with_suffix(".context.json")
            context.write_text(
                json.dumps(
                    {
                        "region": package["region"],
                        "baselines": package["baselines"],
                        "resources": package["resources"],
                        "topology": package.get("topology"),
                    },
                    ensure_ascii=False,
                    indent=1,
                )
            )
            prompt = PROMPT.format(
                context=context, repo=BASELINE_REPO, baselines=BASELINES
            )
            with log.open("w") as output:
                subprocess.run(
                    [
                        self.executable,
                        "exec",
                        "-m",
                        run["model"],
                        "-c",
                        f'model_reasoning_effort="{run["effort"]}"',
                        "-c",
                        'web_search="disabled"',
                        "--disable",
                        "multi_agent",
                        "--disable",
                        "multi_agent_v2",
                        "-s",
                        os.getenv("ENGINEERING_CODEX_SANDBOX") or "workspace-write",
                        "-C",
                        str(folder),
                        "--add-dir",
                        str(BASELINES),
                        "--add-dir",
                        str(context.parent),
                        prompt,
                    ],
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    env={**os.environ, "CODEX_HOME": str(self._codex_home())},
                    timeout=900,
                    check=False,
                )
            infra = folder / "infra"
            files = (
                {
                    f"infra/{path.relative_to(infra).as_posix()}": path.read_text(
                        encoding="utf-8"
                    )
                    for path in sorted(infra.rglob("*"))
                    if path.is_file()
                    and ".terraform" not in path.parts
                    and path.suffix in {".tf", ".tfvars", ".md", ".hcl"}
                }
                if infra.is_dir()
                else {}
            )
            if not files:
                raise ValueError("Codex no generó la carpeta infra/.")
            checks = {}
            for name, command in (
                ("fmt", ("terraform", "fmt", "-check", "-recursive")),
                ("init", ("terraform", "init", "-backend=false", "-input=false")),
                ("validate", ("terraform", "validate", "-no-color")),
            ):
                ok, detail = _run(*command, cwd=infra, timeout=300)
                checks[name] = {
                    "status": "passed" if ok else "failed",
                    "detail": detail,
                }
            checks["emulator"] = {
                "status": "pending",
                "detail": "Corrida en AWS Emulator no ejecutada en esta entrega.",
            }
            run.update(status="done", files=files, checks=checks)
        except Exception as error:
            run.update(status="failed", error=str(error))
        if run.get("session_id"):
            try:
                self.store.stop_work(run["session_id"], "engineering-agent")
            except ValueError:
                pass
        self.store.put(self.key(case_id, revision), "engineering_fast", run)

    def decide(
        self, case_id, revision, approve, architect, engineering_issue, assignee
    ):
        run = self.status(case_id, revision) or {}
        if run.get("status") != "done":
            raise ValueError("La implementación todavía no está lista para decidir.")
        if run.get("decision"):
            return run
        if not approve:
            run["decision"] = {"decision": "changes_requested", "architect": architect}
            self.store.put(self.key(case_id, revision), "engineering_fast", run)
            return run
        record = deliver_stage(
            repository=run["repository"],
            branch=f"engineering/v{revision:03d}",
            folder=".",
            documents=run["files"],
            commit_message=f"feat(infra): Terraform de la arquitectura v{revision:03d}",
            pr_title=f"Ingeniería: Terraform de la arquitectura v{revision:03d}",
            pr_body=(
                "Infraestructura como código con los módulos de línea base fijados. "
                f"terraform validate: {run['checks']['validate']['status']}.\n\n"
                f"Closes #{engineering_issue}"
            ),
            close_issue=engineering_issue,
            close_comment="Terraform aprobado por el arquitecto e integrado con {pr}.",
            next_title=f"[Informe ejecutivo] Cierre del proyecto (arquitectura v{revision:03d})",
            next_body=(
                "## Entrega de Ingeniería\n\n- PR de Terraform: {pr}\n"
                "- Commit en main: `{commit}`\n- Código: `infra/`\n\n"
                "## Tarea\n\nGenerar el informe ejecutivo en PDF y presentarlo a dirección.\n"
            ),
            assignee=assignee,
        )
        run["decision"] = {"decision": "approved", "architect": architect}
        self.store.complete_phase(case_id, "stage-5")
        run["github"] = record
        self.store.put(self.key(case_id, revision), "engineering_fast", run)
        return run
