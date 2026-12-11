"""Browser chat UI that talks to this proxy's own OpenAI-compatible endpoint."""
from pathlib import Path
import html
import secrets

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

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
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": (
            "default-src 'none'; "
            f"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
            "connect-src 'self'; img-src 'self' data:; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        ),
        "Referrer-Policy": "no-referrer",
    }


@router.get("/chat")
async def chat_page():
    nonce = secrets.token_urlsafe(24)
    content = TEMPLATE_PATH.read_text(encoding="utf-8").replace("{{nonce}}", html.escape(nonce, quote=True))
    return HTMLResponse(content=content, headers=_headers(nonce))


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
