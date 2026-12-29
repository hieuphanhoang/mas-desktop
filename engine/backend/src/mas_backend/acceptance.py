"""The Owner's acceptance of a result. Only MAS keeps it, apart from everything that agents write."""
from fastapi import Request
from fastapi.responses import JSONResponse

from .common import Problem, stamp
from .generated import ThreadAcceptance
from .logs import speakers

PATH = "/api/v1/projects/{project_id}/logs/{log_id}/threads/{thread_id}/acceptance"


def install_acceptance_routes(app, runtime, body, mutation):
    store = runtime.store

    def shown(key, thread):
        saved = store.get("thread_acceptance", key)
        value = dict(accepted_at=saved and saved["accepted_at"],
                     current=bool(saved) and saved["comments"] == len(speakers(thread["markdown"])))
        return ThreadAcceptance.model_validate(value).model_dump(mode="json")

    @app.get(PATH)
    async def acceptance(project_id: str, log_id: str, thread_id: str):
        thread = runtime.logs.thread(store.project(project_id), log_id, thread_id)
        return JSONResponse(shown(f"{project_id}:{log_id}:{thread_id}", thread))

    @app.put(PATH)
    async def accept(project_id: str, log_id: str, thread_id: str, request: Request):
        data = await body(request)

        def action():
            if (not isinstance(data, dict) or set(data) != {"revision", "accepted"} or not isinstance(data["revision"], str)
                    or not isinstance(data["accepted"], bool)):
                raise Problem(422, "validation_error", "Expected the revision of the thread and accepted: true or false.")
            thread = runtime.logs.thread(store.project(project_id), log_id, thread_id)
            if thread["metadata"]["revision"] != data["revision"]:
                raise Problem(409, "revision_conflict", "Somebody wrote in this thread since you read it. Read it again first.")
            key = f"{project_id}:{log_id}:{thread_id}"
            if data["accepted"]:
                store.put("thread_acceptance", key, dict(accepted_at=stamp(), comments=len(speakers(thread["markdown"]))))
            else:
                store.remove("thread_acceptance", key)
            return dict(status=200, body=shown(key, thread))
        return mutation(request, data, action)
