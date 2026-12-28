"""Interactive terminals of the Owner, for all systems."""
import os
import shutil

from .adapters import AdapterError, uv_cache, valid_session
from .common import Problem
from .platform.terminal_posix import Posix
from .platform.terminal_windows import Windows, launch, powershell


def supported():
    return powershell().is_file() if os.name == "nt" else bool(shutil.which("tmux"))


def backend(store):
    if os.name == "nt":
        return Windows(store, lambda *args: launch(*args))
    return Posix(store)


async def arguments(adapter, request):
    """The command and environment that continue the agent's session, as closed as its runs."""
    if not valid_session(adapter.harness, request.session_id):
        raise Problem(409, "uncertain", "Stored session ID cannot be resumed safely.")
    if adapter.harness == "codex" and request.login.kind == "api_key":
        raise Problem(422, "unsupported_capability", "Codex accepts an API key only for managed runs, not in a terminal.")
    try:
        return await adapter.terminal(request, dict(UV_CACHE_DIR=uv_cache(request.cwd, adapter.harness), UV_OFFLINE="true"))
    except AdapterError as error:
        raise Problem(422, "unsupported_configuration", str(error)) from error
