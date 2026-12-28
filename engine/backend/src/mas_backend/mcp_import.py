"""Copy MCP servers from the Owner's Claude and Codex settings into the list of MAS.

The files are read only when the Owner asks for it and are never changed. Nothing copied is approved.
"""
import json
import os
from pathlib import Path
import re
import tomllib

from pydantic import ValidationError

from .common import Problem, digest, encoded, token
from .generated import SaveMcpServerRequest
from .mcp_servers import RESERVED, definition, hint, looks_secret, secret_address, secret_argument

MAX_FILE = 32 * 1024 * 1024  # Claude keeps much more than servers in its file
BY_HAND = "Add this server by hand and check if the program accepts the secret in a variable or a header."


def from_claude(raw):
    """Claude's entry as a SaveMcpServerRequest without a name. A problem is a reason not to copy it."""
    kind = raw.get("type") or ("stdio" if "command" in raw else "http")
    if kind not in ("stdio", "http", "streamable-http"):
        return None, f"MAS does not support servers of the type {str(kind)[:20]}. Ask for its address of the type http."
    if raw.get("headersHelper"):
        return None, "It gets its headers from a program of its own, which MAS does not support."
    if kind == "stdio":
        return dict(kind="local", command=raw.get("command"), arguments=raw.get("args") or [], values=values(raw.get("env"))), None
    return dict(kind="remote", address=raw.get("url"), values=values(raw.get("headers"))), None


def from_codex(raw):
    if "command" in raw:
        names = [item.get("name") if isinstance(item, dict) else item for item in raw.get("env_vars") or []]
        return dict(kind="local", command=raw["command"], arguments=raw.get("args") or [], folder=raw.get("cwd"),
                    values=values(raw.get("env"), names)), None
    names = list(raw.get("env_http_headers") or {}) + (["Authorization"] if raw.get("bearer_token_env_var") else [])
    return dict(kind="remote", address=raw.get("url"), values=values(raw.get("http_headers"), names)), None


def values(given, elsewhere=()):
    """elsewhere: names whose value is not in the file. They become secrets that the Owner enters in MAS."""
    found = []
    for name, value in (given or {}).items():
        if isinstance(value, str) and "${" in value:
            elsewhere = [*elsewhere, name]
        else:
            found.append(dict(name=name, secret=looks_secret(str(name), str(value)), value=value))
    return found + [dict(name=name, secret=True) for name in elsewhere if name not in {item["name"] for item in found}]


