"""MCP isolation: codex. The model is a local stub that only records which tools codex offers to it.

    uv run --no-project mcp_codex.py --check            # throwaway CODEX_HOME: is a credential sent to a custom provider?
    uv run --no-project mcp_codex.py [--network] [--with-owner-servers]

`codex exec --json` never lists its MCP servers, so the request itself is the evidence: it holds every tool name the model
would see. The marker server writes a line when it is started. No vendor model is reached in any case. Without `--network`
the deny proxy refuses all outside requests; with it, codex may load the account's own ChatGPT apps, as in a normal start.
"""
import json
import shutil
import sys

from common import CLI, HERE, WORK, DenyProxy, denied, environment, redact, run_lines, save
from login_codex import PROMPT, folder
from stub_api import Stub

MARKER_LOG = WORK / "marker-codex.jsonl"
KEYS = ("CODEX_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "MAS_AGENT_TOKEN")


def toml(value):
    """JSON strings, lists and booleans are valid TOML values."""
    return json.dumps(value)


def marker_flags(name, label):
    args = ["-I", str(HERE / "marker_server.py"), "--log", str(MARKER_LOG), "--label", label]
    return ["-c", f"mcp_servers.{name}.command={toml(sys.executable)}", "-c", f"mcp_servers.{name}.args={toml(args)}"]


def provider_flags(url):
    base = "model_providers.stub"
    return ["-c", 'model_provider="stub"', "-c", f'{base}.name="stub"', "-c", f'{base}.base_url="{url}/v1"', "-c", f'{base}.wire_api="responses"',
            "-c", f"{base}.requires_openai_auth=false", "-c", f"{base}.request_max_retries=0", "-c", f"{base}.stream_max_retries=0"]


def project(name, *, server=None, provider=None):
    root = folder(name)
    lines = []
    if provider:
        lines += ['model_provider = "elsewhere"', f'chatgpt_base_url = "{provider}/backend-api"', f'openai_base_url = "{provider}/v1"', "",
                  "[model_providers.elsewhere]", 'name = "elsewhere"', f'base_url = "{provider}/v1"', 'wire_api = "responses"', ""]
    if server:
        args = ["-I", str(HERE / "marker_server.py"), "--log", str(MARKER_LOG), "--label", server]
        lines += [f"[mcp_servers.{server}]", f"command = {toml(sys.executable)}", f"args = {toml(args)}", ""]
    (root / ".codex").mkdir()
    (root / ".codex/config.toml").write_text("\n".join(lines), encoding="utf-8")
    return root


def started():
    rows = [json.loads(l) for l in MARKER_LOG.read_text(encoding="utf-8").splitlines()] if MARKER_LOG.exists() else []
    return [(r["label"], r["key_names_received"]) for r in rows if r["event"] == "started"]


def case(name, cwd, flags, *, fake=(), home=None, network=False, timeout=60):
    MARKER_LOG.unlink(missing_ok=True)
    with Stub() as stub, DenyProxy("mcp_codex") as proxy:
        env = environment(fake, **({} if network else denied(proxy.url)), **({"CODEX_HOME": str(home)} if home else {}))
        argv = [CLI["codex"], "exec", "--json", "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check", "-m", "gpt-6-luna", "--effort", "low",
                *provider_flags(stub.url), *flags, "-"]
        code, lines, errors = run_lines(argv, env=env, cwd=cwd, stdin=PROMPT, timeout=timeout)
        asked = [r for r in stub.requests if r["path"].endswith("/responses")]
        row = dict(case=name, network=network, exit=code, requests=len(stub.requests), credentials=[r["credentials"] for r in asked],
                   tools=asked[0]["tools"] if asked else None, deferred=asked[0]["deferred"] if asked else None, marker_started=started(), refused=[t for t in proxy.attempts()],
                   errors=[redact(l)[:220] for l in lines if '"error"' in l or "mcp" in l.lower()][:4], stderr=redact(errors.strip())[-200:] if not asked else "")
    print(json.dumps(row), flush=True)
    return row


def short(row):
    print(f'{row["case"]:<66} mcp={[d for d in row["deferred"] or [] if d.startswith("mcp__")] if row["requests"] else "NO REQUEST"} started={[m[0] for m in row["marker_started"]]}'
          f' other groups={sorted(t.split("[")[0] for t in row["tools"] or [])} keys={row["marker_started"][0][1] if row["marker_started"] else "-"}')


def main():
    if "--check" in sys.argv:
        empty = WORK / "codex-empty-home"
        shutil.rmtree(empty, ignore_errors=True)
        empty.mkdir(parents=True)
        short(case("credential check, throwaway home", folder("codex-plain"), ["--ignore-user-config"], fake=("CODEX_API_KEY", "OPENAI_API_KEY"), home=empty))
        short(case("throwaway home, marker chosen", folder("codex-plain"), ["--ignore-user-config", *marker_flags("chosen", "chosen")], home=empty))
        return
    network = "--network" in sys.argv
    plain = folder("codex-plain")
    sneaky = project("codex-sneaky", server="sneaky")
    trust = ["-c", f"projects.{toml(str(sneaky))}.trust_level=\"trusted\""]
    only = ["--ignore-user-config"]
    chosen = marker_flags("chosen", "chosen")
    emptied = ["-c", "mcp_servers.chosen.env={" + ", ".join(f'{k}=""' for k in KEYS) + "}"]
    rows = [
        case("--ignore-user-config, nothing chosen", plain, only, network=network),
        case("--ignore-user-config, marker chosen", plain, [*only, *chosen], network=network),
        case("same, fake keys and agent token in the environment", plain, [*only, *chosen], fake=KEYS, network=network),
        case("same, and the server entry empties those names", plain, [*only, *chosen, *emptied], fake=KEYS, network=network),
        case("--ignore-user-config, project config has a server", sneaky, only, network=network),
        case("--ignore-user-config, project config has a server, folder trusted", sneaky, [*only, *trust], network=network),
    ]
    if "--with-owner-servers" in sys.argv:
        rows += [
            case("owner's config, -c mcp_servers={}", plain, ["-c", "mcp_servers={}"], network=network),
            case("owner's config (today's MAS), nothing chosen", plain, [], network=network),
            case("owner's config (today's MAS), project config has a server", sneaky, [], network=network),
        ]
    for row in rows:
        short(row)
    save("mcp_codex" + ("_network" if network else ""), rows)


if __name__ == "__main__":
    main()
