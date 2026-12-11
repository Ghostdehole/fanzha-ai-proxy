import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv
from dataclasses import replace

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("proxy_self_check", ROOT / "test_chat.py")
self_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(self_check)


def configure(monkeypatch, handler, host="0.0.0.0", proxy_key="local-key"):
    cfg = replace(self_check.config, host=host, port=19123, proxy_api_key=proxy_key,
                  access_token="server-managed")
    monkeypatch.setattr(self_check, "config", cfg)
    client_class = httpx.Client
    monkeypatch.setattr(self_check.httpx, "Client",
                        lambda **kw: client_class(transport=httpx.MockTransport(handler), **kw))


@pytest.mark.parametrize(("host", "expected_host", "proxy_key", "override"), [
    ("0.0.0.0", "127.0.0.1", "local-key", None),
    ("::", "::1", "local-key", "external-token"),
    ("127.0.0.2", "127.0.0.2", "", None),
])
def test_self_check_respects_binding_and_credentials(monkeypatch, host, expected_host, proxy_key, override):
    paths = []

    def handle(request):
        assert request.url.host == expected_host
        assert request.url.port == 19123
        path = request.url.path
        paths.append(path)
        if path == "/health":
            assert "authorization" not in request.headers
            return httpx.Response(200, json={"status": "ok"})
        assert request.headers.get("authorization") == (f"Bearer {proxy_key}" if proxy_key else None)
        if path == "/v1/models":
            assert "x-upstream-token" not in request.headers
            return httpx.Response(200, json={"data": [{"id": "fanzha-ai-deep"}]})
        assert request.headers.get("x-upstream-token") == override
        assert json.loads(request.content)["messages"][0]["content"] == "my question"
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"OK"}}]}\n\ndata: [DONE]\n\n')

    configure(monkeypatch, handle, host, proxy_key)
    args = ["my", "question"]
    if override:
        args.extend(["--token", override])
    assert self_check.main(args) == 0
    assert paths == ["/health", "/v1/models", "/v1/chat/completions"]


def test_self_check_reports_unauthorized_before_reading_model_list(monkeypatch, capsys):
    paths = []

    def handle(request):
        paths.append(request.url.path)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(401, json={"error": {"message": "Denied"}})

    configure(monkeypatch, handle)
    assert self_check.main([]) == 1
    assert "/v1/models returned HTTP 401" in capsys.readouterr().err
    assert paths == ["/health", "/v1/models"]


@pytest.mark.parametrize("delta,message", [
    ({"role": "assistant"}, "without any reply text"),
    (None, "Invalid chat stream delta"),
])
def test_self_check_requires_reply_text(monkeypatch, capsys, delta, message):
    def handle(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": []})
        event = json.dumps({"choices": [{"delta": delta}]})
        return httpx.Response(200, text=f"data: {event}\n\ndata: [DONE]\n\n")

    configure(monkeypatch, handle)
    assert self_check.main([]) == 1
    assert message in capsys.readouterr().err


@pytest.mark.skipif(sys.platform != "win32", reason="Windows cmd launcher")
@pytest.mark.parametrize("shell_port", [None, "19124"])
def test_launcher_uses_configured_port_without_overwriting_it(tmp_path, shell_port):
    venv.EnvBuilder(system_site_packages=True).create(tmp_path / ".venv")
    for name in ("start.bat", "config.py"):
        shutil.copyfile(ROOT / name, tmp_path / name)
    (tmp_path / "main.py").write_text("from config import config\nprint('server-port=', config.port)\n")
    (tmp_path / ".env").write_text("PORT=19123\n")
    # Simulate an empty listener list so no machine processes are touched.
    (tmp_path / "netstat.cmd").write_text("@exit /b 0\n")
    env = dict(os.environ)
    env.pop("PYTHON_DOTENV_DISABLED", None)
    if shell_port is None:
        env.pop("PORT", None)
    else:
        env["PORT"] = shell_port
    result = subprocess.run(["cmd", "/d", "/c", "start.bat"], cwd=tmp_path, env=env,
                            input="\n", capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, (result.stdout, result.stderr)
    expected = shell_port or "19123"
    assert f"configured port {expected}" in result.stdout
    assert f"server-port= {expected}" in result.stdout
