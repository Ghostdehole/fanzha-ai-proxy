"""Display fields shared by the live quota and current-account responses."""

import re
from datetime import datetime
from typing import Any, Dict

# Keys describe displayable account fields. Identifiers, permission lists and
# credentials are never copied to the HTML, including its diagnostic preview.
PROFILE_FIELDS = (
    ("nickname", "Nickname", "昵称", "text"),
    ("role", "Account role", "账户角色", "text"),
    ("isVip", "VIP membership", "VIP 会员", "flag"),
    ("created_at", "Account created", "账户创建时间", "datetime"),
    ("qa_today", "Questions today", "当日提问次数", "count"),
    ("voice_asr_today", "Speech transcriptions today", "当日语音识别次数", "count"),
    ("voice_tts_today", "Speech syntheses today", "当日语音合成次数", "count"),
    ("locale", "Account language", "账户语言", "text"),
    ("version_mode", "Interface mode", "界面模式", "setting"),
    ("elder_font_size", "Large-text size", "长辈模式字号", "setting"),
    ("theme", "Theme preference", "主题偏好", "text"),
    ("followSystem", "Follow system settings", "跟随系统设置", "flag"),
)
_SENSITIVE_TEXT = re.compile(
    r"[\w.+-]+@[\w.-]+\.\w+|(?:https?|data|file)://|(?:bearer|basic)\s+[\w./+=-]+|"
    r"\b(?:sk|ghp|github_pat|AKIA)[_-][\w-]{6,}|\beyJ[\w-]+\.[\w-]+\.|"
    r"[A-Za-z0-9_+/=-]{32,}|(?<!\d)(?:\+?\d[ ()-]?){10,}\d(?!\d)|"
    r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b", re.IGNORECASE
)
_ISO_DATETIME = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?"
    r"(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?)?", re.ASCII
)


def _profile_value(value: Any, kind: str) -> Any:
    if kind == "flag":
        return value if isinstance(value, bool) else None
    if kind in ("count", "setting") and type(value) is int and 0 <= value <= (1 << 53) - 1:
        return value
    if kind != "count" and isinstance(value, str):
        value = value.strip()
        if kind == "datetime":
            if not _ISO_DATETIME.fullmatch(value):
                return None
            # Validate the calendar/time across supported Python versions, while
            # displaying the source's exact precision and timezone, if supplied.
            normalized = re.sub(r"\.\d+", "", value).replace("Z", "+00:00")
            try:
                datetime.fromisoformat(normalized)
            except ValueError:
                return None
            return value
        if 0 < len(value) <= 256 and value.isprintable() and not _SENSITIVE_TEXT.search(value):
            return value
    return None


def public_profile(data: Any) -> Dict[str, Any]:
    profile = {}
    if isinstance(data, dict):
        for key, _, _, kind in PROFILE_FIELDS:
            value = _profile_value(data.get(key), kind)
            if value is not None:
                profile[key] = value
    return profile
