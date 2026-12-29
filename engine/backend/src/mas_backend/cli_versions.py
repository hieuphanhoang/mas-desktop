"""Which installed CLI versions passed the test of closed_check.py. No agent and no chat starts with another one."""
import asyncio
from pathlib import Path

from .adapters import executable
from .closed_check import NAMES, check_cli, remove
from .common import Problem, digest, stamp

PENDING, FAILED = "cli_check_pending", "cli_check_failed"
RETRY = (30, 120, 600, 1800)  # seconds until a test that did not work out is tried again
LOOK = 60  # seconds between two looks at the program files, so that an update is tested before it is needed
# What decides how a CLI is started: with other code an old result says nothing.
SOURCES = ("adapters", "closed_check", "closed_runs", "guard_paths", "logins", "mcp_options", "opencode", "programs", "stand_in", "usage")
UNTESTED = dict(agy="There is no free test for agy yet. MAS checks before each run that nothing else would start with it, and does not start it otherwise.")


def program(command):
    """Cheap to compare before every start: the CLIs update themselves."""
    try:
        found = Path(command[0]).stat()
    except (OSError, IndexError):
        return None
    return [str(command[0]), found.st_size, found.st_mtime_ns]


class CliVersions:
    def __init__(self, store, adapters, capabilities, check=check_cli):
        self.store, self.capabilities, self.check = store, capabilities, check
        self.adapters = {harness: adapter for harness, adapter in adapters.items() if harness in NAMES}
        self.maker = digest(b"".join(Path(__file__).with_name(name + ".py").read_bytes() for name in SOURCES))
        self.changed, self.wait, self.tries = asyncio.Event(), {}, {}
        self.results = {}
        for harness in self.adapters:
            saved = store.get("cli_check", harness)
            # A failed version gets another chance whenever MAS starts.
            if saved and saved["state"] == "passed" and saved["maker"] == self.maker:
                self.results[harness] = saved
            self.look(harness)
        for harness, detail in UNTESTED.items():
            self.show(harness, dict(state="not_checked", detail=detail, checked_at=None))

    def capability(self, harness):
        return next((c for c in self.capabilities.get("adapters", []) if c["harness"] == harness), {})

    def show(self, harness, result):
        if capability := self.capability(harness):
            capability["closed_run"] = {name: result[name] for name in ("state", "detail", "checked_at")}

    def look(self, harness):
        """The result for the program as it is on the disk now. Another file needs a new test."""
        now, result = program(self.adapters[harness].command), self.results.get(harness)
        if result is None or result["program"] != now:
            result = self.results[harness] = dict(state="checking", program=now, version=None, detail="MAS tests this version before it starts agents with it.",
                                                  checked_at=None, maker=self.maker)
            self.wait.pop(harness, None)
            self.tries.pop(harness, None)
            self.changed.set()
        self.show(harness, result)
        return result

    def require(self, harness, waiting=False):
        """Raises a Problem unless this version passed. waiting: work that can stay in the queue meanwhile."""
        if harness not in self.adapters:
            return  # its adapter has checks of its own
        result = self.look(harness)
        if result["state"] == "failed":
            raise Problem(409, FAILED, self.sentence(harness, result))
        if result["state"] != "passed" and not waiting:
            raise Problem(409, PENDING, self.sentence(harness, result), retryable=True)

    def counts(self, harness):
        """What this version counts when it goes on in a session: its "run", or the whole "session". None if the test could not tell."""
        return self.results[harness].get("counts") if harness in self.results else "run"  # agy, tried by hand

    def hold(self, harness):
        """Why queued work has to wait, or None."""
        result = self.look(harness) if harness in self.adapters else None
        return self.sentence(harness, result) if result and result["state"] != "passed" else None

    def sentence(self, harness, result):
        version = result["version"] or self.capability(harness).get("version")
        name = f"{NAMES[harness]}" + (f" ({version})" if version and result["state"] == "failed" else "")
        if result["state"] == "checking":
            return f"MAS is testing this version of {name} first. That takes up to a minute; waiting work then starts by itself."
        if result["state"] == "not_checked":
            return f"MAS could not test this version of {name} yet, so it does not start it. {result['detail']} It tries again by itself."
        return (f"MAS does not start this version of {name}. In MAS's own test, {result['detail']}. Install another version of it, "
                "or update MAS. MAS tests again after each update and whenever it starts.")[:2000]

    async def run(self):
        """One CLI at a time, for as long as the engine runs."""
        await asyncio.to_thread(self.clean)
        while True:
            self.changed.clear()
            for harness in self.adapters:
                if self.look(harness)["state"] in ("checking", "not_checked") and self.wait.get(harness, 0) <= asyncio.get_running_loop().time():
                    result = self.results[harness]
                    try:
                        await self.examine(harness, result)
                    except Exception as error:  # never silently leave every agent waiting
                        self.finish(harness, result, dict(state="not_checked", detail=f"The test broke: {type(error).__name__}."))
            try:
                await asyncio.wait_for(self.changed.wait(), min([LOOK, *(max(0.1, at - asyncio.get_running_loop().time()) for at in self.wait.values())]))
            except TimeoutError:
                pass

    def clean(self):
        folder = self.folder()
        if folder.exists():  # left behind by a crash
            remove(folder)

    def folder(self):
        return Path(self.store.directory).resolve() / "cli-check"

    async def examine(self, harness, result):
        adapter, capability = self.adapters[harness], self.capability(harness)
        if program(adapter.command) is None:  # an update can move the program
            found = await asyncio.to_thread(executable, harness)
            adapter.command = [found] if found else []
        result.update(state="checking", program=program(adapter.command))
        self.show(harness, result)
        version, problem = await asyncio.to_thread(adapter.probe)
        if capability:
            capability.update(version=version, availability="unavailable" if problem else "available",
                              modes=[] if problem else ["managed", "manual"], resume=not problem, stop=not problem,
                              **(dict(reason=problem) if problem or capability.get("availability") != "available" else {}))
        if problem:
            return self.finish(harness, result, dict(state="not_checked", detail=problem))
        self.finish(harness, result, await self.check(harness, adapter.command, self.folder()), version)

    def finish(self, harness, result, found, version=None):
        if self.results[harness] is not result:
            return  # the program changed meanwhile, and this verdict is about the old one
        result.update(state=found["state"], detail=found["detail"], version=version, checked_at=stamp(), counts=found.get("counts"))
        if found["state"] == "not_checked":
            tries = self.tries[harness] = self.tries.get(harness, 0) + 1
            self.wait[harness] = asyncio.get_running_loop().time() + RETRY[min(tries, len(RETRY)) - 1]
        else:
            self.wait.pop(harness, None)
            self.store.put("cli_check", harness, result)
            self.store.db.commit()
        self.look(harness)  # shows the result, or starts over if the program changed during the test
