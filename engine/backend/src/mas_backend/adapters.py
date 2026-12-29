"""Headless Claude, Codex and OpenCode runs. No shell, no session guessing, no second try.

Every run is closed (closed_runs.py): it reads nothing that the project folder brings along.
Before anything is sent, the CLI has to name the login it would use (logins.py).
Protocols: https://code.claude.com/docs/en/cli-reference,
https://learn.chatgpt.com/docs/non-interactive-mode, https://opencode.ai/docs/cli
"""

import asyncio
import codecs
from collections.abc import Sequence
from dataclasses import dataclass
import json
import os
import re
from pathlib import Path
import signal
import subprocess
import tempfile
import uuid

from .closed_runs import (NO_SERVERS, claude_notes, claude_options, codex_options, codex_terminal_options, own_folder,
                          write_once)
from .connections import Login, sign_in
from .guard_paths import claude_member_rules, write_claude_settings
from .logins import (AdapterError, claude_gate, claude_message, codex_login, codex_servers, login_environment,
                     opencode_login)
from .mcp_options import ChosenServer, claude_rules, claude_servers, codex_servers as codex_server_options, run_environment, secrets_of
from .programs import agent_path, find
from .usage import plus, quota, read

STREAM = ["--print", "--verbose", "--input-format", "stream-json", "--output-format", "stream-json"]
HARNESSES = ("claude", "codex", "agy", "opencode")  # the CLIs that MAS runs
MAX_LINE, MAX_OUTPUT = 1024 * 1024, 8 * 1024 * 1024
# What each installed CLI must offer before MAS uses it: arguments of its help, options named there.
NEEDED = dict(
    claude=[(["--help"], ("--session-id", "--resume", "--input-format", "--output-format", "--permission-prompts", "--name",
                          "--strict-mcp-config", "--mcp-config", "--setting-sources", "--append-system-prompt"))],
    codex=[(["exec", "--help"], ("--json", "--sandbox", "--model", "--ignore-user-config", "--disable", "--no-subagents", "--effort", "--web-search")),
           (["exec", "resume", "--help"], ("SESSION_ID", "--json"))],
    opencode=[(["run", "--help"], ("--format", "--model", "--session", "--agent", "--pure", "--title"))],
    agy=[(["--help"], ("--conversation", "--no-server", "--model")),
         (["acp", "--help"], ("--process-per-session", "--gemini-dir", "--agent", "--log-file"))],
)


@dataclass
class Outcome:
    exit_code: int | None
    session_id: str | None
    reason: str | None = None
    cancelled: bool = False
    uncertain: bool = False
    login: str | None = None  # what the CLI said it would use, for example "Claude Max"
    model: str | None = None  # as the CLI named it
    usage: dict | None = None  # as the CLI reported it, see usage.py: in a continued session it may be the whole session
    quota: dict | None = None  # what it said about the limits of the subscription


@dataclass
class Request:
    """One run or terminal, without its prompt."""
    model: str = ""
    cwd: Path | None = None
    session_id: str | None = None
    effort: str | None = None
    permission_profile: str = "default"  # or member, or read_only: a chat that reads its folder
    login: Login | None = None  # None: the CLI's own sign-in
    owned_paths: Sequence[Path] = ()
    handoff_paths: Sequence[Path] = ()
    project_root: Path | None = None
    session_label: str | None = None
    state_dir: Path | None = None  # MAS's own folder, for the files a CLI has to read
    smoke: bool = False  # no tools at all
    keep_session: bool = True
    hidden_servers: Sequence[str] = ()  # MCP servers of the Owner's Codex settings, switched off in a terminal
    servers: Sequence[ChosenServer] = ()  # the MCP servers of this agent, with their secrets


def installed_adapters():
    from .agy import AgyAdapter  # it builds on this module
    return {harness: AgyAdapter() if harness == "agy" else Adapter(harness) for harness in HARNESSES}


def executable(harness):
    """The CLI's own program, never the shell wrapper npm makes for it."""
    return find(harness)


