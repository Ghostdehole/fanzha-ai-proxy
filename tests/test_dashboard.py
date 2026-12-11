import copy
import html
import json
import re
from html.parser import HTMLParser
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import httpx
import pytest
from fastapi import FastAPI

from account_display import public_profile
from errors import APIError
from routers import audio_router, chat_router, dashboard


@pytest.fixture
def usage():
    return {"code": 200, "data": {"remaining": 15, "used": 5, "limit": 20, "role": "USER", "exceeded": False, "banned": False, "ban_ttl": 0}}


@pytest.fixture
def dashboard_app():
    app = FastAPI()
    app.include_router(dashboard.router)
    return app


@pytest.fixture
async def client(monkeypatch, usage, dashboard_app):
    service = SimpleNamespace(access_token="private-credential-should-not-display",
                              fetch_usage=AsyncMock(return_value=usage), fetch_profile=AsyncMock(return_value={}))
    dashboard_app.state.service = service
    monkeypatch.setattr(dashboard, "get_upstream_token", lambda request, service: None)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(dashboard_app), base_url="http://127.0.0.1") as client:
        yield client, service


@pytest.mark.parametrize("path", ["/usage", "/v1/dashboard/billing/usage"])
@pytest.mark.parametrize("accept", ["application/json", "application/json, */*", "application/json;q=1, text/html;q=0.5", "application/*", ""])
async def test_usage_json_negotiation_preserves_success(client, usage, path, accept):
    http, service = client
    response = await http.get(path, headers={"Accept": accept})
    assert response.status_code == 200
    assert response.json() == usage
    assert response.headers["Cache-Control"] == "no-store"
    assert "Accept" in response.headers["Vary"]
    service.fetch_usage.assert_awaited_once_with(None)
    service.fetch_profile.assert_not_awaited()


@pytest.mark.parametrize("accept", ["text/html", "text/html,application/xhtml+xml,*/*;q=0.8", "*/*", "text/html;q=1, application/json;q=0.5"])
async def test_html_success_security_headers_and_controls(client, accept):
    http, service = client
    response = await http.get("/usage", headers={"Accept": accept})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert 'data-state="normal"' in response.text
    assert 'value="25"' in response.text
    assert service.access_token not in response.text
    assert service.access_token[:8] not in response.text
    assert 'data-i18n="credentialConfigured"' in response.text
    assert 'data-i18n="errorTitle"' in response.text
    assert 'role="alert" hidden' in response.text
    assert 'id="theme-mode"' in response.text and "toggleLanguage" in response.text
    assert "document.documentElement.lang = lang" in response.text
    assert "用量与账户" in response.text and "配额概览" in response.text
    assert 'data-theme="dark"' in response.text
    assert "onclick=" not in response.text
    assert "style=" not in response.text
    for button in ("refresh-btn", "lang-btn"):
        assert f"document.getElementById('{button}').addEventListener('click'" in response.text
    nonces = re.findall(r'<(?:style|script) nonce="([^"]+)"', response.text)
    assert len(nonces) == 3 and len(set(nonces)) == 1
    csp = response.headers["Content-Security-Policy"]
    assert f"script-src 'nonce-{nonces[0]}'" in csp
    assert f"style-src 'nonce-{nonces[0]}'" in csp
    assert "'unsafe-inline'" not in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


async def test_runtime_fields_follow_the_running_application(client, monkeypatch, dashboard_app):
    http, service = client
    service.cfg = SimpleNamespace(host="::1", port=9090)
    monkeypatch.setattr(dashboard_app, "version", "4.3.1-test")
    before = (await http.get("/usage", headers={"Accept": "text/html"})).text
    assert "<code>[::1]:9090</code>" in before
    assert "<code>fanzha-ai-proxy v4.3.1-test</code>" in before
    assert "已挂载接口</dt><dd>—</dd>" in before
    dashboard_app.include_router(chat_router)
    dashboard_app.include_router(audio_router)
    after = (await http.get("/usage", headers={"Accept": "text/html"})).text
    assert "已挂载接口</dt><dd>Chat · Deep (xxhd) · English (en) · TTS · ASR</dd>" in after


