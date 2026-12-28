"""How each CLI gets the MCP servers of one run: the chosen ones only, with the chosen tools only.

A secret is never part of these options. It goes into a variable of the run, and the options
name that variable. Whatever else the run has in its environment is hidden from the servers.
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import json
import re

START_SECONDS = 60  # a first start may have to download a package
# Logins and keys of a run. Claude, opencode and agy hand their whole environment to a server.
KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY",
        "CODEX_ACCESS_TOKEN", "GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY", "GOOGLE_API_KEY", "AGY_LLM_GATEWAY_API_KEY",
        "OPENCODE_AUTH_CONTENT", "OPENCODE_CONFIG_CONTENT", "MAS_AGENT_TOKEN", "CLAUDE_CODE_MESSAGING_TOKEN")


@dataclass(frozen=True)
class ChosenServer:
    """One approved server for one run. program is set for a local server, address for a remote one."""
    name: str
    tools: Sequence[str] | None = None  # None: every tool of the server
    hidden: Sequence[str] = ()  # its other tools, as far as MAS knows them
    program: str | None = None
    arguments: Sequence[str] = ()
    folder: str | None = None
    address: str | None = None
    values: Mapping[str, str] = field(default_factory=dict)  # variables of a program, headers of an address
    secrets: Mapping[str, str] = field(default_factory=dict, repr=False)  # the same, but never shown or written


def variables(servers):
    """The variable of the run that carries each secret. Its name makes the adapter hide the value in the output."""
    secrets = [(server.name, name) for server in servers for name in server.secrets]
    return {secret: f"MAS_MCP_TOKEN_{number}" for number, secret in enumerate(secrets, 1)}


def run_environment(harness, servers):
    """The secrets of the chosen servers, for the environment of the CLI."""
    if harness == "agy":  # gets them in its messages
        return {}
    env = dict(MCP_TIMEOUT=str(START_SECONDS * 1000)) if servers and harness == "claude" else {}
    for server in servers:
        for name, value in server.secrets.items():
            if harness == "codex" and server.program:
                env[name] = value  # Codex passes a variable on under its own name only
            else:  # opencode puts the value into the text of its JSON settings
                env[variables(servers)[server.name, name]] = json.dumps(value, ensure_ascii=False)[1:-1] if harness == "opencode" else value
    return env


def secrets_of(servers):
    """What to take out of any output. A header such as "Bearer key" may be shown without its first word."""
    values = [value for server in servers for value in server.secrets.values()]
    parts = [part for value in values for part in value.split() if len(part) >= 8]
    return sorted({value for value in [*values, *parts] if len(value) >= 4}, key=len, reverse=True)


def filled(servers, server, reference):
    """Variables or headers of one server; a secret is named by a reference to its variable."""
    names = variables(servers)
    given = {**server.values, **{name: reference.format(names[server.name, name]) for name in server.secrets}}
    if server.address:
        return given
    own = {name.casefold() for name in given}
    return {**{name: "" for name in (*KEYS, *names.values()) if name.casefold() not in own}, **given}


def tool_part(name):
    """Claude and opencode write a tool name with these characters only."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


# Claude: a settings file with permission rules, and one for --mcp-config

def claude_rules(servers):
    """What to allow and what to deny. Claude refuses other tools by itself; a denied one is not even shown to the model."""
    def named(server, tools):
        return [f"mcp__{server.name}__{tool_part(tool)}" for tool in tools]

    allow = [rule for server in servers
             for rule in ([f"mcp__{server.name}__*"] if server.tools is None else named(server, server.tools))]
    return allow, [rule for server in servers for rule in named(server, server.hidden) if rule not in allow]


def claude_servers(servers):
    """The content for --mcp-config."""
    entries = {}
    for server in servers:
        given = filled(servers, server, "${{{}}}")
        entries[server.name] = (dict(type="http", url=server.address, headers=given) if server.address
                                else dict(type="stdio", command=server.program, args=list(server.arguments), env=given))
    return json.dumps(dict(mcpServers=entries), ensure_ascii=False)


# Codex: -c options

def toml(value):
    """Text in single quotes: an older PowerShell drops double quotes on the way to Codex."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{name} = {toml(item)}" for name, item in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(toml, value)) + "]"
    quote = next((quote for quote in ("'", "'''") if isinstance(value, str) and quote not in value), None)
    return quote + value + quote if quote else json.dumps(value, ensure_ascii=False)


def codex_servers(servers, taken=()):
    """taken: names in the Owner's own settings, which an interactive Codex mixes with these options."""
    options, names = ["-c", "mcp_optional_startup_grace_ms=0"] if servers else [], variables(servers)
    for name in run_environment("codex", servers):  # not for the commands that the agent runs
        options += ["-c", f"shell_environment_policy.filters.{name}='exclude'"]
    for server in servers:
        entry = dict(startup_timeout_sec=START_SECONDS, default_tools_approval_mode="approve")
        if server.tools is not None:
            entry["enabled_tools"] = list(server.tools)
        if server.address:
            entry.update(url=server.address, http_headers=dict(server.values),
                         env_http_headers={name: names[server.name, name] for name in server.secrets})
        else:
            entry.update(command=server.program, args=list(server.arguments), env=dict(server.values), env_vars=list(server.secrets),
                         **(dict(cwd=server.folder) if server.folder else {}))
        name = server.name
        while name in taken:
            name += "-mas"
        for key, value in entry.items():
            options += ["-c", f"mcp_servers.{name}.{key}={toml(value)}"]
    return options


# opencode: a part of its settings

def opencode_rules(servers):
    return {f"{server.name}_{tool}": "allow" for server in servers
            for tool in (["*"] if server.tools is None else map(tool_part, server.tools))}


def opencode_servers(servers):
    entries = {}
    for server in servers:
        given = filled(servers, server, "{{env:{}}}")
        entries[server.name] = dict(
            dict(type="remote", url=server.address, headers=given, oauth=False) if server.address
            else dict(type="local", command=[server.program, *server.arguments], environment=given,
                      **(dict(cwd=server.folder) if server.folder else {})),
            enabled=True, timeout=START_SECONDS * 1000)
    return entries


# agy: messages of the Agent Client Protocol

def acp_servers(servers):
    """mcpServers of session/new and session/load. Values travel in the message, never in a file."""
    pairs = lambda values: [dict(name=name, value=value) for name, value in values.items()]
    result = []
    for server in servers:
        given = {**filled([server], server, "{}"), **server.secrets}
        result.append(dict(type="http", name=server.name, url=server.address, headers=pairs(given)) if server.address
                      else dict(name=server.name, command=server.program, args=list(server.arguments), env=pairs(given)))
    return result


def allows(servers, server_name, tool_name):
    """The answer to a CLI that asks before each call."""
    return any(server.name == server_name and (server.tools is None or tool_name in server.tools) for server in servers)
