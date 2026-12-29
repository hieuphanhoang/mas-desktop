"""Google's agy (Antigravity CLI) as an agent of MAS, over the Agent Client Protocol.

agy has no option that closes a run, and it runs hooks, plugins and MCP servers of the folder it
is started in without a question. So it never starts in a project. It gets
- settings of MAS alone (one Gemini folder for the sign-in, one for API keys), which make it ask
  before every read, edit, command and MCP call,
- a working folder of MAS with the mark of a repository, above which agy does not look, and
- an agent definition of MAS that offers only the tools named here.
MAS answers each question itself (Guard). A tool that worked without its permission ends the run.
Checked with agy 1.6.4 on 2026-12-27. Protocol client: acp.py. Its list and search tools: agy_files.py.
"""
import asyncio
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from .acp import VERSION, AcpError, Client
from .adapters import MAX_LINE, Adapter, Request, Turn, valid_session
from .agy_files import outer
from .closed_runs import own_folder, project_notes
from .connections import sign_in
from .guard_paths import handoff_commands, mas_commands
from .logins import AdapterError, ask, unclear
from .mcp_options import acp_servers

OPEN_SECONDS = 120  # with the start of its MCP servers
MAX_REFUSED_STEPS = 25
# How agy names what it can ask about. "ask" also wins over an "allow" that an Owner's terminal saved.
ASKED = [f"{name}(*)" for name in ("read_file", "write_file", "read_url", "execute_url", "download_url", "command", "mcp", "unsandboxed")]
UNASKED = {"manage_task"}  # looks after the agent's own commands; agy adds it to every agent
# Commands that only agy's own agent has. It takes that one, without a word, if it cannot use the agent of MAS.
FOREIGN = {"goal", "schedule", "browser", "grill-me"}
FILES = "mas-files"
AGENT = ("read_file", "write_file", "edit_file", "run_command")
READER = ("read_file",)

GENERAL = """# Your work

You work for MAS, a program that runs several agents for its Owner. {task}

# Tools

- MAS checks each use of a tool. A refusal also cancels the other calls of the same step. MAS then tells you the reason, and you go on within the rules.
- Give every path as an absolute path. read_file reads one file, not a folder, and at most 800 lines at once.
- To find files, use call_mcp_tool with ServerName "mas-files": ToolName "list_files" with the Arguments pattern and folder, or ToolName "search_text" with the Arguments text and folder. pattern and folder can be left out.
{more}- Never say that something is done before a tool has confirmed it.
"""
WORKER = GENERAL.format(
    task="A message can start with the rules of this run: your folders and the commands you may use. They replace the rules of earlier messages.",
    more="- Start commands with WaitMsBeforeAsync 10000, one command for each call. A command that you leave behind in the background is cut off when you finish.\n")
CHAT = GENERAL.format(task="You answer the Owner's questions. You can read the files of the opened folder. You cannot change anything or start commands.", more="")
SMOKE = "# Your work\n\nAnswer the message. You have no tools.\n"


class Refused(Exception):
    """Why MAS does not allow a tool call. The model gets the text."""


@dataclass
class Offered:
    """An MCP server of a run, as agy gets it. tools: None allows all of its tools."""
    entry: dict
    tools: tuple | None = None

    @property
    def name(self):
        return self.entry["name"]


def servers(request):
    """All MCP servers of a run and their allowed tools. The servers that the Owner chose for an agent belong here too."""
    if request.smoke:
        return []
    # Servers get agy's whole environment, so its secrets are hidden from them by name.
    hidden = [dict(name=name, value="") for name in ("GEMINI_API_KEY", "MAS_AGENT_TOKEN")]
    program = dict(name=FILES, command=sys.executable, env=hidden,
                   args=["-I", "-X", "utf8", "-m", "mas_backend.agy_files", *map(str, readable(request))])
    chosen = [Offered(entry, None if server.tools is None else tuple(server.tools))
              for server, entry in zip(request.servers, acp_servers(request.servers))]
    return [Offered(program, ("list_files", "search_text")), *chosen]


