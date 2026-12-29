"""Saved teams: what one keeps, what it leaves behind, and how it fits another folder."""
import copy
import json
import os
from pathlib import Path

import pytest

from mas_backend import templates

from conftest import mutate
from test_api import contract_response
from test_connections import KEY, add, problem
from test_files import junction

ORCHESTRATED = dict(mode="orchestrated", allowed_edges=[dict(from_agent_id="builder", to_agent_id="reviewer")])


def ref(path, folder="app"):
    return dict(folder_id=folder, path=path)


def member(ident, harness, owns, **more):
    return dict(dict(id=ident, name=ident.title(), level_id="team", role=f"The {ident} of this team.", harness=harness, model=f"{harness}-model",
                     cwd_folder_id="app", owns=owns, reads=[ref(".")], log_ids=["shared"], skills=["house-style"], log_duty="member",
                     invocation="callable", launch_mode="managed", permission_profile="member"), **more)


@pytest.fixture
def old(tmp_path, client, config):
    """A project with a team, folders below it and one beside it."""
    root, beside = Path(config["project"]["root"]), tmp_path / "requirements"
    for folder in (root / "src", root / "tests", root / "backend/api", beside):
        folder.mkdir(parents=True)
    config["project"].update(id="old", name="Old project")
    config.update(
        folders=[dict(id="app", path=root.as_posix()), dict(id="service", path=(root / "backend").as_posix()), dict(id="wishes", path=beside.as_posix())],
        levels=[dict(id="team", label="Team", order=0)],
        logs=[dict(id="shared", folder_id="app", relative_path=".handoff", members=["builder", "reviewer"]),
              dict(id="service-log", folder_id="service", relative_path=".handoff", members=["server"])],
        agents=[member("builder", "claude", [ref("src")], effort="high"),
                member("reviewer", "codex", [ref("tests")], reads=[ref("."), ref("notes.md", "wishes")]),
                member("server", "agy", [ref("api", "service")], cwd_folder_id="service", log_ids=["service-log"])])
    config["call_policy"].update(ORCHESTRATED, max_parallel=1)
    config["guard_policy"].update(mode="advisory", protected_paths=[ref(".git"), ref("secrets")])
    response = mutate(client, "POST", "/projects", config)
    assert response.status_code == 201, response.text
    return config


@pytest.fixture
def new(tmp_path):
    root = tmp_path / "second"
    root.mkdir()
    return root


def save(client, config, name="Web team", **more):
    return mutate(client, "POST", "/templates", dict(name=name, config=config, **more))


def saved(client, config, name="Web team", **more):
    response = save(client, config, name, **more)
    assert response.status_code == 201, response.text
    contract_response(response, "/templates", "post", "201")
    return response.json()


def fit(client, template, root):
    response = mutate(client, "POST", f"/templates/{template['template_id']}/draft", dict(root=Path(root).as_posix()))
    assert response.status_code == 200, response.text
    contract_response(response, "/templates/{template_id}/draft", "post")
    return response.json()


def rows(draft, agent=None):
    return [(r["agent_id"], r["use"], r["path"], r["problem"]) for r in draft["folders"] if agent in (None, r["agent_id"])]


def agent(draft, ident):
    return next(a for a in draft["config"]["agents"] if a["id"] == ident)


def test_release_check_a_missing_test_folder_is_named_and_the_old_one_stays_out_of_reach(client, app, old, new):
    (new / "src").mkdir()
    template = saved(client, old)
    draft = fit(client, template, new)
    assert rows(draft, "reviewer") == [("reviewer", "edits", "tests", "missing"), ("reviewer", "reads", "wishes/notes.md", "outside")]
    assert rows(draft, "builder") == [("builder", "edits", "src", None)]
    assert agent(draft, "reviewer")["owns"] == [] and agent(draft, "builder")["owns"] == [ref("src", "root")]
    # Nothing of the draft leads to the old project or beside it.
    text = json.dumps(draft).replace("\\\\", "/").casefold()
    for path in (old["project"]["root"], old["folders"][2]["path"]):
        assert path.casefold() not in text
    assert [f["path"] for f in draft["config"]["folders"]] == [new.as_posix()]

    # The same is true for what the engine then starts.
    record = mutate(client, "POST", "/projects", draft["config"])
    assert record.status_code == 201, record.text
    runtime = app.state.runtime
    for one in record.json()["config"]["agents"]:
        request = runtime.request(record.json(), one, None)
        assert request.cwd == request.project_root == new
        assert request.owned_paths == ([new / "src"] if one["id"] == "builder" else [])
        assert all(path.is_relative_to(new) for path in request.handoff_paths)
    assert not list(new.glob(".handoff")) and not list(new.glob(".agents"))


