"""Browser chat UI that talks to this proxy's own OpenAI-compatible endpoint."""
import html
import secrets
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse

from auth import get_account_token as _history_token
from config import AppConfig
from errors import APIError

router = APIRouter(tags=["WebChat"])
TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "templates" / "chat.html"

_DENIED_PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>需要访问密钥</title></head>
<body>
<h2>此页面需要代理访问密钥</h2>
<p>服务已启用 PROXY_API_KEY，浏览器无法自动携带 Authorization 请求头。</p>
<p>在地址栏直接打开 /usage 或 /chat 都会返回 401，这是预期行为。</p>
<p>请在 OpenAI 兼容客户端中配置代理访问密钥后使用。</p>
</body></html>"""


def _headers(nonce: str) -> dict:
    return {
        "Cache-Control": "no-store",
        "Cross-Origin-Opener-Policy": "same-origin",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": (
            "default-src 'none'; "
            f"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
            "connect-src 'self'; img-src 'self' data:; media-src blob:; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        ),
        "Referrer-Policy": "no-referrer",
    }


@lru_cache(maxsize=1)
def _chat_template() -> str:
    assets = TEMPLATE_PATH.parent
    content = TEMPLATE_PATH.read_text(encoding="utf-8")
    css = "\n".join((assets / name).read_text(encoding="utf-8") for name in
                    ("workspace.css", "chat.css", "chat-history.css"))
    content = content.replace("{{chat_css}}", css)
    # Embed local assets so a protected page loads with the same authorization and nonce.
    for key, filename in (("workspace_theme", "workspace-theme.js"),
                          ("chat_voice", "chat-voice.js"),
                          ("chat_account_history", "chat-account-history.js"),
                          ("chat_conversations", "chat-conversations.js")):
        content = content.replace("{{" + key + "}}", (assets / filename).read_text(encoding="utf-8"))
    # Keep any literal HTML in a greeting inside the JSON script element.
    catalog = (assets / "chat-welcomes.json").read_text(encoding="utf-8").replace("<", "\\u003c")
    return content.replace("{{welcome_catalog}}", catalog)


def render_chat_html(nonce: str, cfg: AppConfig) -> str:
    return (_chat_template().replace("{{nonce}}", html.escape(nonce, quote=True))
            .replace("{{max_audio}}", str(cfg.max_audio_upload_bytes))
            .replace("{{max_tts}}", str(cfg.max_tts_chars)))


@router.get("/chat")
async def chat_page(request: Request):
    nonce = secrets.token_urlsafe(24)
    content = render_chat_html(nonce, request.app.state.config)
    return HTMLResponse(content=content, headers=_headers(nonce))


_HISTORY_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                    "Vary": "Authorization, X-Upstream-Token, Origin, Sec-Fetch-Site"}


@router.get("/chat/history")
async def chat_history(request: Request, page: int = Query(1, ge=1, le=2147483647)):
    token = _history_token(request)
    data = await request.app.state.service.history.page(page, token)
    return JSONResponse(data, headers=_HISTORY_HEADERS)


@router.get("/chat/history/{handle}")
async def chat_history_detail(request: Request, handle: str):
    token = _history_token(request)
    data = await request.app.state.service.history.detail(handle, token)
    return JSONResponse(data, headers=_HISTORY_HEADERS)


@router.delete("/chat/history/{handle}")
async def delete_chat_history(request: Request, handle: str):
    token = _history_token(request)
    if request.headers.getlist("x-history-action") != ["delete"]:
        raise APIError("Conversation deletion requires X-History-Action: delete.", 400, "invalid_request_error")
    data = await request.app.state.service.history.delete(handle, token)
    return JSONResponse(data, headers=_HISTORY_HEADERS)


def chat_auth_required(error: APIError) -> HTMLResponse:
    headers = {
        **error.headers,
        "Cache-Control": "no-store",
        "Vary": "Accept, Authorization",
        "Content-Security-Policy": "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }
    return HTMLResponse(_DENIED_PAGE, status_code=error.status_code, headers=headers)