@pytest.mark.parametrize("status_code", [401, 429, 502, 504])
@pytest.mark.parametrize("accept", ["text/html", "application/json, */*"])
async def test_upstream_failures_keep_http_status_and_unknown_state(client, status_code, accept):
    http, service = client
    error = APIError("Upstream quota unavailable <img src=x onerror=alert(1)>.", status_code=status_code, headers={"Retry-After": "60"})
    service.fetch_usage.side_effect = error
    response = await http.get("/usage", headers={"Accept": accept})
    assert response.status_code == status_code
    assert response.headers["Retry-After"] == "60"
    assert response.headers["Cache-Control"] == "no-store"
    if accept.startswith("text/html"):
        assert 'data-state="unknown"' in response.text
        assert 'data-i18n="statusUnknown"' in response.text
        assert 'data-state="normal"' not in response.text
        assert "<img" not in response.text
        assert "&lt;img" in response.text
        assert 'role="alert" hidden' not in response.text
        assert '<div id="metric-remaining-val" class="metric-value">—</div>' in response.text
    else:
        assert response.json() == error.as_dict()


async def test_unexpected_error_does_not_expose_exception_or_credentials(client, caplog):
    http, service = client
    secret = "https://upstream.invalid/?access_token=very-private-credential"
    service.fetch_usage.side_effect = RuntimeError(secret)
    response = await http.get("/usage", headers={"Accept": "text/html"})
    assert response.status_code == 502
    assert 'data-state="unknown"' in response.text
    assert secret not in response.text
    assert secret not in caplog.text


async def test_auth_error_does_not_query_upstream(client, monkeypatch):
    http, service = client
    def no_auth(request, service):
        raise APIError("Missing access token.", status_code=401)
    monkeypatch.setattr(dashboard, "get_upstream_token", no_auth)
    response = await http.get("/usage", headers={"Accept": "text/html"})
    assert response.status_code == 401
    assert 'data-state="unknown"' in response.text
    service.fetch_usage.assert_not_awaited()
    service.fetch_profile.assert_not_awaited()


@pytest.mark.parametrize("key,value", [
    ("remaining", -1), ("remaining", True), ("remaining", "15"),
    ("remaining", 21), ("used", float("nan")), ("limit", float("inf")),
    ("limit", None), ("used", 1 << 54), ("used", {}), ("limit", []),
    ("banned", "false"), ("exceeded", 0), ("ban_ttl", -1),
])
async def test_malformed_telemetry_is_unavailable_not_green(client, usage, key, value):
    http, service = client
    malformed = copy.deepcopy(usage)
    malformed["data"][key] = value
    service.fetch_usage.return_value = malformed
    response = await http.get("/usage", headers={"Accept": "text/html"})
    assert response.status_code == 502
    assert 'data-state="unknown"' in response.text
    assert 'data-state="normal"' not in response.text


@pytest.mark.parametrize("key", ["remaining", "used", "limit", "banned", "exceeded"])
async def test_missing_required_telemetry_is_unavailable(client, usage, key):
    http, service = client
    malformed = copy.deepcopy(usage)
    del malformed["data"][key]
    service.fetch_usage.return_value = malformed
    response = await http.get("/usage", headers={"Accept": "application/json"})
    assert response.status_code == 502
    assert response.json()["error"]["type"] == "upstream_error"


@pytest.mark.parametrize("malformed", [None, [], {}, {"data": None}, {"data": []}, {"data": {}}])
async def test_malformed_top_level_payload_is_unavailable(client, malformed):
    http, service = client
    service.fetch_usage.return_value = malformed
    response = await http.get("/usage", headers={"Accept": "text/html"})
    assert response.status_code == 502
    assert 'data-state="unknown"' in response.text


async def test_optional_role_and_ban_ttl_can_be_absent(client, usage):
    http, service = client
    minimal = copy.deepcopy(usage)
    del minimal["data"]["role"]
    del minimal["data"]["ban_ttl"]
    service.fetch_usage.return_value = minimal
    response = await http.get("/usage", headers={"Accept": "text/html"})
    assert response.status_code == 200
    assert 'data-state="normal"' in response.text
    assert "UNKNOWN" in response.text


