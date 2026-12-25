"""Names (never values) of the settings a codex run inherits from the owner's config, read through `config/read`.

    uv run --no-project codex_config_names.py
"""
import json

from common import DenyProxy, denied, environment, save
from codex_app import AppServer
from login_codex import folder

SAFE_VALUES = ("model_provider", "forced_login_method", "sandbox_mode", "approval_policy", "cli_auth_credentials_store")


def names():
    with DenyProxy("codex_config_names") as proxy:
        with AppServer(environment((), **denied(proxy.url)), folder("codex-plain")) as app:
            answer = app.call("config/read", dict(includeLayers=False))
    config = answer.get("config") or {}
    servers = config.get("mcp_servers") or {}
    windows = config.get("windows") or {}
    return dict(error=answer.get("error"), top_level_names=sorted(k for k, v in config.items() if v not in (None, {}, [])),
                harmless_values={k: config.get(k) for k in SAFE_VALUES}, windows_sandbox=windows.get("sandbox"),
                mcp_server_names=sorted(servers), mcp_enabled=sum(1 for s in servers.values() if s.get("enabled", True)),
                plugins=len(config.get("plugins") or {}), projects_trusted=sum(1 for p in (config.get("projects") or {}).values() if (p or {}).get("trust_level") == "trusted"),
                trusted_parents_of_spike=sorted({n for n, p in (config.get("projects") or {}).items() if (p or {}).get("trust_level") == "trusted" and "multi-agents-app" in n.lower().replace("\\", "/")}))


if __name__ == "__main__":
    value = names()
    save("codex_config_names", value)
    print(json.dumps(value, indent=1))
