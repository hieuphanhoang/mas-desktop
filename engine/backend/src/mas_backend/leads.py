"""Who gets the Owner's requests for a project.

The choice is in the database. In the project's configuration it would make queued work fail.
"""
from .common import Problem, stamp


def able(config):
    """The members a request can go to: it needs a log to be written into."""
    return [a for a in config["agents"] if a["log_duty"] == "member" and a["log_ids"]]


def lead(store, record):
    config = record["config"]
    saved = store.get("project_lead", config["project"]["id"])
    if saved is None:
        found = next(iter(able(config)), None)
    else:
        found = next((a for a in able(config) if a["id"] == saved["agent_id"]), None)
    problem = None
    if saved and not found:
        here = next((a["name"] for a in config["agents"] if a["id"] == saved["agent_id"]), None)
        problem = f"{here} has no log any more, so it cannot get requests." if here else f"{saved['name']} is no longer in this team."
        problem += " Choose a new lead."
    return dict(agent_id=found and found["id"], name=found and found["name"], chosen=saved is not None, problem=problem)


def choose(store, record, agent_id):
    project_id = record["config"]["project"]["id"]
    if agent_id is None:
        store.remove("project_lead", project_id)
        return lead(store, record)
    found = next((a for a in able(record["config"]) if a["id"] == agent_id), None)
    if found is None:
        raise Problem(422, "invalid_lead", "The lead must be a member of this team that has a log.")
    store.put("project_lead", project_id, dict(project_id=project_id, agent_id=agent_id, name=found["name"], chosen_at=stamp()))
    return lead(store, record)
