"""The Owner's MCP servers: what may be started or called, with which secrets, and which agents may use it.

The database keeps the names and the last 4 characters of secrets; their values are only in Windows
Credential Manager. Nothing is started or called before the Owner approved exactly its definition.
"""
import os
from pathlib import Path
import re
import shutil
from urllib.parse import parse_qsl, urlsplit

from .closed_runs import own_folder
from .common import Problem, digest, encoded, stamp, token
from .connections import check_address
from .mcp_client import McpError, look_at
from .mcp_options import ChosenServer
from .platform.key_store import KeyStoreUnavailable

HARNESSES = dict(claude="Claude", codex="Codex", opencode="opencode", agy="agy")
# Names the CLIs use for servers or permissions of their own.
RESERVED = {"workspace", "ide", "claude-in-chrome", "claude-preview", "claude-browser", "computer-use", "anthropic-skills",
            "codex-apps", "external", "doom", "mas-files"}
# Headers that belong to HTTP and to the protocol.
OWN_HEADERS = {"host", "accept", "connection", "content-type", "content-length", "transfer-encoding",
               "mcp-protocol-version", "mcp-session-id", "mcp-method", "mcp-name"}
# Each CLI replaces another kind of these in its settings, so the same server would not be the same everywhere.
REFERENCE = re.compile(r"\$\{|\{(?:env|file):")
SECRET_NAME = re.compile(r"token|secret|passw|pwd|credential|bearer|cookie|auth(?!or(?!iz))|(?:api|access|private|license|licence|service)[-_]?key"
                         r"|(?:^|[^a-z])(?:key|pat)(?:[^a-z]|$)", re.I)
