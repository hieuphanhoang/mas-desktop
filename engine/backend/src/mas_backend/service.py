"""Status, clean stop and start tokens of the running engine itself."""
import asyncio

from fastapi import Request
from fastapi.responses import JSONResponse

from .common import Problem

ROUTES = {"/api/v1/service", "/api/v1/service/stop", "/api/v1/service/start-token"}


def install_service_routes(app, runtime, owner, body, mutation):
    app.state.shutdown = lambda: None  # set by whoever runs the server

    def status():
        return dict(state="stopping" if runtime.stopping else "running",
                    started_by="desktop" if owner.desktop else "command", answers=runtime.chats.workload(),
                    next_run=runtime.schedules.next_run(), **runtime.workload())

    async def leave_when_idle():
        while tasks := [*runtime.tasks.values(), *runtime.chats.tasks()]:
            await asyncio.wait(tasks)
        app.state.shutdown()

    @app.get("/api/v1/service")
    async def service():
        return status()

    @app.post("/api/v1/service/stop")
    async def stop(request: Request):
        data = await body(request)

        def action():
            if data not in (dict(runs="finish"), dict(runs="cancel")):
                raise Problem(422, "validation_error", "Expected only runs: finish or cancel.")
            runtime.stopping = True
            return dict(status=202, body=status())

        response = mutation(request, data, action)
        if response.status_code == 202:
            if data["runs"] == "cancel":
                app.state.shutdown()  # closing the runtime cancels what still runs
            else:
                app.state.leaving = asyncio.create_task(leave_when_idle())
        return response

    @app.post("/api/v1/service/start-token")
    async def start_token(request: Request):
        if request.state.principal != "instance":
            raise Problem(403, "forbidden", "Only the mas command may ask for a start address.")
        return JSONResponse(dict(start_token=owner.start_token()), status_code=201)
