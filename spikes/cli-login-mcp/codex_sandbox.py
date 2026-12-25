"""codex: does `--sandbox workspace-write` survive `--ignore-user-config`? Free: the model is the local stub.

    uv run --no-project codex_sandbox.py

codex tells the model which sandbox it works in. That sentence is the evidence; no command is run.
"""
from common import CLI, DenyProxy, denied, environment, run_lines, save
from login_codex import PROMPT, folder
from mcp_codex import provider_flags
from stub_api import Stub

MODES = ("read-only", "workspace-write", "danger-full-access")


def case(name, asked_mode, flags):
    with Stub(watch=[f"`sandbox_mode` is `{m}`" for m in MODES]) as stub, DenyProxy("codex_sandbox") as proxy:
        env = environment((), **denied(proxy.url))
        argv = [CLI["codex"], "exec", "--json", "--ephemeral", "--sandbox", asked_mode, "--skip-git-repo-check", "-m", "gpt-6-luna", "--effort", "low", *provider_flags(stub.url), *flags, "-"]
        _, lines, errors = run_lines(argv, env=env, cwd=folder("codex-plain"), stdin=PROMPT, timeout=45)
        told = sorted({m.split("`")[3] for r in stub.requests for m in r.get("mentions", [])})
        warned = [w for w in ("sandbox", "read-only") if any(w in l.lower() for l in [*lines, *errors.splitlines()])]
    row = dict(case=name, asked=asked_mode, model_is_told=told, requests=len(stub.requests), words_in_codex_output=warned)
    print(f'{name:<58} asked={asked_mode:<18} model is told={told} codex output mentions={warned}', flush=True)
    return row


if __name__ == "__main__":
    alone = ["--ignore-user-config", "--disable", "apps", "--disable", "plugins"]
    save("codex_sandbox", [
        case("owner's config (today's MAS)", "workspace-write", []),
        case("isolated flags", "workspace-write", alone),
        case('isolated flags + -c windows.sandbox="elevated"', "workspace-write", [*alone, "-c", 'windows.sandbox="elevated"']),
        case('isolated flags + -c windows.sandbox="unelevated"', "workspace-write", [*alone, "-c", 'windows.sandbox="unelevated"']),
        case("isolated flags", "danger-full-access", alone),
        case("isolated flags", "read-only", alone),
    ])
