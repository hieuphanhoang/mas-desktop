"""Do MAS's own settings survive the isolation flags, and what about a project that has only AGENTS.md? Free, as side_effects.py.

    uv run --no-project side_effects_more.py

claude: a tool that is denied as a whole is missing from the init event, so `--settings` with one denied tool shows whether
that file is still obeyed. codex: the model is told whether commands may use the network, so that sentence shows it.
"""
import json
import shutil

from common import CLI, WORK, DenyProxy, denied, environment, run_lines, save
from login_claude import PROMPT, RUN, init_event, project
from login_codex import folder
from mcp_codex import provider_flags
from mcp_codex_more import ISOLATED
from side_effects import WORDS, notes
from stub_api import Stub

DENY = WORK / "mas-settings.json"


def claude_tools(flags):
    with DenyProxy("side_effects_more") as proxy:
        _, lines, _ = run_lines([*RUN, *flags], env=environment((), **denied(proxy.url)), cwd=project("claude-plain"), stdin=PROMPT, timeout=40, until=lambda l: init_event(l) is not None)
    init = next((e for e in map(init_event, lines) if e), {})
    return dict(web_search_offered="WebSearch" in init.get("tools", []), tools=len(init.get("tools", [])), plugins=sorted(p.get("name", "?") if isinstance(p, dict) else str(p) for p in init.get("plugins") or []), skills=len(init.get("skills") or []))


def claude_notes(flags):
    home = WORK / "claude-stub-home"
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    cwd = notes("notes-claude-agents")
    (cwd / "CLAUDE.md").unlink()
    with Stub(WORDS) as stub, DenyProxy("side_effects_more") as proxy:
        env = environment(("ANTHROPIC_API_KEY",), CLAUDE_CONFIG_DIR=str(home), ANTHROPIC_BASE_URL=stub.url, **denied(proxy.url))
        run_lines([*RUN, *flags], env=env, cwd=cwd, stdin=PROMPT, timeout=40, until=lambda l: '"result"' in l)
        asked = [r for r in stub.requests if r["path"].endswith("/messages")]
    return dict(requests=len(asked), words=sorted({w for r in asked for w in r["mentions"]}))


def codex_told(flags):
    words = ("network access is enabled", "network access is restricted", "`approval_policy` is `never`", "approval policy is currently never", "`sandbox_mode` is `workspace-write`")
    with Stub(words) as stub, DenyProxy("side_effects_more") as proxy:
        argv = [CLI["codex"], "exec", "--json", "--ephemeral", "--sandbox", "workspace-write", "--skip-git-repo-check", "-m", "gpt-6-luna", "--effort", "low", *provider_flags(stub.url), *flags, "-"]
        run_lines(argv, env=environment((), **denied(proxy.url)), cwd=folder("codex-plain"), stdin=PROMPT, timeout=45)
    return dict(told=sorted({w for r in stub.requests for w in r.get("mentions", [])}), subagent_tools=any("spawn_agent" in t for r in stub.requests for t in r.get("tools", [])))


if __name__ == "__main__":
    DENY.write_text(json.dumps(dict(permissions=dict(deny=["WebSearch"]))), encoding="utf-8")
    mas = ["-c", 'windows.sandbox="elevated"', "-c", 'approval_policy="never"', "-c", "features.multi_agent=false"]
    result = {
        "claude, MAS settings: --setting-sources user": claude_tools(["--setting-sources", "user"]),
        "claude, MAS settings: --setting-sources user --settings <deny WebSearch>": claude_tools(["--setting-sources", "user", "--settings", str(DENY)]),
        'claude, MAS settings: --setting-sources "" --settings <deny WebSearch>': claude_tools(["--setting-sources", "", "--settings", str(DENY)]),
        "claude, only AGENTS.md: default sources": claude_notes([]),
        "claude, only AGENTS.md: --setting-sources user": claude_notes(["--setting-sources", "user"]),
        "claude, only AGENTS.md: --setting-sources user --append-system-prompt-file AGENTS.md": claude_notes(["--setting-sources", "user", "--append-system-prompt-file", "AGENTS.md"]),
        "codex, isolated + MAS flags": codex_told([*ISOLATED, *mas]),
        "codex, isolated + MAS flags + network_access=true": codex_told([*ISOLATED, *mas, "-c", "sandbox_workspace_write.network_access=true"]),
        "codex, isolated + MAS flags + --no-subagents": codex_told([*ISOLATED, *mas, "--no-subagents"]),
        "codex, today's MAS flags + network_access=true": codex_told([*mas[2:], "-c", "sandbox_workspace_write.network_access=true"]),
    }
    for name, value in result.items():
        print(f"{name:<88} {value}", flush=True)
    save("side_effects_more", result)