def readable(request):
    """The folders and files an agent may read. A chat has only its opened folder."""
    if request.permission_profile == "read_only":
        return [Path(request.cwd)]
    paths = [request.cwd, request.project_root, *request.owned_paths, *(Path(path).parent for path in request.handoff_paths)]
    return outer(path for path in paths if path)


# Paths and commands

def real_path(text):
    """The file that a path really means: links and short names followed, no other notation accepted."""
    if not isinstance(text, str) or not text or len(text) > 4096 or any(ord(c) < 32 for c in text):
        raise Refused("This is not a path.")
    parts = re.split(r"[\\/]", text)
    if os.name == "nt":
        if not re.match(r"[A-Za-z]:[\\/]", text) or re.search(r'[<>"|?*:]', text[2:]):
            raise Refused("Give a plain absolute path, such as D:/project/src/main.c.")
        if any(part != part.rstrip(". ") for part in parts) or Path(text).is_reserved():
            raise Refused("Windows gives this name another meaning.")
    elif not text.startswith("/") or text.startswith("//"):
        raise Refused("Give a plain absolute path.")
    if ".." in parts or "." in parts:
        raise Refused("Give the path without . and .. parts.")
    path, rest = Path(text), []
    while True:
        try:
            return path.resolve(strict=True).joinpath(*reversed(rest))
        except FileNotFoundError:
            if os.path.lexists(path):
                raise Refused("This path goes through a link that leads nowhere.") from None
            if path == path.parent:
                raise Refused("There is no such drive.") from None
            rest.append(path.name)
            path = path.parent
        except (OSError, RuntimeError, ValueError):
            raise Refused("MAS cannot check where this path leads.") from None


def inside(path, folders):
    """The part of the path below the first folder that contains it, or None."""
    for folder in folders:
        try:
            return path.relative_to(Path(folder).resolve())
        except (OSError, RuntimeError, ValueError):
            continue
    return None


QUOTED = r"""(?:"([^"]+)"|'([^'"]+)')"""
WORD = re.compile(rf"""[ ]+(?:{QUOTED}|(--?[A-Za-z][A-Za-z-]*|[A-Za-z0-9_./\\][A-Za-z0-9_./\\:-]*))(?=[ ]|$)""")


def check_command(command, allowed, folders):
    """Exactly one allowed command, whose words mean the same to the shell as they do here."""
    if not isinstance(command, str):
        raise Refused("This is not a command.")
    command = command.strip(" ")
    start = max((prefix for prefix in allowed if command == prefix or command.startswith(prefix + " ")), key=len, default=None)
    if start is None:
        raise Refused("Only the commands named in the rules of this run are allowed.")
    text, words, at = command[len(start):], [], 0
    plain = text
    for folder in folders:  # a folder may be called R&D; the check of the words below keeps it in quotation marks
        if not re.search("[$`]", str(folder)):
            plain = plain.replace(Path(folder).as_posix(), "")
    # The second group: quotation marks and spaces that PowerShell reads like the plain ones.
    if re.search("[;&|<>$`]", plain) or any(not c.isprintable() or c in "\u2018\u2019\u201a\u201b\u201c\u201d\u201e" or c.isspace() and c != " " for c in text):
        raise Refused("A command may not contain ; & | < > $ ` or a line break, not even in quotation marks. Write such text into a file and use --body-file.")
    if os.name != "nt" and "\\" in text:
        raise Refused("A command may not contain a backslash.")
    while at < len(text.rstrip(" ")):
        word = WORD.match(text, at)
        if not word:
            raise Refused('Write options as --name value, and put a value with other characters than letters, digits and _ . / \\ : - in "quotation marks".')
        quoted = word[1] or word[2]
        if quoted and (quoted.startswith("-") or quoted.endswith("\\")):
            raise Refused("A quoted value may not start with - or end with a backslash.")
        words.append(quoted or word[3])
        at = word.end()
    for option, value in zip(words, [*words[1:], ""]):
        # The log tool also takes the beginning of an option for the whole one.
        if not option.startswith("--") or option == "--body":
            continue
        if "--state-dir".startswith(option):
            if value in ("", ".", "..") or re.search(r"[\\/:]", value):
                raise Refused("--state-dir has to be the name of the log folder.")
        elif "--root".startswith(option) or "--body-file".startswith(option):
            if inside(real_path(value), folders) is None:
                raise Refused(f"{option} has to name a place in your folders, as an absolute path.")


