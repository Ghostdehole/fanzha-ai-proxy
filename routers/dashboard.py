"""Quota dashboard with explicit unavailable states and safe HTML rendering."""

import asyncio
import html
import json
import math
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import NoMatchFound

from account_display import PROFILE_FIELDS, public_profile
from adapter import CHAT_MODELS
from auth import get_upstream_token
from config import config, logger
from errors import APIError

router = APIRouter(tags=["Dashboard"])
TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "templates" / "dashboard.html"
_MAX_QUOTA_VALUE = (1 << 53) - 1
_PRIVATE_KEY = re.compile(
    r"token|secret|auth|session|credential|password|passwd|cookie|signature|apikey|"
    r"email|mail|phone|mobile|avatar|permission|privilege|address|contact|account|user|"
    r"identity|identifier|uuid|userid|device|fingerprint|serial|trace|requestid|"
    r"nickname|fullname|realname|surname|licen[cs]e|certificate|openid|unionid|tenant|ipaddress|"
    r"ssn|passport|postal|latitude|longitude|telnumber|telno|uidmap|"
    r"(?:employee|staff|customer|member)(?:number|no$|id)"
)
_METRIC_UNITS = frozenset("""
    count counts quota quotas limit limits remaining used left consumed total capacity
    requests queries questions messages calls retries successes failures bytes size ttl duration
    latency seconds milliseconds minutes hours percent percentage utilization
""".split())
_DIAGNOSTIC_WORDS = frozenset("""
    ok success successful successfully active inactive enabled disabled normal available unavailable
    valid invalid quota usage query queries request requests cycle period limit limits reached exceeded
    remaining used current daily weekly monthly yearly annual day week month year hourly hour unlimited
    free trial starter standard basic plus pro premium vip enterprise paid default tier plan rate
    retrieval retrieved completed returned reset pending blocked banned exhausted healthy ready
    account is has been the this for of and in per no data status good billing within
""".split())


