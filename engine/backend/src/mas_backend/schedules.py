"""Requests that MAS sends to the lead by itself, every day or every week, while it runs.

They are in the database: in the project's configuration a new time would make queued work fail. A request starts only
with the setup that the Owner approved, and a planned time that passed without MAS is never made up for."""
import asyncio
from datetime import datetime, time, timedelta, timezone
import json
from pathlib import Path
import traceback
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .common import Problem, digest, encoded, reason, stamp, token, utcnow
from .generated import ChangedSchedule, NewSchedule, Schedule, ScheduleList
from .leads import lead
from .notes import listed
from .scaffold import read_file, role_file

MOST = 10
LATE = timedelta(seconds=60)  # MAS looks every second, so by then the computer slept through the planned time
PLAN = ("text", "repeats", "weekday", "local_time")


def title_of(text):
    """The start of a request as one short line."""
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return line if len(line) <= 80 else line[:79].rstrip() + "…"


def next_time(plan, zone, after):
    """The first planned time after this one. A local time that a clock change leaves out is skipped, and one that it
    brings twice counts once."""
    at, day = time.fromisoformat(plan["local_time"]), after.astimezone(zone).date()
    while True:
        if plan["weekday"] in (None, day.isoweekday()):
            local = datetime.combine(day, at)
            planned = local.replace(tzinfo=zone).astimezone(timezone.utc)  # the first one of two
            if planned > after and planned.astimezone(zone).replace(tzinfo=None) == local:
                return planned
        day += timedelta(days=1)


