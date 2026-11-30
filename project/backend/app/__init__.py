"""Backend namespace for the shared runtime and agent-owned packages."""

from pathlib import Path

# Keep app.* imports and module entry points stable across local tools and CI.
_AGENT_BACKEND_PATHS = tuple(
    sorted((Path(__file__).resolve().parents[2] / "agents").glob("[1-6].*/backend"))
)
__path__.extend(str(path) for path in _AGENT_BACKEND_PATHS)