# The answers to agy's questions

CUSTOM = {".git", ".agents", ".agent", "_agents", "_agent", ".gemini"}  # what is in there can start programs later
KNOWN = dict(
    read_file={"Path", "StartLine", "EndLine", "ByteOffset", "AudioOptions", "DocumentOptions", "ImageOptions", "SpreadsheetOptions", "VideoOptions"},
    write_file={"Path", "Content", "Append", "Overwrite"}, edit_file={"Path", "Target", "Replacement", "Edits"},
    run_command={"CommandLine", "WaitMsBeforeAsync", "NotificationTimeoutSeconds", "IsDaemon", "toolSummary"},
    call_mcp_tool={"ServerName", "ToolName", "Arguments"})


class Guard:
    """Decides on each tool call of one run, and watches that agy asks at all."""

    def __init__(self, request, home, offered):
        self.request, self.home, self.offered = request, home, {server.name: server for server in offered}
        self.reads, self.edits, self.session = readable(request), [], None
        self.commands = []
        if request.permission_profile == "member":
            self.edits = list(request.owned_paths)
            relative = handoff_commands([])  # agy's commands do not start in the project, so these find nothing
            self.commands = [*mas_commands(), *(command for command in handoff_commands(request.handoff_paths) if command not in relative)]
        self.allowed, self.refused, self.announced = set(), [], set()

    def allows(self, call):
        name, given = call.get("name"), call.get("rawInput")
        try:
            if name not in KNOWN:
                raise Refused("This tool is not available here.")
            if not isinstance(given, dict) or call.get("args", given) != given:
                raise Refused("MAS does not understand this call.")
            if unknown := given.keys() - KNOWN[name]:
                raise Refused(f"MAS does not allow {', '.join(sorted(map(str, unknown)))} here.")
            getattr(self, name)(given)
        except Refused as error:
            subject = next((given[key] for key in ("Path", "CommandLine", "ToolName") if isinstance(given, dict) and key in given), "")
            self.refused.append(f"{name} {str(subject)[:300]}: {error}")
            return False
        self.allowed.add(str(call.get("toolCallId")))
        return True

    def read_file(self, given):
        path = real_path(given.get("Path"))
        own = [self.home / "antigravity-cli/mcp" / name for name in self.offered]  # how to use a tool of a server
        if self.session:
            own.append(self.home / "antigravity-cli/brain" / self.session)  # long results of this conversation
        if inside(path, [*self.reads, *own]) is None:
            raise Refused("You may read only in your folders.")

    def write_file(self, given):
        if not self.edits:
            raise Refused("You may not change files in this run.")
        below = inside(real_path(given.get("Path")), self.edits)
        if below is None:
            raise Refused("You may change files only in the places you own.")
        if any(part.casefold() in CUSTOM for part in below.parts):
            raise Refused("Agents do not change the settings of git or of other tools.")

    edit_file = write_file

    def run_command(self, given):
        if not self.commands:
            raise Refused("You may not start commands in this run.")
        if given.get("IsDaemon", False) is not False:
            raise Refused("A command may not stay in the background.")
        wait = given.get("WaitMsBeforeAsync")
        if type(wait) is not int or wait < 5000:
            raise Refused("Set WaitMsBeforeAsync to 10000, so that you see the result of the command.")
        check_command(given.get("CommandLine"), self.commands, self.reads)

    def call_mcp_tool(self, given):
        server = self.offered.get(given.get("ServerName")) if isinstance(given.get("ServerName"), str) else None
        if server is None or server.tools is not None and given.get("ToolName") not in server.tools:
            raise Refused("The Owner did not choose this tool for you.")

    def watch(self, update):
        """agy reports every tool call. One that worked must have been allowed here."""
        kind = update.get("sessionUpdate")
        if kind == "available_commands_update":
            self.announced = {str(command.get("name")) for command in update.get("availableCommands") or [] if isinstance(command, dict)}
        elif kind in ("tool_call", "tool_call_update") and update.get("status") == "completed":
            if update.get("name") not in UNASKED and str(update.get("toolCallId")) not in self.allowed:
                raise AdapterError(f"tool_not_allowed: agy used {str(update.get('name'))[:60]} without the permission of MAS, so MAS stopped the run. "
                                   "This agy version may not be supported yet.", uncertain=True)