class Schedules:
    def __init__(self, runtime, clock=utcnow):
        self.runtime, self.store, self.clock = runtime, runtime.store, clock
        self.since = self.looked = clock()  # MAS did not run at any time before
        self.roles = {}  # path of a role file: its times and size, and the digest of what was in it then

    async def run(self):
        while not self.runtime.closing:
            pause = 1
            try:
                self.look()
            except Exception:  # later times must not be lost without a word because of one error
                self.store.db.rollback()
                traceback.print_exc()
                pause = 30
            await asyncio.sleep(pause)

    def look(self):
        """Handles every planned time that has come."""
        now = self.clock()
        turned_back, self.since = now < self.looked, min(self.since, now)
        with self.store.lock:
            for schedule in self.store.documents("schedule"):
                if not schedule["approved"] or self.runtime.stopping:
                    continue
                if turned_back:  # the clock of this computer was ahead, so an earlier time can come first
                    schedule["next_at"] = stamp(min(datetime.fromisoformat(schedule["next_at"]), self.after(schedule, now)))
                    self.save(schedule)
                    self.store.db.commit()
                if datetime.fromisoformat(schedule["next_at"]) <= now:
                    self.handle(schedule, now)
        self.looked = now

    @staticmethod
    def after(schedule, moment):
        """The next planned time in the time zone that the Owner approved."""
        return next_time(schedule, ZoneInfo(schedule["approved"]["time_zone"]), moment)

    def handle(self, schedule, now):
        """At most one request, however many times have passed. Every time is settled by its record, also when it comes again
        because the clock was set back. The record is stored in one step with the request, so an interruption before that
        leaves a time that MAS finds as missed at the next start."""
        record, coming, passed = self.store.project(schedule["project_id"]), datetime.fromisoformat(schedule["next_at"]), []
        key = f"{schedule['project_id']}:{schedule['schedule_id']}:"
        while coming <= now:
            if not self.store.get("planned_run", key + stamp(coming)):
                passed.append(coming)
            coming = self.after(schedule, coming)
        if passed:
            planned, waiting = passed[-1], self.waiting(schedule)
            run = dict(planned_at=stamp(planned), at=stamp(now), state="sent", reason=None, missed_count=0,
                       delivery_id=waiting[0]["delivery_id"] if waiting else None)
            if self.changed(record, schedule):
                run.update(state="not_sent", reason="schedule_changed")
            elif waiting:
                run.update(state="skipped")
            elif planned < self.since or now - planned > LATE:
                run.update(state="missed", missed_count=len(passed))
            else:
                try:
                    run["delivery_id"] = self.send(record, schedule, schedule["approved"])["delivery_id"]
                except Exception as error:
                    self.store.db.rollback()
                    run.update(state="not_sent", reason=reason(error) if isinstance(error, Problem) else "supervisor_error")
            self.store.put("planned_run", key + run["planned_at"], run)
            schedule["last"] = run
        schedule["next_at"] = stamp(coming)
        self.save(schedule)
        self.store.db.commit()

    def send(self, record, schedule, approved):
        """Writes the request into a new thread for the lead and queues it, as if the Owner had sent it now."""
        agent = self.ready(record)
        receipt = self.runtime.handoff.append(record, agent["log_ids"][0], schedule["text"], target=agent["name"],
                                              title="Scheduled: " + title_of(schedule["text"]).replace("|", "/"))
        return self.runtime.deliver(schedule["project_id"], agent["id"], receipt, dict(schedule_id=schedule["schedule_id"], approved=approved))

    # What a run depends on

    def lead(self, record):
        agent_id = lead(self.store, record)["agent_id"]
        return next((a for a in record["config"]["agents"] if a["id"] == agent_id), None)

    def ready(self, record):
        """The lead, or a Problem when no request can be sent to it now."""
        agent = self.lead(record)
        if agent is None:
            raise Problem(409, "no_lead", "This project has no lead that can get requests.")
        if agent["launch_mode"] == "manual" or agent["harness"] == "relay":
            raise Problem(409, "manual_lead", f"MAS does not start {agent['name']} by itself, so a schedule cannot use it.")
        self.runtime.validate_target(record["config"]["project"]["id"], agent["id"])
        return agent

    def role(self, config, agent):
        """A digest of the file that a run of this agent starts with, or None when it cannot be read. MAS asks many times a
        second, so it reads the file only when its time or size changed. Other line ends are no change."""
        ref = role_file(agent)
        path = Path(next(f["path"] for f in config["folders"] if f["id"] == ref["folder_id"])) / ref["path"]
        try:
            about = path.stat()
            seen = (about.st_mtime_ns, about.st_ctime_ns, about.st_size, about.st_ino)
            if self.roles.get(path, (None,))[0] != seen:
                self.roles[path] = seen, digest((read_file(path) or b"").replace(b"\r\n", b"\n"))
            return self.roles[path][1]
        except (OSError, Problem):
            return None  # its run would not start either

    def parts(self, record):
        """What the Owner approves besides the request and its times: the time zone, and a digest of each other part."""
        config, runtime = record["config"], self.runtime
        project_id, agents, leader = config["project"]["id"], config["agents"], self.lead(record)

        def paid_by(agent):
            chosen = runtime.connections.agent(project_id, agent) and runtime.connections.chosen(project_id, agent)
            stored = chosen and self.store.get("connection", chosen) or {}  # nothing is stored about a sign-in
            return [chosen, *(stored.get(name) for name in ("provider", "base_url", "key_hint"))]

        values = dict(
            lead=leader and leader["id"],
            team=[[{k: v for k, v in a.items() if k not in ("harness", "model", "effort")}, runtime.mcp.choice(project_id, a)] for a in agents]
                 + [config[name] for name in ("folders", "logs", "levels", "call_policy", "guard_policy", "adapter_options")],
            model=[[a["id"], a["harness"], a["model"], a.get("effort")] for a in agents],
            connection=[[a["id"], paid_by(a)] for a in agents],
            notes=[[note["kind"], note["text"]] for note in listed(self.store, project_id) if note["active"]],
            role_files=[[a["id"], self.role(config, a)] for a in agents])
        return dict({name: digest(encoded(value)) for name, value in values.items()}, time_zone=config["project"]["timezone"])

    def approved(self, schedule):
        """The setup that counts: the one of the enabled schedule, or while a request that the Owner started from a paused one
        waits, the one that they saw then. None when nothing can start."""
        if schedule["approved"]:
            return schedule["approved"]
        last = schedule["last"] and schedule["last"]["delivery_id"]
        if last and (self.store.get("delivery", last) or {}).get("state") == "queued":
            return (self.store.get("delivery_input", last) or {}).get("approved") or {}  # {}: from version 0.2.0, which kept none
        return None

    def changed(self, record, schedule, parts=None):
        """What is no longer as the Owner approved it."""
        approved = self.approved(schedule)
        if approved is None:
            return []
        return [name for name, value in (parts or self.parts(record)).items() if approved.get(name) != value]

    @staticmethod
    def setup_id(schedule, parts):
        return digest(encoded([parts, [schedule[name] for name in PLAN]]))

    def check(self, record, schedule, setup_id):
        """The Owner decides about what the page showed, not about what came after."""
        parts = self.parts(record)
        if setup_id != self.setup_id(schedule, parts):
            raise Problem(409, "setup_changed", "The setup has changed since this page showed it. Look at it again.")
        return parts

    def behind(self, delivery):
        """The schedule that a request is from, or None."""
        ident = (self.store.get("delivery_input", delivery["delivery_id"]) or {}).get("schedule_id")
        return self.store.get("schedule", f"{delivery['project_id']}:{ident}") if ident else None

    def not_for_wake(self, project_id, agent_id):
        """The threads of requests that wait here for their turn or for the Owner, or that were taken back before they
        started. Something that the Owner sent into such a thread later counts again."""
        latest = {(d["thread_ref"]["log_id"], d["thread_ref"]["thread_id"]): d
                  for d in self.runtime.calls(project_id, agent_id) if d["thread_ref"]}
        return {thread for thread, d in latest.items() if (d["state"] == "queued" or d["state"] == "cancelled" and not d["run_id"])
                and (self.store.get("delivery_input", d["delivery_id"]) or {}).get("schedule_id")}

    def waiting(self, schedule):
        """Its requests that have not started."""
        return [d for d in self.runtime.calls(schedule["project_id"]) if d["state"] == "queued"
                and (self.store.get("delivery_input", d["delivery_id"]) or {}).get("schedule_id") == schedule["schedule_id"]]

    def undecided(self, schedule):
        """Its last planned time passed without a request, and the Owner has not enabled it again since."""
        last = schedule["last"]
        return bool(schedule["approved"] and last and last["state"] in ("missed", "not_sent") and last["planned_at"] != schedule["known"])

    # What the Owner sees

    def of(self, project_id):
        return sorted(self.store.documents_of("schedule", project_id + ":"), key=lambda s: s["created_at"])

    def find(self, project_id, schedule_id):
        record, schedule = self.store.project(project_id), self.store.get("schedule", f"{project_id}:{schedule_id}")
        if schedule is None:
            raise Problem(404, "not_found", "This schedule does not exist any more.")
        return record, schedule

    def view(self, record, schedule, parts=None):
        parts = parts or self.parts(record)
        changed, zone, last = self.changed(record, schedule, parts), record["config"]["project"]["timezone"], schedule["last"]
        state = "paused" if not schedule["approved"] else "changed" if changed else "enabled"
        return dict({name: schedule[name] for name in ("schedule_id", "project_id", *PLAN, "created_at", "updated_at")},
                    title=title_of(schedule["text"]), time_zone=zone, state=state, changed=changed,
                    next_run_at=schedule["next_at"] if state == "enabled" else stamp(next_time(schedule, ZoneInfo(zone), self.clock())),
                    setup_id=self.setup_id(schedule, parts),
                    last_run=last and dict({name: value for name, value in last.items() if name != "delivery_id"},
                                           delivery=self.store.get("delivery", last["delivery_id"] or "")))

    def views(self, record):
        """The schedules of a project, each as it is stored and as the Owner sees it."""
        saved = self.of(record["config"]["project"]["id"])
        parts = saved and self.parts(record)
        return [(schedule, self.view(record, schedule, parts)) for schedule in saved]

    def setup(self, record):
        """What a request meets if it is sent now."""
        project_id, agent, problem = record["config"]["project"]["id"], self.lead(record), None
        try:
            self.ready(record)
        except Problem as error:
            problem = reason(error)
        paid = agent and self.runtime.connections.agent(project_id, agent)
        return dict(agent_id=agent and agent["id"], name=agent and agent["name"], harness=agent and agent["harness"],
                    model=agent and agent["model"], effort=agent and agent.get("effort"),
                    connection=paid and {name: paid[name] for name in ("connection_id", "name", "kind")},
                    notes=[note for note in listed(self.store, project_id) if note["active"]], problem=problem)

    def next_run(self):
        """The next planned time of all enabled schedules."""
        coming = []
        for record in self.store.projects():
            project, schedules = record["config"]["project"], self.of(record["config"]["project"]["id"])
            coming += [dict(project_id=project["id"], project_name=project["name"], schedule_id=s["schedule_id"],
                            title=title_of(s["text"]), planned_at=s["next_at"])
                       for s in schedules if s["approved"] and not self.changed(record, s)]
        return min(coming, key=lambda run: run["planned_at"], default=None)

    # What the Owner does

    def save(self, schedule):
        self.store.put("schedule", f"{schedule['project_id']}:{schedule['schedule_id']}", schedule)

    def enable(self, record, schedule, setup_id):
        parts, agent = self.check(record, schedule, setup_id), self.ready(record)
        if schedule["approved"] == parts:
            return
        self.keep(schedule, agent)
        schedule.update(approved=parts, approved_at=stamp(), known=schedule["last"] and schedule["last"]["planned_at"])
        schedule["next_at"] = stamp(self.after(schedule, self.clock()))

    def keep(self, schedule, agent):
        """What waits for this lead still waits, and is returned. A request for the lead before is taken back."""
        kept = []
        for delivery in self.waiting(schedule):
            if delivery["agent_id"] == agent["id"] and delivery["thread_ref"]["log_id"] in agent["log_ids"]:
                kept.append(delivery)
            else:
                self.runtime.cancel(schedule["project_id"], delivery["delivery_id"], "schedule_stopped")
        return kept

    def pause(self, schedule):
        """Nothing is sent any more, and what has not started is taken back."""
        for delivery in self.waiting(schedule):
            self.runtime.cancel(schedule["project_id"], delivery["delivery_id"], "schedule_stopped")
        schedule.update(approved=None, approved_at=None, known=None, next_at=None)

    def run_now(self, record, schedule, setup_id):
        changed = self.changed(record, schedule)
        if changed and schedule["approved"]:
            raise Problem(409, "approval_needed", "The approved setup has changed. Check it and enable the schedule again first.")
        parts = self.check(record, schedule, setup_id)
        if changed:  # the Owner has looked again at a request that was held
            for delivery in self.keep(schedule, self.ready(record)):
                self.store.put("delivery_input", delivery["delivery_id"], dict(self.store.get("delivery_input", delivery["delivery_id"]), approved=parts))
                return
        if self.waiting(schedule):
            raise Problem(409, "already_waiting", "A request of this schedule still waits in the queue.")
        delivery = self.send(record, schedule, parts)
        schedule["last"] = dict(planned_at=None, at=stamp(self.clock()), state="sent", reason=None, missed_count=0, delivery_id=delivery["delivery_id"])


