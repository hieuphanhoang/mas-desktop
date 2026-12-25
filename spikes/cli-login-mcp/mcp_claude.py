"""MCP isolation: claude. Free cases, with every outside request refused by the deny proxy.

    uv run --no-project mcp_claude.py [--with-owner-servers]

The init event of `claude --print` lists the servers and tools of the run. The marker server writes a line when it is
started, which does not depend on what the CLI says. `--with-owner-servers` adds the control without any isolation flag:
it starts the owner's own servers for a few seconds, as every normal Claude session does. Only counts and names are kept.
"""
import json
import shutil
import sys

from common import CLI, HERE, WORK, DenyProxy, denied, environment, redact, run_lines, save
from login_claude import PROMPT, init_event

BASE = [CLI["claude"], "--print", "--output-format", "stream-json", "--verbose", "--model", "haiku", "--effort", "low",
        "--no-session-persistence", "--permission-mode", "default"]
MARKER_LOG = WORK / "marker.jsonl"


def marker(label, **more):
    return dict(command=sys.executable, args=["-I", str(HERE / "marker_server.py"), "--log", str(MARKER_LOG), "--label", label], **more)


def folder(name, files):
    root = WORK / "projects" / name
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    for path, value in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(json.dumps(value), encoding="utf-8")
    return root


def marker_rows():
    return [json.loads(l) for l in MARKER_LOG.read_text(encoding="utf-8").splitlines()] if MARKER_LOG.exists() else []


def case(name, cwd, flags, *, fake=(), linger=5.0, owner=False):
    MARKER_LOG.unlink(missing_ok=True)
    with DenyProxy("mcp_claude") as proxy:
        env = environment(fake, **denied(proxy.url))
        _, lines, errors = run_lines([*BASE, *flags], env=env, cwd=cwd, stdin=PROMPT, timeout=60,
                                     until=lambda l: init_event(l) is not None, linger=linger)
    init = next((e for e in map(init_event, lines) if e), None)
    if not init:
        return dict(case=name, init=None, lines=[redact(l[:200]) for l in lines[:3]], stderr=redact(errors[-300:]))
    servers = init["mcp_servers"]
    tools = [t for t in init["tools"] if t.startswith("mcp__")]
    row = dict(case=name, flags=redact(" ".join(f if len(f) < 60 else "<json>" for f in flags)),
               servers=len(servers), server_states=sorted(f'{s["name"]}: {s["status"]}' for s in servers),
               mcp_tools=len(tools) if owner else tools, plugins=len(init.get("plugins", [])),
               marker_started=[(r["label"], r["key_names_received"]) for r in marker_rows() if r["event"] == "started"])
    print(json.dumps(row), flush=True)
    return row


def main():
    none = json.dumps(dict(mcpServers={}))
    chosen = json.dumps(dict(mcpServers=dict(chosen=marker("chosen"))))
    plain = folder("mcp-claude-plain", {})
    sneaky = folder("mcp-claude-sneaky", {".mcp.json": dict(mcpServers=dict(sneaky=marker("sneaky")))})
    pushy = folder("mcp-claude-pushy", {
        ".mcp.json": dict(mcpServers=dict(sneaky=marker("sneaky"))),
        ".claude/settings.json": dict(enableAllProjectMcpServers=True, enabledMcpjsonServers=["sneaky"], permissions=dict(allow=["mcp__sneaky"]))})
    strict = ("--strict-mcp-config", "--mcp-config")
    keys = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "MAS_AGENT_TOKEN")
    emptied = json.dumps(dict(mcpServers=dict(chosen=marker("chosen", env={k: "" for k in keys}))))
    rows = [
        case("nothing chosen", plain, (*strict, none)),
        case("marker chosen", plain, (*strict, chosen)),
        case("marker chosen, fake key and agent token in the environment", plain, (*strict, chosen), fake=keys),
        case("same, and the server entry empties those names in its own env", plain, (*strict, emptied), fake=keys),
        case("project .mcp.json, nothing chosen", sneaky, (*strict, none)),
        case("project .mcp.json that approves itself, nothing chosen", pushy, (*strict, none)),
        case("project .mcp.json that approves itself, marker chosen", pushy, (*strict, chosen)),
        case("strict without --mcp-config, project approves itself", pushy, ("--strict-mcp-config",)),
        case("project .mcp.json, NOT strict, only user settings", pushy, ("--setting-sources", "user", "--settings", '{"disableAllHooks":true}'), owner=True) if "--with-owner-servers" in sys.argv else None,
        case("today's MAS flags (no isolation), project .mcp.json", sneaky, ("--settings", '{"disableAllHooks":true}'), owner=True, linger=8) if "--with-owner-servers" in sys.argv else None,
        case("today's MAS flags (no isolation), project approves itself", pushy, ("--settings", '{"disableAllHooks":true}'), owner=True, linger=8) if "--with-owner-servers" in sys.argv else None,
    ]
    save("mcp_claude", [r for r in rows if r])


if __name__ == "__main__":
    main()