@pytest.mark.parametrize("changes,state", [
    ({"banned": True}, "banned"),
    ({"exceeded": True}, "exceeded"),
    ({"remaining": 0}, "exceeded"),
    ({"remaining": 0, "limit": 0}, "exceeded"),
    ({"remaining": 0, "used": 20, "limit": 5e-324}, "exceeded"),
])
async def test_valid_restriction_states_and_zero_limits(client, usage, changes, state):
    http, service = client
    payload = copy.deepcopy(usage)
    payload["data"].update(changes)
    service.fetch_usage.return_value = payload
    response = await http.get("/usage", headers={"Accept": "text/html"})
    assert response.status_code == 200
    assert f'data-state="{state}"' in response.text


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.data = []
        self.script_depth = 0
        self.script_data = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag == "script":
            self.script_depth += 1

    def handle_endtag(self, tag):
        if tag == "script":
            self.script_depth -= 1

    def handle_data(self, data):
        self.data.append(data)
        if self.script_depth:
            self.script_data.append(data)


def test_html_escapes_all_upstream_text_and_does_not_interpolate_it_in_js(usage):
    attack = '</code><img src=x onerror="alert(1)"><script>alert("xss-marker")</script>& {{token_status}}'
    usage["data"]["role"] = attack
    usage["message"] = attack
    page = dashboard.render_dashboard_html(usage, "dont-ever-show-this-token", nonce='safe"nonce')
    parsed = PageParser()
    parsed.feed(page)
    assert all(tag != "img" for tag, attrs in parsed.tags)
    assert sum(tag == "script" for tag, attrs in parsed.tags) == 2
    assert "xss-marker" not in "".join(parsed.script_data)
    assert attack in "".join(parsed.data)
    assert "{{token_status}}" in page
    assert "dont-ever-show-this-token" not in page
    assert any(tag == "script" and attrs.get("nonce") == 'safe"nonce' for tag, attrs in parsed.tags)


def test_direct_render_of_bad_business_response_is_unknown(usage):
    usage["code"] = 401
    assert 'data-state="unknown"' in dashboard.render_dashboard_html(usage, "configured")


async def test_profile_sources_are_separate_and_html_preview_only_shows_public_fields(client, usage):
    http, service = client
    fields = {
        "nickname": "Example <Reader>", "role": "USER", "isVip": False,
        "created_at": "2026-01-02T09:08:07", "qa_today": 0, "voice_asr_today": 2,
        "voice_tts_today": 3, "locale": "zh-CN", "version_mode": "default",
        "elder_font_size": 18, "theme": "light", "followSystem": True,
    }
    private = {"accessToken": "hidden-token", "email": "hidden@example.invalid",
               "phone": "hidden-phone", "user_id": "hidden-id",
               "permissions": ["hidden-permission"], "avatar": "https://hidden.invalid/a"}
    usage["data"].update(fields, **private)
    usage["message"] = "hidden-diagnostic"
    service.fetch_usage.return_value = usage
    page = (await http.get("/usage", headers={"Accept": "text/html"})).text
    for key, value in fields.items():
        row = re.search(rf'<tr data-profile-key="{key}".*?</tr>', page).group()
        display = {True: "Yes", False: "No"}[value] if isinstance(value, bool) else str(value)
        assert f">{html.escape(display)}<" in row
    for marker in ("hidden-", "hidden@example.invalid", "hidden.invalid"):
        assert marker not in page
    preview = json.loads(html.unescape(re.findall(r"<pre><code>(.*?)</code></pre>", page, re.S)[-1]))
    assert preview == {"code": 200, "message": "[redacted]", "data": {key: val for key, val in usage["data"].items() if key not in private}}
    # Machine clients keep the original upstream response even when it has extensions.
    assert (await http.get("/usage", headers={"Accept": "application/json"})).json() == usage


async def test_malformed_optional_profile_fields_leave_quota_available(client, usage):
    http, service = client
    usage["data"].update({"nickname": {"unwanted": "nested-private"}, "isVip": 1,
                          "qa_today": "0", "voice_asr_today": -1, "voice_tts_today": True,
                          "theme": "x" * 257, "followSystem": None})
    service.fetch_usage.return_value = usage
    response = await http.get("/usage", headers={"Accept": "text/html"})
    assert response.status_code == 200
    assert 'data-state="normal"' in response.text
    assert "nested-private" not in response.text
    for key in ("nickname", "isVip", "qa_today", "voice_asr_today", "voice_tts_today", "theme", "followSystem"):
        row = re.search(rf'<tr data-profile-key="{key}".*?</tr>', response.text).group()
        assert '<td>—</td><td>—</td>' in row


