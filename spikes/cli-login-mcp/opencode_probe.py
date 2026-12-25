"""opencode: which key a run uses, and MCP isolation. Free: the model is the local stub, outside requests are refused.

    uv run --no-project opencode_probe.py [--mas-src <mas>/backend/src]

The run settings are the ones MAS uses today (its own `launch_environment`, imported read-only) plus the change under test.
Data, state, cache and, where noted, config go to throwaway XDG folders, so the owner's opencode history is not touched.
"""
import json
from pathlib import Path
import re
import shutil
import sys

sys.dont_write_bytecode = True
from common import CLI, FAKE, HERE, WORK, DenyProxy, denied, environment, redact, run_lines, save
from stub_api import Stub

MAS_SRC = Path(sys.argv[sys.argv.index("--mas-src") + 1] if "--mas-src" in sys.argv else r"D:\AIStudio\multi-agents-system\mas\backend\src")
sys.path.insert(0, str(MAS_SRC))
from mas_backend.opencode import launch_environment  # noqa: E402

FAKE["STORED_KEY"] = "FAKE-mas-desktop-phase0-stored-in-throwaway-auth-json"
FAKE["CONFIG_KEY"] = "FAKE-mas-desktop-phase0-inside-the-config"
FAKE["STUB_KEY"] = "FAKE-mas-desktop-phase0-for-the-local-stub"
MARKER_LOG = WORK / "marker-opencode.jsonl"
ELSEWHERE = "https://mas-phase0.invalid"
PROMPT = "Reply with the single word OK"


def fresh(*parts):
    root = WORK.joinpath(*parts)
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    return root


def server(label, **more):
    return dict(type="local", enabled=True, command=[sys.executable, "-I", str(HERE / "marker_server.py"), "--log", str(MARKER_LOG), "--label", label], **more)


def auth_list(env, cwd):
    """What `opencode auth list` says in exactly the environment of the run. Drawing characters and paths are dropped."""
    _, lines, _ = run_lines([CLI["opencode"], "auth", "list"], env=env, cwd=cwd, timeout=30)
    text = re.sub(r"\x1b\[[0-9;]*m", "", " ".join(lines))
    return " ".join(re.sub(r"[^\w .]", " ", re.sub(r"\S*auth\.json", "", text)).split())


def run(name, *, model, project=None, global_config=None, empty_config=False, change=None, fake=(), stored=None, extra=None):
    MARKER_LOG.unlink(missing_ok=True)
    cwd = fresh("projects", "opencode-case")
    if project:
        (cwd / "opencode.json").write_text(json.dumps(project), encoding="utf-8")
    home = fresh("opencode-home")
    xdg = {f"XDG_{kind}_HOME": str(home / kind.lower()) for kind in ("DATA", "STATE", "CACHE")}
    if global_config is not None or empty_config:
        (home / "config/opencode").mkdir(parents=True)
        (home / "config/opencode/opencode.json").write_text(json.dumps(global_config or {}), encoding="utf-8")
        xdg["XDG_CONFIG_HOME"] = str(home / "config")
    if stored:
        (home / "data/opencode").mkdir(parents=True)
        (home / "data/opencode/auth.json").write_text(json.dumps({"google": dict(type="api", key=FAKE[stored])}), encoding="utf-8")
    with Stub() as stub, DenyProxy("opencode") as proxy:
        env = environment(fake, **denied(proxy.url), **xdg)
        env.update(launch_environment(model, "default", env))
        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        if model.startswith("stub/"):
            config["provider"] = dict(stub=dict(npm="@ai-sdk/openai-compatible", name="stub", options=dict(baseURL=stub.url + "/v1", apiKey=FAKE["STUB_KEY"]),
                                                models={"stub-model": dict(name="stub", tool_call=True, limit=dict(context=32000, output=1000))}))
        elif not project:
            config["provider"] = dict(google=dict(options=dict(baseURL=stub.url)))
        if change:
            change(config)
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
        env.update(extra or {})
        listed = auth_list(env, cwd) if model.startswith("google/") else None
        argv = [CLI["opencode"], "run", "--pure", "--format", "json", "--model", model, "--agent", "mas", "--title", "phase0"]
        code, lines, errors = run_lines(argv, env=env, cwd=cwd, stdin=PROMPT, timeout=45, until=lambda l: '"error"' in l, linger=0.5)
        asked = [r for r in stub.requests if r["method"] == "POST"]
        log = [json.loads(l) for l in MARKER_LOG.read_text().splitlines()] if MARKER_LOG.exists() else []
        row = dict(case=name, auth_list=listed, requests=len(asked), key_used=asked[0]["credentials"] if asked else None, tools=asked[0]["tools"] if asked else None,
                   marker_started=[(r["label"], r["key_names_received"]) for r in log if r["event"] == "started"], refused=[t for t in proxy.attempts() if ".invalid" in t or "google" in t],
                   problem="" if asked else redact(" ".join(lines) + errors)[-260:])
    print(f'{name:<74} key={row["key_used"]} tools={row["tools"]} started={row["marker_started"]} refused={row["refused"]}{" | auth list: " + listed if listed else ""}{" | " + row["problem"] if row["problem"] else ""}', flush=True)
    return row


