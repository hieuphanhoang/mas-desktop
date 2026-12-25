"""The only runs of this folder that reach a vendor. Every run is written to model-runs.md before it starts.

    uv run --no-project vendor_runs.py claude-login claude-marker claude-fake-key claude-fake-token codex-none codex-marker codex-fake-key

The refused runs use a fake value from common.py, so nothing can be billed to them; they still count for the budget.
"""
import json
from pathlib import Path
import sys

from common import CLI, HERE, environment, redact, run_lines, save
from login_codex import folder as codex_folder
from mcp_claude import MARKER_LOG as CLAUDE_LOG, folder, marker, marker_rows
import mcp_codex

RUNS = HERE / "model-runs.md"
LIMIT = {"claude": 6, "codex": 6}
QUIET = ["--settings", '{"disableAllHooks":true}']
STRICT = ["--strict-mcp-config", "--mcp-config"]
NONE = '{"mcpServers":{}}'
CODEX_ISOLATED = ["--ignore-user-config", "--disable", "apps", "--disable", "plugins", "-c", 'windows.sandbox="elevated"', "-c", 'approval_policy="never"']


def reserve(cli, purpose, model):
    text = RUNS.read_text(encoding="utf-8")
    rows = [l for l in text.splitlines() if l.startswith("| ") and l.split("|")[1].strip().isdigit()]
    used = sum(1 for l in rows if l.split("|")[2].strip() == cli)
    if used >= LIMIT[cli]:
        raise SystemExit(f"budget used up for {cli}")
    number = len(rows) + 1
    RUNS.write_text(text.rstrip("\n") + f"\n| {number} | {cli} | {purpose} | {model} | low | started |\n", encoding="utf-8")
    return number


def finish(number, result):
    lines = RUNS.read_text(encoding="utf-8").splitlines()
    lines = [l.rsplit("| started |", 1)[0] + f"| {result} |" if l.startswith(f"| {number} |") else l for l in lines]
    RUNS.write_text("\n".join(lines) + "\n", encoding="utf-8")


def claude(name, purpose, prompt, flags, fake=()):
    CLAUDE_LOG.unlink(missing_ok=True)
    number = reserve("claude", purpose, "haiku")
    argv = [CLI["claude"], "--print", "--output-format", "stream-json", "--verbose", "--model", "haiku", "--effort", "low", "--no-session-persistence",
            "--permission-mode", "default", *QUIET, *flags]
    code, lines, errors = run_lines(argv, env=environment(fake), cwd=folder("claude-vendor", {}), stdin=prompt, timeout=120)
    events = [json.loads(l) for l in lines if l.startswith("{")]
    init = next((e for e in events if e.get("subtype") == "init"), {})
    result = next((e for e in events if e.get("type") == "result"), {})
    row = dict(run=number, name=name, exit=code, init_apiKeySource=init.get("apiKeySource"), mcp_servers=[(s["name"], s["status"]) for s in init.get("mcp_servers", [])],
               mcp_tools=[t for t in init.get("tools", []) if t.startswith("mcp__")], plugins=len(init.get("plugins", [])), is_error=result.get("is_error"),
               api_error_status=result.get("api_error_status"), result=redact(str(result.get("result")))[:200], marker=[(r["event"], r["label"]) for r in marker_rows()], stderr=redact(errors)[-200:])
    finish(number, f"exit {code}, error={result.get('is_error')}: {row['result'][:80]!r}")
    return row


def codex(name, purpose, prompt, flags, fake=()):
    mcp_codex.MARKER_LOG.unlink(missing_ok=True)
    number = reserve("codex", purpose, "gpt-6-luna")
    argv = [CLI["codex"], "exec", "--json", "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check", "-m", "gpt-6-luna", "--effort", "low", *CODEX_ISOLATED, *flags, "-"]
    code, lines, errors = run_lines(argv, env=environment(fake), cwd=codex_folder("codex-vendor"), stdin=prompt, timeout=150)
    events = [json.loads(l) for l in lines if l.startswith("{")]
    items = [e["item"] for e in events if e.get("type") == "item.completed"]
    said = [i.get("text") for i in items if i.get("type") == "agent_message"]
    calls = [{k: i.get(k) for k in ("server", "tool", "status")} for i in items if i.get("type") == "mcp_tool_call"]
    failures = sorted({redact(str(e.get("message") or (e.get("error") or {}).get("message")))[:220] for e in events if e.get("type") in ("error", "turn.failed")})
    log = [json.loads(l) for l in mcp_codex.MARKER_LOG.read_text().splitlines()] if mcp_codex.MARKER_LOG.exists() else []
    row = dict(run=number, name=name, exit=code, event_types=sorted({e.get("type") for e in events}), said=redact(str(said[-1:]))[:300], mcp_calls=calls, failures=failures,
               item_types=sorted({i.get("type") for i in items}), marker=[(r["event"], r["label"]) for r in log], stderr=redact(errors)[-300:])
    finish(number, f"exit {code}: {(row['said'] if said else (failures or ['no answer'])[-1])[:80]!r}")
    return row


def main():
    chosen = json.dumps(dict(mcpServers=dict(chosen=marker("chosen"))))
    ping = "mcp__chosen__marker_ping"
    ok = "Reply with the single word OK"
    todo = {
        "claude-login": lambda n: claude(n, "subscription, no key, nothing chosen, network on", ok, [*STRICT, NONE, "--setting-sources", "user"]),
        "claude-marker": lambda n: claude(n, "marker chosen: is its tool really callable", f"Call the tool {ping} once and reply with exactly its output.", [*STRICT, chosen, "--setting-sources", "user", "--allowedTools", ping]),
        "claude-fake-key": lambda n: claude(n, "fake ANTHROPIC_API_KEY while the subscription login is present", ok, [*STRICT, NONE], ("ANTHROPIC_API_KEY",)),
        "claude-fake-token": lambda n: claude(n, "fake CLAUDE_CODE_OAUTH_TOKEN while the subscription login is present", ok, [*STRICT, NONE], ("CLAUDE_CODE_OAUTH_TOKEN",)),
        "codex-none": lambda n: codex(n, "subscription, isolated flags, nothing chosen: model lists its mcp__ tools", "Use your exec tool to read ALL_TOOLS and reply with only the names that start with mcp__ , separated by commas. If there are none, reply NONE.", []),
        "codex-marker": lambda n: codex(n, "isolated flags, marker chosen: is its tool really callable", "Call the tool marker_ping of the MCP server named chosen once and reply with exactly its output.", mcp_codex.marker_flags("chosen", "chosen")),
        "codex-fake-key": lambda n: codex(n, "fake CODEX_API_KEY while the ChatGPT login is present", ok, [], ("CODEX_API_KEY",)),
    }
    for name in sys.argv[1:]:
        row = todo[name](name)
        save(f"vendor_{name}", row)
        print(json.dumps(row, indent=1), flush=True)


if __name__ == "__main__":
    main()
