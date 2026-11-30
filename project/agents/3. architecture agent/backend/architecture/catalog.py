"""Read-only catalog over the real Terraform baseline repository."""

import re
import subprocess
from collections import defaultdict
from pathlib import Path

import yaml

from app.architecture.models import BaselineSelection
from app.architecture.topology import TERRAFORM_RESOURCE_TYPES, ArchitectureTopology

RESOURCE_DECLARATION = r'^[[:space:]]*resource[[:space:]]+"aws_[a-z0-9_]+"'


class BaselineCatalog:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    def modules(self, *, include_resource_types: bool = False) -> list[dict]:
        aws = self.root / "aws"
        if not aws.is_dir():
            raise ValueError("No se encontró el catálogo de módulos baseline.")
        terraform = self._terraform_resources("HEAD") if include_resource_types else {}
        result = []
        for manifest in sorted(aws.glob("*/module.yaml")):
            module = yaml.safe_load(manifest.read_text(encoding="utf-8"))
            audit_path = manifest.with_name("audit-record.yaml")
            audit = (
                yaml.safe_load(audit_path.read_text(encoding="utf-8"))
                if audit_path.is_file()
                else {}
            )
            entry = {
                **module,
                "path": manifest.parent.relative_to(self.root).as_posix(),
                "implementation_review": audit.get("implementation_review"),
                "production_approval": audit.get("production_approval"),
                "approved_commit": audit.get("approved_commit"),
                "aws_integration_validation": audit.get("aws_integration_validation"),
            }
            if include_resource_types:
                declared = terraform.get(module["module_id"], set())
                entry["aws_resource_types"] = [
                    aws_type
                    for aws_type, terraform_type in TERRAFORM_RESOURCE_TYPES.items()
                    if terraform_type in declared
                ]
                entry["approval_status_at_head"] = self._approval_status(
                    module["module_id"], "HEAD", entry
                )
            result.append(entry)
        return result

    def _terraform_resources(self, commit: str, *paths: str) -> dict[str, set[str]]:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(self.root),
                "grep",
                "-E",
                RESOURCE_DECLARATION,
                commit,
                "--",
                *(paths or (":(glob)aws/*/*.tf",)),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode not in {0, 1}:
            raise ValueError(
                "No se pudo leer el código Terraform del catálogo baseline."
            )
        resources = defaultdict(set)
        for line in result.stdout.splitlines():
            _, path, declaration = line.split(":", 2)
            resources[path.split("/")[1]].add(declaration.split('"')[1])
        return resources

    def _module_at_commit(self, commit: str, module_id: str) -> dict:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(self.root),
                "show",
                f"{commit}:aws/{module_id}/module.yaml",
            ],
            check=False,
            capture_output=True,
        )
        if result.returncode:
            raise ValueError(f"El commit baseline no contiene el módulo {module_id}.")
        try:
            return yaml.safe_load(result.stdout.decode("utf-8"))
        except (UnicodeDecodeError, yaml.YAMLError) as error:
            raise ValueError("El manifiesto baseline fijado no es válido.") from error

    def _approval_status(self, module_id: str, commit: str, audit: dict) -> str:
        approved = audit.get("approved_commit")
        if (
            audit.get("production_approval") != "approved"
            or not isinstance(approved, str)
            or not re.fullmatch(r"[0-9a-f]{40}", approved)
        ):
            return "draft"

        directory = f"aws/{module_id}"
        comparison = subprocess.run(
            [
                "git",
                "-C",
                str(self.root),
                "diff",
                "--quiet",
                "--no-ext-diff",
                approved,
                commit,
                "--",
                directory,
                f":(exclude){directory}/audit-record.yaml",
            ],
            check=False,
            capture_output=True,
        )
        return "approved" if comparison.returncode == 0 else "draft"

    def validate(
        self,
        selections: list[BaselineSelection],
        *,
        topology: ArchitectureTopology | None = None,
    ) -> None:
        catalog = {item["module_id"]: item for item in self.modules()}
        paths_by_commit = defaultdict(set)
        for selection in selections:
            actual = catalog.get(selection.module_id)
            if not actual:
                raise ValueError(f"Módulo baseline inexistente: {selection.module_id}.")
            pinned = self._module_at_commit(selection.commit, selection.module_id)
            if selection.candidate_version != pinned["candidate_version"]:
                raise ValueError(
                    f"Versión incorrecta para {selection.module_id}; consultar el catálogo."
                )
            profiles = {profile["name"] for profile in pinned.get("profiles", [])}
            if selection.profile not in profiles:
                raise ValueError(
                    f"Perfil inexistente para {selection.module_id}: {selection.profile}."
                )
            if (
                selection.approval_status == "approved"
                and self._approval_status(selection.module_id, selection.commit, actual)
                != "approved"
            ):
                raise ValueError(
                    f"El estado declarado de {selection.module_id} no coincide con su auditoría."
                )
            paths_by_commit[selection.commit].add(
                f":(glob)aws/{selection.module_id}/*.tf"
            )
        if topology is None:
            return
        implemented = {
            resource_type
            for commit, paths in paths_by_commit.items()
            for resources in self._terraform_resources(commit, *sorted(paths)).values()
            for resource_type in resources
        }
        unsupported = [
            f"{node.resource_id} ({node.aws_resource_type})"
            for node in topology.nodes
            if TERRAFORM_RESOURCE_TYPES[node.aws_resource_type] not in implemented
        ]
        if unsupported:
            raise ValueError(
                "Recursos sin respaldo de los módulos baseline seleccionados: "
                + ", ".join(unsupported)
                + "."
            )
