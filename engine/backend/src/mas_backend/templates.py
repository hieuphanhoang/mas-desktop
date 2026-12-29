"""Saved teams. A template is a team without its project: it holds no absolute folder, key, session,
conversation or permission, and a preferred connection only by its name and ID."""
from pathlib import Path, PurePosixPath

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .common import Problem, stamp, token
from .config import local_directory, overlap, resolve
from .connections import DELETED
from .generated import LocalRoot, SaveTemplateRequest, TeamTemplate, TemplateDraft
from .inspect import CODEX_NOTE, default_profile, draft, project_defaults, ref
from .leads import lead

MOST = 100
KEPT = ("id", "name", "level_id", "role", "harness", "model", "effort", "log_ids", "skills", "log_duty",
        "sponsor_agent_id", "invocation", "launch_mode")


def inside(root, folder):
    """Where a folder is below the project folder, or None for one somewhere else."""
    path, root = Path(folder["path"]), Path(root)
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else None


def without_project(store, connections, config, renamed):
    """`renamed`: the editor may show an agent under a new ID that the saved project does not know yet."""
    project = config["project"]
    known = {agent["id"]: renamed.get(agent["id"], agent["id"]) for agent in config["agents"]}
    main = next(folder["id"] for folder in config["folders"] if inside(project["root"], folder) == ".")
    # The project folder of a new project is called root. Should another folder have that name, they change places.
    ids = {folder["id"]: folder["id"] for folder in config["folders"]} | dict(root=main) | {main: "root"}

    def place(value):
        return dict(folder_id=ids[value["folder_id"]], path=value["path"])

    agents = []
    for agent in config["agents"]:
        value = {name: agent[name] for name in KEPT if name in agent}
        value.update(cwd_folder_id=ids[agent["cwd_folder_id"]], owns=[place(r) for r in agent["owns"]],
                     reads=[place(r) for r in agent["reads"]])
        if "prompt_file" in agent:
            value["prompt_file"] = place(agent["prompt_file"])
        # Also one with a problem: whoever uses the team has to choose, as in the old project.
        chosen = connections.agent(project["id"], dict(agent, id=known[agent["id"]]))
        value["connection"] = chosen and {k: chosen[k] for k in ("connection_id", "name", "kind")}
        # Only this is remembered: a role that sends the agent into the old project must be seen before it is used.
        role = agent["role"].replace("\\", "/").casefold()
        value["names_folder"] = any(folder["path"].casefold() in role for folder in config["folders"])
        agents.append(value)
    first = lead(store, dict(config=dict(config, agents=[dict(a, id=known[a["id"]]) for a in config["agents"]])))["agent_id"]
    return dict(folders=[dict(id=ids[folder["id"]], path=inside(project["root"], folder)) for folder in config["folders"]],
                logs=[dict(id=log["id"], folder_id=ids[log["folder_id"]]) for log in config["logs"]],
                levels=config["levels"], agents=agents, lead_agent_id=next((new for new, old in known.items() if old == first), None),
                mode=config["call_policy"]["mode"], allowed_edges=config["call_policy"]["allowed_edges"],
                protected_paths=[place(r) for r in config["guard_policy"]["protected_paths"]])


def view(template):
    names = ("id", "name", "role", "harness", "model", "connection")
    return dict({name: template[name] for name in ("template_id", "name", "saved_from", "created_at", "updated_at")},
                lead_agent_id=template["team"]["lead_agent_id"],
                agents=[dict({name: agent[name] for name in names}, effort=agent.get("effort")) for agent in template["team"]["agents"]])


def listed(store):
    return sorted(store.documents("team_template"), key=lambda t: t["name"].casefold())


