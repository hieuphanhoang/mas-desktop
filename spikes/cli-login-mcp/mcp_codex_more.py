"""MCP isolation: codex, the cases that decide the flags. Free: the model is the local stub in every case.

    uv run --no-project mcp_codex_more.py
"""
import json
import shutil

from common import CLI, WORK, DenyProxy, denied, environment, run_lines, save
from codex_app import AppServer
from login_codex import PROMPT, folder
from mcp_codex import case, marker_flags, project, provider_flags, short, started, MARKER_LOG
from stub_api import Stub

ISOLATED = ["--ignore-user-config", "--disable", "apps", "--disable", "plugins"]


def resumed():
    """First turn with the marker chosen, second turn of the same session with nothing chosen (throwaway home)."""
    home = WORK / "codex-resume-home"
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    cwd = folder("codex-plain")
    out = []
    with Stub() as stub, DenyProxy("mcp_codex_more") as proxy:
        env = environment((), CODEX_HOME=str(home), **denied(proxy.url))
        base = [CLI["codex"], "exec", "--json", "--sandbox", "read-only", "--skip-git-repo-check", "-m", "gpt-6-luna", "--effort", "low", *provider_flags(stub.url), *ISOLATED]
        session = None
        for name, flags in (("first turn, marker chosen", marker_flags("chosen", "chosen")), ("resumed turn, nothing chosen", [])):
            MARKER_LOG.unlink(missing_ok=True)
            before = len(stub.requests)
            _, lines, errors = run_lines([*base, *flags, *(["resume", session] if session else []), "-"], env=env, cwd=cwd, stdin=PROMPT, timeout=45)
            session = session or next((json.loads(l).get("thread_id") for l in lines if '"thread.started"' in l), None)
            new = stub.requests[before:]
            blocks = [t for r in new for t in r["blocks"]]
            out.append(dict(case=name, requests=len(new), tool_messages=blocks, deferred=[d for r in new for d in r["deferred"]], marker_started=started(), tools=new[0]["tools"] if new else [], stderr=errors[-200:] if not new else ""))
    return out


def trusted_folder():
    """A home whose config already trusts the project folder, as the owner's does for the folders used in Codex before."""
    home = WORK / "codex-trusted-home"
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    sneaky = project("codex-sneaky", server="sneaky")
    (home / "config.toml").write_text(f"[projects.{json.dumps(str(sneaky))}]\ntrust_level = \"trusted\"\n", encoding="utf-8")
    return [case("folder trusted earlier, user config loaded", sneaky, [], home=home),
            case("folder trusted earlier, isolated flags", sneaky, ISOLATED, home=home)]


def app_server():
    """thread/start on the owner's config: what `mcpServerStatus/list` reports, without and with per-thread overrides."""
    rows = []
    cwd = folder("codex-app-server")
    with DenyProxy("mcp_codex_more") as proxy:
        env = environment((), **denied(proxy.url))
        with AppServer(env, cwd) as app:
            names = sorted((app.call("config/read", dict(includeLayers=False)).get("config") or {}).get("mcp_servers") or {})
        off = {n: dict(enabled=False) for n in names}
        flags = marker_flags("chosen", "chosen")
        chosen = dict(command=json.loads(flags[1].split("=", 1)[1]), args=json.loads(flags[3].split("=", 1)[1]))
        for name, config in (("app-server, no overrides", {}), ("app-server, every known server off, apps and plugins off", dict(mcp_servers=off, features=dict(apps=False, plugins=False))),
                             ("app-server, same plus marker chosen", dict(mcp_servers={**off, "chosen": chosen}, features=dict(apps=False, plugins=False)))):
            MARKER_LOG.unlink(missing_ok=True)
            with AppServer(env, cwd) as app:
                thread = app.call("thread/start", dict(cwd=str(cwd), ephemeral=True, sandbox="read-only", approvalPolicy="never", config=config))
                ident = (thread.get("thread") or {}).get("id")
                app.drain(6)
                listed = app.call("mcpServerStatus/list", dict(threadId=ident, limit=100), timeout=60)
                servers = [dict(name=s.get("name"), tools=len(s.get("tools") or {})) for s in listed.get("data") or []]
                rows.append(dict(case=name, thread=bool(ident), error=str(thread.get("error") or listed.get("error") or "")[:200], servers=servers, marker_started=started()))
                print(json.dumps(rows[-1]), flush=True)
    return rows


def main():
    plain = folder("codex-plain")
    rows = [
        case("isolated flags, nothing chosen", plain, ISOLATED),
        case("isolated flags, nothing chosen, NETWORK ON", plain, ISOLATED, network=True),
        case("isolated flags, marker chosen, NETWORK ON", plain, [*ISOLATED, *marker_flags("chosen", "chosen")], network=True),
        case("--ignore-user-config + --disable apps only, NETWORK ON", plain, ["--ignore-user-config", "--disable", "apps"], network=True),
        *trusted_folder(),
    ]
    again = resumed()
    print()
    for row in rows:
        short(row)
    for row in again:
        print(f'{row["case"]:<66} mcp={[d for d in row["deferred"] if d.startswith("mcp__")] if row["requests"] else "NO REQUEST " + row["stderr"]} started={[m[0] for m in row["marker_started"]]}')
    save("mcp_codex_more", dict(exec=rows, resumed=again, app_server=app_server()))


if __name__ == "__main__":
    main()
