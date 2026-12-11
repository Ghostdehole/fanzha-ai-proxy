from dataclasses import replace

import httpx
import pytest

from account_history import PAGE_SIZE
from client import AntiFraudClient
from config import AppConfig
from errors import APIError
from main import create_app


@pytest.fixture
async def history_app():
    cfg = replace(AppConfig(), base_url="https://upstream.test", proxy_api_key="proxy-key",
                  access_token="server-token", refresh_token="", token_state_file="")
    calls = []
    records = [{"conversation_id": f"record-{n}", "title": f"Title {n}", "updated_at": "2026-01-03T12:34:00",
                "user_id": 123, "internal": "private-field"} for n in range(PAGE_SIZE + 1)]
    pairs = [{"id": n, "conversation_id": "record-0", "question": f"Question {n}", "answer": f"Answer {n}",
              "created_at": 1000 + n, "model_params": {"private": True}} for n in reversed(range(24))]
    pairs[-1]["answer_detail"] = "Expanded reply"
    pairs[0]["answer"] = None
    pairs[0]["answer_detail"] = "Only expanded reply"

    def upstream(request):
        assert request.method == "GET"
        assert "no-store" in request.headers["cache-control"]
        token = request.headers["authorization"]
        calls.append((request.url.path, token))
        owner = {"Bearer server-token": "account-A", "Bearer external-B": "account-B"}[token]
        params = request.url.params
        if request.url.path == "/api/v1/user/me":
            data = {"id": owner, "email": "private-field"}
        elif request.url.path == "/api/v1/conversations":
            assert params["user"] == owner and params["sort_by"] == "-updated_at"
            offset, limit = int(params["offset"]), int(params["limit"])
            data = {"items": records[offset:offset + limit], "has_more": offset + limit < len(records)}
        else:
            assert request.url.path == "/api/v1/conversations/record-0"
            assert dict(params) == {"user": owner, "conversation_id": "record-0"}
            data = pairs
        return httpx.Response(200, json={"code": 200, "data": data})

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as http:
        app = create_app(cfg)
        app.state.service = AntiFraudClient(cfg, http)
        yield app, calls, records, pairs


_AUTH = {"Authorization": "Bearer proxy-key"}


