"""The settings of one OpenCode run. Never writes a key or a global setting into a file.

Sources: opencode.ai/docs/config and /permissions; native Ollama options:
github.com/nordwestt/ollama-ai-provider-v2 (3.x / AI SDK 6).
The native Ollama SDK must be provisioned separately with Owner approval.
"""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from .closed_runs import opencode_environment, opencode_plugins, project_notes
from .guard_paths import handoff_commands, mas_commands, opencode_edits, opencode_external
from .logins import OPENCODE_PROVIDERS
from .mcp_options import opencode_rules, opencode_servers

OLLAMA_SDK = "ollama-ai-provider-v2@3.6.0"


def ollama_address():
    host = os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
    if "://" not in host:
        host = "http://" + host
    parsed = urlsplit(host)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("OLLAMA_HOST must be an HTTP(S) URL without credentials/query.")
    return host.rstrip("/").removesuffix("/api") + "/api"


def providers(model, login):
    """Addresses opencode does not know by itself."""
    if login.provider == "openai_compatible":
        name = OPENCODE_PROVIDERS[login.provider]
        return {name: dict(npm="@ai-sdk/openai-compatible", name=login.name, options=dict(baseURL=login.base_url),
                           models={model.partition("/")[2]: dict(name=model.partition("/")[2], tool_call=True)})}
    if model.startswith("ollama/"):
        return {"ollama": dict(npm=OLLAMA_SDK, name="Ollama local", options=dict(baseURL=ollama_address()),
                               models={"qwen3.5:latest": dict(name="Qwen 3.5", tool_call=True, limit=dict(context=32768, output=8192),
                                                              options=dict(options=dict(num_ctx=32768)))})}
    return {}


def launch_environment(request, login):
    if login.kind == "api_key" and request.model and not request.model.startswith(OPENCODE_PROVIDERS[login.provider] + "/"):
        raise ValueError(f"With \"{login.name}\" the model must start with {OPENCODE_PROVIDERS[login.provider]}/.")
    if request.cwd and (plugin := opencode_plugins(request.project_root, request.cwd)):
        raise ValueError(f"opencode would run the plugins that {plugin.as_posix()} brings along, and MAS cannot switch "
                         "them off. Remove them, or use another CLI for this folder. Nothing was started.")
    permission = dict.fromkeys(
        ("*", "bash", "edit", "task", "question", "webfetch", "websearch",
         "external_directory", "lsp", "todowrite", "todoread"), "deny"
    )
    permission.update(dict.fromkeys(("read", "glob", "grep", "list", "skill"), "allow"))
    if request.permission_profile == "member":
        permission.update(edit=opencode_edits(request.cwd or Path.cwd(), request.owned_paths),
                          external_directory=opencode_external(request.owned_paths),
                          bash={"*": "deny",
                                **{command + " *": "allow" for command in
                                   [*mas_commands(), *handoff_commands(request.handoff_paths)]}})
    permission.update(opencode_rules(request.servers))
    config = dict(share="disabled", autoupdate=False, lsp=False, formatter=False, permission=permission,
                  agent={"mas": dict(mode="primary", permission=permission), "title": dict(disable=True), "summary": dict(disable=True)})
    if request.servers:
        config["mcp"] = opencode_servers(request.servers)
    if request.model:
        config.update(model=request.model, small_model=request.model)
        config["agent"]["mas"]["model"] = request.model
    if request.effort:
        config["agent"]["mas"]["variant"] = request.effort
    if more := providers(request.model, login):
        config["provider"] = more
    if request.cwd and (notes := project_notes(request.project_root, request.cwd)):
        config["instructions"] = [path.as_posix() for path, _ in notes]
    return dict(
        opencode_environment(request.state_dir),
        OPENCODE_CONFIG_CONTENT=json.dumps(config),
        OPENCODE_DISABLE_AUTOUPDATE="true",
        OPENCODE_DISABLE_DEFAULT_PLUGINS="true",
        OPENCODE_DISABLE_LSP_DOWNLOAD="true",
        OPENCODE_DISABLE_MODELS_FETCH="true",
    )