async def test_dashboard_reads_both_sources_again_on_each_visit(client, usage, monkeypatch):
    http, service = client
    monkeypatch.setattr(dashboard, "get_upstream_token", lambda request, service: "example-override")
    updated = copy.deepcopy(usage)
    updated["data"].update({"used": 8, "remaining": 12})
    service.fetch_usage.side_effect = [usage, updated]
    service.fetch_profile.side_effect = [{"nickname": "FirstUser", "qa_today": 0},
                                        {"nickname": "SecondUser", "qa_today": 2}]
    first, second = [await http.get("/usage", headers={"Accept": "text/html"}) for _ in range(2)]
    assert "FirstUser" in first.text and "FirstUser" not in second.text
    assert "SecondUser" in second.text and ">12</div>" in second.text
    assert service.fetch_usage.await_args_list == service.fetch_profile.await_args_list == [call("example-override")] * 2
    assert 'data-i18n="profileUnavailable" hidden' in first.text
    assert second.headers["cache-control"] == "no-store"
    assert 'type="file"' not in second.text
    assert "window.addEventListener('pageshow'" in second.text and "if (event.persisted) location.reload()" in second.text


async def test_account_and_usage_fail_independently(client, usage):
    http, service = client
    failure = APIError("Internal credential detail", status_code=503)
    service.fetch_profile.side_effect = [{"nickname": "LiveAccount"}, failure]
    service.fetch_usage.side_effect = [APIError("Quota unavailable", status_code=503), usage]
    first, second = [await http.get("/usage", headers={"Accept": "text/html"}) for _ in range(2)]
    assert first.status_code == 503 and "LiveAccount" in first.text
    assert 'data-state="unknown"' in first.text
    assert second.status_code == 200 and 'data-state="normal"' in second.text
    assert "LiveAccount" not in second.text and failure.message not in second.text
    assert 'data-i18n="profileUnavailable" >' in second.text


async def test_safe_extended_telemetry_and_recursive_redaction(client, usage):
    http, service = client
    usage.update({"message": "Quota available", "period": {"start": "2026-05-01", "unit": "month"}})
    usage["data"]["plan"] = {"name": "Pro", "status": "active", "limits": [{"extra_requests": 16}]}
    usage["data"]["diagnostics"] = {
        "label": "example-private", "traceId": 4321, "accessToken": "example-hidden-secret",
        "readings": [{"left": 7, "permissions": ["example-private-permission"],
                      "message": "Bearer example-credential", "plan": "person@example.invalid"}],
    }
    service.fetch_usage.return_value = usage
    page = (await http.get("/usage", headers={"Accept": "text/html"})).text
    preview = json.loads(html.unescape(re.findall(r"<pre><code>(.*?)</code></pre>", page, re.S)[-1]))
    assert preview["period"] == usage["period"]
    assert preview["message"] == "Quota available"
    assert preview["data"]["plan"] == usage["data"]["plan"]
    assert preview["data"]["diagnostics"] == {
        "label": "[redacted]", "readings": [{"left": 7, "message": "[redacted]", "plan": "[redacted]"}],
    }


async def test_diagnostics_have_bounded_depth_and_size_and_profile_values_are_filtered(client, usage):
    http, service = client
    usage["data"].update({"nickname": "reader@example.invalid", "period": "2026-05",
                          "nested": {"a": {"b": {"c": {"d": {"e": {"f": 1}}}}}},
                          "samples": list(range(500))})
    service.fetch_profile.return_value = {"nickname": "Bearer fixture-credential", "role": "user@example.invalid"}
    page = (await http.get("/usage", headers={"Accept": "text/html"})).text
    assert "example.invalid" not in page and "fixture-credential" not in page
    data = json.loads(html.unescape(re.findall(r"<pre><code>(.*?)</code></pre>", page, re.S)[-1]))["data"]
    assert data["period"] == "2026-05" and "nickname" not in data
    assert "[truncated]" in json.dumps(data["nested"])
    assert 0 < len(data["samples"]) < 192


