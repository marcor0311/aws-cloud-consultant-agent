"""Shared delivery contracts and the engineering and closure modules."""

from app import _AGENT_BACKEND_PATHS

__path__.extend(
    str(path / "delivery")
    for path in _AGENT_BACKEND_PATHS
    if (path / "delivery").is_dir()
)