def install_schedule_routes(app, runtime, body, mutation):
    store, schedules = runtime.store, runtime.schedules

    def wish(model, data):
        try:
            model.model_validate_json(json.dumps(data), strict=True)
        except ValidationError:
            data = None
        if not data or not title_of(data["text"]) or (data["weekday"] is None) != (data["repeats"] == "daily"):
            raise Problem(422, "validation_error", "Expected a request, a time and, for a weekly schedule only, a day of the week.")
        return {name: data[name] for name in PLAN}

    def shown(model, value):
        return model.model_validate(value).model_dump(mode="json", exclude_unset=True)  # a request has no call history here

    def answer(record, schedule, status=200):
        schedules.save(schedule)
        return dict(status=status, body=shown(Schedule, schedules.view(record, schedule)))

    def seen(data):
        if not isinstance(data, dict) or set(data) != {"setup_id"} or not isinstance(data["setup_id"], str):
            raise Problem(422, "validation_error", "Expected only the setup_id that the Owner saw.")
        return data["setup_id"]

    @app.get("/api/v1/projects/{project_id}/schedules")
    async def list_schedules(project_id: str):
        record = store.project(project_id)
        value = dict(items=[view for _, view in schedules.views(record)], setup=schedules.setup(record),
                     time_zone=record["config"]["project"]["timezone"], max_schedules=MOST)
        store.db.commit()  # the first look at an agent stores its state
        return JSONResponse(shown(ScheduleList, value))

    @app.post("/api/v1/projects/{project_id}/schedules")
    async def add_schedule(project_id: str, request: Request):
        data = await body(request)

        def action():
            record, plan = store.project(project_id), wish(NewSchedule, data)
            if len(schedules.of(project_id)) >= MOST:
                raise Problem(409, "too_many_schedules", f"A project holds at most {MOST} schedules. Delete one first.")
            now = stamp()
            return answer(record, dict(schedule_id=token(), project_id=project_id, **plan, approved=None, approved_at=None,
                                       known=None, next_at=None, last=None, created_at=now, updated_at=now), 201)
        return mutation(request, data, action)

    @app.put("/api/v1/projects/{project_id}/schedules/{schedule_id}")
    async def change_schedule(project_id: str, schedule_id: str, request: Request):
        data = await body(request)

        def action():
            record, schedule = schedules.find(project_id, schedule_id)
            plan = wish(ChangedSchedule, data)
            if data["updated_at"] != shown(Schedule, schedules.view(record, schedule))["updated_at"]:
                raise Problem(409, "revision_conflict", "This schedule was changed in the meantime. Read it again before you change it.")
            if plan != {name: schedule[name] for name in PLAN}:
                schedules.pause(schedule)
                schedule.update(plan, updated_at=stamp())
            return answer(record, schedule)
        return mutation(request, data, action)

    @app.delete("/api/v1/projects/{project_id}/schedules/{schedule_id}")
    async def delete_schedule(project_id: str, schedule_id: str, request: Request):
        def action():
            _, schedule = schedules.find(project_id, schedule_id)
            schedules.pause(schedule)
            store.remove("schedule", f"{project_id}:{schedule_id}")
            for run in store.documents_of("planned_run", f"{project_id}:{schedule_id}:"):
                store.remove("planned_run", f"{project_id}:{schedule_id}:{run['planned_at']}")
            return dict(status=200, body=dict(schedule_id=schedule_id, deleted=True))
        return mutation(request, None, action)

    async def step(request, project_id, schedule_id, take, status=200):
        data = await body(request)

        def action():
            record, schedule = schedules.find(project_id, schedule_id)
            take(record, schedule, data)
            return answer(record, schedule, status)
        return mutation(request, data, action)

    @app.post("/api/v1/projects/{project_id}/schedules/{schedule_id}/enable")
    async def enable_schedule(project_id: str, schedule_id: str, request: Request):
        return await step(request, project_id, schedule_id, lambda record, schedule, data: schedules.enable(record, schedule, seen(data)))

    @app.post("/api/v1/projects/{project_id}/schedules/{schedule_id}/pause")
    async def pause_schedule(project_id: str, schedule_id: str, request: Request):
        def take(_, schedule, data):
            if data is not None:
                raise Problem(422, "validation_error", "This operation takes no request body.")
            schedules.pause(schedule)
        return await step(request, project_id, schedule_id, take)

    @app.post("/api/v1/projects/{project_id}/schedules/{schedule_id}/run")
    async def run_schedule(project_id: str, schedule_id: str, request: Request):
        return await step(request, project_id, schedule_id, lambda record, schedule, data: schedules.run_now(record, schedule, seen(data)), 202)
