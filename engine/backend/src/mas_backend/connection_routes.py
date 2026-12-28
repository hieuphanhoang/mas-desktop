"""Owner-only routes for connections and for what pays for an agent."""
from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .common import Problem
from .connection_checks import ConnectionChecks
from .connections import key_hint
from .generated import AgentView, Connection, ConnectionStatus, ConnectionTest, CreateConnectionRequest, ModelOption, UpdateConnectionRequest


def install_connection_routes(app, runtime, body, mutation, mutation_response):
    connections = runtime.connections
    checks = app.state.connection_checks = ConnectionChecks(runtime)

    def checked(model, value):
        try:
            model.model_validate(value)
        except ValidationError as error:
            # Never echo the input: it can hold a key.
            raise Problem(422, "validation_error", "Invalid connection.", [
                dict(location="/".join(map(str, e["loc"])), code=e["type"], message=e["msg"][:2000]) for e in error.errors()[:100]]) from None
        return value

    def without_key(data):
        """What the receipt may remember of a request."""
        return dict(data, key=key_hint(str(data["key"]))) if isinstance(data, dict) and "key" in data else data

    def answer(status, value):
        return dict(status=status, body=Connection.model_validate(value).model_dump(mode="json"))

    async def once(request, status, action):
        """Like mutation, for work that takes a while."""
        with runtime.store.receipt(request.state.principal, request.method, request.url.path,
                                   request.headers["idempotency-key"], None) as receipt:
            if receipt["state"] == "pending":
                receipt["response"] = dict(status=status, body=await action())
        return mutation_response(request, receipt["response"])

    @app.get("/api/v1/connections")
    async def list_connections():
        return JSONResponse(dict(items=[Connection.model_validate(value).model_dump(mode="json") for value in connections.list()]))

    @app.post("/api/v1/connections")
    async def create_connection(request: Request):
        data = await body(request)
        return mutation(request, without_key(data), lambda: answer(201, connections.create(checked(CreateConnectionRequest, data))))

    @app.put("/api/v1/connections/{connection_id}")
    async def update_connection(connection_id: str, request: Request):
        data = await body(request)
        checks.forget(connection_id)
        return mutation(request, without_key(data), lambda: answer(200, connections.update(connection_id, checked(UpdateConnectionRequest, data))))

    @app.delete("/api/v1/connections/{connection_id}")
    async def delete_connection(connection_id: str, request: Request):
        checks.forget(connection_id)
        return mutation(request, None, lambda: dict(status=200, body=connections.delete(connection_id)))

    @app.get("/api/v1/connections/{connection_id}/status")
    async def connection_status(connection_id: str):
        return JSONResponse(ConnectionStatus.model_validate(await checks.status(connection_id)).model_dump(mode="json"))

    @app.post("/api/v1/connections/{connection_id}/test")
    async def test_connection(connection_id: str, request: Request):
        async def action():
            return ConnectionTest.model_validate(await checks.test(connection_id)).model_dump(mode="json")
        return await once(request, 200, action)

    @app.post("/api/v1/connections/{connection_id}/sign-in")
    async def open_sign_in(connection_id: str, request: Request):
        return mutation(request, None, lambda: dict(status=202, body=checks.open_sign_in(connection_id)))

    @app.get("/api/v1/connections/{connection_id}/models")
    async def list_models(connection_id: str):
        found = await checks.models(connection_id)
        return JSONResponse(dict(items=[ModelOption.model_validate(value).model_dump(mode="json") for value in found["items"]]))

    @app.put("/api/v1/projects/{project_id}/agents/{agent_id}/connection")
    async def set_agent_connection(project_id: str, agent_id: str, request: Request):
        data = await body(request)
        await runtime.refresh_liveness(project_id, agent_id)

        def action():
            if (not isinstance(data, dict) or not {"connection_id"} <= set(data) <= {"connection_id", "start_new_session"}
                    or not isinstance(data["connection_id"], str) or not isinstance(data.get("start_new_session", False), bool)):
                raise Problem(422, "validation_error", "Expected a connection_id and optionally start_new_session.")
            view = runtime.choose_connection(project_id, agent_id, data["connection_id"], data.get("start_new_session", False))
            return dict(status=200, body=AgentView.model_validate(view).model_dump(mode="json", exclude_unset=True))
        return mutation(request, data, action)
