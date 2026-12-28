"""The client side of the Agent Client Protocol: JSON-RPC 2.0, one message per line.

One call is open at a time. While MAS waits for its answer, the agent reports its work and
asks for permission; both go to the functions given here.
Protocol: https://agentclientprotocol.com/protocol/overview
"""
from .logins import AdapterError

VERSION = 1


class AcpError(Exception):
    """The agent answered a call with an error."""

    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(message)


class Client:
    def __init__(self, turn, *, on_permission, on_update):
        """on_permission gets a tool call and returns True to allow it. on_update gets each session update."""
        self.turn, self.on_permission, self.on_update = turn, on_permission, on_update
        self.events, self.number, self.session = turn.events(), 0, None

    async def call(self, method, **params):
        self.number += 1
        await self.turn.send(dict(jsonrpc="2.0", id=self.number, method=method, params=params))
        async for message in self.events:
            if "method" in message:
                await self.incoming(message)
            elif message.get("id") == self.number:
                if "error" in message:
                    error = message["error"] if isinstance(message["error"], dict) else {}
                    raise AcpError(error.get("code"), str(error.get("message") or "unknown error"))
                if not isinstance(message.get("result"), dict):
                    raise AdapterError("invalid_structured_output", uncertain=True)
                return message["result"]
        raise AdapterError("process_failed")  # it ended without an answer

    async def until(self, ready):
        """Take what the agent reports until ready() is true."""
        while not ready():
            message = await anext(self.events, None)
            if message is None:
                raise AdapterError("process_failed")
            if "method" in message:
                await self.incoming(message)

    async def incoming(self, message):
        params = message.get("params")
        params = params if isinstance(params, dict) else {}
        if message["method"] == "session/update":
            update = params.get("update")
            if isinstance(update, dict) and self.session in (None, params.get("sessionId")):
                self.on_update(update)
        elif message.get("id") is None:
            return  # another notification
        elif message["method"] == "session/request_permission":
            await self.reply(message["id"], result=dict(outcome=self.decide(params)))
        else:  # MAS offers the agent neither files nor a terminal
            await self.reply(message["id"], error=dict(code=-32601, message="MAS does not offer this."))

    def decide(self, params):
        """Only the option that allows or refuses this one call. There is no "always"."""
        call = params.get("toolCall")
        allowed = (isinstance(call, dict) and self.session is not None and params.get("sessionId") == self.session
                   and self.on_permission(call))
        wanted = "allow_once" if allowed else "reject_once"
        options = params.get("options") if isinstance(params.get("options"), list) else []
        choice = next((option.get("optionId") for option in options if isinstance(option, dict) and option.get("kind") == wanted), None)
        return dict(outcome="selected", optionId=choice) if choice else dict(outcome="cancelled")

    async def reply(self, ident, **answer):
        await self.turn.send(dict(jsonrpc="2.0", id=ident, **answer))
