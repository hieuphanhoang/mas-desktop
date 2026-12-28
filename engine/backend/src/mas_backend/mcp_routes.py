"""Owner-only routes for MCP servers, their import and the choice of each agent."""
from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .common import Problem
from .generated import AgentMcpServers, McpImportSource, McpServer, SaveMcpServerRequest
from .mcp_import import McpImport


def install_mcp_routes(app, runtime, body, mutation, mutation_response, settings_home=None):
    servers, imports, store = runtime.mcp, McpImport(runtime.mcp, settings_home), runtime.store

    def invalid(details=()):
        return Problem(422, "validation_error", "The request is not valid.", list(details))

    def definition(value):
        """Never echo the input: it can hold a secret."""
        try:
            return SaveMcpServerRequest.model_validate(value).model_dump(mode="json", exclude_unset=True)
        except ValidationError as error:
            raise invalid(dict(location="/".join(map(str, e["loc"])), code=e["type"], message=e["msg"][:2000])
                          for e in error.errors()[:100]) from None

    def without_secrets(data):
        """What the receipt may remember of a request."""
        if not isinstance(data, dict) or not isinstance(data.get("values"), list):
            return data
        return dict(data, values=[dict(item, value=str(item["value"])[-4:]) if isinstance(item, dict) and item.get("secret") is not False and "value" in item
                                  else item for item in data["values"]])

    def answer(status, value):
        return dict(status=status, body=McpServer.model_validate(value).model_dump(mode="json"))

    @app.get("/api/v1/mcp-servers")
    async def list_servers():
        return JSONResponse(dict(items=[McpServer.model_validate(value).model_dump(mode="json") for value in servers.list()]))

    @app.post("/api/v1/mcp-servers")
    async def create_server(request: Request):
        data = await body(request)
        return mutation(request, without_secrets(data), lambda: answer(201, servers.create(definition(data))))

    @app.get("/api/v1/mcp-servers/import")
    async def list_imports():
        return JSONResponse(dict(items=[McpImportSource.model_validate(value).model_dump(mode="json") for value in imports.sources()[0]]))

    @app.post("/api/v1/mcp-servers/import")
    async def import_servers(request: Request):
        data = await body(request)

        def action():
            items = data.get("items") if isinstance(data, dict) and set(data) == {"items"} else None
            if (not isinstance(items, list) or not 1 <= len(items) <= 100
                    or not all(isinstance(item, dict) and set(item) <= {"import_id", "secret"} and isinstance(item.get("import_id"), str)
                               and isinstance(item.get("secret", []), list) and all(isinstance(name, str) for name in item.get("secret", [])) for item in items)
                    or len({item["import_id"] for item in items}) < len(items)):
                raise invalid()
            found = imports.copy(items)
            return dict(status=201, body=dict(items=[McpServer.model_validate(value).model_dump(mode="json") for value in found["items"]]))
        return mutation(request, data, action)

    @app.put("/api/v1/mcp-servers/{server_id}")
    async def update_server(server_id: str, request: Request):
        data = await body(request)
        return mutation(request, without_secrets(data), lambda: answer(200, servers.update(server_id, definition(data))))

    @app.delete("/api/v1/mcp-servers/{server_id}")
    async def delete_server(server_id: str, request: Request):
        return mutation(request, None, lambda: dict(status=200, body=servers.delete(server_id)))

    @app.post("/api/v1/mcp-servers/{server_id}/approve")
    async def approve_server(server_id: str, request: Request):
        data = await body(request)

        def action():
            if not isinstance(data, dict) or set(data) != {"digest"} or not isinstance(data["digest"], str):
                raise invalid()
            return answer(200, servers.approve(server_id, data["digest"]))
        return mutation(request, data, action)

    @app.post("/api/v1/mcp-servers/{server_id}/test")
    async def test_server(server_id: str, request: Request):
        with store.receipt(request.state.principal, request.method, request.url.path, request.headers["idempotency-key"], None) as receipt:
            if receipt["state"] == "pending":
                receipt["response"] = answer(200, await servers.test(server_id))
        return mutation_response(request, receipt["response"])

    @app.get("/api/v1/projects/{project_id}/agents/{agent_id}/mcp-servers")
    async def agent_servers(project_id: str, agent_id: str):
        _, agent = runtime.agent(project_id, agent_id)
        return JSONResponse(AgentMcpServers.model_validate(servers.agent(project_id, agent)).model_dump(mode="json"))

    @app.put("/api/v1/projects/{project_id}/agents/{agent_id}/mcp-servers")
    async def choose_servers(project_id: str, agent_id: str, request: Request):
        data = await body(request)

        def valid(item):
            tools = item.get("tools") if isinstance(item, dict) and set(item) == {"server_id", "tools"} and isinstance(item["server_id"], str) else 0
            return tools is None or isinstance(tools, list) and len(tools) <= 500 and all(isinstance(name, str) and 0 < len(name) <= 200 for name in tools)

        def action():
            _, agent = runtime.agent(project_id, agent_id)
            items = data.get("items") if isinstance(data, dict) and set(data) == {"items"} else None
            if not isinstance(items, list) or len(items) > 50 or not all(map(valid, items)):
                raise invalid()
            view = servers.choose(project_id, agent, items)
            return dict(status=200, body=AgentMcpServers.model_validate(view).model_dump(mode="json"))
        return mutation(request, data, action)