SECRET_TEXT = re.compile(r"(?:sk|pk|rk)[-_]|gh[opsur]_|github_pat_|glpat-|xox[a-z]-|AKIA|AIza|ya29\.|eyJ|npm_|hf_|ntn_|secret_|figd_|tvly-|"
                         r"(?:Bearer|Basic) |[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)


def looks_secret(name, value):
    if not value or value.isdigit() or re.match(r"[A-Za-z]:[\\/]|[~./\\]", value):  # a number or a path
        return False
    if SECRET_TEXT.match(value) or SECRET_NAME.search(name) and value.lower() not in ("true", "false", "yes", "no"):
        return True
    # A long part with letters and several digits is no word.
    return any(len(part) >= 16 and len(re.findall(r"\d", part)) >= 3 and re.search(r"[A-Za-z]", part) for part in re.split(r"[^A-Za-z0-9+]", value))


def secret_argument(before, argument):
    """The part of an argument that looks like a secret, or None. before is the argument in front of it."""
    if "://" in argument:
        try:
            address = urlsplit(argument)
        except ValueError:
            return None
        if address.password or any(looks_secret(name, value) for name, value in parse_qsl(address.query)):
            return argument
        return None
    named = re.match(r"(-{0,2}[\w.-]+)(?:=|:\s+)(.+)", argument, re.S)
    name, value = named.groups() if named else (before if before.startswith("-") and not argument.startswith("-") else "", argument)
    return value if looks_secret(name, value) else None


def hint(secret):
    """What the pages may show of a secret."""
    return secret[-4:] if len(secret) >= 12 else ""


def secret_address(address):
    """True if a part of the path looks like a key. A query or a sign-in in the address is refused anyway."""
    return any(looks_secret("", part) for part in urlsplit(address).path.split("/"))


def plain(label, text):
    """Text that means the same for the Owner, for MAS and for each CLI."""
    if not text.isprintable():
        raise Problem(422, "validation_error", f"{label} has a character that cannot be shown. Type it again instead of pasting it.")
    if REFERENCE.search(text):
        raise Problem(422, "reference_not_supported", f"{label} refers to a variable or a file with ${{...}} or {{env:...}}. "
                      "Enter the value itself. If it is secret, add it as a secret variable.")
    return text


def locate(command, folder=None):
    """The file that will be started. Never one from MAS's current folder, where Windows would look first."""
    given = Path(plain("The program", command.strip()))
    if given.is_absolute():
        places = [given]
    elif re.search(r"[\\/]", command):
        if folder is None:
            raise Problem(422, "program_not_found", "Enter the full path of the program, or the working folder its path starts from.")
        places = [Path(folder) / given]
    else:
        places = [Path(part) / given for part in os.environ.get("PATH", "").split(os.pathsep) if part and Path(part).is_absolute()]
    found = next(filter(None, (shutil.which(str(place)) for place in places)), None)
    if found is None:
        raise Problem(422, "program_not_found", f"MAS did not find the program \"{command.strip()}\" on this computer. Check that it is installed, or enter its full path.")
    program = Path(found)
    if os.name == "nt":
        program = program.with_suffix(program.suffix.lower())
        if program.suffix not in (".exe", ".com", ".cmd", ".bat"):
            raise Problem(422, "program_not_found", f"Windows cannot start {program} by itself. Enter the program that runs it, "
                          "for example node or python, and this file as the first argument.")
        if str(program).startswith("\\\\"):
            raise Problem(422, "program_not_found", "The program must be on a drive of this computer.")
    return str(program)


def check_local(data):
    if not data.get("command", "").strip() or data.get("address") is not None:
        raise Problem(422, "validation_error", "A local server needs a program, and no address.")
    folder = data.get("folder")
    if folder is not None:
        if not Path(plain("The working folder", folder)).is_absolute() or not Path(folder).is_dir():
            raise Problem(422, "folder_not_found", "The working folder must be the full path of a folder that exists.")
        folder = str(Path(folder))
    arguments = [plain("An argument", argument) for argument in data.get("arguments") or []]
    program = locate(data["command"], folder)
    if Path(program).suffix in (".cmd", ".bat"):
        odd = next((argument for argument in arguments if re.search(r'[&|<>^%"]', argument)), None)
        if odd is not None:
            raise Problem(422, "validation_error", f"{Path(program).name} is a batch file, and Windows would change the argument {odd} on the way to it. "
                          'Arguments of a batch file cannot have & | < > ^ % or ".')
    return dict(command=data["command"].strip(), program=program, arguments=arguments, folder=folder, address=None)


def check_remote(data):
    if data.get("address") is None or any(data.get(name) for name in ("command", "arguments", "folder")):
        raise Problem(422, "validation_error", "A remote server needs an address, and no program.")
    if "?" in data["address"]:
        raise Problem(422, "invalid_address", "MAS does not accept an address with ?. If it holds a key, ask the maker of the server how to send the key in a header.")
    try:
        address = check_address(plain("The address", data["address"].strip()))
    except Problem as error:
        if error.message.startswith("Enter"):
            error.message = "Enter an address such as https://example.com/mcp, without a name or password in it."
        raise
    return dict(command=None, program=None, arguments=[], folder=None, address=address)


def definition(data):
    """Check and complete what the Owner entered. Returns what an approval covers, and the secret values apart from it."""
    local = data["kind"] == "local"
    made = dict(kind=data["kind"], **(check_local if local else check_remote)(data), plain={}, secret=[])
    secrets, seen = {}, set()
    for item in data["values"]:
        name, value = item["name"].strip(), item.get("value")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*" if local else r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
            raise Problem(422, "validation_error", f"\"{name}\" cannot be the name of a {'variable' if local else 'header'}.")
        if name.upper().startswith("MAS_") if local else name.lower() in OWN_HEADERS:
            raise Problem(422, "validation_error", f"{name} is used by {'MAS' if local else 'the protocol'} itself.")
        if name.casefold() in seen:
            raise Problem(422, "validation_error", f"{name} is there twice.")
        seen.add(name.casefold())
        if value is not None:
            if not local:
                value = value.strip()
                if not re.fullmatch(r"[ -~]*", value):
                    raise Problem(422, "validation_error", f"The value of the header {name} may have only plain letters, digits and signs.")
            if item["secret"] and (not value or not value.isprintable()):
                raise Problem(422, "validation_error", f"The value of {name} is empty or has a character that cannot be shown.")
        if item["secret"]:
            made["secret"].append(name)
            if value is not None:
                secrets[name] = value
        elif value is None:
            raise Problem(422, "validation_error", f"Enter the value of {name}.")
        else:
            made["plain"][name] = plain(f"The value of {name}", value)
    made["secret"].sort()
    return made, secrets


def warnings(made):
    found = [f"The argument {argument} looks like a secret. MAS stores arguments as plain text, and other programs on this computer can read them. "
             "If the program accepts a variable instead, use a secret variable." for before, argument in zip(["", *made["arguments"]], made["arguments"])
             if secret_argument(before, argument)]
    if made["address"] and secret_address(made["address"]):
        found.append("A part of the address looks like a secret. MAS stores addresses as plain text.")
    return found + [f"The value of {name} looks like a secret, but it is stored as plain text. Mark it as secret."
                    for name, value in made["plain"].items() if looks_secret(name, value)]


class McpServers:
    def __init__(self, store, connections):
        self.store, self.connections = store, connections

    # Reading

    def stored(self):
        return sorted(self.store.documents("mcp_server"), key=lambda value: value["name"].casefold())

    def find(self, server_id):
        value = self.store.get("mcp_server", server_id)
        if value is None:
            raise Problem(404, "not_found", "This MCP server does not exist any more.")
        return value

    @staticmethod
    def digest(made):
        return digest(encoded(made))

    def approved(self, value):
        return value["approved"] is not None and value["approved"]["digest"] == self.digest(value["definition"])

    @staticmethod
    def problem(value):
        made = value["definition"]
        missing = [name for name in made["secret"] if value["hints"].get(name.casefold()) is None]
        if missing:
            return f"Enter the value of {', '.join(missing)}."
        if made["program"] and not Path(made["program"]).is_file():
            return f"{made['program']} is not there any more. Edit the server and save it again to look the program up."
        if made["folder"] and not Path(made["folder"]).is_dir():
            return f"The working folder {made['folder']} is not there any more."
        return None

    def view(self, value, agents=None):
        """The contract's McpServer. Pass agents() once when listing many."""
        made = value["definition"]
        values = [dict(name=name, secret=False, value=text, hint=None) for name, text in made["plain"].items()]
        values += [dict(name=name, secret=True, value=None, hint=value["hints"].get(name.casefold())) for name in made["secret"]]
        return dict({name: made[name] for name in ("kind", "command", "program", "arguments", "folder", "address")},
                    server_id=value["server_id"], name=value["name"], values=values, digest=self.digest(made),
                    approved_at=value["approved"]["at"] if self.approved(value) else None, problem=self.problem(value), warnings=warnings(made),
                    last_test=value["last_test"], tools=value["tools"],
                    agents=(self.agents() if agents is None else agents).get(value["server_id"], []))

    def list(self):
        agents = self.agents()
        return [self.view(value, agents) for value in self.stored()]

    # Secrets

    def entry(self, value, name):
        return self.connections.key_name(f"mcp/{value['server_id']}/{name.casefold()}")

    def store_secrets(self, value, secrets):
        """All or none: after a failure the entries are what they were."""
        keys, before = self.connections.keys, []
        try:
            for name, secret in secrets.items():
                before.append((self.entry(value, name), keys.get(self.entry(value, name))))
                keys.put(before[-1][0], f"{value['name']}: {name}", secret)
        except KeyStoreUnavailable as error:
            for entry, old in before:
                try:
                    keys.put(entry, value["name"], old) if old is not None else keys.delete(entry)
                except KeyStoreUnavailable:
                    pass
            raise Problem(503, "key_store_unavailable", f"{error} Nothing was saved.") from error
        for name, secret in secrets.items():
            value["hints"][name.casefold()] = hint(secret)

    def forget_secrets(self, value, names):
        try:
            for name in names:
                self.connections.keys.delete(self.entry(value, name))
        except KeyStoreUnavailable as error:
            raise Problem(503, "key_store_unavailable", str(error)) from error

    # Changing

    def check_name(self, name, server_id=None):
        if name.lower() in RESERVED:
            raise Problem(422, "validation_error", f"A CLI uses the name \"{name}\" itself. Choose another one.")
        if any(other["name"].casefold() == name.casefold() for other in self.stored() if other["server_id"] != server_id):
            raise Problem(409, "name_taken", f"Another MCP server is already called \"{name}\".")
        return name

    def create(self, data, complete=True):
        """complete=False: secrets without a value are entered later, before the server can start."""
        made, secrets = definition(data)
        missing = [name for name in made["secret"] if name not in secrets]
        if missing and complete:
            raise Problem(422, "secret_required", f"Enter the value of {missing[0]}.")
        value = dict(server_id=token()[:24], name=self.check_name(data["name"]), definition=made, hints={}, approved=None,
                     last_test=None, tools=[], created_at=stamp())
        self.store_secrets(value, secrets)
        self.store.put("mcp_server", value["server_id"], value)
        return self.view(value)

    def update(self, server_id, data):
        value = self.find(server_id)
        old, before = value["definition"], value["hints"]
        made, secrets = definition(data)
        kept = [name for name in made["secret"] if name not in secrets]
        unknown = [name for name in kept if name.casefold() not in before]
        if unknown:
            raise Problem(422, "secret_required", f"Enter the value of {unknown[0]}.")
        if made["address"] != old["address"] and any(before[name.casefold()] is not None for name in kept):
            raise Problem(422, "secret_required", f"Enter the value of {kept[0]} again: MAS sends a stored secret only to the address it was entered for.")
        value.update(name=self.check_name(data["name"], server_id), definition=made, hints={name.casefold(): before[name.casefold()] for name in kept})
        self.store_secrets(value, secrets)
        self.forget_secrets(value, [name for name in old["secret"] if name.casefold() not in value["hints"]])
        if self.digest(made) != self.digest(old):
            value.update(approved=None, last_test=None, tools=[])
        self.store.put("mcp_server", server_id, value)
        return self.view(value)

    def delete(self, server_id):
        value = self.find(server_id)
        self.forget_secrets(value, value["definition"]["secret"])
        self.store.remove("mcp_server", server_id)
        for choice in self.store.documents("agent_mcp"):
            left = [item for item in choice["items"] if item["server_id"] != server_id]
            if len(left) < len(choice["items"]):
                self.save_choice(choice["agent"], left)
        return dict(server_id=server_id, deleted=True)

    def approve(self, server_id, shown):
        value = self.find(server_id)
        if shown != self.digest(value["definition"]):
            raise Problem(409, "definition_changed", "This server was changed in the meantime. Look at it again before you approve it.")
        value["approved"] = dict(digest=shown, at=stamp())
        self.store.put("mcp_server", server_id, value)
        return self.view(value)

    # Starting

    def chosen_server(self, value, tools=None, with_secrets=True):
        """Everything needed to start or call this server. Without approval nobody gets it."""
        name, made = value["name"], value["definition"]
        if not self.approved(value):
            raise Problem(409, "approval_needed", f"\"{name}\" is not approved. Look at it on the MCP servers page and approve it.")
        if problem := self.problem(value):
            raise Problem(409, "mcp_server_problem", f"\"{name}\" cannot start. {problem}")
        secrets = {}
        for secret in made["secret"] if with_secrets else []:
            try:
                secrets[secret] = self.connections.keys.get(self.entry(value, secret))
            except KeyStoreUnavailable as error:
                raise Problem(503, "key_store_unavailable", str(error)) from error
            if secrets[secret] is None:
                raise Problem(409, "mcp_server_problem", f"\"{name}\" cannot start. The value of {secret} is no longer in Windows Credential Manager. Enter it again on the MCP servers page.")
        return ChosenServer(name, tools, [] if tools is None else [tool["name"] for tool in value["tools"] if tool["name"] not in tools],
                            program=made["program"], arguments=made["arguments"], folder=made["folder"], address=made["address"],
                            values=made["plain"], secrets=secrets)

    async def test(self, server_id):
        """Start or call the server, read its tools and stop it again. A server that fails is a result too."""
        value = self.find(server_id)
        shown = self.digest(value["definition"])
        result = dict(ok=False, server_name=None, server_version=None, protocol_version=None, stderr=None, tested_at=stamp())
        try:
            found = await look_at(self.chosen_server(value), own_folder(self.store.directory, "checks"))
            tools = found.pop("tools")
            result.update(found, ok=True)
        except McpError as error:
            result.update(detail=error.message, stderr=error.stderr)
        value = self.find(server_id)
        if self.digest(value["definition"]) != shown:
            raise Problem(409, "definition_changed", "This server was changed during the test. Test it again.")
        value["last_test"] = result
        if result["ok"]:
            value["tools"] = tools
        self.store.put("mcp_server", server_id, value)
        return self.view(value)

    # Agents

    def choice(self, project_id, agent):
        """What the Owner chose for this agent: server_id and tools, None for all of them."""
        saved = self.store.get("agent_mcp", f"{project_id}:{agent['id']}")
        return saved["items"] if saved and agent["launch_mode"] != "manual" and agent["harness"] in HARNESSES else []

    def save_choice(self, key, items):
        if items:
            self.store.put("agent_mcp", key, dict(agent=key, items=items))
        else:
            self.store.remove("agent_mcp", key)

    def unsupported(self, agent, values):
        """Why this kind of agent cannot get these servers, or None."""
        cli = HARNESSES.get(agent["harness"])
        if cli is None or agent["launch_mode"] == "manual":
            return "This agent cannot use MCP servers, because MAS does not start it."
        own = [value["name"] for value in values if value["definition"]["folder"]]
        if own and agent["harness"] in ("claude", "agy"):
            return (f"{cli} starts every server in the same folder, and \"{own[0]}\" has a working folder of its own. "
                    "Use full paths in the arguments and remove the working folder, or choose another agent.")
        names = {}
        for value in values if agent["harness"] == "codex" else []:
            for name in value["definition"]["secret"] if value["definition"]["program"] else []:
                if re.match(r"CODEX_|OPENAI_(?!API_KEY$)|PATH$|PATHEXT$|SYSTEMROOT$|TEMP$|TMP$|USERPROFILE$|HTTPS?_PROXY$|NO_PROXY$", name, re.I):
                    return f"Codex passes a secret on under its own name, and {name} would change Codex itself. \"{value['name']}\" cannot be used by a Codex agent."
                other = names.setdefault(name.casefold(), value["name"])
                if other != value["name"]:
                    return f"\"{other}\" and \"{value['name']}\" both have a secret called {name}, and Codex can pass on only one of them. Choose one of the two."
        return None

    def agent(self, project_id, agent):
        """The contract's AgentMcpServers."""
        items = []
        for item in self.choice(project_id, agent):
            value = self.find(item["server_id"])
            problem = (None if self.approved(value) else "It was changed and needs your approval again.") or self.problem(value) or self.unsupported(agent, [value])
            items.append(dict(item, name=value["name"], problem=problem))
        return dict(items=sorted(items, key=lambda item: item["name"].casefold()))

    def agents(self):
        """Which agents use which server."""
        used = {}
        for record in self.store.projects():
            project = record["config"]["project"]
            for agent in record["config"]["agents"]:
                for item in self.choice(project["id"], agent):
                    used.setdefault(item["server_id"], []).append(dict(
                        project_id=project["id"], project_name=project["name"], agent_id=agent["id"], agent_name=agent["name"]))
        return used

    def choose(self, project_id, agent, items):
        values = [self.find(item["server_id"]) for item in items]
        if len({value["server_id"] for value in values}) < len(values) or any(item["tools"] is not None and len(set(item["tools"])) < len(item["tools"]) for item in items):
            raise Problem(422, "validation_error", "A server or a tool is there twice.")
        if values and (reason := self.unsupported(agent, values)):
            raise Problem(422, "unsupported_server", reason)
        for value in values:
            if not self.approved(value):
                raise Problem(409, "approval_needed", f"\"{value['name']}\" is not approved. Look at it on the MCP servers page and approve it first.")
        self.save_choice(f"{project_id}:{agent['id']}", [dict(server_id=item["server_id"], tools=item["tools"]) for item in items])
        return self.agent(project_id, agent)

    def for_run(self, project_id, agent, secrets=True):
        """The servers of an agent's next run. Raises instead of leaving one out. secrets=False only checks."""
        items = self.choice(project_id, agent)
        values = [self.find(item["server_id"]) for item in items]
        try:
            if values and (reason := self.unsupported(agent, values)):
                raise Problem(422, "unsupported_server", reason)
            return [self.chosen_server(value, item["tools"], secrets) for value, item in zip(values, items)]
        except Problem as error:
            if error.code == "key_store_unavailable":
                raise
            raise Problem(409, "mcp_server_problem", error.message) from error