def test_the_same_folders_keep_the_whole_team(client, old, new):
    for path in ("src", "tests", "backend/api"):
        (new / path).mkdir(parents=True)
    mutate(client, "PUT", "/projects/old/lead", dict(agent_id="reviewer"))
    template = saved(client, old)
    assert (template["name"], template["saved_from"], template["lead_agent_id"]) == ("Web team", "Old project", "reviewer")
    assert [(a["name"], a["harness"], a["model"], a["effort"]) for a in template["agents"]] == [
        ("Builder", "claude", "claude-model", "high"), ("Reviewer", "codex", "codex-model", None), ("Server", "agy", "agy-model", None)]
    draft = fit(client, template, new)
    config = draft["config"]
    assert [r[3] for r in rows(draft)] == [None, None, "outside", None, None]
    assert ("server", "works_in", "backend", None) in rows(draft) and ("server", "edits", "backend/api", None) in rows(draft)
    assert config["folders"] == [dict(id="root", path=new.as_posix()), dict(id="service", path=(new / "backend").as_posix())]
    assert config["logs"] == [dict(id="shared", folder_id="root", relative_path=".handoff", members=["builder", "reviewer"]),
                              dict(id="service-log", folder_id="service", relative_path=".handoff", members=["server"])]
    server = agent(draft, "server")
    assert (server["cwd_folder_id"], server["owns"], server["log_ids"]) == ("service", [ref("api", "service")], ["service-log"])
    assert config["levels"] == old["levels"] and agent(draft, "builder")["effort"] == "high"
    assert [a["role"] for a in config["agents"]] == [a["role"] for a in old["agents"]] and server["skills"] == ["house-style"]
    assert {k: config["call_policy"][k] for k in ORCHESTRATED} == ORCHESTRATED
    # What the old project was allowed is no part of a team. Protection only ever takes something away, so it stays.
    assert [a["permission_profile"] for a in config["agents"]] == ["member", "default", "member"]
    assert config["call_policy"]["max_parallel"] == 2 and config["guard_policy"]["mode"] == "guarded"
    assert config["guard_policy"]["protected_paths"] == [ref(p, "root") for p in (".git", ".agents", "secrets")]
    assert any("no network" in w for w in draft["warnings"])


def test_a_template_stores_nothing_private(client, app, old, keys):
    key = add(client, "openai")
    assert mutate(client, "PUT", "/projects/old/agents/reviewer/connection", dict(connection_id=key["connection_id"])).status_code == 200
    app.state.runtime.save_status("old", dict(app.state.runtime.status("old", "builder"), session_id="0f0f-session"))
    template = saved(client, old)
    assert [a["connection"] and a["connection"]["name"] for a in template["agents"]] == ["Claude subscription", "Work key", "Google subscription (agy)"]
    text = json.dumps(app.state.store.get("team_template", template["template_id"])).replace("\\\\", "/")
    for secret in (KEY, KEY[-4:], "0f0f-session", old["project"]["root"], old["folders"][2]["path"], "permission_profile"):
        assert secret.casefold() not in text.casefold()


def test_folders_and_logs_that_are_not_here(client, old, new):
    template = saved(client, old)
    draft = fit(client, template, new)
    assert rows(draft, "server") == [("server", "works_in", "backend", "missing"), ("server", "edits", "backend/api", "missing"), ("server", "log", "backend", "missing")]
    server = agent(draft, "server")
    assert (server["cwd_folder_id"], server["owns"], server["log_ids"]) == ("root", [], ["shared"])
    assert draft["config"]["logs"] == [dict(id="shared", folder_id="root", relative_path=".handoff", members=["builder", "reviewer", "server"])]
    assert draft["config"]["folders"] == [dict(id="root", path=new.as_posix())]

    # A team whose only log was in such a folder gets one in the project folder.
    config = copy.deepcopy(old)
    config["logs"] = config["logs"][1:]
    config["agents"] = config["agents"][2:]
    config["call_policy"]["allowed_edges"] = []
    draft = fit(client, saved(client, config, "Server only"), new)
    assert draft["config"]["logs"] == [dict(id="main", folder_id="root", relative_path=".handoff", members=["server"])]
    # A file where the folder should be is no folder.
    (new / "backend").write_text("no folder")
    assert rows(fit(client, template, new), "server")[0] == ("server", "works_in", "backend", "missing")


