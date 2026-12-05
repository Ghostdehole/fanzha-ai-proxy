"""一键抓取国家反诈 AI 的 accessToken / refreshToken 并写回 .env。

原理：用本机已安装的 Edge/Chrome 打开官方网页，你在窗口里正常登录；
脚本定时读取浏览器 LocalStorage 里的 user 对象，拿到令牌后自动写入 .env，
顺带捕获聊天请求里的 X-Chat-Key（需要你在页面里真的发一条消息）。

用法：
    .venv\\Scripts\\python.exe get_token.py                # 默认 Edge，超时 10 分钟
    .venv\\Scripts\\python.exe get_token.py --browser chrome
    .venv\\Scripts\\python.exe get_token.py --cdp 9222     # 附加到已开调试端口的浏览器
    .venv\\Scripts\\python.exe get_token.py --keep-open    # 抓完不关浏览器

写完后重启服务（start.bat）即可生效。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"
DEFAULT_URL = "https://xzfzznt.gaj.sh.gov.cn"
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")

DUMP_JS = """
() => {
  const out = {};
  const read = (store, tag) => {
    try {
      for (let i = 0; i < store.length; i++) {
        const k = store.key(i);
        out[tag + ':' + k] = store.getItem(k);
      }
    } catch (e) {}
  };
  read(localStorage, 'local');
  read(sessionStorage, 'session');
  return out;
}
"""


def mask(token: str) -> str:
    if len(token) <= 16:
        return token[:4] + "…"
    return f"{token[:10]}…{token[-6:]}（{len(token)} 字符）"


def find_tokens(dump: dict[str, str]) -> tuple[str, str]:
    """从 localStorage/sessionStorage 的键值里找 accessToken 与 refreshToken。"""
    access = refresh = ""
    candidates: list[str] = []

    def walk(node) -> None:
        nonlocal access, refresh
        if isinstance(node, dict):
            for k, v in node.items():
                lk = str(k).lower().replace("_", "")
                if isinstance(v, str) and v:
                    if lk in ("accesstoken", "token", "accesstokenvalue"):
                        if not access:
                            access = v
                    elif lk in ("refreshtoken", "refreshtokenvalue"):
                        if not refresh:
                            refresh = v
                walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, str):
            candidates.append(node)

    for value in dump.values():
        if not value:
            continue
        text = value.strip()
        if text[:1] in "{[":
            try:
                walk(json.loads(text))
                continue
            except Exception:
                pass
        candidates.append(text)

    # 兜底：直接在任意值里找 JWT 形态的串
    if not access:
        hits: list[str] = []
        for text in candidates:
            hits.extend(JWT_RE.findall(text))
        hits.sort(key=len, reverse=True)
        if hits:
            access = hits[0]
            if len(hits) > 1 and hits[1] != hits[0]:
                refresh = hits[1]
    return access, refresh


def update_env(updates: dict[str, str]) -> list[str]:
    """按 key 替换 .env 中的行，保留注释与顺序；文件不存在时新建。"""
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    touched: list[str] = []
    for key, value in updates.items():
        pattern = re.compile(rf"^\s*#?\s*{re.escape(key)}\s*=")
        replaced = False
        for i, line in enumerate(lines):
            if pattern.match(line):
                lines[i] = f"{key}={value}"
                replaced = True
                break
        if not replaced:
            lines.append(f"{key}={value}")
        touched.append(key)
    text = "\n".join(lines).rstrip("\n") + "\n"
    ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(ENV_PATH.parent), prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, ENV_PATH)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return touched


def launch(pw, args):
    """返回 (待关闭对象, page, 是否自己启动的浏览器)。"""
    if args.cdp:
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{args.cdp}")
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        return browser, page, False

    channel = "msedge" if args.browser == "edge" else "chrome"
    # 持久化用户目录：第一次登录后 cookie 留在本地，下次跑脚本通常免登录
    ctx = pw.chromium.launch_persistent_context(
        user_data_dir=str(ROOT / ".browser-profile"),
        channel=channel,
        headless=False,
        no_viewport=True,
        locale="zh-CN",
        args=["--disable-blink-features=AutomationControlled", "--start-maximized"],
    )
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    return ctx, page, True


def main() -> int:
    ap = argparse.ArgumentParser(description="抓取反诈 AI 令牌并写入 .env")
    ap.add_argument("--browser", choices=["edge", "chrome"], default="edge")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--timeout", type=int, default=600, help="等待登录的秒数，默认 600")
    ap.add_argument("--cdp", type=int, default=0, help="附加到已开 --remote-debugging-port 的浏览器")
    ap.add_argument("--keep-open", action="store_true", help="写完后保留浏览器窗口")
    ap.add_argument("--no-chat-key", action="store_true", help="不等待捕获 X-Chat-Key")
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[!] 缺少 playwright：.venv\\Scripts\\python -m pip install playwright")
        return 2

    captured = {"chat_key": ""}

    with sync_playwright() as pw:
        try:
            browser, page, owned = launch(pw, args)
        except Exception as exc:
            print(f"[!] 启动浏览器失败：{exc}")
            print("    Edge 不可用时试 --browser chrome，或用 --cdp 附加到已开的调试实例。")
            return 1

        def on_request(req):
            try:
                key = req.headers.get("x-chat-key")
            except Exception:
                key = None
            if key and not captured["chat_key"]:
                captured["chat_key"] = key
                print(f"[+] 捕获到 X-Chat-Key：{mask(key)}")

        page.on("request", on_request)

        if args.cdp:
            print(f"[*] 已附加到端口 {args.cdp} 的浏览器，当前页面：{page.url}")
        else:
            page.goto(args.url, wait_until="domcontentloaded", timeout=60000)

        print("=" * 66)
        print("请在弹出的浏览器里完成登录（短信/邮箱验证码都行）。")
        print("登录后如果页面有「开始对话」入口，进去发一句话，能顺带抓到 X-Chat-Key。")
        print(f"最长等待 {args.timeout} 秒，拿到 accessToken 就自动写入 .env。")
        print("=" * 66)

        access = refresh = ""
        deadline = time.time() + args.timeout
        last_hint = 0.0
        while time.time() < deadline:
            try:
                dump = page.evaluate(DUMP_JS)
            except Exception:
                dump = {}
            if dump:
                access, refresh = find_tokens(dump)
                if access:
                    break
            now = time.time()
            if now - last_hint > 15:
                left = int(deadline - now)
                print(f"[…] 等待登录中，剩余 {left}s（当前 {len(dump)} 个存储键）")
                last_hint = now
            page.wait_for_timeout(1500)

        if not access:
            print("[!] 超时仍未拿到 accessToken。确认已登录成功、页面不是登录页，然后重跑。")
            if not args.keep_open and owned:
                browser.close()
            return 3

        print(f"[+] accessToken：{mask(access)}")
        print(f"[+] refreshToken：{mask(refresh) if refresh else '未找到（只能靠手动续期）'}")

        # 给页面一点时间发聊天请求，好把 X-Chat-Key 一起带回来
        if not args.no_chat_key and not captured["chat_key"]:
            print("[…] 再等 20 秒抓 X-Chat-Key；不需要可 Ctrl+C 跳过")
            wait_until = time.time() + 20
            while time.time() < wait_until and not captured["chat_key"]:
                page.wait_for_timeout(1000)

        updates = {"FANZHA_ACCESS_TOKEN": access}
        if refresh:
            updates["FANZHA_REFRESH_TOKEN"] = refresh
        if captured["chat_key"]:
            updates["FANZHA_CHAT_KEY"] = captured["chat_key"]
        keys = update_env(updates)
        print(f"[√] 已写入 {ENV_PATH}：{', '.join(keys)}")

        if captured["chat_key"]:
            print("[√] X-Chat-Key 已一并写入，之前遇到的 403 大多能缓解。")
        else:
            print("[i] 未抓到 X-Chat-Key（可选）。若聊天报 403，在页面里发一条消息后重跑本脚本。")

        if not args.keep_open and owned:
            browser.close()

    print("\n下一步：重启代理服务让新令牌生效")
    print(r"    E:\api\fanzha-ai-proxy\start.bat")
    print("然后自检：")
    print(r"    .venv\Scripts\python.exe test_chat.py ""有人冒充领导让我垫付转账，是诈骗吗？""")
    return 0


if __name__ == "__main__":
    sys.exit(main())