def _quota_number(value: Any) -> Optional[float]:
    """Reject booleans, coercions, infinities and unrealistic/unsafe numbers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 0 <= value <= _MAX_QUOTA_VALUE or not math.isfinite(value):
        return None
    return value


def _usage_data(raw_json: Any) -> Tuple[Dict[str, Any], bool]:
    if not isinstance(raw_json, dict) or not isinstance(raw_json.get("data"), dict):
        return {}, False
    data = raw_json["data"]
    valid = all(_quota_number(data.get(key)) is not None for key in ("remaining", "used", "limit"))
    valid = valid and all(isinstance(data.get(key), bool) for key in ("banned", "exceeded"))
    # Remaining may not exceed the cycle limit. Used can exceed it upstream.
    if valid and data["remaining"] > data["limit"]:
        valid = False
    if "ban_ttl" in data and _quota_number(data["ban_ttl"]) is None:
        valid = False
    # The client checks business codes too, but keep standalone rendering safe.
    code = raw_json.get("code")
    if code is not None and (isinstance(code, bool) or str(code) not in ("0", "200", "10000")):
        valid = False
    if raw_json.get("success") is False or raw_json.get("error"):
        valid = False
    return data, valid


def _display_number(value: Any) -> str:
    number = _quota_number(value)
    if number is None:
        return "—"
    return format(number, ".15g") if isinstance(number, float) else str(number)


def _profile_cell(value: Any, missing: str) -> str:
    if isinstance(value, bool):
        return '<td data-i18n="yes">Yes</td>' if value else '<td data-i18n="no">No</td>'
    return "<td>" + (html.escape(str(value), quote=True) if value is not None else missing) + "</td>"


def _profile_rows(usage: Dict[str, Any], account: Dict[str, Any]) -> str:
    rows = []
    for key, english, chinese, _ in PROFILE_FIELDS:
        missing = "UNKNOWN" if key == "role" else "—"
        # Keys and labels come exclusively from PROFILE_FIELDS.
        rows.append(
            f'<tr data-profile-key="{key}">'
            f'<th scope="row"><span data-en="{english}" data-zh="{chinese}">{english}</span>'
            f'<small>{key}</small></th>{_profile_cell(usage.get(key), missing)}'
            f'{_profile_cell(account.get(key), "—")}</tr>'
        )
    return "\n".join(rows)


def _diagnostic_extras(source: dict, excluded: set, budget: list) -> dict:
    """Keep additional bounded telemetry, never echo arbitrary text or identifiers."""
    def visit(value, field, depth, *, list_item=False):
        key = re.sub("[_-]", "", field.lower())
        if isinstance(value, (dict, list)):
            if depth >= 5:
                return "[truncated]"
            if isinstance(value, dict):
                return fields(value, set(), depth + 1, key)
            items = []
            for item in value:
                if budget[0] <= 0:
                    break
                budget[0] -= 1
                items.append(visit(item, field, depth + 1, list_item=True))
            return items
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            # Require an explicit metric/unit; unknown numbers can be short IDs.
            # A plural object list (e.g. "requests") can contain raw record IDs.
            words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", field).lower()
            words = re.sub(r"(?:[_-]per)?[_-](?:day|week|month|hour|minute|second|today)$", "", words)
            unit = re.split(r"[_-]", words)[-1]
            if unit in _METRIC_UNITS and (not list_item or unit == "counts"):
                if 0 <= value < 10**10 and math.isfinite(value):
                    return value
            return "[redacted]"
        if not isinstance(value, str) or len(value) > 120:
            return "[redacted]"
        if key in {"status", "message", "msg", "plan", "tier", "period", "name", "unit", "type", "cycle"}:
            words = re.split(r"[ ._/-]+", value.strip(" .").lower())
            if words and all(word in _DIAGNOSTIC_WORDS for word in words):
                return value
            if value in {"成功", "操作成功", "查询成功", "正常", "已启用", "每日", "每周", "每月", "标准", "免费"}:
                return value
        if key == "period" and re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", value):
            return value
        if (key == "period" or key.endswith(("date", "time", "start", "end", "at"))) and re.fullmatch(
            r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:?\d{2})?)?", value
        ):
            return value
        return "[redacted]"

    def fields(mapping, skip, depth, parent):
        result = {}
        for key, value in mapping.items():
            if budget[0] <= 0:
                break
            budget[0] -= 1
            if key in skip or not isinstance(key, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}", key):
                continue
            normalized = re.sub("[_-]", "", key.lower())
            if (_PRIVATE_KEY.search(normalized) or normalized in {"ip", "key", "tel", "name", "id", "uid", "url"}
                    or normalized.endswith(("id", "key", "url", "name"))):
                if not (normalized == "name" and parent in {"plan", "period", "tier"}):
                    continue
            result[key] = visit(value, key, depth)
        return result

    return fields(source, excluded, 0, "")


def _mounted_capabilities(app: Optional[FastAPI]) -> str:
    labels = []
    if app is not None:
        for name, label in (("chat_completions", "Chat"), ("text_to_speech", "TTS"), ("transcribe_audio", "ASR")):
            try:
                app.url_path_for(name)
            except NoMatchFound:
                continue
            labels.append(label)
            if name == "chat_completions":
                if any(deep for deep, _ in CHAT_MODELS.values()):
                    labels.append("Deep (xxhd)")
                if any(english for _, english in CHAT_MODELS.values()):
                    labels.append("English (en)")
    return " · ".join(labels) or "—"


def render_dashboard_html(
    raw_json: Dict[str, Any], token: Optional[str], *, error: Optional[str] = None,
    nonce: str = "", port: Optional[int] = None, account: Optional[Dict[str, Any]] = None,
    host: Optional[str] = None, app: Optional[FastAPI] = None,
) -> str:
    """Render telemetry without putting untrusted text into executable contexts.

    The original two positional arguments remain supported. Credentials are
    represented only by whether one is configured; no fragments are displayed.
    """
    data, valid = _usage_data(raw_json)
    known = valid and error is None
    if not known:
        state = "unknown"
        error = error or "Upstream returned incomplete or invalid quota data."
    elif data["banned"]:
        state = "banned"
    elif data["exceeded"] or data["remaining"] == 0:
        state = "exceeded"
    else:
        state = "normal"

    percentage = 0
    if known and data["limit"] > 0:
        percentage = 100 if data["used"] >= data["limit"] else int(data["used"] / data["limit"] * 100)
    profile = public_profile(data) if known else {}
    if known:
        preview = {"code": raw_json["code"]} if "code" in raw_json else {}
        preview["data"] = {key: data[key] for key in ("remaining", "used", "limit", "exceeded", "banned", "ban_ttl") if key in data}
        preview["data"].update(profile)
        budget = [192]
        preview["data"].update(_diagnostic_extras(data, set(preview["data"]) | {entry[0] for entry in PROFILE_FIELDS}, budget))
        preview.update(_diagnostic_extras(raw_json, {"code", "data"}, budget))
    else:
        preview = {"error": {"message": error}}
        # Preserve the proxy's own normalized HTTP error details.
        if isinstance(raw_json, dict) and isinstance(raw_json.get("error"), dict):
            details = raw_json["error"]
            for key in ("code", "type", "param"):
                if type(details.get(key)) in (int, str, type(None)) and key in details:
                    preview["error"][key] = details[key]
    current_profile = public_profile(account)
    daily_counts = {key: _display_number(current_profile.get(key, profile.get(key)))
                    for key in ("qa_today", "voice_asr_today", "voice_tts_today")}
    listen_host = config.host if host is None else host
    if ":" in listen_host:
        listen_host = "[" + listen_host.strip("[]") + "]"
    values = {
        "today_questions": daily_counts["qa_today"],
        "today_asr": daily_counts["voice_asr_today"],
        "today_tts": daily_counts["voice_tts_today"],
        "profile_hidden": "" if account is None else "hidden",
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "remaining": _display_number(data.get("remaining")) if known else "—",
        "used": _display_number(data.get("used")) if known else "—",
        "limit": _display_number(data.get("limit")) if known else "—",
        "percentage": str(percentage),
        "percentage_label": f"{percentage}%" if known else "—",
        "exceeded": str(data["exceeded"]).lower() if known else "unknown",
        "banned": str(data["banned"]).lower() if known else "unknown",
        "ban_ttl": _display_number(data.get("ban_ttl")) if known else "—",
        "token_status_key": "credentialConfigured" if token else "credentialMissing",
        "token_status": "Configured" if token else "Not configured",
        "pretty_json": json.dumps(preview, indent=2, ensure_ascii=False, allow_nan=False),
        "listen_address": f"{listen_host}:{config.port if port is None else port}",
        "proxy_version": f"fanzha-ai-proxy v{app.version}" if app is not None else "—",
        "capabilities": _mounted_capabilities(app),
        "state": state,
        "status_key": {"normal": "statusNormal", "banned": "statusBanned", "exceeded": "statusExceeded", "unknown": "statusUnknown"}[state],
        "status_text": {"normal": "Quota available", "banned": "Banned", "exceeded": "Exceeded", "unknown": "Unavailable"}[state],
        "error": error or "",
        "error_hidden": "" if error else "hidden",
        "nonce": nonce,
    }
    escaped = {key: html.escape(value, quote=True) for key, value in values.items()}
    escaped["profile_rows"] = _profile_rows(profile, current_profile)
    escaped["workspace_theme"] = (TEMPLATE_PATH.parent / "workspace-theme.js").read_text(encoding="utf-8")
    escaped["dashboard_css"] = "\n".join(
        (TEMPLATE_PATH.parent / name).read_text(encoding="utf-8")
        for name in ("workspace.css", "dashboard.css")
    )
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    # One pass prevents user-supplied {{placeholders}} from being expanded later.
    return re.sub(r"\{\{([a-z_]+)\}\}", lambda match: escaped.get(match.group(1), match.group(0)), template)


def accepts_html(accept: str, *, explicit: bool = False) -> bool:
    """Honor explicit media types and q-values; generic browser requests get UI."""
    if not accept.strip():
        return False
    entries = {}
    for item in accept.lower().split(","):
        media_type, *parameters = item.strip().split(";")
        quality = 1.0
        for parameter in parameters:
            name, separator, value = parameter.strip().partition("=")
            if separator and name == "q":
                try:
                    quality = float(value)
                    if not math.isfinite(quality) or not 0 <= quality <= 1:
                        quality = 0.0
                except ValueError:
                    quality = 0.0
        entries[media_type] = max(quality, entries.get(media_type, 0.0))

    def quality(media_type: str) -> float:
        if media_type in entries:
            return entries[media_type]
        major = media_type.split("/", 1)[0] + "/*"
        return entries.get(major, entries.get("*/*", 0.0))

    if explicit and "text/html" not in entries:
        return False
    html_quality, json_quality = quality("text/html"), quality("application/json")
    if "application/json" in entries and json_quality > 0 and json_quality >= html_quality:
        return False
    return html_quality > 0 and html_quality >= json_quality


def _response_headers(nonce: Optional[str] = None) -> Dict[str, str]:
    headers = {"Cache-Control": "no-store", "Vary": "Accept, Authorization, X-Upstream-Token", "X-Content-Type-Options": "nosniff"}
    if nonce:
        headers.update({
            "Cross-Origin-Opener-Policy": "same-origin",
            "Content-Security-Policy": (
                "default-src 'none'; "
                f"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            ),
            "Referrer-Policy": "no-referrer",
        })
    return headers


@router.get("/health")
async def health_check():
    """Public process liveness only; does not test upstream connectivity/auth."""
    return JSONResponse(
        content={"status": "ok", "service": "fanzha-ai-proxy", "check": "liveness", "upstream_checked": False, "timestamp": int(time.time())},
        headers={"Cache-Control": "no-store"},
    )


@router.get("/")
async def root(request: Request):
    """Browsers land on the chat UI; scripts keep the JSON liveness payload."""
    if accepts_html(request.headers.get("accept", ""), explicit=True):
        return RedirectResponse(url="/chat", status_code=307, headers={"Cache-Control": "no-store", "Vary": "Accept"})
    response = await health_check()
    response.headers["Vary"] = "Accept"
    return response


async def _query_usage(service, token):
    try:
        raw_res = await service.fetch_usage(token)
        if not _usage_data(raw_res)[1]:
            raise APIError("Upstream returned incomplete or invalid quota data.", status_code=502)
        # Validate the full JSON value too: extra fields must not cause an
        # uncaught JSONResponse error (NaN, surrogates or excessive nesting).
        json.dumps(raw_res, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return raw_res, None
    except APIError as exc:
        return exc.as_dict(), exc
    except Exception:
        logger.error("Quota query failed unexpectedly.")
        error = APIError("Unable to retrieve upstream quota data.", status_code=502)
        return error.as_dict(), error


async def _query_profile(service, token):
    try:
        values = await service.fetch_profile(token)
        return values if isinstance(values, dict) else None
    except APIError:
        return None
    except Exception:
        logger.error("Account profile query failed unexpectedly.")
        return None


@router.get("/usage")
@router.get("/v1/dashboard/billing/usage")
async def check_usage(request: Request):
    """Fetch both live sources for browsers and preserve the JSON quota contract."""
    service = request.app.state.service
    show_html = accepts_html(request.headers.get("accept", ""))
    account = None
    token = None
    try:
        token = get_upstream_token(request, service)
        if show_html:
            (raw_res, error), account = await asyncio.gather(
                _query_usage(service, token), _query_profile(service, token)
            )
        else:
            raw_res, error = await _query_usage(service, token)
    except APIError as exc:
        error = exc
        raw_res = exc.as_dict()
    except Exception:
        logger.error("Dashboard request failed unexpectedly.")
        error = APIError("Unable to retrieve upstream quota data.", status_code=502)
        raw_res = error.as_dict()

    status_code = error.status_code if error else 200
    if show_html:
        nonce = secrets.token_urlsafe(24)
        # None means server-managed credentials, not a missing credential.
        active_token = token if token is not None else getattr(service, "access_token", "")
        error_message = raw_res["error"]["message"] if error else None
        cfg = getattr(service, "cfg", config)
        content = render_dashboard_html(raw_res, active_token, error=error_message, nonce=nonce, account=account,
                                        host=cfg.host, port=cfg.port, app=request.app)
        headers = dict(getattr(error, "headers", None) or {})
        headers.update(_response_headers(nonce))
        return HTMLResponse(content=content, status_code=status_code, headers=headers)
    headers = dict(getattr(error, "headers", None) or {})
    headers.update(_response_headers())
    return JSONResponse(content=raw_res, status_code=status_code, headers=headers)