@pytest.mark.skipif(os.name != "nt", reason="Junctions")
def test_a_link_does_not_lead_back_into_the_old_project(client, old, new):
    (new / "src").mkdir()
    junction(Path(old["project"]["root"]) / "tests", new / "tests")
    junction(Path(old["project"]["root"]) / "backend", new / "backend")
    draft = fit(client, saved(client, old), new)
    assert rows(draft, "reviewer")[0] == ("reviewer", "edits", "tests", "link") and agent(draft, "reviewer")["owns"] == []
    assert {r[3] for r in rows(draft, "server")} == {"link"} and len(draft["config"]["folders"]) == 1


@pytest.mark.skipif(os.name != "nt", reason="Junctions")
def test_a_protected_path_or_a_log_that_is_a_link(client, old, new):
    template = saved(client, old)
    (new / "backend").mkdir()
    junction(Path(old["project"]["root"]), new / "secrets")
    junction(Path(old["project"]["root"]), new / "backend/.handoff")
    draft = fit(client, template, new)
    assert "The saved team protects secrets. It is a link here, so MAS cannot protect it." in draft["warnings"]
    assert draft["config"]["guard_policy"]["protected_paths"] == [ref(".git", "root"), ref(".agents", "root")]
    assert ("server", "log", "backend", "link") in rows(draft) and agent(draft, "server")["log_ids"] == ["shared"]
    junction(Path(old["project"]["root"]), new / ".agents")
    message = problem(mutate(client, "POST", f"/templates/{template['template_id']}/draft", dict(root=new.as_posix())), 422, "invalid_path")
    assert message.startswith(".agents is a link in this folder.")


def test_instructions_of_its_own(client, old, new):
    (Path(old["project"]["root"]) / "team").mkdir()
    (Path(old["project"]["root"]) / "team/builder.md").write_text("Be brief.")
    old["agents"][0]["prompt_file"] = ref("team/builder.md")
    template = saved(client, old)
    assert ("builder", "instructions", "team/builder.md", "missing") in rows(fit(client, template, new))
    (new / "team").mkdir()
    (new / "team/builder.md").write_text("Be brief.")
    draft = fit(client, template, new)
    assert ("builder", "instructions", "team/builder.md", None) in rows(draft)
    assert agent(draft, "builder")["prompt_file"] == ref("team/builder.md", "root")


def test_a_role_that_names_the_old_project_is_reported(client, old, new):
    old["agents"][0]["role"] = "Work only in " + old["project"]["root"].replace("/", "\\").upper() + "\\src."
    warning, = [w for w in fit(client, saved(client, old), new)["warnings"] if "role" in w]
    assert warning.startswith("The role of Builder names a folder of the project")


def test_whoever_edits_the_whole_folder_loses_it_to_the_protected_paths(client, old, new):
    """Without a log and without protected paths one agent could edit everything. A new team always protects .git."""
    config = copy.deepcopy(old)
    config.update(folders=config["folders"][:1], logs=[], agents=[member("builder", "claude", [ref(".")], log_ids=[])])
    config["guard_policy"]["protected_paths"], config["call_policy"]["allowed_edges"] = [], []
    draft = fit(client, saved(client, config), new)
    assert rows(draft) == [("builder", "edits", ".", "protected")] and agent(draft, "builder")["owns"] == []
    assert draft["config"]["logs"] == [] and draft["template"]["lead_agent_id"] is None


def test_two_folders_change_names(client, old, new):
    """The project folder of a new project is always called root."""
    (new / "backend/api").mkdir(parents=True)
    text = json.dumps(old).replace('"service"', '"root"')
    draft = fit(client, saved(client, json.loads(text)), new)
    assert draft["config"]["folders"] == [dict(id="root", path=new.as_posix()), dict(id="app", path=(new / "backend").as_posix())]
    assert agent(draft, "server")["owns"] == [ref("api", "app")]


def test_a_connection_that_is_gone_or_changed_is_never_replaced(client, app, old, new):
    key = add(client, "openai")
    chosen = dict(connection_id=key["connection_id"])
    mutate(client, "PUT", "/projects/old/agents/reviewer/connection", chosen)
    template = saved(client, old)

    def reviewer():
        return next(c for c in fit(client, template, new)["connections"] if c["agent_id"] == "reviewer")
    assert reviewer() == dict(agent_id="reviewer", connection=dict(chosen, name="Work key", kind="api_key"), problem=None)
    mutate(client, "PUT", "/connections/" + key["connection_id"], dict(name="Team key"))
    assert reviewer()["connection"]["name"] == "Team key"
    mutate(client, "PUT", "/projects/old/agents/reviewer/connection", dict(connection_id="codex"))
    assert mutate(client, "DELETE", "/connections/" + key["connection_id"]).status_code == 200
    assert reviewer() == dict(agent_id="reviewer", connection=dict(chosen, name="Work key", kind="api_key"),
                              problem='The connection "Work key" does not exist any more.')

    # An agent whose connection cannot be used is no agent without a preference: the next project has to choose, too.
    other = add(client, "openai", "Another key")
    mutate(client, "PUT", "/projects/old/agents/reviewer/connection", dict(connection_id=other["connection_id"]))
    changed = copy.deepcopy(old)
    changed["agents"][1].update(harness="opencode", model="google/gemini-4")
    template = saved(client, changed, "Changed type")
    assert "must start with openai/" in reviewer()["problem"]
    app.state.store.remove("connection", other["connection_id"])
    template = saved(client, old, "Deleted key")
    assert reviewer()["problem"] == "The connection of this agent was deleted."
    old["agents"][1].update(harness="relay", launch_mode="manual", invocation="relay")
    assert saved(client, old, "By hand")["agents"][1]["connection"] is None


