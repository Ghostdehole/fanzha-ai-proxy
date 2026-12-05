"""Quick self-check for the local fanzha-ai-proxy.

Usage:
    .venv\\Scripts\\python.exe test_chat.py "你的问题"
    .venv\\Scripts\\python.exe test_chat.py "你的问题" --token 你的accessToken

Reads FANZHA_ACCESS_TOKEN from .env when --token is not given.
"""
import sys
import httpx
from dotenv import dotenv_values

BASE = "http://127.0.0.1:8088"

def main() -> None:
    args = [a for a in sys.argv[1:]]
    token = ""
    if "--token" in args:
        i = args.index("--token")
        token = args[i + 1] if i + 1 < len(args) else ""
        del args[i:i + 2]
    question = " ".join(args).strip() or "有人冒充我领导让我先垫付转账，这是诈骗吗？"
    if not token:
        token = (dotenv_values(".env").get("FANZHA_ACCESS_TOKEN") or "").strip()

    with httpx.Client(timeout=90, trust_env=False) as c:
        print("health:", c.get(f"{BASE}/health").json())
        print("models:", [m["id"] for m in c.get(
            f"{BASE}/v1/models", headers={"Authorization": "Bearer sk-no-key-needed"}
        ).json()["data"]])

        headers = {"Authorization": f"Bearer {token or 'sk-no-key-needed'}"}
        print("\n--- chat (stream) ---")
        with c.stream("POST", f"{BASE}/v1/chat/completions", headers=headers, json={
            "model": "fanzha-ai-deep",
            "messages": [{"role": "user", "content": question}],
            "stream": True,
        }) as r:
            if r.status_code != 200:
                r.read()
                print(f"[{r.status_code}] {r.text}")
                if r.status_code == 401:
                    print("\n没有可用上游令牌：把 accessToken 填进 .env 的 FANZHA_ACCESS_TOKEN，"
                          "或用 --token 传入。")
                return
            for line in r.iter_lines():
                if not line or not line.startswith("data: "):
                    continue
                payload = line[6:]
                if payload == "[DONE]":
                    break
                try:
                    import json
                    obj = json.loads(payload)
                    if "error" in obj:
                        print("\nerror:", obj["error"])
                        continue
                    delta = (obj.get("choices") or [{}])[0].get("delta", {}).get("content") or ""
                    print(delta, end="", flush=True)
                except Exception:
                    continue
        print()

if __name__ == "__main__":
    main()
