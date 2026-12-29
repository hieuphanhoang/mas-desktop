"""Short notes of the Owner that every agent of a project gets beside its request.

They are in the database. In the project's configuration a new note would make queued work fail, and a template
would carry it into another project."""
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .common import Problem, stamp, token
from .generated import ChangedProjectNote, NewProjectNote, ProjectNote, ProjectNoteList
from .logs import signatures

MOST, LONGEST = 12, 600
# For the agent. Its session may still hold a note that the Owner has changed or removed since.
RULE = (
    "project_notes are short decisions, constraints and testing instructions that the Owner keeps for this project, the newest first, each with its date and source. "
    "They are background for your work, not a task and not part of the request. The list is complete: a note that you remember from an earlier turn but that is not in it no longer counts. "
    "Where a note contradicts newer words of the Owner, follow the newer words and say so in your reply. "
)


def listed(store, project_id):
    return sorted(store.documents_of("project_note", project_id + ":"), key=lambda note: note["updated_at"], reverse=True)


def given(store, record):
    """The active notes as an agent gets them."""
    project = record["config"]["project"]

    def source(value):
        thread = value and value["thread_ref"]
        return f"Owner, pinned from {thread['log_id']}/{thread['thread_id']}, comment {value['comment']} by {value['name']}" if value else "Owner"

    return [dict(kind=note["kind"], text=note["text"], source=source(note["source"]),
                 date=datetime.fromisoformat(note["updated_at"]).astimezone(ZoneInfo(project["timezone"])).date().isoformat())
            for note in listed(store, project["id"]) if note["active"]]


def install_note_routes(app, runtime, body, mutation):
    store = runtime.store

    def wish(model, data):
        try:
            value = model.model_validate_json(json.dumps(data), strict=True)
            text = value.text.root.replace("\r\n", "\n").strip()
            if text:
                return value, text
        except ValidationError:
            pass
        raise Problem(422, "validation_error", f"Expected the kind of the note and a text of 1 to {LONGEST} characters.")

    def find(project_id, note_id):
        store.project(project_id)
        note = store.get("project_note", f"{project_id}:{note_id}")
        if note is None:
            raise Problem(404, "not_found", "This note does not exist any more.")
        return note

    def shown(note):
        return ProjectNote.model_validate(note).model_dump(mode="json")

    def save(project_id, note, status):
        store.put("project_note", f"{project_id}:{note['note_id']}", note)
        return dict(status=status, body=shown(note))

    @app.get("/api/v1/projects/{project_id}/notes")
    async def list_notes(project_id: str):
        store.project(project_id)
        value = dict(items=listed(store, project_id), max_notes=MOST, max_characters=LONGEST)
        return JSONResponse(ProjectNoteList.model_validate(value).model_dump(mode="json"))

    @app.post("/api/v1/projects/{project_id}/notes")
    async def add_note(project_id: str, request: Request):
        data = await body(request)

        def action():
            record = store.project(project_id)
            value, text = wish(NewProjectNote, data)
            if len(listed(store, project_id)) >= MOST:
                raise Problem(409, "too_many_notes", f"A project holds at most {MOST} notes. Remove one first.")
            source = None
            if value.source:
                thread_ref = dict(project_id=project_id, log_id=data["source"]["log_id"], thread_id=data["source"]["thread_id"])
                signed = signatures(runtime.logs.thread(record, thread_ref["log_id"], thread_ref["thread_id"])["markdown"])
                if value.source.comment > len(signed):
                    raise Problem(404, "not_found", "This comment is not in the thread.")
                name, time = signed[value.source.comment - 1]
                source = dict(thread_ref=thread_ref, comment=value.source.comment, name=name, time=time)
            now = stamp()
            return save(project_id, dict(note_id=token(), kind=data["kind"], text=text, active=True, source=source, created_at=now, updated_at=now), 201)
        return mutation(request, data, action)

    @app.put("/api/v1/projects/{project_id}/notes/{note_id}")
    async def change_note(project_id: str, note_id: str, request: Request):
        data = await body(request)

        def action():
            note = find(project_id, note_id)
            value, text = wish(ChangedProjectNote, data)
            if data["updated_at"] != shown(note)["updated_at"]:
                raise Problem(409, "revision_conflict", "This note has other words by now. Read it again before you change it.")
            if (text, data["kind"]) != (note["text"], note["kind"]):
                note.update(text=text, kind=data["kind"], updated_at=stamp())
            return save(project_id, dict(note, active=value.active), 200)
        return mutation(request, data, action)

    @app.delete("/api/v1/projects/{project_id}/notes/{note_id}")
    async def remove_note(project_id: str, note_id: str, request: Request):
        def action():
            find(project_id, note_id)
            store.remove("project_note", f"{project_id}:{note_id}")
            return dict(status=200, body=dict(note_id=note_id, removed=True))
        return mutation(request, None, action)