async def test_all_pages_and_complete_timestamp_ordered_account_history(history_app):
    app, _, _, _ = history_app
    transport = httpx.ASGITransport(app, client=("127.0.0.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8088", headers=_AUTH) as api:
        response = await api.get("/chat/history?user=other", headers={"Origin": "http://127.0.0.1:8088"})
        assert response.status_code == 200
        assert "no-store" in response.headers["cache-control"]
        assert "X-Upstream-Token" in response.headers["vary"]
        assert "account-A" not in response.text and "private-field" not in response.text
        first = response.json()
        assert first["next_page"] == 2 and len(first["items"]) == PAGE_SIZE
        second = (await api.get("/chat/history?page=2")).json()
        assert second["next_page"] is None and [r["title"] for r in second["items"]] == [f"Title {PAGE_SIZE}"]
        assert first["scope"] == second["scope"]
        assert first["items"][0]["updated_at"] == "2026-01-03T12:34:00"
        handle = first["items"][0]["id"]
        reply = await api.get("/chat/history/" + handle)
        assert reply.status_code == 200 and "no-store" in reply.headers["cache-control"]
        assert "model_params" not in reply.text and reply.json()["scope"] == first["scope"]
        messages = reply.json()["messages"]
        assert len(messages) == 48 and len({m["id"] for m in messages}) == 48
        assert messages[:2] == [{"role": "user", "id": "0-user", "content": "Question 0"},
                                {"role": "assistant", "id": "0-assistant", "content": "Answer 0", "detail": "Expanded reply"}]
        assert messages[-1] == {"role": "assistant", "id": "23-assistant", "content": "Only expanded reply"}


async def test_history_handles_cannot_be_reused_by_different_account_or_forged(history_app):
    app, calls, _, _ = history_app
    transport = httpx.ASGITransport(app, client=("127.0.0.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1", headers=_AUTH) as api:
        a = (await api.get("/chat/history")).json()
        external = {"X-Upstream-Token": "external-B"}
        b = (await api.get("/chat/history", headers=external)).json()
        assert a["scope"] != b["scope"] and a["items"][0]["id"] != b["items"][0]["id"]
        handle = a["items"][0]["id"]
        for target, headers in ((handle, external), (handle.replace("record-0", "record-1"), {}), ("record-0", {})):
            assert (await api.get("/chat/history/" + target, headers=headers)).status_code == 404
        assert not any(path.endswith("/record-0") or path.endswith("/record-1") for path, _ in calls)


async def test_history_restricts_other_origins_and_remote_shared_keys(history_app):
    app, calls, _, _ = history_app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8088",
                                 headers=_AUTH) as local:
        assert (await local.get("/chat/history", headers={"Origin": "http://localhost:5050"})).status_code == 403
        assert (await local.get("/chat/history", headers={"Sec-Fetch-Site": "same-site"})).status_code == 403
        assert (await local.get("/chat/history?page=0")).status_code == 400
    remote = httpx.ASGITransport(app, client=("198.51.100.1", 1234))
    async with httpx.AsyncClient(transport=remote, base_url="https://proxy.test") as api:
        assert (await api.get("/chat/history")).status_code == 401
        assert (await api.get("/chat/history", headers=_AUTH)).status_code == 403
        assert not calls
        assert (await api.get("/chat/history", headers={**_AUTH, "X-Upstream-Token": "external-B"})).status_code == 200
        assert {token for _, token in calls} == {"Bearer external-B"}


async def test_history_rejects_mismatched_detail_and_malformed_list(history_app):
    app, _, records, pairs = history_app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://127.0.0.1", headers=_AUTH) as api:
        data = (await api.get("/chat/history")).json()
        pairs[-1]["conversation_id"] = "wrong-conversation"
        result = await api.get("/chat/history/" + data["items"][0]["id"])
        assert result.status_code == 502 and "Question 0" not in result.text
        records[0]["title"] = {"unexpected": "shape"}
        assert (await api.get("/chat/history")).status_code == 502


async def test_create_and_continue_only_the_current_accounts_listed_conversation(history_app, monkeypatch):
    app, _, records, _ = history_app
    history = app.state.service.history
    created = []

    async def create(token):
        created.append(token)
        return "new-record"

    monkeypatch.setattr(app.state.service, "create_session", create)
    record, scope, handle = await history.conversation(None)
    assert record == "new-record" and created == [None]
    records.append({"conversation_id": record, "title": "New"})
    assert await history.conversation(None, handle) == (record, scope, handle)
    with pytest.raises(APIError) as other:
        await history.conversation("external-B", handle)
    assert other.value.status_code == 404
    records.pop()
    with pytest.raises(APIError) as gone:
        await history.conversation(None, handle)
    assert gone.value.status_code == 404 and created == [None]


@pytest.mark.parametrize(("behavior", "status"), [
    ("immediate", 200), ("delayed", 200), ("unchanged", 409), ("unacknowledged", 502),
    ("verification_error", 502),
])
async def test_official_delete_checks_every_page_and_never_blindly_repeats_write(history_app, monkeypatch, behavior, status):
    app, _, records, _ = history_app
    history = app.state.service.history
    target = records[-1]
    raw_id = target["conversation_id"]
    data = await history.page(2, None)
    path = "/chat/history/" + data["items"][0]["id"]
    original = app.state.service._request_json
    mutations = []
    offsets = []

    async def track(method, url, token=None, **kwargs):
        if method == "POST":
            assert url == history.url + "/" + raw_id + "/delete" and token is None
            mutations.append(url)
            if behavior == "immediate":
                records.remove(target)
            return {"code": 0 if behavior == "unacknowledged" else 200}
        if mutations and url == history.url:
            offsets.append(kwargs["params"]["offset"])
            if behavior == "verification_error":
                raise APIError("Upstream request failed.")
            if behavior == "delayed" and offsets.count(0) == 2:
                records.remove(target)
        return await original(method, url, token, **kwargs)

    monkeypatch.setattr(app.state.service, "_request_json", track)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://127.0.0.1", headers=_AUTH) as api:
        headers = {"X-History-Action": "delete"}
        assert (await api.delete(path)).status_code == 400
        assert (await api.delete(path, headers={**headers, "X-Upstream-Token": "external-B"})).status_code == 404
        assert (await api.delete(path, headers={**headers, "Origin": "http://localhost:9090"})).status_code == 403
        assert (await api.delete("/chat/history/all", headers=headers)).status_code == 404
        assert not mutations
        result = await api.delete(path, headers=headers)
        assert result.status_code == status and len(mutations) == 1
        if status == 200:
            assert result.json() == {"deleted": True, "scope": data["scope"]}
            assert (await api.delete(path, headers=headers)).status_code == 200 and len(mutations) == 1
            assert (await api.get(path)).status_code == 404
        if behavior in {"delayed", "unchanged"}:
            assert PAGE_SIZE in offsets
        if status != 200:
            assert "deleted" not in result.json() and target in records


async def test_skip_full_page_of_soft_deleted_records_and_refuse_their_previous_handles(history_app):
    app, _, records, _ = history_app
    history = app.state.service.history
    old = (await history.page(1, None))["items"][0]["id"]
    for row in records[:PAGE_SIZE]:
        row["is_deleted"] = True
    page = await history.page(1, None)
    assert page["next_page"] is None and [r["title"] for r in page["items"]] == [f"Title {PAGE_SIZE}"]
    with pytest.raises(APIError) as gone:
        await history.detail(old, None)
    assert gone.value.status_code == 404


async def test_repeated_official_page_cannot_confirm_absence(history_app, monkeypatch):
    app, _, records, _ = history_app
    history = app.state.service.history
    data = await history.page(2, None)
    handle = data["items"][0]["id"]
    original = app.state.service._request_json

    async def repeated(method, url, token=None, **kwargs):
        if url == history.url:
            assert method == "GET"
            return {"data": {"items": records[:PAGE_SIZE], "has_more": kwargs["params"]["offset"] == 0}}
        return await original(method, url, token, **kwargs)

    monkeypatch.setattr(app.state.service, "_request_json", repeated)
    with pytest.raises(APIError) as ambiguous:
        await history.delete(handle, None)
    assert ambiguous.value.status_code == 502