# Everything else stays outside: no key, no token, no address of a provider, no setting of a parent CLI.
KEPT = set("""PATH PATHEXT SYSTEMROOT SYSTEMDRIVE WINDIR COMSPEC TEMP TMP HOME USERPROFILE APPDATA LOCALAPPDATA
    PROGRAMFILES PROGRAMFILES(X86) PROGRAMDATA USERNAME USERDOMAIN LANG LC_ALL CLAUDE_CONFIG_DIR CODEX_HOME
    OS PROCESSOR_ARCHITECTURE NUMBER_OF_PROCESSORS COMPUTERNAME PROGRAMW6432 COMMONPROGRAMFILES COMMONPROGRAMFILES(X86)
    HOMEDRIVE HOMEPATH ALLUSERSPROFILE CLAUDE_CODE_GIT_BASH_PATH
    XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME HTTPS_PROXY HTTP_PROXY NO_PROXY SSL_CERT_FILE NODE_EXTRA_CA_CERTS""".split())


def clean_environment(extra=None):
    """What a run may see. The key of its own connection is added by the adapter, and only that one."""
    env = {k: v for k, v in os.environ.items() if k.upper() in KEPT}
    # Windows would otherwise prefer a git.exe or git.bat that lies in the project folder.
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", NoDefaultCurrentDirectoryInExePath="1")
    if extra:
        env.update(extra)
    path_key = next((key for key in env if key.upper() == "PATH"), "PATH")
    env["PATH"] = agent_path(env.pop(path_key, ""))
    return env


def uv_cache(cwd, harness):
    """In the project, but Codex protects .agents against its own commands. It may write in the folder for temporary files."""
    return str(Path(tempfile.gettempdir()) / "mas-uv-cache" if harness == "codex" else Path(cwd) / ".agents/mas/uv-cache")


def valid_session(harness, value):
    if not isinstance(value, str):
        return False
    if harness == "opencode":
        return re.fullmatch(r"ses_[A-Za-z0-9]{1,120}", value) is not None
    if harness == "agy":  # it would take another spelling and then use that one
        return re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", value) is not None
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


class OwnedTree:
    """Hold an OS job/process group for exactly this spawned process tree."""

    def __init__(self, process):
        self.process = process
        self.job = None
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes as w

            class Basic(ctypes.Structure):
                _fields_ = [
                    ("process_time", ctypes.c_longlong),
                    ("job_time", ctypes.c_longlong),
                    ("flags", w.DWORD),
                    ("min_ws", ctypes.c_size_t),
                    ("max_ws", ctypes.c_size_t),
                    ("active", w.DWORD),
                    ("affinity", ctypes.c_size_t),
                    ("priority", w.DWORD),
                    ("scheduling", w.DWORD),
                ]

            class Counters(ctypes.Structure):
                _fields_ = [
                    (n, ctypes.c_ulonglong)
                    for n in (
                        "read_ops",
                        "write_ops",
                        "other_ops",
                        "read_bytes",
                        "write_bytes",
                        "other_bytes",
                    )
                ]

            class Extended(ctypes.Structure):
                _fields_ = [
                    ("basic", Basic),
                    ("io", Counters),
                    ("process_memory", ctypes.c_size_t),
                    ("job_memory", ctypes.c_size_t),
                    ("peak_process", ctypes.c_size_t),
                    ("peak_job", ctypes.c_size_t),
                ]

            self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
            self.kernel.CreateJobObjectW.restype = w.HANDLE
            self.kernel.SetInformationJobObject.argtypes = [
                w.HANDLE,
                ctypes.c_int,
                ctypes.c_void_p,
                w.DWORD,
            ]
            self.kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
            self.kernel.OpenProcess.restype = w.HANDLE
            self.kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
            self.kernel.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
            self.kernel.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
            self.kernel.CloseHandle.argtypes = [w.HANDLE]
            job = self.kernel.CreateJobObjectW(None, None)
            limits = Extended()
            limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            handle = self.kernel.OpenProcess(0x1000 | 0x0100 | 0x0001, False, process.pid)
            ok = (
                job
                and handle
                and self.kernel.SetInformationJobObject(
                    job, 9, ctypes.byref(limits), ctypes.sizeof(limits)
                )
            )
            code = w.DWORD(259)  # STILL_ACTIVE
            # Windows takes no process into a job that has already ended. Then there is nothing to hold, and what it said counts.
            ok = ok and (self.kernel.AssignProcessToJobObject(job, handle)
                         or self.kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259)
            if handle:
                self.kernel.CloseHandle(handle)
            if not ok:
                if job:
                    self.kernel.CloseHandle(job)
                raise AdapterError("process_tree_unavailable", uncertain=True)
            self.job = job

    async def stop(self):
        if self.process.stdin:
            self.process.stdin.close()
        if os.name == "nt":
            # No interactive console is owned for print-mode children. EOF is
            # the graceful attempt; then terminate this held job only.
            try:
                await asyncio.wait_for(self.process.wait(), 0.3)
            except asyncio.TimeoutError:
                self.kernel.TerminateJobObject(self.job, 130)
        else:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(self.process.wait(), 0.3)
            except asyncio.TimeoutError:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        await asyncio.wait_for(self.process.wait(), 5)

    def close(self):
        if self.job:
            self.kernel.CloseHandle(self.job)
            self.job = None
        elif os.name != "nt":
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def shortened(value, longest):
    if isinstance(value, dict):
        return {name: shortened(item, longest) for name, item in value.items()}
    if isinstance(value, list):
        return [shortened(item, longest) for item in value]
    if isinstance(value, str) and len(value) > longest:
        return f"{value[:longest]}... ({len(value)} characters)"
    return value


