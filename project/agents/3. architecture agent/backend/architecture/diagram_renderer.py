"""Strict adapter for the pinned awslabs/diagram-as-code CLI."""

import os
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

from app.architecture.diagram_layout import CLOUD
from app.architecture.diagram_rendering import render_routed_diagram
from app.architecture.topology import AWSDAC_VERSION
from app.core.config import BACKEND_DIR

ROUTING_VERSION = "orthogonal-v1"


class AwsDacRenderer:
    def __init__(self, executable: str | None = None):
        system = platform.system().lower()
        machine = platform.machine().lower()
        architectures = {
            "x86_64": "amd64",
            "aarch64": "arm64",
            "armv7l": "arm",
            "i386": "386",
            "i686": "386",
        }
        architecture = architectures.get(machine, machine)
        binary = "awsdac.exe" if system == "windows" else "awsdac"
        bundled = (
            BACKEND_DIR
            / "tools"
            / "awsdac"
            / f"v{AWSDAC_VERSION}"
            / "dist"
            / f"awsdac-v{AWSDAC_VERSION}_{system}-{architecture}"
            / binary
        )
        self.executable = (
            executable
            or os.environ.get("AWSDAC_EXECUTABLE")
            or (str(bundled) if bundled.is_file() else "awsdac")
        )

    def _resolved_executable(self) -> str:
        resolved = shutil.which(self.executable)
        if not resolved:
            raise RuntimeError(
                f"awsdac v{AWSDAC_VERSION} no está instalado o no está en PATH."
            )
        return resolved

    def verify_version(self) -> str:
        try:
            result = subprocess.run(
                [self._resolved_executable(), "--version"],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except subprocess.SubprocessError as error:
            raise RuntimeError("No se pudo comprobar la versión de awsdac.") from error
        match = re.search(r"(?:v)?([0-9]+\.[0-9]+(?:\.[0-9]+)?)", result.stdout)
        if not match or match.group(1) != AWSDAC_VERSION:
            actual = match.group(1) if match else "desconocida"
            raise RuntimeError(
                f"Versión awsdac incompatible: {actual}; se requiere {AWSDAC_VERSION}."
            )
        return match.group(1)

    def render(self, source: Path, output: Path) -> Path:
        self.verify_version()
        source = source.resolve()
        output = output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(
                [
                    self._resolved_executable(),
                    str(source),
                    "-o",
                    str(output),
                    "--force",
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=90,
            )
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                "awsdac excedió el tiempo para generar el diagrama."
            ) from error
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or "sin diagnóstico").strip()
            raise RuntimeError(
                f"awsdac no pudo renderizar el diagrama: {detail}"
            ) from error
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError("awsdac no produjo un PNG válido.")
        return output

    def render_bytes(self, source_yaml: str) -> bytes:
        with tempfile.TemporaryDirectory(prefix="architecture-awsdac-") as directory:
            root = Path(directory)
            diagram = yaml.safe_load(source_yaml).get("Diagram", {})
            if CLOUD in diagram.get("Resources", {}) and diagram.get("Links"):
                try:
                    return render_routed_diagram(self, diagram, root)
                except ValueError as error:
                    raise RuntimeError(
                        f"El trazado del diagrama AWS falló: {error}"
                    ) from error
            source = root / "architecture.aws-dac.yaml"
            output = root / "architecture.png"
            source.write_text(source_yaml, encoding="utf-8", newline="\n")
            self.render(source, output)
            return output.read_bytes()
