"""Exercise browser account sessions and the existing OpenAI API through the real app."""
import json
from dataclasses import replace

import httpx
import pytest

from client import AntiFraudClient
from config import AppConfig
from main import create_app


WEB = "/chat/session/completions"
OPENAI = "/v1/chat/completions"


@pytest.fixture
async def account_chat():
    cfg = replace(AppConfig(), base_url="https://upstream.test", proxy_api_key="test-proxy",
                  access_token="test-A", refresh_token="", token_state_file="", chat_key="")
    owners = {"Bearer test-A": "owner-A", "Bearer test-B": "owner-B"}
    sessions = {}
    chats = []

    async def official(request):
        path = request.url.path
        owner = owners[request.headers["authorization"]]
        if path == "/api/v1/user/me":
            assert request.method == "GET"
            data = {"id": owner}
        elif path == "/api/ai/create_session":
            assert request.method == "POST"
            data = "session-" + str(len(sessions) + 1)
            sessions[data] = owner
        elif path == "/api/v1/conversations":
            assert request.method == "GET" and request.url.params["user"] == owner
            data = {"items": [{"conversation_id": i, "title": "Test title"} for i, user in sessions.items()
                              if user == owner], "has_more": False}
        else:
            assert path == "/api/ai/chat" and request.method == "POST"
            body = json.loads(await request.aread())
            assert body["query"] == body["text"] and body["conversation_id"] == body["session_id"]
            assert sessions[body["session_id"]] == owner
            mode = body["answer_mode"]
            chats.append((body["session_id"], body["text"], mode))
            # Multiple content events per phase reveal duplicated brief events
            # and accidental mixing of the two variants into delta.content.
            tokens = ("Expanded ", "answer") if mode in {"detailed", "english_detailed"} else ("Brief ", "answer")
            body = "".join("data: " + json.dumps({"code": 200, "data": {"type": "answer", "answer": chunk}})
                           + "\n\n" for chunk in tokens)
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=body + "data: [DONE]\n\n")
        return httpx.Response(200, json={"code": 200, "data": data})

    async with httpx.AsyncClient(transport=httpx.MockTransport(official)) as raw:
        app = create_app(cfg)
        app.state.service = AntiFraudClient(cfg, raw)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://127.0.0.1",
                                     headers={"Authorization": "Bearer test-proxy"}) as api:
            yield api, sessions, chats


def question(text):
    return {"role": "user", "content": text}


def events(response):
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
    data = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
    assert data[-1] == "[DONE]" and data.count("[DONE]") == 1
    return [json.loads(item) for item in data[:-1]]


def answer(chunks):
    return "".join(e["choices"][0]["delta"].get("content", "") for e in chunks if "choices" in e)


@pytest.mark.parametrize(("model", "mode"), [("fanzha-ai", "normal"), ("fanzha-ai-en", "english")])
async def test_web_followup_reuses_real_session_and_sends_only_latest_text(account_chat, model, mode):
    api, sessions, chats = account_chat
    first = await api.post(WEB, json={"model": model, "conversation": None,
                                     "messages": [question("Question one")], "stream": True})
    first_events = events(first)
    assert answer(first_events) == "Brief answer" and all("brief_reply" not in e for e in first_events)
    handle, scope = first.headers["x-conversation-handle"], first.headers["x-conversation-scope"]
    listing = (await api.get("/chat/history")).json()
    assert listing["items"][0]["id"] == handle and listing["scope"] == scope
    second = await api.post(WEB, json={"model": model, "conversation": handle,
                                      "messages": [question("Question two")], "stream": True})
    assert answer(events(second)) == "Brief answer"
    assert second.headers["x-conversation-handle"] == handle and second.headers["x-conversation-scope"] == scope
    session, = sessions
    assert chats == [(session, "Question one", mode), (session, "Question two", mode)]


async def test_openai_api_keeps_independent_sessions_and_client_supplied_context(account_chat):
    api, sessions, chats = account_chat
    messages = [question("Earlier question"), {"role": "assistant", "content": "Earlier answer"},
                question("Latest question")]
    for _ in range(2):
        response = await api.post(OPENAI, json={"messages": messages})
        assert response.status_code == 200
        assert response.json()["choices"][0]["message"]["content"] == "Brief answer"
        assert "x-conversation-handle" not in response.headers
    assert len(sessions) == 2 and chats[0][0] != chats[1][0]
    assert all(all(m["content"] in prompt for m in messages) for _, prompt, _ in chats)


@pytest.mark.parametrize("messages", [[], [question("old"), question("new")], [{"role": "assistant", "content": "reply"}],
                                      [{"role": "user", "content": [{"type": "text", "text": "block"}]}]])
async def test_web_rejects_invalid_messages_before_creating_conversation(account_chat, messages):
    api, sessions, chats = account_chat
    response = await api.post(WEB, json={"messages": messages})
    assert response.status_code == 400 and not sessions and not chats


async def test_web_rejects_deleted_or_other_accounts_handle_without_creating_or_writing(account_chat):
    api, sessions, chats = account_chat
    created = await api.post(WEB, json={"messages": [question("Start")]})
    assert created.status_code == 200
    payload = {"conversation": created.headers["x-conversation-handle"], "messages": [question("Follow up")]}
    assert (await api.post(WEB, json=payload, headers={"X-Upstream-Token": "test-B"})).status_code == 404
    assert len(sessions) == 1 and len(chats) == 1
    sessions.clear()
    assert (await api.post(WEB, json=payload)).status_code == 404
    assert not sessions and len(chats) == 1


@pytest.mark.parametrize(("model", "modes"), [("fanzha-ai-deep", ["normal", "detailed"]),
                                            ("fanzha-ai-en-deep", ["english", "english_detailed"])])
async def test_deep_brief_event_is_complete_once_and_only_on_web(account_chat, model, modes):
    api, sessions, chats = account_chat
    payload = {"model": model, "messages": [question("A question")], "stream": True}
    web = events(await api.post(WEB, json=payload))
    public = events(await api.post(OPENAI, json=payload))
    assert [event["brief_reply"] for event in web if "brief_reply" in event] == ["Brief answer"]
    assert all("brief_reply" not in event and "choices" in event for event in public)
    assert answer(web) == answer(public) == "Expanded answer"
    assert len(sessions) == 2 and [c[2] for c in chats] == modes * 2
    assert chats[0][0] == chats[1][0] != chats[2][0] == chats[3][0]