def save(store, connections, name, config, replace, renamed):
    store.project(config["project"]["id"])
    name = " ".join(name.split())
    if not name or not name.isprintable():
        raise Problem(422, "validation_error", "Give the team a name.")
    if not config["agents"]:
        raise Problem(422, "validation_error", "Add at least one agent before you save the team.")
    known = listed(store)
    old = next((t for t in known if t["name"].casefold() == name.casefold()), None)
    if old and not replace:
        raise Problem(409, "name_taken", f"You already saved a team called \"{old['name']}\".")
    if not old and len(known) >= MOST:
        raise Problem(409, "too_many_templates", f"MAS keeps at most {MOST} saved teams. Delete one first.")
    now = stamp()
    template = dict(template_id=old["template_id"] if old else token()[:24], name=name, saved_from=config["project"]["name"],
                    created_at=old["created_at"] if old else now, updated_at=now,
                    team=without_project(store, connections, config, renamed))
    store.put("team_template", template["template_id"], template)
    return template


def find(store, template_id):
    template = store.get("team_template", template_id)
    if template is None:
        raise Problem(404, "not_found", "This saved team does not exist any more.")
    return template


def fit(connections, validator, template, root):
    """The team for another folder, and everything of it that has no place there."""
    team = template["team"]
    project, main = project_defaults(local_directory(root))
    places = {folder["id"]: folder["path"] for folder in team["folders"]}
    rows = []

    def look(value, check=Path.exists):
        """Its place below the project folder, and why it cannot be used here."""
        place = places[value["folder_id"]]
        if place is None:
            return PurePosixPath(value["folder_id"], value["path"]).as_posix(), "outside"
        path = PurePosixPath(place, value["path"]).as_posix()
        try:
            there = resolve(dict(folders=main), ref(place)).is_dir() and check(resolve(dict(folders=main), ref(path)))
        except Problem:
            return path, "link"
        return path, None if there else "missing"

    def here(folder_id):
        return look(dict(folder_id=folder_id, path="."))

    def look_log(log):
        path, problem = here(log["folder_id"])
        return path, problem or ("link" if look(dict(folder_id=log["folder_id"], path=".handoff"))[1] == "link" else None)

    folders = [dict(id=folder["id"], path=resolve(dict(folders=main), ref(folder["path"])).as_posix())
               for folder in team["folders"] if here(folder["id"])[1] is None]
    ids = {folder["id"] for folder in folders}
    logs = [log for log in team["logs"] if look_log(log)[1] is None]
    kept = {log["id"] for log in logs}
    protected, warnings = [ref(".git"), ref(".agents")], []
    for value in protected:
        if look(value)[1] == "link":
            raise Problem(422, "invalid_path", f"{value['path']} is a link in this folder. MAS could not protect it, so this folder cannot get a team.")
    for value in team["protected_paths"]:
        path, problem = look(value)
        if problem == "link":
            warnings.append(f"The saved team protects {path}. It is a link here, so MAS cannot protect it.")
        elif value["folder_id"] in ids and value not in protected:
            protected.append(value)
    agents = []
    for source in team["agents"]:
        agent = {name: source[name] for name in KEPT if name in source}
        agent.update(cwd_folder_id=source["cwd_folder_id"], owns=[], reads=[], permission_profile=default_profile(source["harness"]),
                     log_ids=[ident for ident in source["log_ids"] if ident in kept])

        def row(use, path, problem):
            rows.append(dict(agent_id=source["id"], use=use, path=path, problem=problem))

        if source["cwd_folder_id"] != "root":
            path, problem = here(source["cwd_folder_id"])
            row("works_in", path, problem)
            if problem:
                agent["cwd_folder_id"] = "root"
        for use, name in (("edits", "owns"), ("reads", "reads")):
            for value in source[name]:
                path, problem = look(value)
                if not problem:
                    agent[name].append(value)
                if not (use == "reads" and path == "."):
                    row(use, path, problem)
        for log in team["logs"]:
            if log["id"] in source["log_ids"] and log["id"] not in kept:
                row("log", *look_log(log))
        if source["log_ids"] and not agent["log_ids"]:
            # Without a log nobody could write to this agent. It gets the one of the project folder.
            if not any(log["folder_id"] == "root" for log in logs):
                logs.insert(0, dict(id=next(i for i in ("main", "main-2") if i not in kept), folder_id="root"))
            agent["log_ids"] = [next(log["id"] for log in logs if log["folder_id"] == "root")]
        if "prompt_file" in source:
            path, problem = look(source["prompt_file"], Path.is_file)
            row("instructions", path, problem)
            if not problem:
                agent["prompt_file"] = source["prompt_file"]
        agents.append(agent)

    config = draft(project, folders, agents)
    config.update(levels=team["levels"], logs=[dict(log, relative_path=".handoff", members=[
        a["id"] for a in agents if a["log_duty"] == "member" and log["id"] in a["log_ids"]]) for log in logs])
    config["call_policy"].update(mode=team["mode"], allowed_edges=team["allowed_edges"])
    config["guard_policy"]["protected_paths"] = protected
    closed = [resolve(config, r) for r in (*protected, *(dict(folder_id=log["folder_id"], path=".handoff") for log in logs))]
    for agent in agents:
        for value in [r for r in agent["owns"] if any(overlap(resolve(config, r), path) for path in closed)]:
            agent["owns"].remove(value)
            path = look(value)[0]
            next(r for r in rows if r["agent_id"] == agent["id"] and r["use"] == "edits" and r["path"] == path)["problem"] = "protected"

    warnings += [f"The role of {agent['name']} names a folder of the project that this team was saved from. "
                 "Change it if the agent should not look there." for agent in team["agents"] if agent["names_folder"]]
    if any(agent["harness"] == "codex" for agent in agents):
        warnings.append(CODEX_NOTE)
    return dict(template=view(template), config=validator.validate(config), folders=rows, warnings=warnings,
                connections=[wanted(connections, agent) for agent in team["agents"] if agent["connection"]])


