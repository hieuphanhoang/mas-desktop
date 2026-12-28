"""Owner-only routes for chats about an opened folder."""
from fastapi import Query, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .common import Problem, encoded
from .generated import Chat, ChatDocument, ChatMessage, CreateChatRequest, SendChatMessageRequest, UpdateChatRequest

CHATS = "/api/v1/projects/{project_id}/folders/{folder_id}/chats"
CHAT = CHATS + "/{chat_id}"


def checked(model, data):
    """The request's fields. Only the effort may be null: it means the provider's own default."""
    try:
        value = model.model_validate(data, strict=True).model_dump(mode="json", exclude_unset=True)
    except ValidationError as error:
        raise Problem(422, "validation_error", "Invalid chat request.", [
            dict(location="/".join(map(str, e["loc"])), code=e["type"], message=e["msg"][:2000]) for e in error.errors()[:100]]) from None
    empty = [name for name, given in value.items() if given is None and name != "effort"]
    if empty or not value:
        raise Problem(422, "validation_error", f"{empty[0]} cannot be empty." if empty else "Name what to change.")
    return value


def shown(model, value):
    return model.model_validate(value).model_dump(mode="json")


def install_chat_routes(app, runtime, events, body, mutation_response):
    chats, store = runtime.chats, runtime.store

    def receipt(request, data):
        """It holds IDs only, never a text: nothing of a deleted chat may stay behind."""
        try:
            encoded(data)
        except UnicodeEncodeError:  # half of an emoji, for example
            raise Problem(422, "validation_error", "The text holds characters that are not valid.") from None
        return store.receipt(request.state.principal, request.method, request.url.path, request.headers["idempotency-key"], data)

    def answer(request, result, show):
        return mutation_response(request, result) if "problem" in result else JSONResponse(show(result["body"]), status_code=result["status"])

    def change(request, data, status, action, show, stored=lambda: None):
        with receipt(request, data) as kept:
            if kept["state"] == "pending":
                kept["response"] = dict(status=status, body=action())
        stored()
        return answer(request, kept["response"], show)

    @app.get(CHATS)
    async def list_chats(project_id: str, folder_id: str):
        return JSONResponse(dict(items=[shown(Chat, chat) for chat in chats.list(project_id, folder_id)]))

    @app.post(CHATS)
    async def create_chat(project_id: str, folder_id: str, request: Request):
        data = await body(request)
        return change(request, data, 201, lambda: chats.create(project_id, folder_id, checked(CreateChatRequest, data))["chat_id"],
                      lambda chat_id: shown(Chat, chats.view(chats.find(project_id, folder_id, chat_id))))

    @app.get(CHAT)
    async def get_chat(project_id: str, folder_id: str, chat_id: str):
        return JSONResponse(shown(ChatDocument, chats.document(chats.find(project_id, folder_id, chat_id))))

    @app.put(CHAT)
    async def update_chat(project_id: str, folder_id: str, chat_id: str, request: Request):
        data = await body(request)
        find = lambda: chats.find(project_id, folder_id, chat_id)
        return change(request, data, 200, lambda: chats.update(find(), checked(UpdateChatRequest, data)), lambda _: shown(Chat, chats.view(find())))

    @app.delete(CHAT)
    async def delete_chat(project_id: str, folder_id: str, chat_id: str, request: Request):
        return change(request, None, 200, lambda: chats.delete(chats.find(project_id, folder_id, chat_id)), lambda _: dict(chat_id=chat_id, deleted=True))

    @app.post(CHAT + "/messages")
    async def send_message(project_id: str, folder_id: str, chat_id: str, request: Request):
        data = await body(request)
        find, asked = (lambda: chats.find(project_id, folder_id, chat_id)), []

        def action():
            question = checked(SendChatMessageRequest, data)
            asked.append(chats.ask(find(), question["text"], question.get("attachments", [])))
            return [message["message_id"] for message in chats.messages(find())[-2:]]

        def begin():  # before the reply is made: an answer without a writer counts as interrupted
            for new in asked:
                chats.begin(new)

        return change(request, data, 202, action, lambda ids: {
            role: shown(ChatMessage, chats.message(find(), ident)) for role, ident in zip(("question", "answer"), ids)}, begin)

    @app.get(CHAT + "/messages/{message_id}")
    async def get_message(project_id: str, folder_id: str, chat_id: str, message_id: str, after: int | None = Query(None, ge=0)):
        chat = chats.find(project_id, folder_id, chat_id)
        message = (chats.message(chat, message_id) if after is None else await chats.wait(chat, message_id, after, events.closing))
        return JSONResponse(shown(ChatMessage, message))

    @app.post(CHAT + "/messages/{message_id}/stop")
    async def stop_message(project_id: str, folder_id: str, chat_id: str, message_id: str, request: Request):
        find = lambda: chats.find(project_id, folder_id, chat_id)
        with receipt(request, None) as kept:
            if kept["state"] == "pending":
                await chats.stop(find(), message_id)
                kept["response"] = dict(status=200, body=None)
        return answer(request, kept["response"], lambda _: shown(ChatMessage, chats.message(find(), message_id)))