def test_extra_diagnostic_numbers_require_metric_semantics():
    source = {
        "employeeNumber": 123456, "unrecognized": 987654, "status": 54321,
        "requests": [1314, 2718], "dailyCounts": [0, 2], "calls_per_day": 19,
        "unfamiliar": {"details": 5150, "latencyMilliseconds": 14.5,
                       "extra_requests": 8, "quotaLeft": 0, "count": 12345678901},
    }
    result = dashboard._diagnostic_extras(source, set(), [192])
    hidden = "[redacted]"
    assert result == {
        "unrecognized": hidden, "status": hidden, "requests": [hidden, hidden],
        "dailyCounts": [0, 2], "calls_per_day": 19,
        "unfamiliar": {"details": hidden, "latencyMilliseconds": 14.5,
                       "extra_requests": 8, "quotaLeft": 0, "count": hidden},
    }


@pytest.mark.parametrize("created_at", [
    "2024-02-29", "2026-12-11T18:04:15", "2026-12-11 18:04:15.123456",
    "2026-12-11T18:04:15Z", "2026-12-11T18:04:15.123456789+08:00",
])
def test_profile_keeps_source_date_precision_and_timezone(created_at):
    assert public_profile({"created_at": created_at}) == {"created_at": created_at}


@pytest.mark.parametrize("created_at", [
    "2026-02-29", "2026-12-11T25:00:00", "2026-12-11T18:04:15+08:90",
    "reader@example.invalid", "Bearer fixture-credential", 1790000000,
])
def test_profile_omits_malformed_dates(created_at):
    assert public_profile({"created_at": created_at}) == {}


async def test_public_health_is_only_process_liveness(client):
    http, service = client
    for path in ("/", "/health"):
        response = await http.get(path)
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert response.json()["check"] == "liveness"
        assert response.json()["upstream_checked"] is False
        assert response.headers["Cache-Control"] == "no-store"
    service.fetch_usage.assert_not_awaited()


@pytest.mark.parametrize("value", [float("nan"), float("inf"), "\ud800"])
@pytest.mark.parametrize("accept", ["application/json", "text/html"])
async def test_malformed_extra_fields_cannot_cause_response_500(client, usage, value, accept):
    http, service = client
    payload = copy.deepcopy(usage)
    payload["extra"] = value
    service.fetch_usage.return_value = payload
    response = await http.get("/usage", headers={"Accept": accept})
    assert response.status_code == 502
    if accept == "text/html":
        assert 'data-state="unknown"' in response.text
    else:
        assert response.json()["error"]["type"] == "upstream_error"


@pytest.mark.parametrize("code", [0, "0", 200, "200", 10000, "10000", None])
@pytest.mark.parametrize("accept", ["application/json", "text/html"])
async def test_usage_accepts_every_client_supported_success_code(client, usage, code, accept):
    http, service = client
    payload = copy.deepcopy(usage)
    payload["code"] = code
    service.fetch_usage.return_value = payload
    response = await http.get("/usage", headers={"Accept": accept})
    assert response.status_code == 200
    if accept == "application/json":
        assert response.json() == payload
    else:
        assert 'data-state="normal"' in response.text


@pytest.mark.parametrize("code", [False, True, 0.0, 200.0, "false", 401, "401"])
async def test_usage_rejects_non_success_codes_even_if_quota_fields_are_present(client, usage, code):
    http, service = client
    payload = copy.deepcopy(usage)
    payload["code"] = code
    service.fetch_usage.return_value = payload
    response = await http.get("/usage", headers={"Accept": "text/html"})
    assert response.status_code == 502
    assert 'data-state="unknown"' in response.text


def test_template_has_no_style_attributes_or_inline_event_handlers(usage):
    page = dashboard.render_dashboard_html(usage, "configured", nonce="test-nonce")
    parsed = PageParser()
    parsed.feed(page)
    for tag, attrs in parsed.tags:
        assert "style" not in attrs
        assert not any(key.startswith("on") for key in attrs)
        if tag in ("style", "script"):
            assert attrs.get("nonce") == "test-nonce"
    # A native progress element replaces the former inline width style.
    assert any(tag == "progress" and attrs.get("value") == "25" for tag, attrs in parsed.tags)
