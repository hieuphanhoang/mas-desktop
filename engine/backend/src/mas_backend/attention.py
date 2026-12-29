"""Work that stopped and needs the Owner.

Only what the Owner dismissed is stored. Everything else is worked out from the present state: one problem gives
one entry however often it is asked for, and the entry goes away when the problem is solved.
"""
from .common import LOGIN_PROBLEMS, Problem, digest, encoded, stamp
from .leads import lead
from .logs import LIVE, replies


def key(*parts):
    """Names one problem, so a later one of the same kind is another entry."""
    return digest(encoded(parts))[:32]


def after_login(work):
    """The run did not start because of its connection, and that paused the queue."""
    return (work["reason"] or "").startswith(LOGIN_PROBLEMS)


class Attention:
    def __init__(self, store, logs, schedules):
        self.store, self.logs, self.schedules = store, logs, schedules

    def items(self):
        """The entries to show, those without a time first and then the newest first."""
        problems = self.problems()
        known = {k for keys, _ in problems for k in keys}
        dismissed = {saved["attention_id"] for saved in self.store.documents("attention_dismissed")}
        for solved in dismissed - known:
            self.store.remove("attention_dismissed", solved)
        if dismissed - known:
            self.store.db.commit()
        return [entry for keys, entry in problems if keys[0] not in dismissed]

    def dismiss(self, attention_id):
        keys = next((keys for keys, _ in self.problems() if keys[0] == attention_id), None)
        if keys is None:
            raise Problem(404, "not_found", "This entry is gone: its problem was solved or has changed.")
        for k in keys:
            self.store.put("attention_dismissed", k, dict(attention_id=k, dismissed_at=stamp()))
        return dict(attention_id=attention_id, dismissed=True)

    def problems(self):
        """Pairs of keys and entry. The first key is the entry's own; the others name problems it speaks for."""
        work = {}
        for delivery in sorted(self.store.documents("delivery"), key=lambda d: (d["created_at"], d["delivery_id"])):
            work.setdefault(delivery["project_id"], []).append(delivery)
        found = [p for record in self.store.projects() for p in self.of_project(record, work.get(record["config"]["project"]["id"], []))]
        return sorted(found, key=lambda p: (p[1]["since"] is None, p[1]["since"] or ""), reverse=True)

    def of_project(self, record, deliveries):
        config = record["config"]
        project_id = config["project"]["id"]
        names = {a["id"]: a["name"] for a in config["agents"]}

        def problem(kind, keys, *, agent_id=None, work=None, title=None, log_id=None, reason=None, waiting=(), since=None, schedule=None):
            work = work or dict(thread_ref=None, delivery_id=None, run_id=None)
            return keys, dict(
                attention_id=keys[0], kind=kind, project_id=project_id, project_name=config["project"]["name"],
                agent_id=agent_id, agent_name=names.get(agent_id, agent_id), thread_ref=work["thread_ref"], thread_title=title,
                log_id=log_id, delivery_id=work["delivery_id"], run_id=work["run_id"], reason=reason and reason[:2000],
                waiting_count=len(waiting), since=since, schedule=schedule)

        chosen = lead(self.store, record)
        if chosen["problem"]:
            gone = self.store.get("project_lead", project_id)["agent_id"]
            yield problem("lead_missing", [key("lead", project_id, gone)], reason=chosen["problem"])
        for saved, schedule in self.schedules.views(record):
            # Without a lead the choice of a new one comes first.
            if schedule["state"] == "changed" and not chosen["problem"]:
                yield problem("schedule_changed", [key("schedule", project_id, saved["schedule_id"], saved["approved_at"], schedule["setup_id"])],
                              schedule=schedule)
            elif schedule["state"] == "enabled" and self.schedules.undecided(saved):
                last = saved["last"]
                yield problem("run_missed", [key("planned", project_id, saved["schedule_id"], last["planned_at"])],
                              reason=last["reason"], since=last["planned_at"], schedule=schedule)
        # Before the setup is applied, a log of it need not exist yet.
        if record["applied_revision"] == record["revision"]:
            for log in config["logs"]:
                trouble = self.logs.trouble(record, log)
                if trouble:
                    yield problem("log_unavailable", [key("log", project_id, log["id"])], log_id=log["id"], reason=trouble)

        lost = self.lost(record, names, deliveries)
        for agent_id in names:
            status = self.store.get("agent_status", f"{project_id}:{agent_id}") or dict(state="offline", queue_paused=False)
            waiting = [d for d in deliveries if d["agent_id"] == agent_id and d["state"] == "queued"]
            # New work behind the same stop is news, also for an Owner who dismissed the entry.
            newest = waiting[-1]["delivery_id"] if waiting else None
            if status["state"] == "unknown":
                run = next((d for d in reversed(deliveries) if d["agent_id"] == agent_id and d["state"] == "uncertain"), None)
                yield problem("run_unknown", [key("unknown", project_id, agent_id, run and run["delivery_id"], newest)],
                              agent_id=agent_id, work=run, reason=run["reason"] if run else status["reason"], waiting=waiting,
                              since=run["updated_at"] if run else status["observed_at"])
            elif status["queue_paused"]:
                # The work whose sign-in problem paused this queue, or None when the Owner paused it.
                noted = self.store.get("login_pause", f"{project_id}:{agent_id}")
                cause = noted and next((d for d in deliveries if d["delivery_id"] == noted["delivery_id"]), None)
                stuck = [(d, title) for d, title in lost if cause and d["agent_id"] == agent_id and after_login(d)]
                if not stuck and not waiting:
                    continue
                lost = [pair for pair in lost if pair not in stuck]
                work, title = stuck[-1] if stuck else (None, None)
                yield problem("queue_paused", [key("paused", project_id, agent_id, cause and cause["delivery_id"], newest),
                                               *(key("work", d["delivery_id"]) for d, _ in stuck)],
                              agent_id=agent_id, work=work, title=title, reason=cause and cause["reason"], waiting=waiting,
                              since=cause["updated_at"] if cause else waiting[0]["created_at"])
        for work, title in lost:
            yield problem("missing_reply" if work["reason"] == "missing_reply" else "run_failed", [key("work", work["delivery_id"])],
                          agent_id=work["agent_id"], work=work, title=title, reason=work["reason"], since=work["updated_at"])

    def lost(self, record, names, deliveries):
        """Failed work that nobody took over, oldest first, with the title of its thread."""
        latest = {}
        for delivery in deliveries:
            if delivery["state"] == "cancelled":
                continue  # it took nothing over
            thread = delivery["thread_ref"]
            brief = None if thread else (self.store.get("delivery_input", delivery["delivery_id"]) or {}).get("data", {}).get("brief")
            latest[delivery["agent_id"], encoded(thread or brief)] = delivery
        found = []
        for delivery in latest.values():
            # The Owner said that this run had stopped, so it is no news.
            if delivery["state"] == "failed" and delivery["reason"] != "owner_confirmed_stopped":
                waits, title = self.waits(record, names.get(delivery["agent_id"]), delivery)
                if waits:
                    found.append((delivery, title))
        return sorted(found, key=lambda pair: pair[0]["updated_at"])

    def waits(self, record, name, delivery):
        """Is the answer still missing? And the title of the thread. If MAS cannot tell, it is missing."""
        reference = delivery["thread_ref"]
        if reference is None:
            return True, None
        try:
            thread = self.logs.read_thread(record, reference["log_id"], reference["thread_id"])
        except Problem as error:
            return error.status != 404, None  # the Owner removed the thread or its log
        except (OSError, UnicodeError):
            return True, None
        about = thread["metadata"]
        if about["status"] not in LIVE:
            return about["status"] is None, about["title"]
        if name is None:
            return True, about["title"]
        before = (self.store.get("delivery_input", delivery["delivery_id"]) or {}).get("reply_count_before")
        if before is None:  # it failed before its start in a version that did not count then
            parties = [part.strip().casefold() for part in f"{about['from_name']},{about['to_name']}".split(",")]
            owes = [part.strip().casefold() for part in (about["owes_reply"] or "").split(",")]
            return name.casefold() in owes or name.casefold() not in parties, about["title"]
        return replies(thread["markdown"], name) <= before, about["title"]