def test_an_agent_with_a_new_id_keeps_its_connection_and_its_lead(client, old):
    """The editor can save a team before the project knows the change."""
    key = add(client, "openai")
    mutate(client, "PUT", "/projects/old/agents/reviewer/connection", dict(connection_id=key["connection_id"]))
    mutate(client, "PUT", "/projects/old/lead", dict(agent_id="reviewer"))
    config = json.loads(json.dumps(old).replace('"reviewer"', '"qa"'))
    template = saved(client, config, renamed=dict(qa="reviewer"))
    assert template["lead_agent_id"] == "qa" and template["agents"][1]["connection"]["name"] == "Work key"
    problem(save(client, config, "Other", renamed=dict(qa="not an id")), 422, "validation_error")


def test_names_replace_and_delete(client, old, monkeypatch):
    first = saved(client, old, "  Web   team ")
    assert first["name"] == "Web team"
    assert "Web team" in problem(save(client, old, "web TEAM"), 409, "name_taken")
    old["agents"][0]["model"] = "another-model"
    second = saved(client, old, "Web team", replace=True)
    assert second["template_id"] == first["template_id"] and second["created_at"] == first["created_at"] and second["agents"][0]["model"] == "another-model"
    saved(client, old, "Another team")
    listed = client.get("/api/v1/templates")
    contract_response(listed, "/templates")
    assert [t["name"] for t in listed.json()["items"]] == ["Another team", "Web team"]

    monkeypatch.setattr(templates, "MOST", 2)
    problem(save(client, old, "A third"), 409, "too_many_templates")
    assert save(client, old, "Web team", replace=True).status_code == 201
    path = "/templates/" + first["template_id"]
    contract_response(mutate(client, "DELETE", path), "/templates/{template_id}", "delete")
    problem(mutate(client, "DELETE", path), 404, "not_found")
    problem(mutate(client, "POST", path + "/draft", dict(root=old["project"]["root"])), 404, "not_found")
    assert [t["name"] for t in client.get("/api/v1/templates").json()["items"]] == ["Another team"]
    assert client.get("/api/v1/projects/old").json()["config"]["agents"]


def test_refused_requests(client, app, old, new):
    problem(save(client, dict(old, agents=[], logs=[], call_policy=dict(old["call_policy"], allowed_edges=[]))), 422, "validation_error")
    problem(save(client, old, " \n "), 422, "validation_error")
    problem(save(client, old, "x" * 81), 422, "validation_error")
    problem(save(client, dict(old, project=dict(old["project"], id="unknown"))), 404, "not_found")
    problem(mutate(client, "POST", "/templates", dict(name="No team")), 422, "validation_error")
    path = f"/templates/{saved(client, old)['template_id']}/draft"
    problem(mutate(client, "POST", path, dict(root="second")), 422, "invalid_path")
    problem(mutate(client, "POST", path, dict(root=(new / "nowhere").as_posix())), 422, "invalid_path")
    problem(mutate(client, "POST", path, dict(root=new.as_posix(), config={})), 422, "validation_error")
    app.state.runtime.authenticate = lambda _: dict(project_id="old", agent_id="builder")
    for method, where in [("GET", "/templates"), ("POST", "/templates"), ("DELETE", path[:-6]), ("POST", path)]:
        response = client.request(method, "/api/v1" + where, json={}, headers={"Authorization": "Bearer agent", "Idempotency-Key": "agent-request"})
        problem(response, 403, "forbidden")


def test_a_saved_team_does_not_need_its_old_project_folder(client, old, new):
    template = saved(client, old)
    Path(old["project"]["root"]).rename(new.parent / "moved away")
    assert fit(client, template, new)["config"]["project"]["root"] == new.as_posix()
