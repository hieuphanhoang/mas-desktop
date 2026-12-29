"""Owner-only routes for the lead of a project and for work that needs the Owner."""
from fastapi import Query, Request
from fastapi.responses import JSONResponse

from .attention import Attention
from .common import Problem
from .generated import AttentionItem, ProjectLead
from .leads import choose, lead


def install_attention_routes(app, runtime, body, mutation):
    store = runtime.store
    attention = app.state.attention = Attention(store, runtime.logs, runtime.schedules)

    def shown(model, value):
        return model.model_validate(value).model_dump(mode="json", exclude_unset=True)

    @app.get("/api/v1/projects/{project_id}/lead")
    async def project_lead(project_id: str):
        return JSONResponse(shown(ProjectLead, lead(store, store.project(project_id))))

    @app.put("/api/v1/projects/{project_id}/lead")
    async def choose_lead(project_id: str, request: Request):
        data = await body(request)

        def action():
            if not isinstance(data, dict) or set(data) != {"agent_id"} or not isinstance(data["agent_id"], str | None):
                raise Problem(422, "validation_error", "Expected only an agent_id; null takes the choice back.")
            return dict(status=200, body=shown(ProjectLead, choose(store, store.project(project_id), data["agent_id"])))
        return mutation(request, data, action)

    @app.get("/api/v1/attention")
    async def list_attention(request: Request, limit: int = Query(50, ge=1, le=100),
                             cursor: str | None = Query(None, min_length=1, max_length=2048)):
        items, next_cursor = store.paginate([] if cursor else attention.items(), request.state.principal + ":attention", limit, cursor)
        return JSONResponse(dict(items=[shown(AttentionItem, item) for item in items], next_cursor=next_cursor))

    @app.post("/api/v1/attention/{attention_id}/dismiss")
    async def dismiss_attention(attention_id: str, request: Request):
        data = await body(request)

        def action():
            if data is not None:
                raise Problem(422, "validation_error", "This operation takes no request body.")
            return dict(status=200, body=attention.dismiss(attention_id))
        return mutation(request, data, action)
