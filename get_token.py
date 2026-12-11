"""Import the signed-in user's credentials from the official site in a dedicated browser."""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from io import StringIO
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from dotenv.parser import parse_stream

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"
DEFAULT_URL = "https://xzfzznt.gaj.sh.gov.cn"
CHAT_PATH = "/api/ai/chat"

# Navigation can race with polling. Check the origin in the same JavaScript task
# that reads the documented account record, and return only its named fields.
READ_ACCOUNT = """
(origin) => {
    if (location.origin !== origin || window !== window.top) return null;
    const user = JSON.parse(localStorage.getItem('user') || 'null');
    if (!user || typeof user.accessToken !== 'string' || !user.accessToken) return null;
    if (user.refreshToken != null && typeof user.refreshToken !== 'string') return null;
    return [user.accessToken, user.refreshToken || ''];
}
"""


def official_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return (parts.scheme == "https" and parts.hostname == urlsplit(DEFAULT_URL).hostname
                and parts.port in (None, 443) and parts.username is None and parts.password is None)
    except ValueError:
        return False


def write_credentials(path: Path, access: str, refresh: str = "", chat_key: str = "") -> None:
    """Replace the whole account in one write and preserve unrelated dotenv bindings."""
    values = {
        "FANZHA_ACCESS_TOKEN": access,
        "FANZHA_REFRESH_TOKEN": refresh,
        "FANZHA_CHAT_KEY": chat_key,
    }
    if not access:
        raise ValueError("需要当前账号的 access token。")
    replacements = {}
    for key, value in values.items():
        if any(not 33 <= ord(c) <= 126 for c in value) or "${" in value:
            raise ValueError(f"{key} 含有不支持的空白、控制字符或变量引用。")
        escaped = value.replace("\\", "\\\\").replace("'", "\\'")
        replacements[key] = f"{key}='{escaped}'\n"

    remaining = []
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as source:
            for binding in parse_stream(source):
                if binding.error:
                    raise ValueError("现有 .env 格式无效，请先修正。")
                if binding.key not in values:
                    remaining.append(binding.original.string)
                elif binding.key in replacements:
                    remaining.append(replacements.pop(binding.key))
    text = "".join(remaining)
    if text and not text.endswith(("\n", "\r")):
        text += "\n"
    text += "".join(replacements.values())

    decoded = dotenv_values(stream=StringIO(text))
    destination = os.environ.get("FANZHA_BASE_URL", decoded.get("FANZHA_BASE_URL", DEFAULT_URL))
    if not official_url(destination or ""):
        raise ValueError("FANZHA_BASE_URL 必须指向官方 HTTPS 站点才能导入此账号。")
    if any(decoded.get(key) != value for key, value in values.items()):
        raise ValueError("凭证无法按原值保存到 .env。")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def import_account(page, timeout: int, wait_for_key: bool, *, path: Path) -> bool:
    # A chat key belongs only to the account that sent that authenticated chat.
    # Keep at most one candidate, and clear it whenever the visible account changes.
    access = ""
    candidate_key = ""
    key_deadline = None

    def on_request(request):
        nonlocal candidate_key
        if not access or request.method != "POST" or not official_url(request.url):
            return
        if urlsplit(request.url).path != CHAT_PATH or not official_url(page.url):
            return
        if request.frame != page.main_frame:
            return
        headers = request.headers
        if headers.get("authorization") == f"Bearer {access}":
            candidate_key = headers.get("x-chat-key", "")

    if wait_for_key:
        page.on("request", on_request)
    deadline = time.monotonic() + timeout
    try:
        while True:
            account = None
            if official_url(page.url):
                try:
                    account = page.evaluate(READ_ACCOUNT, DEFAULT_URL)
                except Exception:
                    # The tab may be navigating through the login flow.
                    pass
            now = time.monotonic()
            if account is None:
                access, candidate_key, key_deadline = "", "", None
            else:
                current, refresh = account
                if current != access:
                    access, candidate_key, key_deadline = current, "", min(now + 20, deadline)
                    if wait_for_key:
                        print("已识别账号。可在官方页面发送一条消息以读取本账号的可选聊天密钥。")
                if not wait_for_key or candidate_key or now >= key_deadline:
                    write_credentials(path, access, refresh, candidate_key)
                    return True
            if now >= deadline:
                return False
            page.wait_for_timeout(250)
    finally:
        if wait_for_key:
            page.remove_listener("request", on_request)


def main() -> int:
    parser = argparse.ArgumentParser(description="从官方站点的专用浏览器窗口导入本人凭证")
    parser.add_argument("--browser", choices=["edge", "chrome"], default="edge")
    parser.add_argument("--url", default=DEFAULT_URL, help="官方站点内的登录地址")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--no-chat-key", action="store_true")
    parser.add_argument("--keep-open", action="store_true")
    args = parser.parse_args()
    if args.timeout <= 0 or not official_url(args.url):
        parser.error("需要正数超时及官方 HTTPS 站点地址。")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("请先执行 python -m pip install playwright。")
        return 2

    try:
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(ROOT / ".browser-profile"),
                channel="chrome" if args.browser == "chrome" else "msedge",
                headless=False,
            )
            try:
                page = context.new_page()
                page.goto(args.url, wait_until="domcontentloaded", timeout=60000)
                print("请在专用窗口的官方站点登录本人账号。")
                if not import_account(page, args.timeout, not args.no_chat_key, path=ENV_PATH):
                    print("已超时，未更新配置。")
                    return 3
                print("已更新本账号的凭证。请重启代理服务。")
                if args.keep_open:
                    input("按 Enter 关闭浏览器。")
            finally:
                context.close()
    except KeyboardInterrupt:
        return 130
    except ValueError as exc:
        print(str(exc))
        return 1
    except Exception as exc:
        print(f"导入失败（{type(exc).__name__}）。请确认所选浏览器已安装，专用窗口未被占用。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