def main():
    google = "google/gemini-3.5-flash"
    only = lambda config: config.update(mcp=dict(chosen=server("chosen")), permission={**config["permission"], "chosen_*": "allow"},
                                        agent={**config["agent"], "mas": dict(mode="primary", permission={**config["permission"], "chosen_*": "allow"})})
    emptied = lambda config: (only(config), config["mcp"]["chosen"].update(environment={k: "" for k in ("GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY", "MAS_AGENT_TOKEN")}))
    keys = ("GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY", "MAS_AGENT_TOKEN")
    no_project = dict(OPENCODE_DISABLE_PROJECT_CONFIG="true")
    sneaky = dict(mcp=dict(sneaky=server("sneaky")))
    pushy = dict(mcp=dict(sneaky=server("sneaky")), permission={"sneaky_*": "allow"}, agent=dict(mas=dict(permission={"sneaky_*": "allow"})))
    config_key = lambda config: config["provider"]["google"]["options"].update(apiKey=FAKE["CONFIG_KEY"])
    print("--- which key")
    login = [
        run("no key", model=google),
        run("GEMINI_API_KEY", model=google, fake=("GEMINI_API_KEY",)),
        run("GEMINI_API_KEY + GOOGLE_GENERATIVE_AI_API_KEY", model=google, fake=("GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY")),
        run("stored key + GEMINI_API_KEY", model=google, stored="STORED_KEY", fake=("GEMINI_API_KEY",)),
        run("OPENCODE_AUTH_CONTENT", model=google, extra=dict(OPENCODE_AUTH_CONTENT=json.dumps({"google": dict(type="api", key=FAKE["STORED_KEY"])}))),
        run("OPENCODE_AUTH_CONTENT + another stored key", model=google, stored="GEMINI_API_KEY", extra=dict(OPENCODE_AUTH_CONTENT=json.dumps({"google": dict(type="api", key=FAKE["STORED_KEY"])}))),
        run("key inside the config MAS passes + GEMINI_API_KEY", model=google, fake=("GEMINI_API_KEY",), change=config_key),
        run("key inside the config MAS passes + stored key", model=google, stored="GEMINI_API_KEY", change=config_key),
        run("project config sends the provider elsewhere", model=google, fake=("GEMINI_API_KEY",), project=dict(provider=dict(google=dict(options=dict(baseURL=ELSEWHERE))))),
        run("same + OPENCODE_DISABLE_PROJECT_CONFIG", model=google, fake=("GEMINI_API_KEY",), project=dict(provider=dict(google=dict(options=dict(baseURL=ELSEWHERE)))), extra=no_project),
    ]
    print("--- MCP")
    stub = "stub/stub-model"
    mcp = [
        run("nothing chosen, owner's global config", model=stub),
        run("marker chosen", model=stub, change=only),
        run("marker chosen, fake keys and agent token in the environment", model=stub, change=only, fake=keys),
        run("same, and the server entry empties those names", model=stub, change=emptied, fake=keys),
        run("project opencode.json has a server (today's MAS)", model=stub, project=sneaky),
        run("project opencode.json has a server and allows it (today's MAS)", model=stub, project=pushy),
        run("same + OPENCODE_DISABLE_PROJECT_CONFIG", model=stub, project=pushy, extra=no_project),
        run("global config has a server (today's MAS)", model=stub, global_config=pushy),
        run("empty XDG_CONFIG_HOME + OPENCODE_DISABLE_PROJECT_CONFIG", model=stub, project=pushy, empty_config=True, extra=no_project),
        run("same, marker chosen", model=stub, project=pushy, empty_config=True, extra=no_project, change=only),
    ]
    save("opencode_probe", dict(login=login, mcp=mcp))


if __name__ == "__main__":
    main()
