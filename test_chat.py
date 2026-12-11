"""Self-check the configured local proxy with a streaming chat request.

Run python test_chat.py ["question"] [--token UPSTREAM_ACCESS_TOKEN].
By default the running proxy manages its own upstream credentials. This check
uses the deep model and consumes two upstream questions when completed.
"""
import argparse
import json
import sys

import httpx

from config import config


def check(client, question, proxy_key, upstream_token):
    health = client.get("/health")
    health.raise_for_status()
    print("health:", health.json())

    headers = {"Authorization": f"Bearer {proxy_key}"} if proxy_key else {}
    models = client.get("/v1/models", headers=headers)
    models.raise_for_status()
    print("models:", [model["id"] for model in models.json()["data"]])

    if upstream_token:
        headers["X-Upstream-Token"] = upstream_token
    print("--- chat (stream) ---")
    with client.stream("POST", "/v1/chat/completions", headers=headers, json={
        "model": "fanzha-ai-deep",
        "messages": [{"role": "user", "content": question}],
        "stream": True,
    }) as response:
        response.raise_for_status()
        received_text = False
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                if not received_text:
                    raise ValueError("Chat stream finished without any reply text.")
                print()
                return
            event = json.loads(payload)
            if not isinstance(event, dict):
                raise ValueError("Invalid chat stream event.")
            if "error" in event:
                raise ValueError("Chat returned a stream error.")
            choices = event.get("choices")
            if not isinstance(choices, list):
                raise ValueError("Invalid chat stream choices.")
            for choice in choices:
                delta = choice.get("delta") if isinstance(choice, dict) else None
                if not isinstance(delta, dict):
                    raise ValueError("Invalid chat stream delta.")
                content = delta.get("content")
                if content is not None:
                    if not isinstance(content, str):
                        raise ValueError("Invalid chat stream content.")
                    received_text = received_text or bool(content.strip())
                    print(content, end="", flush=True)
        raise ValueError("Chat stream ended before [DONE].")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="*", help="Question to send")
    parser.add_argument("--token", help="Optional upstream token for this chat")
    args = parser.parse_intermixed_args(argv)
    question = " ".join(args.question).strip() or "有人冒充我领导让我先垫付转账，这是诈骗吗？"
    try:
        config.validate_server()
        host = config.host.strip("[]")
        host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
        base_url = httpx.URL(scheme="http", host=host, port=config.port)
        with httpx.Client(base_url=base_url, timeout=90, trust_env=False) as client:
            check(client, question, config.proxy_api_key, args.token)
    except httpx.HTTPStatusError as error:
        path = error.request.url.path
        status = error.response.status_code
        print(f"{path} returned HTTP {status}.", file=sys.stderr)
        if status == 401:
            hint = "Check PROXY_API_KEY." if path == "/v1/models" else "Check proxy and upstream credentials."
            print(hint, file=sys.stderr)
        return 1
    except httpx.RequestError:
        print("Could not reach the proxy. Check HOST, PORT and the running service.", file=sys.stderr)
        return 1
    except (ValueError, KeyError, TypeError) as error:
        print(f"Self-check failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
