"""What pays for a run or an answer: a CLI's own sign-in, or one stored API key.

The database keeps names and the last 4 characters of a key. The key itself is only in
Windows Credential Manager and, while a run needs it, in the Login of that run.
"""
from dataclasses import dataclass, field
import ipaddress
from urllib.parse import urlsplit

from .common import Problem, stamp, token
from .logins import OPENCODE_PROVIDERS
from .platform.key_store import KeyStoreUnavailable, system_key_store

SIGN_INS = dict(claude="Claude subscription", codex="ChatGPT subscription (Codex)",
                agy="Google subscription (agy)", opencode="Logins stored in opencode")
CHAT_SIGN_INS = ("claude", "codex", "agy")
# Agent types that can run with a key of each provider. List a combination only once it is tested.
KEY_HARNESSES = dict(anthropic=("claude", "opencode"), openai=("codex", "opencode"),
                     google=("agy", "opencode"), openai_compatible=("opencode",))
DELETED = "Deleted connection"
PROVIDERS = dict(anthropic="Anthropic", openai="OpenAI", google="Google Gemini", openai_compatible="OpenAI-compatible")


def key_hint(key):
    """What may be shown and remembered of a key. The end of a very short one would be most of it."""
    return key[-4:] if len(key) >= 12 else ""


@dataclass(frozen=True)
class Login:
    """All that one run may pay with. Never put it into a log, a file or a command line."""
    connection_id: str
    name: str
    kind: str  # sign_in or api_key
    provider: str | None = None
    base_url: str | None = None
    key: str | None = field(default=None, repr=False)

    @property
    def ref(self):
        return dict(connection_id=self.connection_id, name=self.name, kind=self.kind)

    @property
    def key_text(self):
        return ("API key ..." + key_hint(self.key)).removesuffix(" ...") if self.key else "no key"


def sign_in(harness):
    return Login(harness, SIGN_INS[harness], "sign_in")


def check_address(value):
    """An https address, or http inside this computer or a private network."""
    try:
        parsed = urlsplit(value)
        host, _ = parsed.hostname, parsed.port
    except ValueError:
        host = None
    if not host or parsed.scheme not in ("http", "https") or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise Problem(422, "invalid_address", "Enter an address such as http://127.0.0.1:11434/v1.")
    if parsed.scheme == "http":
        try:
            address = ipaddress.ip_address(host)
            near = address.is_loopback or address.is_private
        except ValueError:
            near = host == "localhost"
        if not near:
            raise Problem(422, "invalid_address", "Use https:// for this address. Plain http:// is accepted only for this "
                          "computer and for addresses in a private network.")
    return value.rstrip("/")