class McpImport:
    def __init__(self, servers, settings_home=None):
        """settings_home: read the settings below this folder instead of the Owner's own, for tests."""
        self.servers, self.nonce = servers, token()
        if settings_home is not None:
            claude, codex = Path(settings_home), Path(settings_home) / ".codex"
        else:
            claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home())
            codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        self.claude, self.codex = claude / ".claude.json", codex / "config.toml"

    def files(self):
        """program, label, path, how to find the servers in it, how to understand one, and if it is shown without servers."""
        yield "claude", "Claude, all projects", self.claude, lambda data: data.get("mcpServers"), from_claude, True
        found, _ = self.read(self.claude)
        folders = found.get("projects") if isinstance(found, dict) else None
        for folder in folders if isinstance(folders, dict) else ():
            yield ("claude", f"Claude, only in {folder}"[:200], self.claude,
                   lambda data, folder=folder: data["projects"][folder].get("mcpServers"), from_claude, False)
        for record in self.servers.store.projects():
            project = record["config"]["project"]
            yield "claude", f"Project {project['name']}"[:200], Path(project["root"]) / ".mcp.json", lambda data: data.get("mcpServers"), from_claude, True
        yield "codex", "Codex", self.codex, lambda data: data.get("mcp_servers"), from_codex, True

    @staticmethod
    def read(path):
        """The content, or None and why. The reason never quotes the file: it may hold keys."""
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_FILE + 1)
            if len(data) > MAX_FILE:
                return None, "The file is too large."
            text = data.decode("utf-8-sig")
            return (tomllib.loads(text) if path.suffix == ".toml" else json.loads(text)), None
        except FileNotFoundError:
            return None, None
        except OSError:
            return None, "MAS could not read the file."
        except (ValueError, RecursionError):
            return None, f"The file is not valid {'TOML' if path.suffix == '.toml' else 'JSON'}."

    def name(self, original, taken):
        base = re.sub(r"[^A-Za-z0-9]+", "-", original).strip("-")[:28].strip("-") or "server"
        base = base if base[0].isalpha() else f"mcp-{base}"[:28].strip("-")
        number, name = 1, base
        while name.casefold() in taken or name.lower() in RESERVED:
            number += 1
            name = f"{base}-{number}"
        taken.add(name.casefold())
        return name

    def sources(self):
        """The contract's McpImportSource list, and what to copy for each import_id."""
        stored = self.servers.stored()
        taken, known = {value["name"].casefold() for value in stored}, {self.servers.digest(value["definition"]) for value in stored}
        result, ready = [], {}
        for program, label, path, find, understand, always in self.files():
            data, problem = self.read(path)
            if data is None and problem is None:
                continue
            try:
                entries = dict(find(data) or {}) if data is not None else {}
            except (AttributeError, KeyError, TypeError, ValueError):
                entries, problem = {}, "MAS does not understand the list of servers in this file."
            items = []
            for original, raw in entries.items():
                import_id = digest(encoded([self.nonce, label, str(path), original, repr(raw)]))[:24]
                item, copy = self.item(original, raw, understand, self.name(original, taken), known)
                items.append(dict(item, import_id=import_id))
                if copy:
                    ready[import_id] = copy
            if items or problem or always:
                result.append(dict(program=program, label=label, path=str(path), problem=problem, items=items))
        return result, ready

    def item(self, original, raw, understand, name, known):
        shown = dict(name=name, original_name=original[:200], kind="local", command=None, arguments=[], folder=None, address=None,
                     values=[], problem=None, already_listed=False)
        try:
            data, problem = understand(raw)
            if data is None:
                return dict(shown, kind="remote", problem=problem), None
            data = SaveMcpServerRequest.model_validate(dict(data, name=name)).model_dump(mode="json", exclude_unset=True)
        except (AttributeError, TypeError, ValidationError):
            return dict(shown, problem="MAS does not understand this entry."), None
        arguments, address = data.get("arguments", []), data.get("address")
        for number, (before, argument) in enumerate(zip(["", *arguments], arguments)):
            if secret := secret_argument(before, argument):
                shown["arguments"].append(argument.replace(secret, "[secret]"))
                problem = f"Argument {number + 1} looks like a secret, and arguments are stored as plain text. {BY_HAND}"
            else:
                shown["arguments"].append(argument)
        if address is not None:
            hidden = re.sub(r"[?#].*", "?[hidden]", re.sub(r"//[^/@]*@", "//[secret]@", address, count=1), flags=re.S)
            try:
                if hidden != address or secret_address(address):
                    problem = f"The address holds what looks like a secret, and addresses are stored as plain text. {BY_HAND}"
                    hidden = "/".join("[secret]" if looks_secret("", part) else part for part in hidden.split("/"))
            except ValueError:
                pass  # definition() says what is wrong with it
            address = hidden
        shown.update(kind=data["kind"], command=data.get("command"), folder=data.get("folder"), address=address, values=[
            dict(name=value["name"], secret=value["secret"], value=None if value["secret"] else value["value"],
                 hint=hint(value["value"]) if value["secret"] and "value" in value else None) for value in data["values"]])
        if problem is None:
            try:
                shown["already_listed"] = self.servers.digest(definition(data)[0]) in known
            except Problem as error:
                problem = error.message
        shown["problem"] = problem
        return shown, None if problem else data

    def copy(self, chosen):
        """All of them or none."""
        ready, made = self.sources()[1], []
        if any(item["import_id"] not in ready for item in chosen):
            raise Problem(409, "import_changed", "The settings changed in the meantime. Look at the list again.")
        try:
            for item in chosen:
                data, more = ready[item["import_id"]], set(item.get("secret") or [])
                made.append(self.servers.create(dict(data, values=[dict(value, secret=value["secret"] or value["name"] in more)
                                                                   for value in data["values"]]), complete=False))
        except Problem:
            for server in made:  # the database forgets them by itself, Credential Manager does not
                try:
                    self.servers.delete(server["server_id"])
                except Problem:
                    pass
            raise
        return dict(items=made)
