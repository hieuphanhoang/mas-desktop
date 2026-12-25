"""What else the isolation flags change. Free: every model request goes to the local stub, with fake keys only.

    uv run --no-project side_effects.py

1. claude: which credential header each variable produces (empty CLAUDE_CONFIG_DIR, so no real login can be sent).
2. All three: is a word written in the project's AGENTS.md / CLAUDE.md still part of the request?
"""
import json
import shutil

from common import CLI, FAKE, WORK, DenyProxy, denied, environment, run_lines, save
from login_claude import RUN as CLAUDE_RUN
from login_codex import PROMPT
from mcp_codex import provider_flags
from mcp_codex_more import ISOLATED
from stub_api import Stub
import opencode_probe as oc

WORDS = ("zebra-agents-md", "zebra-claude-md")


def notes(name):
    root = WORK / "projects" / name
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    (root / "AGENTS.md").write_text("# Notes\n\nThe project code word is zebra-agents-md.\n", encoding="utf-8")
    (root / "CLAUDE.md").write_text("# Notes\n\nThe project code word is zebra-claude-md.\n", encoding="utf-8")
    return root


def claude(fake, flags=()):
    home = WORK / "claude-stub-home"
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    with Stub(WORDS) as stub, DenyProxy("side_effects") as proxy:
        env = environment(fake, CLAUDE_CONFIG_DIR=str(home), ANTHROPIC_BASE_URL=stub.url, **denied(proxy.url))
        run_lines([*CLAUDE_RUN, *flags], env=env, cwd=notes("notes-claude"), stdin=PROMPT, timeout=40, until=lambda l: '"result"' in l)
        asked = [r for r in stub.requests if r["path"].endswith("/messages")]
    return dict(headers=asked[0]["credentials"] if asked else None, words=sorted({w for r in asked for w in r["mentions"]}), requests=len(asked))


def claude_resumed():
    """Turn 1 with the marker chosen, turn 2 of the same session with nothing chosen (throwaway config dir, stub model)."""
    import uuid
    from mcp_claude import MARKER_LOG, marker, marker_rows
    from login_claude import init_event
    home = WORK / "claude-stub-home"
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    ident, cwd, out = str(uuid.uuid4()), notes("notes-claude"), []
    base = [CLI["claude"], "--print", "--output-format", "stream-json", "--verbose", "--model", "haiku", "--effort", "low", "--strict-mcp-config", "--mcp-config"]
    chosen, none = json.dumps(dict(mcpServers=dict(chosen=marker("chosen")))), '{"mcpServers":{}}'
    with Stub() as stub, DenyProxy("side_effects") as proxy:
        env = environment(("ANTHROPIC_API_KEY",), CLAUDE_CONFIG_DIR=str(home), ANTHROPIC_BASE_URL=stub.url, **denied(proxy.url))
        for flags in ([chosen, "--session-id", ident], [none, "--resume", ident]):
            MARKER_LOG.unlink(missing_ok=True)
            _, lines, _ = run_lines([*base, *flags], env=env, cwd=cwd, stdin=PROMPT, timeout=40, until=lambda l: '"result"' in l)
            init = next((e for e in map(init_event, lines) if e), {})
            out.append(dict(same_session=init.get("session_id") == ident, servers=[s["name"] for s in init.get("mcp_servers", [])], marker_started=[r["event"] for r in marker_rows()]))
    return out


def codex(flags):
    home = WORK / "codex-empty-home"
    home.mkdir(parents=True, exist_ok=True)
    with Stub(WORDS) as stub, DenyProxy("side_effects") as proxy:
        argv = [CLI["codex"], "exec", "--json", "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check", "-m", "gpt-6-luna", "--effort", "low", *provider_flags(stub.url), *flags, "-"]
        run_lines(argv, env=environment((), CODEX_HOME=str(home), **denied(proxy.url)), cwd=notes("notes-codex"), stdin=PROMPT, timeout=45)
        return dict(words=sorted({w for r in stub.requests for w in r.get("mentions", [])}), requests=len(stub.requests))


def opencode(extra, change=None):
    home = oc.fresh("opencode-home")
    xdg = {f"XDG_{kind}_HOME": str(home / kind.lower()) for kind in ("DATA", "STATE", "CACHE", "CONFIG")}
    with Stub(WORDS) as stub, DenyProxy("side_effects") as proxy:
        env = environment((), **denied(proxy.url), **xdg)
        env.update(oc.launch_environment("stub/stub-model", "default", env))
        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        config["provider"] = dict(stub=dict(npm="@ai-sdk/openai-compatible", name="stub", options=dict(baseURL=stub.url + "/v1", apiKey=FAKE["STUB_KEY"]),
                                            models={"stub-model": dict(name="stub", tool_call=True, limit=dict(context=32000, output=1000))}))
        cwd = notes("notes-opencode")
        if change:
            change(config, cwd)
        env.update(OPENCODE_CONFIG_CONTENT=json.dumps(config), **extra)
        run_lines([CLI["opencode"], "run", "--pure", "--format", "json", "--model", "stub/stub-model", "--agent", "mas", "--title", "phase0"], env=env, cwd=cwd,
                  stdin=PROMPT, timeout=45, until=lambda l: '"error"' in l)
        return dict(words=sorted({w for r in stub.requests for w in r.get("mentions", [])}), requests=len(stub.requests))


def main():
    result = {"claude resumed session": claude_resumed()}
    for name, fake in (("ANTHROPIC_API_KEY", ("ANTHROPIC_API_KEY",)), ("ANTHROPIC_AUTH_TOKEN", ("ANTHROPIC_AUTH_TOKEN",)), ("CLAUDE_CODE_OAUTH_TOKEN", ("CLAUDE_CODE_OAUTH_TOKEN",)),
                       ("ANTHROPIC_API_KEY + ANTHROPIC_AUTH_TOKEN", ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")), ("ANTHROPIC_API_KEY + CLAUDE_CODE_OAUTH_TOKEN", ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"))):
        result["claude headers: " + name] = claude(fake)["headers"]
    for name, flags in (("default sources", ()), ("--setting-sources user", ("--setting-sources", "user")), ('--setting-sources ""', ("--setting-sources", "")), ("--setting-sources user,project", ("--setting-sources", "user,project"))):
        result["claude project notes: " + name] = claude(("ANTHROPIC_API_KEY",), flags)
    result["claude project notes: --setting-sources user --append-system-prompt-file CLAUDE.md"] = claude(("ANTHROPIC_API_KEY",), ("--setting-sources", "user", "--append-system-prompt-file", "CLAUDE.md"))
    result["codex project notes: default"] = codex([])
    result["codex project notes: isolated flags"] = codex(ISOLATED)
    result["opencode project notes: today's MAS"] = opencode({})
    result["opencode project notes: OPENCODE_DISABLE_PROJECT_CONFIG"] = opencode(dict(OPENCODE_DISABLE_PROJECT_CONFIG="true"))
    result["opencode project notes: same + instructions=[AGENTS.md]"] = opencode(dict(OPENCODE_DISABLE_PROJECT_CONFIG="true"), lambda c, cwd: c.update(instructions=[(cwd / "AGENTS.md").as_posix()]))
    for name, value in result.items():
        print(f"{name:<66} {value}")
    save("side_effects", result)


if __name__ == "__main__":
    main()