class Connections:
    def __init__(self, store, keys=None):
        self.store, self.keys = store, keys if keys is not None else system_key_store()

    # Reading

    def stored(self):
        return sorted(self.store.documents("connection"), key=lambda c: c["name"].casefold())

    def find(self, connection_id):
        if connection_id in SIGN_INS:
            return dict(connection_id=connection_id, kind="sign_in", name=SIGN_INS[connection_id], harness=connection_id,
                        provider=None, base_url=None, key_hint=None)
        found = self.store.get("connection", connection_id)
        if found is None:
            raise Problem(404, "not_found", "This connection does not exist any more.")
        return dict(found, kind="api_key", harness=None)

    def view(self, connection_id, agents=None):
        """The contract's Connection. Pass agents() once when listing many."""
        value = self.find(connection_id)
        users = (self.agents() if agents is None else agents).get(connection_id, [])
        chats = sum(chat["connection_id"] == connection_id for chat in self.store.documents("chat"))
        return dict({name: value[name] for name in ("connection_id", "kind", "name", "harness", "provider", "base_url", "key_hint")},
                    chat=value["kind"] == "api_key" or connection_id in CHAT_SIGN_INS,
                    agent_harnesses=list(self.harnesses(value)), agents=users, chat_count=chats)

    def list(self):
        agents = self.agents()
        return [self.view(ident, agents) for ident in [*SIGN_INS, *(c["connection_id"] for c in self.stored())]]

    @staticmethod
    def harnesses(value):
        return (value["harness"],) if value["kind"] == "sign_in" else KEY_HARNESSES[value["provider"]]

    def ref(self, connection_id):
        """Name and kind for a chat or a run, None after the connection was deleted."""
        try:
            value = self.find(connection_id)
        except Problem:
            return None
        return {name: value[name] for name in ("connection_id", "name", "kind")}

    def login(self, connection_id):
        """Read the key, for one run or one answer."""
        value = self.find(connection_id)
        if value["kind"] == "sign_in":
            return sign_in(connection_id)
        key = None
        if value["key_hint"] is not None:
            try:
                key = self.keys.get(self.key_name(connection_id))
            except KeyStoreUnavailable as error:
                raise Problem(503, "key_store_unavailable", str(error)) from error
            if key is None:
                raise Problem(409, "key_missing", f"The key of \"{value['name']}\" is no longer in Windows Credential Manager. "
                              "Enter it again on the Connections page.")
        return Login(connection_id, value["name"], "api_key", value["provider"], value["base_url"], key)

    # Changing

    def key_name(self, connection_id):
        """Entries of different data folders, such as a test, never meet: each folder has its own ID."""
        owner = self.store.get("key_owner", "id")
        if owner is None:
            owner = dict(id=token()[:16])
            self.store.put("key_owner", "id", owner)
        return f"MAS Desktop/{owner['id']}/{connection_id}"

    def check_name(self, name, connection_id=None):
        name = " ".join(name.split())
        if not name or not name.isprintable():
            raise Problem(422, "validation_error", "Give the connection a name.")
        taken = [*SIGN_INS.values(), *(c["name"] for c in self.stored() if c["connection_id"] != connection_id)]
        if name.casefold() in (other.casefold() for other in taken):
            raise Problem(409, "name_taken", f"Another connection is already called \"{name}\".")
        return name

    def store_key(self, value, key):
        value["key_hint"] = key_hint(key)
        # In Windows' own list the Owner sees which key it is. The name of the connection can change.
        label = f"{PROVIDERS[value['provider']]} {value['key_hint']}".strip()
        try:
            self.keys.put(self.key_name(value["connection_id"]), label, key)
        except KeyStoreUnavailable as error:
            raise Problem(503, "key_store_unavailable", f"{error} Nothing was saved.") from error

    def create(self, data):
        provider, address, key = data["provider"], data.get("base_url"), data.get("key")
        if (provider == "openai_compatible") != (address is not None):
            raise Problem(422, "validation_error", "Only an OpenAI-compatible service needs an address, and it always does.")
        if provider != "openai_compatible" and key is None:
            raise Problem(422, "key_required", f"{PROVIDERS[provider]} needs an API key.")
        value = dict(connection_id=token()[:24], name=self.check_name(data["name"]), provider=provider,
                     base_url=check_address(address) if address else None, key_hint=None, created_at=stamp())
        if key:
            self.store_key(value, key)
        self.store.put("connection", value["connection_id"], value)
        return self.view(value["connection_id"])

    def own(self, connection_id):
        if connection_id in SIGN_INS:
            raise Problem(422, "unsupported_capability", "A sign-in belongs to its CLI and cannot be changed here.")
        self.find(connection_id)
        return self.store.get("connection", connection_id)

    def update(self, connection_id, data):
        value = self.own(connection_id)
        value["name"] = self.check_name(data["name"], connection_id)
        if "base_url" in data:
            if value["provider"] != "openai_compatible":
                raise Problem(422, "validation_error", f"The address of {PROVIDERS[value['provider']]} cannot be changed.")
            address = check_address(data["base_url"])
            if address != value["base_url"]:
                if value["key_hint"] is not None and "key" not in data:
                    raise Problem(422, "key_required", "Enter the key again: MAS sends a stored key only to the address it was entered for.")
                value["base_url"] = address
        if "key" in data:
            self.store_key(value, data["key"])
        self.store.put("connection", connection_id, value)
        return self.view(connection_id)

    def delete(self, connection_id):
        value = self.own(connection_id)
        users = self.agents().get(connection_id, [])
        if users:
            names = ", ".join(f"{user['agent_name']} ({user['project_name']})" for user in users[:10])
            raise Problem(409, "connection_in_use", f"These agents still use \"{value['name']}\": {names}. Choose another connection for them first.")
        try:
            self.keys.delete(self.key_name(connection_id))
        except KeyStoreUnavailable as error:
            raise Problem(503, "key_store_unavailable", str(error)) from error
        self.store.remove("connection", connection_id)
        # An agent that comes back to its project later still points here. It asks for another
        # connection then, instead of silently using the sign-in.
        return dict(connection_id=connection_id, deleted=True)

    # Agents

    def misfit(self, value, agent):
        """Why this agent cannot run with this connection, or None."""
        if agent["harness"] not in self.harnesses(value):
            return f"\"{value['name']}\" cannot be used by an agent of type {agent['harness']}."
        if agent["harness"] == "opencode" and value["kind"] == "api_key":
            start = OPENCODE_PROVIDERS[value["provider"]] + "/"
            if not agent["model"].startswith(start):
                return f"With \"{value['name']}\" the model of an opencode agent must start with {start}, but it is {agent['model']}."
        return None

    def chosen(self, project_id, agent):
        saved = self.store.get("agent_connection", f"{project_id}:{agent['id']}")
        return saved["connection_id"] if saved else agent["harness"]

    def agent(self, project_id, agent):
        """The contract's AgentConnection, or None for entries that never start a process."""
        if agent["launch_mode"] == "manual" or agent["harness"] not in SIGN_INS:
            return None
        connection_id = self.chosen(project_id, agent)
        try:
            value = self.find(connection_id)
        except Problem:
            return dict(connection_id=connection_id, name=DELETED, kind="api_key",
                        problem="The connection of this agent was deleted. Choose another one.")
        problem = self.misfit(value, agent)
        return dict(connection_id=connection_id, name=value["name"], kind=value["kind"],
                    problem=problem and problem + " Choose another connection, or change the agent in its project.")

    def agents(self):
        """Which agents use which connection."""
        used = {}
        for record in self.store.projects():
            project = record["config"]["project"]
            for agent in record["config"]["agents"]:
                if self.agent(project["id"], agent):
                    used.setdefault(self.chosen(project["id"], agent), []).append(dict(
                        project_id=project["id"], project_name=project["name"], agent_id=agent["id"], agent_name=agent["name"]))
        return used

    def choose(self, project_id, agent, connection_id):
        value = self.find(connection_id)
        if agent["launch_mode"] == "manual":
            raise Problem(422, "unsupported_connection", "MAS does not start this agent, so it uses no connection.")
        if problem := self.misfit(value, agent):
            raise Problem(422, "unsupported_connection", problem)
        key = f"{project_id}:{agent['id']}"
        if connection_id == agent["harness"]:
            self.store.remove("agent_connection", key)  # the CLI's own sign-in is what an agent starts with
        else:
            self.store.put("agent_connection", key, dict(connection_id=connection_id))