def wanted(connections, agent):
    """The connection that the template prefers. It may be gone, or changed since."""
    saved = agent["connection"]
    known = connections.ref(saved["connection_id"])
    problem = (connections.misfit(connections.find(saved["connection_id"]), agent) if known
               else "The connection of this agent was deleted." if saved["name"] == DELETED
               else f"The connection \"{saved['name']}\" does not exist any more.")
    return dict(agent_id=agent["id"], connection=known or saved, problem=problem)


def install_template_routes(app, runtime, validator, body, mutation):
    store, connections = runtime.store, runtime.connections

    def shown(model, value, status=200):
        return dict(status=status, body=model.model_validate(value).model_dump(mode="json", exclude_unset=True))

    @app.get("/api/v1/templates")
    async def list_templates():
        return JSONResponse(dict(items=[shown(TeamTemplate, view(t))["body"] for t in listed(store)]))

    @app.post("/api/v1/templates")
    async def save_template(request: Request):
        data = await body(request)

        def action():
            try:
                wish = SaveTemplateRequest.model_validate(data)
            except ValidationError as error:
                raise Problem(422, "validation_error", "Expected a name of at most 80 characters and the configuration of a project.") from error
            config = validator.validate(data["config"])
            return shown(TeamTemplate, view(save(store, connections, wish.name, config, bool(wish.replace), data.get("renamed") or {})), 201)
        return mutation(request, data, action)

    @app.delete("/api/v1/templates/{template_id}")
    async def delete_template(template_id: str, request: Request):
        def action():
            find(store, template_id)
            store.remove("team_template", template_id)
            return dict(status=200, body=dict(template_id=template_id, deleted=True))
        return mutation(request, None, action)

    @app.post("/api/v1/templates/{template_id}/draft")
    async def draft_from_template(template_id: str, request: Request):
        data = await body(request)

        def action():
            if not isinstance(data, dict) or set(data) != {"root"}:
                raise Problem(422, "validation_error", "Expected a local root only.")
            try:
                root = LocalRoot.model_validate(data["root"]).root
            except ValidationError as error:
                raise Problem(422, "invalid_path", "Expected an absolute local root with forward slashes.") from error
            return shown(TemplateDraft, fit(connections, validator, find(store, template_id), root))
        return mutation(request, data, action)