# What the model reads

def rules(request, guard, offered, home):
    """The start of a message: what counts for this run. The agent definition of an old conversation never changes."""
    new, lines = request.session_id is None, []
    if request.smoke:
        return ""
    if request.permission_profile == "read_only":
        return f"The opened folder is {Path(request.cwd).as_posix()}\n\n" if new else ""
    listed = lambda paths: "".join(f"\n- {Path(path).as_posix()}" for path in paths)
    lines += ["MAS RULES FOR THIS RUN", f"Your working folder is {Path(request.cwd).as_posix()}", "You may read in:" + listed(guard.reads)]
    if guard.edits:
        lines.append(f"You may change and create files only in the places you own:{listed(guard.edits)}\nBut never in {', '.join(sorted(CUSTOM))}.")
    else:
        lines.append("You may not change files.")
    if guard.commands:
        lines.append(
            "You may start only these commands. They start in a folder of MAS, not in the project. So write them exactly like this, with absolute "
            "paths, also where the task shows a shorter form. Never use ; & | < > $ or ` in them.\n- mas call AGENT --thread ID --note \"TEXT\""
            + "".join(f"\n- {reply_command(path)} reply ID --frm YOUR_NAME --body-file \"ABSOLUTE_PATH/reply.md\" --status answered" for path in request.handoff_paths))
    else:
        lines.append("You may not start commands. So give your result in your last message.")
    for server in offered:
        if server.name != FILES:
            folder = home / "antigravity-cli/mcp" / server.name
            names = server.tools if server.tools is not None else sorted(path.stem for path in folder.glob("*.json"))
            lines.append(f"With call_mcp_tool you may also use the MCP server {server.name}. Its tools: {', '.join(names)}. "
                         f"Before the first use of a tool, read its description in {folder.as_posix()}/TOOL.json")
    if new:
        lines += [f"Instructions of this project, from {path.as_posix()}:\n\n{text}" for path, text in project_notes(request.project_root, request.cwd)]
    return "\n\n".join([*lines, "THE TASK"]) + "\n\n"


def reply_command(path):
    """How this MAS writes in a log from any folder."""
    path = Path(path)
    root, state = path.parent.parent.as_posix(), path.parent.name
    start = "mas handoff" if "mas handoff" in mas_commands() else f'uv run --no-project "{path.as_posix()}"'
    return f'{start} --root "{root}"' + (f' --state-dir "{state}"' if state != ".handoff" else "")


def message(text):
    """agy takes a message that starts with / as a command of its own."""
    return "The Owner writes:\n" + text if text.lstrip().startswith("/") else text


# agy's settings, as MAS writes them

def keep(path, text):
    """A file with a fixed name that parallel runs share. It is only written when it differs."""
    data = text.encode("utf-8")
    for last in (False, False, False, True):
        try:
            if path.is_file() and path.read_bytes() == data:
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            fresh = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            fresh.write_bytes(data)
            os.replace(fresh, path)
            return
        except OSError:  # another agy reads it just now
            if last:
                raise AdapterError("unsupported_configuration: MAS could not write its settings for agy. Nothing was sent.") from None
            time.sleep(0.05)


def definition(name, tools, text):
    return "\n".join(["---", f"name: {name}", "description: Agent of MAS", "excludeDefaultComponents: true", "subagent: false", "mainAgent: true",
                      'commandExecutionPolicy: "off"', "tools:" if tools else "tools: []", *(f"  - {tool}" for tool in tools), "---", "", text])


