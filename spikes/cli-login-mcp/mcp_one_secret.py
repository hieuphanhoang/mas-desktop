"""A chosen MCP server gets the ONE secret it needs, by name: no other key of the run, and no secret on the command line.

    uv run --no-project mcp_one_secret.py

Free: fake values only, the model is the local stub or the request is refused. The marker server reports which key names
it received with a value, and whether that value is one of our fakes (so a placeholder that was not replaced is noticed).
"""
import json

from common import CLI, FAKE, WORK, DenyProxy, denied, environment, run_lines, save
import login_claude
import mcp_claude
import mcp_codex
import opencode_probe as oc
from login_codex import folder
from mcp_codex_more import ISOLATED

OTHERS = ("OPENAI_API_KEY", "GEMINI_API_KEY", "MAS_AGENT_TOKEN")
SECRET = dict(MAS_MCP_SECRET=FAKE["OPENAI_API_KEY"])  # the name MAS would choose for this run


def seen(log):
    rows = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    return next(((r["key_names_received"], r["of_these_our_fakes"]) for r in rows if r["event"] == "started"), None)


def claude():
    mcp_claude.MARKER_LOG.unlink(missing_ok=True)
    entry = mcp_claude.marker("chosen", env={"OPENAI_API_KEY": "${MAS_MCP_SECRET}", "GEMINI_API_KEY": "", "MAS_AGENT_TOKEN": "", "ANTHROPIC_API_KEY": "", "MAS_MCP_SECRET": ""})
    chosen = WORK / "chosen-servers.json"
    chosen.write_text(json.dumps(dict(mcpServers=dict(chosen=entry))), encoding="utf-8")
    argv = [*mcp_claude.BASE, "--strict-mcp-config", "--mcp-config", str(chosen), "--setting-sources", "user"]
    with DenyProxy("mcp_one_secret") as proxy:
        env = environment(("GEMINI_API_KEY", "MAS_AGENT_TOKEN", "ANTHROPIC_API_KEY"), **SECRET, **denied(proxy.url))
        run_lines(argv, env=env, cwd=login_claude.project("claude-plain"), stdin=login_claude.PROMPT, timeout=60, until=lambda l: login_claude.init_event(l) is not None, linger=3)
    return argv, seen(mcp_claude.MARKER_LOG)


def codex():
    flags = [*ISOLATED, *mcp_codex.marker_flags("chosen", "chosen"), "-c", 'mcp_servers.chosen.env_vars=["OPENAI_API_KEY"]']
    row = mcp_codex.case("env_vars", folder("codex-plain"), flags, fake=OTHERS)
    return flags, (seen(mcp_codex.MARKER_LOG), row["requests"])[0]


def opencode():
    def change(config):
        entry = oc.server("chosen", environment={"OPENAI_API_KEY": "{env:MAS_MCP_SECRET}", "GEMINI_API_KEY": "", "GOOGLE_GENERATIVE_AI_API_KEY": "", "MAS_AGENT_TOKEN": "", "MAS_MCP_SECRET": ""})
        config.update(mcp=dict(chosen=entry))
    oc.run("one secret", model="stub/stub-model", empty_config=True, extra=dict(OPENCODE_DISABLE_PROJECT_CONFIG="true", **SECRET), change=change, fake=("GEMINI_API_KEY", "MAS_AGENT_TOKEN"))
    return [], seen(oc.MARKER_LOG)


if __name__ == "__main__":
    result = {}
    for name, test in (("claude", claude), ("codex", codex), ("opencode", opencode)):
        argv, got = test()
        result[name] = dict(server_received=got and got[0], of_these_our_fakes=got and got[1], secret_on_command_line=any(v in str(a) for v in FAKE.values() for a in argv))
        print("RESULT", name, result[name], flush=True)
    save("mcp_one_secret", result)
