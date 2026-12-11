"""Manage the signed-in user's conversations using the official account API."""
import asyncio
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timezone

from errors import APIError


PAGE_SIZE = 20
_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,256}")


def _invalid():
    return APIError("Upstream returned invalid conversation history.", 502, "upstream_error")


def _identifier(value):
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise _invalid()
    return value


def _text(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _invalid()
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise _invalid() from None
    return value


def _date(value):
    if value is None:
        return None
    try:
        if type(value) in (int, float):
            return datetime.fromtimestamp(value, timezone.utc)
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, OSError, OverflowError, TypeError, ValueError):
        raise _invalid() from None


class AccountHistory:
    def __init__(self, client, base_url):
        self.client = client
        self.url = base_url + "/api/v1/conversations"
        # A record handle comes from an authenticated list, and belongs to that
        # account. No per-user index or conversation content is cached here.
        self._key = secrets.token_bytes(32)

    def _sign(self, *parts):
        return hmac.new(self._key, "\0".join(parts).encode(), hashlib.sha256).hexdigest()

    async def _owner(self, token):
        response = await self.client._request_json("GET", self.client.profile_url, token, timeout=10.0)
        profile = response.get("data")
        if not isinstance(profile, dict):
            raise _invalid()
        owner = _identifier(profile.get("id"))
        return owner, self._sign("account", owner)

    def _handle(self, scope, record):
        return record + "." + self._sign("conversation", scope, record)

    async def _page_rows(self, page, owner, token):
        response = await self.client._request_json("GET", self.url, token, timeout=15.0, params={
            "user": owner, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE, "sort_by": "-updated_at",
        })
        data = response.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("items"), list) or type(data.get("has_more")) is not bool:
            raise _invalid()
        rows = data["items"]
        if data["has_more"] and len(rows) != PAGE_SIZE:
            raise _invalid()
        visible = []
        raw_ids = set()
        for row in rows:
            if not isinstance(row, dict):
                raise _invalid()
            record = _identifier(row.get("conversation_id") or row.get("id"))
            raw_ids.add(record)
            deleted = row.get("is_deleted")
            if deleted is not None and (type(deleted) not in (bool, int) or deleted not in (0, 1)):
                raise _invalid()
            if not deleted:
                visible.append((record, row))
        return visible, raw_ids, data["has_more"]

    async def _pages(self, page, owner, token):
        seen = set()
        while True:
            visible, raw_ids, more = await self._page_rows(page, owner, token)
            if raw_ids and not raw_ids.difference(seen):
                raise _invalid()
            seen.update(raw_ids)
            if visible or not more:
                yield page, visible, more
            if not more:
                return
            page += 1

    async def page(self, page, token):
        owner, scope = await self._owner(token)
        async for number, visible, more in self._pages(page, owner, token):
            items = []
            for record, row in visible:
                title = _text(row.get("title") or row.get("name"))
                updated = _date(row.get("updated_at") or row.get("created_at"))
                items.append({"id": self._handle(scope, record),
                              "title": title, "updated_at": updated.isoformat() if updated else None})
            return {"scope": scope, "items": items, "next_page": number + 1 if more else None}

    async def _resolve(self, handle, token):
        missing = APIError("Conversation is unavailable for this account.", 404, "not_found_error")
        if not isinstance(handle, str):
            raise missing
        record, dot, signature = handle.partition(".")
        if not dot or not _IDENTIFIER.fullmatch(record) or not re.fullmatch("[0-9a-f]{64}", signature):
            raise missing
        owner, scope = await self._owner(token)
        if not hmac.compare_digest(signature, self._sign("conversation", scope, record)):
            raise missing
        return record, owner, scope

    async def _listed(self, record, owner, token):
        async for _, rows, _more in self._pages(1, owner, token):
            if any(item_id == record for item_id, _ in rows):
                return True
        return False

    async def conversation(self, token, handle=None):
        if handle is None:
            _, scope = await self._owner(token)
            record = _identifier(await self.client.create_session(token))
            return record, scope, self._handle(scope, record)
        record, owner, scope = await self._resolve(handle, token)
        if not await self._listed(record, owner, token):
            raise APIError("Conversation is unavailable for this account.", 404, "not_found_error")
        return record, scope, handle

    async def delete(self, handle, token):
        record, owner, scope = await self._resolve(handle, token)
        if await self._listed(record, owner, token):
            result = await self.client._request_json("POST", self.url + "/" + record + "/delete", token, timeout=15.0)
            if result.get("code") != 200:
                raise APIError("Upstream did not acknowledge the conversation deletion.", 502, "upstream_error")
            # A successful mutation can precede the list update. Retry reads
            # only. An ambiguous mutation can be safely retried by the caller.
            for delay in (0, 0.25, 0.75):
                if delay:
                    await asyncio.sleep(delay)
                if not await self._listed(record, owner, token):
                    break
            else:
                raise APIError("The conversation is still present in upstream history.", 409, "history_not_updated")
        return {"scope": scope, "deleted": True}

    async def detail(self, handle, token):
        record, owner, scope = await self._resolve(handle, token)
        if not await self._listed(record, owner, token):
            raise APIError("Conversation is unavailable for this account.", 404, "not_found_error")
        # The detail resource is a complete array, even for a multi-turn
        # conversation. limit/offset paginate the index, not this resource.
        response = await self.client._request_json("GET", self.url + "/" + record, token, timeout=20.0,
                                                   params={"user": owner, "conversation_id": record})
        pairs = response.get("data")
        if not isinstance(pairs, list):
            raise _invalid()
        ordered = []
        for pair in pairs:
            if not isinstance(pair, dict) or _identifier(pair.get("conversation_id")) != record:
                raise _invalid()
            created = _date(pair.get("created_at"))
            # Missing or equal timestamps retain their original order.
            sort_date = (created.replace(tzinfo=timezone.utc) if created and created.tzinfo is None else created)
            ordered.append((sort_date.timestamp() if sort_date else 0, pair))
        messages = []
        for _, pair in sorted(ordered, key=lambda entry: entry[0]):
            message_id = _identifier(pair.get("id"))
            question = _text(pair.get("query") or pair.get("question"))
            answer = _text(pair.get("answer"))
            detail = _text(pair.get("answer_detail"))
            if question:
                messages.append({"id": message_id + "-user", "role": "user", "content": question})
            if answer or detail:
                reply = {"id": message_id + "-assistant", "role": "assistant", "content": answer or detail}
                if detail and answer and detail != answer:
                    reply["detail"] = detail
                messages.append(reply)
        return {"scope": scope, "messages": messages}