def prepare(state_dir, kind):
    """The Gemini folder of MAS for this kind of login, and the working folder of all its runs."""
    home = own_folder(state_dir, "agy") / ("api-key" if kind == "api_key" else "sign-in")
    work = home / "work"
    settings = dict(agentMode="", toolPermission="strict", allowNonWorkspaceAccess=False, useG1Credits=False,
                    permissions=dict(allow=[], deny=[], ask=ASKED), trustedWorkspaces=[str(work)])
    if kind == "api_key":
        settings["modelProvider"] = "gemini"
    keep(home / "antigravity-cli/settings.json", json.dumps(settings, indent=1))
    keep(home / "config/mcp_config.json", '{"mcpServers": {}}')
    for name, tools, text in (("mas-agent", AGENT, WORKER), ("mas-chat", READER, CHAT), ("mas-smoke", (), SMOKE)):
        keep(home / "config/agents" / (name + ".md"), definition(name, tools, text))
    keep(work / ".git/HEAD", "ref: refs/heads/main\n")
    return home, work


def onboarding(home):
    """An Owner who has finished agy's first pages does not see them again in a terminal of MAS."""
    try:
        text = (Path.home() / ".gemini/antigravity-cli/cache/onboarding.json").read_text(encoding="utf-8")
        if json.loads(text).get("onboardingComplete") is True:
            keep(home / "antigravity-cli/cache/onboarding.json", text)
    except (OSError, ValueError, AttributeError):
        pass