class Turn:
    """One supervised process: what it says, which session it is and how it ended."""

    def __init__(self, harness, request, candidate, secrets, on_session, on_output, on_event):
        self.harness, self.request, self.wanted = harness, request, request.session_id or candidate
        self.secrets, self.on_session, self.on_output, self.on_event = secrets, on_session, on_output, on_event
        self.process = self.observed = self.error = self.login = None
        self.model = self.usage = self.finished = None
        self.quota = {}
        self.sent = False  # the prompt left MAS
        self.terminal = False  # the CLI reported the end of its answer
        self.longest = None  # a CLI that repeats whole files in its events gets them recorded in short
        self.total = 0

    def redact(self, text):
        for secret in self.secrets:
            text = text.replace(secret, "[redacted]")
        return text

    def output(self, stream, text):
        self.total += len(text.encode("utf-8"))
        if self.total > MAX_OUTPUT:
            raise AdapterError("output_limit")
        for start in range(0, len(text), 4096):
            self.on_output(stream, text[start : start + 4096])

    def used(self, value, final=True):
        """Add one report of the CLI: some make one for each step. The next report replaces one that is not final."""
        if found := read(self.harness, value):
            self.usage = plus(self.finished, found)
        if final:
            self.finished = self.usage

    def session(self, found):
        """Take the session ID the CLI reports. Another one than expected ends the run."""
        if not valid_session(self.harness, found):
            raise AdapterError("invalid_session_id", uncertain=True)
        if found != (self.observed or self.wanted or found):
            raise AdapterError("session_mismatch", uncertain=True)
        if self.observed is None:
            self.observed = found
            self.on_session(found)

    async def write(self, data):
        self.process.stdin.write(data)
        await asyncio.wait_for(self.process.stdin.drain(), 10)

    async def send(self, value):
        await self.write((json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8"))

    def close_input(self):
        self.process.stdin.close()

    async def events(self):
        """The JSON objects of standard output, one per line, without secrets."""
        while True:
            try:
                raw = await self.process.stdout.readline()
            except ValueError:  # longer than the stream's own limit
                raise AdapterError("protocol_line_limit") from None
            if not raw:
                return
            if len(raw) > MAX_LINE:
                raise AdapterError("protocol_line_limit")
            try:
                text = self.redact(raw.decode("utf-8"))
                event = json.loads(text)
                if not isinstance(event, dict):
                    raise ValueError()
            except (ValueError, UnicodeError):
                raise AdapterError("invalid_structured_output", uncertain=True) from None
            if self.on_event:
                self.on_event(event)
            if self.longest is not None and len(text) > self.longest:
                text = json.dumps(shortened(event, self.longest), ensure_ascii=False) + "\n"
            self.output("stdout", text)
            yield event

    async def read_errors(self):
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        pending = ""
        while raw := await self.process.stderr.read(4096):
            pending += decoder.decode(raw)
            # Keep the unfinished line, so a secret split between two writes is still found.
            if "\n" in pending:
                last = pending.rfind("\n") + 1
                self.output("stderr", self.redact(pending[:last]))
                pending = pending[last:]
            if len(pending) > 65536:
                raise AdapterError("stderr_line_limit")
        pending += decoder.decode(b"", final=True)
        if pending:
            self.output("stderr", self.redact(pending))


class Interrupted(Exception):
    """The Owner's Stop or the time limit."""


class Adapter:
    def __init__(self, harness, command=None):
        self.harness = harness
        native = executable(harness) if command is None else None
        self.command = list(command) if command is not None else [native] if native else []

    def probe(self):
        """Version and options of the installed CLI. Never starts a model."""
        if not self.command:
            return None, "Executable not found."
        try:
            options = dict(capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
                           env=clean_environment(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            version = subprocess.run([*self.command, "--version"], **options)
            for arguments, needed in NEEDED[self.harness]:
                shown = subprocess.run([*self.command, *arguments], **options)
                text = shown.stdout + (shown.stderr if self.harness in ("opencode", "agy") else "")
                missing = [name for name in needed if name not in text]
                if version.returncode or shown.returncode or missing:
                    return None, "The installed version does not offer what MAS needs" + (f": {', '.join(missing)}." if missing else ".")
            return version.stdout.strip().splitlines()[0][:100], None
        except (OSError, subprocess.TimeoutExpired, IndexError):
            return None, "Executable probe failed or timed out."

    def argv(self, request, candidate=None, interactive=False):
        if (request.permission_profile not in ("default", "member", "read_only") or not self.command
                or not request.model or request.model.startswith("-")
                or request.servers and (request.smoke or request.permission_profile == "read_only")):
            raise AdapterError("unsupported_configuration")
        if request.session_id and not valid_session(self.harness, request.session_id):
            raise AdapterError("invalid_session_id", uncertain=True)
        args = getattr(self, self.harness + "_argv")(request, candidate, interactive)
        if os.name == "nt" and len(subprocess.list2cmdline(map(str, args))) > 30000:
            raise AdapterError("command_too_long")
        return [*self.command, *map(str, args)]

    def claude_argv(self, request, candidate, interactive):
        args = ([] if interactive else STREAM) + [
            "--model", request.model, "--permission-mode", "manual", "--permission-prompts", "none", "--disallowedTools", "Agent,Task"]
        args += ["--resume", request.session_id] if request.session_id else ["--session-id", candidate] if candidate else []
        if request.session_label and not request.session_id:
            args += ["--name", request.session_label]
        if request.effort:
            args += ["--effort", request.effort]
        if not request.keep_session:
            args += ["--no-session-persistence"]
        if request.smoke:
            return args + ["--tools", "", *claude_options("")]
        if request.permission_profile == "read_only":
            return args + ["--tools", "Read,Glob,Grep", "--include-partial-messages", *claude_options("")]
        allow, deny = [], []
        if request.permission_profile == "member":
            allow, deny = claude_member_rules(request.owned_paths, request.handoff_paths, request.cwd)
        if allow or request.servers:
            chosen, hidden = claude_rules(request.servers)
            args += ["--settings", write_claude_settings([*allow, *chosen], [*deny, *hidden], request.state_dir)]
        servers = (write_once(own_folder(request.state_dir, "claude-servers"), ".json", claude_servers(request.servers).encode("utf-8"))
                   if request.servers else NO_SERVERS)
        return args + claude_options("user", servers) + claude_notes(request.project_root, request.cwd, request.state_dir)

    def codex_argv(self, request, candidate, interactive):
        reads = request.smoke or request.permission_profile == "read_only"
        args = ([] if interactive else ["exec", "--json", "--skip-git-repo-check"]) + [
            "--model", request.model, "--sandbox", "read-only" if reads else "workspace-write", "-c", 'approval_policy="never"']
        args += codex_terminal_options(request.hidden_servers, request.effort) if interactive else codex_options(request.effort, bool(request.session_id))
        args += codex_server_options(request.servers, request.hidden_servers)
        if request.login and request.login.kind == "api_key":  # not for the commands that the agent runs
            args += ["-c", "shell_environment_policy.filters.CODEX_API_KEY='exclude'"]
        if reads:  # a search on the web could carry code out of the folder
            args += ["-c", "project_doc_max_bytes=0", "--web-search", "disabled"]
        elif request.permission_profile == "member":
            args += ["-c", "sandbox_workspace_write.network_access=true"]
        if request.session_id:
            args += ["resume", request.session_id]
        return args + (["-C", request.cwd] if interactive else ["-"])

    def opencode_argv(self, request, candidate, interactive):
        if not re.fullmatch(r"[^/\s]+/[^\s]+", request.model) or request.smoke:
            raise AdapterError("unsupported_configuration")
        args = ([] if interactive else ["run", "--format", "json"]) + ["--pure", "--model", request.model, "--agent", "mas"]
        if request.session_id:
            args += ["--session", request.session_id]
        elif request.session_label:
            args += ["--title", request.session_label]
        # The terminal has no such option and takes the effort from the generated settings.
        return args + (["--variant", request.effort] if request.effort and not interactive else [])

    def environment(self, request, extra=None):
        login = request.login or sign_in(self.harness)
        env = clean_environment({**login_environment(self.harness, login), **run_environment(self.harness, request.servers), **(extra or {})})
        if self.harness == "opencode":
            from .opencode import launch_environment
            try:
                env.update(launch_environment(request, login))
            except ValueError as error:
                raise AdapterError(f"unsupported_configuration: {error}") from None
        return env

    def folder(self, request):
        """Where the CLI starts."""
        return request.cwd

    async def terminal(self, request, extra):
        """Command and environment of an interactive window, as closed as a run."""
        env = self.environment(request, extra)
        if self.harness == "codex":
            request.hidden_servers = await codex_servers(self.command, env, request.cwd)
        return self.argv(request, interactive=True), env

    async def preflight(self, request, env):
        """The login check of the CLIs that cannot answer inside the run itself."""
        if self.harness == "codex":
            return await codex_login(self.command, env, request.cwd, request.login)
        if self.harness == "opencode":
            return await opencode_login(self.command, env, request.cwd, request.login)
        return None

    async def introduce(self, login, *, state_dir, cwd=None):
        """Claude only: start it, let it name its login and its models, and let it go without a question."""
        request = Request(cwd=cwd or own_folder(state_dir, "checks"), login=login, state_dir=state_dir)
        process = await asyncio.create_subprocess_exec(
            *self.command, *STREAM, "--no-session-persistence", *claude_options(""), env=self.environment(request),
            cwd=request.cwd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            limit=2 * MAX_LINE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            return await claude_gate(process, login)
        finally:
            process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), 5)
            except TimeoutError:
                process.kill()
                await process.wait()

    async def check_login(self, login, *, state_dir, cwd=None):
        """What the CLI would use right now, for example "Claude Max". Nothing is sent to a model."""
        if not self.command:
            raise AdapterError("not_installed: MAS did not find this CLI on this computer.")
        if self.harness == "claude":
            return (await self.introduce(login, state_dir=state_dir, cwd=cwd))[0]
        request = Request(cwd=cwd or own_folder(state_dir, "checks"), login=login, state_dir=state_dir)
        return await self.preflight(request, self.environment(request))

    async def converse(self, turn, prompt):
        """Hand over the prompt and follow the answer to its end."""
        if self.harness == "claude":
            turn.login, _ = await claude_gate(turn.process, turn.request.login)
        turn.sent = True
        await turn.write(claude_message(prompt) if self.harness == "claude" else prompt.encode("utf-8"))
        turn.close_input()
        async for event in turn.events():
            self.follow(turn, event)

    def follow(self, turn, event):
        kind = event.get("type")
        found = (event.get("session_id") if self.harness == "claude" else event.get("sessionID") if self.harness == "opencode"
                 else event.get("thread_id") if kind == "thread.started" else None)
        if found:
            turn.session(found)
        if self.harness == "codex":
            if kind == "turn.completed":
                turn.terminal, turn.error = True, None  # an "error" before it was only a lost connection
                turn.used(event.get("usage"))
            elif moved := re.match(r"model rerouted: \S+ -> (\S+)", str((event.get("item") or {}).get("message"))):
                turn.model = moved[1]
            elif kind in ("turn.failed", "error"):
                turn.error = "provider_error"
        elif self.harness == "opencode":
            if kind == "error":
                turn.error = "provider_error"
            elif kind == "step_start":
                turn.terminal = False
            elif kind == "step_finish":
                reason = (event.get("part") or {}).get("reason")
                turn.used((event.get("part") or {}).get("tokens"))
                turn.terminal = reason in ("stop", "length")  # a tool step is not the final answer
                if reason in ("error", "content-filter"):
                    turn.error = "provider_error"
        elif kind == "system" and event.get("subtype") == "init" and isinstance(event.get("model"), str):
            turn.model = event["model"]
        elif kind == "rate_limit_event":
            turn.quota.update(quota(event.get("rate_limit_info")))
        elif kind == "result":
            turn.terminal = True
            turn.used(event.get("usage"))
            if event.get("is_error") or event.get("subtype", "success") != "success":
                turn.error = "provider_error"

    async def run(self, request, *, prompt, timeout, cancelled, on_session, on_output, on_event=None, extra_env=None):
        """One turn. on_event gets every parsed event of the CLI, on_output the same as text."""
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        request.login = request.login or sign_in(self.harness)
        candidate = str(uuid.uuid4()) if self.harness == "claude" and request.session_id is None else None
        turn = Turn(self.harness, request, candidate, [], on_session, on_output, on_event)
        tree, jobs = None, []

        async def wait_cancel():
            while not cancelled():
                await asyncio.sleep(0.05)

        async def supervise(work):
            jobs[:] = [asyncio.create_task(work), asyncio.create_task(wait_cancel())]
            done, _ = await asyncio.wait(jobs, timeout=max(0, end - loop.time()), return_when=asyncio.FIRST_COMPLETED)
            if jobs[1] in done:
                raise Interrupted("cancelled")
            if jobs[0] not in done:
                raise Interrupted("run_timeout")
            jobs[1].cancel()
            return jobs[0].result()

        async def conversation():
            await asyncio.gather(self.converse(turn, prompt), turn.read_errors())
            return await turn.process.wait()

        def ended(reason, **more):
            return Outcome(turn.process.returncode if turn.process else None, turn.observed, reason, login=turn.login,
                           model=turn.model, usage=turn.usage, quota=turn.quota, **more)

        try:
            argv, env = self.argv(request, candidate), self.environment(request, extra_env)
            turn.secrets = [value for name, value in env.items() if len(value) > 6
                            and any(word in name.upper() for word in ("TOKEN", "API_KEY"))]
            turn.secrets += [secret for secret in [request.login.key, *secrets_of(request.servers)] if secret]
            turn.login = await supervise(self.preflight(request, env))
            turn.process = await asyncio.create_subprocess_exec(
                *argv, cwd=self.folder(request), env=env, limit=2 * MAX_LINE, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                **(dict(creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt"
                   else dict(start_new_session=True)))
            tree = OwnedTree(turn.process)
            exit_code = await supervise(conversation())
            reason = turn.error or ("process_failed" if exit_code else None)
            if turn.observed is None or not turn.terminal:
                return ended(reason or "session_or_result_missing", uncertain=turn.observed is None or not reason)
            return ended(reason)
        except Interrupted as error:
            if tree:
                await tree.stop()
            return ended(str(error), cancelled=str(error) == "cancelled")
        except AdapterError as error:
            if tree:
                await tree.stop()
            return ended(error.reason, uncertain=error.uncertain and turn.sent)
        except asyncio.CancelledError:
            if tree:
                await tree.stop()
            return ended("cancelled", cancelled=True)
        except TimeoutError:  # the CLI did not take the prompt
            if tree:
                await tree.stop()
            return ended("run_timeout")
        except OSError:
            if tree:
                await tree.stop()
            return ended("spawn_or_io_failed", uncertain=turn.sent)
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            if tree:
                tree.close()
            elif turn.process and turn.process.returncode is None:
                turn.process.kill()
                await turn.process.wait()
