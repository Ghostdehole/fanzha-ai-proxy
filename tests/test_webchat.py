import os
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from config import AppConfig
from main import create_app
from routers.webchat import render_chat_html


@pytest.fixture
async def api():
    app = create_app(replace(AppConfig(), proxy_api_key="test-proxy"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://127.0.0.1") as client:
        yield client


@pytest.mark.parametrize(("accept", "status"), [
    ("text/html,application/xhtml+xml,*/*;q=0.8", 307),
    ("text/html;q=0.8,application/json;q=0.1", 307),
    ("application/json,text/html;q=0", 200),
    ("text/html;q=0.2,application/json;q=0.8", 200),
    ("text/html;q=0", 200), ("text/html-extra", 200), ("*/*", 200), ("", 200),
])
async def test_root_content_negotiation(api, accept, status):
    response = await api.get("/", headers={"Accept": accept})
    assert response.status_code == status
    assert "Accept" in response.headers["Vary"].split(", ")
    if status == 307:
        assert response.headers["Location"] == "/chat"
    else:
        assert response.json()["check"] == "liveness"


async def test_chat_browser_auth_and_api_errors(api):
    denied = await api.get("/chat", headers={"Accept": "text/html"})
    assert denied.status_code == 401
    assert denied.headers["www-authenticate"] == "Bearer"
    assert denied.headers["content-type"].startswith("text/html")
    assert "PROXY_API_KEY" in denied.text and "test-proxy" not in denied.text
    assert "default-src 'none'" in denied.headers["content-security-policy"]
    for path, accept in [("/chat", "application/json"), ("/chat", "*/*"), ("/v1/models", "text/html")]:
        denied = await api.get(path, headers={"Accept": accept})
        assert denied.status_code == 401
        assert denied.json()["error"]["type"] == "authentication_error"
        assert denied.headers["www-authenticate"] == "Bearer"
    page = await api.get("/chat", headers={"Accept": "text/html", "Authorization": "Bearer test-proxy"})
    assert page.status_code == 200 and 'id="newChat"' in page.text


@pytest.mark.parametrize("feature", ["history", "voice", "account"])
def test_webchat_interactions(tmp_path, feature):
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chrome")
    if not chrome and os.name == "nt":
        for folder in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            candidate = Path(os.environ.get(folder, "")) / "Google/Chrome/Application/chrome.exe"
            if candidate.is_file():
                chrome = str(candidate)
                break
    if not chrome:
        pytest.skip("Chrome or Chromium is required for the browser regression test")

    fixture = Path(__file__).with_name(f"webchat_{feature}.js").read_text(encoding="utf-8")
    page = tmp_path / "chat.html"
    template = render_chat_html("offline-test", AppConfig())
    page.write_text(template.replace("<head>", "<head><script>" + fixture + "</script>", 1), encoding="utf-8")
    run = subprocess.run([
        chrome, "--headless", "--disable-gpu", "--disable-background-networking", "--no-first-run",
        "--no-default-browser-check", f"--user-data-dir={tmp_path / 'profile'}",
        "--dump-dom", "--virtual-time-budget=5000", page.as_uri(),
    ], capture_output=True, encoding="utf-8", errors="replace", timeout=45)
    assert run.returncode == 0, run.stderr[-1200:]
    assert f'data-{feature}-test="passed"' in run.stdout, run.stdout[-1200:]