class AgyAdapter(Adapter):
    def __init__(self, command=None):
        super().__init__("agy", command)

    def place(self, request):
        return prepare(request.state_dir, (request.login or sign_in("agy")).kind)

    def folder(self, request):
        return self.place(request)[1]

    def agy_argv(self, request, candidate, interactive):
        home, _ = self.place(request)
        if interactive:
            onboarding(home)
            return ["--gemini_dir", home, "--no-server", "--conversation", request.session_id, "--model", request.model]
        name = "mas-smoke" if request.smoke else "mas-chat" if request.permission_profile == "read_only" else "mas-agent"
        return ["acp", "--process-per-session", "--gemini-dir", home, "--log-file", os.devnull, "--agent", name]

    def environment(self, request, extra=None):
        return {**super().environment(request, extra), "MODEL_ROUTER": "off", "AGY_CLI_DISABLE_AUTO_UPDATE": "1"}

    async def open(self, turn):
        """Start or continue the conversation and check it. No model is asked yet."""
        request, offered = turn.request, servers(turn.request)
        home, work = self.place(request)
        guard = Guard(request, home, offered)

        def heard(update):
            guard.watch(update)
            if update.get("sessionUpdate") == "usage_update":
                turn.used(update, final=False)

        client = Client(turn, on_permission=guard.allows, on_update=heard)
        turn.longest = 8000  # agy sends the content of each file it writes about ten times
        try:
            async with asyncio.timeout(OPEN_SECONDS):
                answer = await client.call("initialize", protocolVersion=VERSION, clientInfo=dict(name="mas", version="1"), clientCapabilities=dict(
                    fs=dict(readTextFile=False, writeTextFile=False), terminal=False))
                if answer.get("protocolVersion") != VERSION:
                    raise AdapterError("unsupported_configuration: This agy speaks another version of its protocol. Nothing was sent.")
                place = dict(cwd=str(work), mcpServers=[server.entry for server in offered])
                opened = await (client.call("session/resume", sessionId=request.session_id, **place) if request.session_id
                                else client.call("session/new", **place))
                session = opened.get("sessionId", request.session_id)
                if not valid_session("agy", session):
                    raise AdapterError("invalid_session_id")
                if request.session_id and session != request.session_id:
                    raise AdapterError("session_mismatch")
                client.session = guard.session = session
                turn.login = await self.login(turn, opened)
                await client.call("session/set_mode", sessionId=session, modeId="default")
                await client.until(lambda: guard.announced)  # agy sends them on its own, right after the start
                if guard.announced & FOREIGN:
                    raise AdapterError("unsupported_configuration: agy did not start with the limits that MAS set. Nothing was sent.")
                await self.choose(client, request)
        except AcpError as error:
            if error.code == -32000 or "authentication required" in error.message.lower():
                raise self.no_login(request.login) from None
            if request.session_id:
                raise AdapterError("invalid_session_id: The session was not found in agy, or it could not continue it. Nothing was sent.") from None
            raise AdapterError(f"unsupported_configuration: agy could not start the conversation: {error.message[:300]} Nothing was sent.") from None
        except TimeoutError:
            raise AdapterError("process_failed: agy did not answer in time. Nothing was sent.") from None
        return client, guard, offered, home

    async def choose(self, client, request):
        try:
            if request.model:
                await client.call("session/set_model", sessionId=client.session, modelId=request.model)
        except AcpError:
            raise AdapterError(f"unsupported_configuration: agy does not offer the model {request.model[:100]}. Nothing was sent.") from None
        try:
            if request.effort:
                await client.call("session/set_config_option", sessionId=client.session, configId="thought_level", value=request.effort)
        except AcpError:
            raise AdapterError(f"unsupported_configuration: agy does not offer the effort {request.effort[:40]} for {request.model[:100]}. Nothing was sent.") from None

    def no_login(self, login):
        if login.kind == "api_key":
            return unclear("agy would not use the API key of this connection.")
        return AdapterError("sign_in_needed: agy is not signed in. Sign in on the Connections page. Nothing was sent.")

    async def login(self, turn, opened):
        """agy names the subscription of a signed-in account. With a key it names none."""
        tier = opened
        for name in ("_meta", "antigravity", "tier"):
            tier = tier.get(name) if isinstance(tier, dict) else None
        login = turn.request.login
        if login.kind == "api_key":
            if tier:
                raise unclear("agy would use your Google subscription instead of the API key of this connection.")
            return login.key_text
        if isinstance(tier, dict) and tier.get("name"):
            return str(tier["name"])[:100]
        # Its status command answers for the same folder and environment: 0 for a sign-in, 2 for a key.
        home, work = self.place(turn.request)
        answer = await ask([*self.command, "--gemini_dir", str(home), "--no-server", "usage", "--json"], self.environment(turn.request), work, 30)
        if answer and answer[0] == 0:
            return "Google account"
        if answer and "sign in" in "".join(answer[1:]).lower():
            raise self.no_login(login)
        raise unclear("agy did not say that it would use your Google subscription.")

    async def check_login(self, login, *, state_dir, cwd=None):
        """Open an empty conversation, as a run does, and let it go without a question."""
        if not self.command:
            raise AdapterError("not_installed: MAS did not find this CLI on this computer.")
        request = Request(model="check", cwd=cwd or own_folder(state_dir, "checks"), login=login, state_dir=state_dir, smoke=True)
        turn = Turn(self.harness, request, None, [], lambda _: None, lambda *_: None, None)
        argv = self.argv(request)
        request.model = ""  # nothing to choose: the conversation ends here
        turn.process = await asyncio.create_subprocess_exec(
            *argv, env=self.environment(request), cwd=self.folder(request), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=2 * MAX_LINE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            await self.open(turn)
            return turn.login
        finally:
            turn.close_input()
            try:
                await asyncio.wait_for(turn.process.wait(), 5)
            except TimeoutError:
                turn.process.kill()
                await turn.process.wait()

    async def converse(self, turn, prompt):
        client, guard, offered, home = await self.open(turn)
        text = message(rules(turn.request, guard, offered, home) + prompt)
        turn.sent = True
        turn.session(client.session)
        for _ in range(MAX_REFUSED_STEPS):
            guard.refused.clear()
            try:
                answer = await client.call("session/prompt", sessionId=client.session, prompt=[dict(type="text", text=text)])
            except AcpError:
                turn.error = "provider_error"
                break
            turn.used(answer.get("usage"))
            if answer.get("stopReason") not in ("end_turn", "max_tokens") or not answer.get("usage"):
                turn.error = "provider_error"  # a failed model request ends the turn too, but without a count of tokens
                break
            if not guard.refused:
                break
            # agy ends the turn when a call is refused. The agent learns why and goes on.
            text = ("MAS refused:\n" + "".join(f"- {entry}\n" for entry in guard.refused) + "\nNothing of this was done. Other calls of the same step may have "
                    "been cancelled too: check, and repeat what you still need. Go on with your task within the rules. If something is not possible, say so at the end.")
        else:
            turn.error = "too_many_refusals: The agent kept asking for things it is not allowed to do, so MAS ended the run."
        turn.terminal = True
        turn.close_input()
        async for _ in client.events:
            pass
