"""Which login pays: claude. Compares `claude auth status --json` with the init event of the run mode MAS uses.

    uv run --no-project login_claude.py

Costs nothing: the deny proxy refuses every request, so no model is reached. Saved to work/logs/login_claude.json.
"""
import json
import shutil

from common import CLI, WORK, DenyProxy, denied, environment, pick, run_lines, save, show

RUN = [CLI["claude"], "--print", "--output-format", "stream-json", "--verbose", "--model", "haiku", "--effort", "low",
       "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--no-session-persistence", "--permission-mode", "default"]
PROMPT = "Reply with the single word OK"
CLOSED = "http://127.0.0.1:9"  # nothing listens here


def project(name, settings=None):
    folder = WORK / "projects" / name
    shutil.rmtree(folder, ignore_errors=True)
    (folder / ".claude").mkdir(parents=True)
    if settings:
        (folder / ".claude/settings.json").write_text(json.dumps(settings), encoding="utf-8")
    return folder


def cases():
    from common import FAKE
    plain = project("claude-plain")
    helper = project("claude-helper", {"apiKeyHelper": "echo " + FAKE["ANTHROPIC_API_KEY"]})
    env_key = project("claude-env-key", {"env": {"ANTHROPIC_API_KEY": FAKE["ANTHROPIC_API_KEY"]}})
    env_url = project("claude-env-url", {"env": {"ANTHROPIC_BASE_URL": CLOSED}})
    empty_home = WORK / "claude-empty-home"
    shutil.rmtree(empty_home, ignore_errors=True)
    empty_home.mkdir(parents=True)
    yield "no key", plain, (), {}
    yield "ANTHROPIC_API_KEY", plain, ("ANTHROPIC_API_KEY",), {}
    yield "ANTHROPIC_AUTH_TOKEN", plain, ("ANTHROPIC_AUTH_TOKEN",), {}
    yield "CLAUDE_CODE_OAUTH_TOKEN", plain, ("CLAUDE_CODE_OAUTH_TOKEN",), {}
    yield "ANTHROPIC_API_KEY + CLAUDE_CODE_OAUTH_TOKEN", plain, ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"), {}
    yield "ANTHROPIC_API_KEY + ANTHROPIC_AUTH_TOKEN", plain, ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"), {}
    yield "ANTHROPIC_BASE_URL (closed port)", plain, (), {"ANTHROPIC_BASE_URL": CLOSED}
    yield "CLAUDE_CODE_USE_BEDROCK=1", plain, (), {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "us-east-1"}
    yield "empty ANTHROPIC_API_KEY", plain, (), {"ANTHROPIC_API_KEY": ""}
    yield "project settings: env.ANTHROPIC_API_KEY", env_key, (), {}
    yield "project settings: apiKeyHelper", helper, (), {}
    yield "project settings: env.ANTHROPIC_BASE_URL", env_url, (), {}
    yield "no login at all (empty CLAUDE_CONFIG_DIR)", plain, (), {"CLAUDE_CONFIG_DIR": str(empty_home)}


def init_event(line):
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if value.get("type") == "system" and value.get("subtype") == "init" else None


def run_case(cwd, env, extra=()):
    code, lines, errors = run_lines([*RUN, *extra], env=env, cwd=cwd, stdin=PROMPT, timeout=45, until=lambda l: init_event(l) is not None, linger=1.5)
    init = next((e for e in map(init_event, lines) if e), None)
    if not init:
        return dict(init=None, exit=code, first_lines=lines[:3], stderr=errors[-400:])
    return pick({k: v for k, v in init.items() if k in ("apiKeySource", "mcp_servers", "model")}, "apiKeySource", "mcp_servers", "model")


def main():
    result = []
    with DenyProxy("login_claude") as proxy:
        for name, cwd, fake, extra in cases():
            env = environment(fake, **denied(proxy.url), **extra)
            code, lines, errors = run_lines([CLI["claude"], "auth", "status", "--json"], env=env, cwd=cwd, timeout=40)
            try:
                status = pick(json.loads("\n".join(lines)), "loggedIn", "authMethod", "apiProvider", "apiKeySource")
            except ValueError:
                status = dict(unreadable=lines[:3], stderr=errors[-300:])
            row = dict(case=name, status_exit=code, status=status, run=run_case(cwd, env))
            result.append(row)
            show(name, row)
        summary = dict(cli="claude", cases=result, refused_targets=proxy.attempts())
    save("login_claude", summary)
    print("refused targets:", summary["refused_targets"])


if __name__ == "__main__":
    main()
