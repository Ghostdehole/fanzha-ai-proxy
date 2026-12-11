"""Credential-import scope and account changes using synthetic browser events."""
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from dotenv import dotenv_values

import get_token


@pytest.mark.parametrize("url,allowed", [
    (get_token.DEFAULT_URL + "/login", True),
    (get_token.DEFAULT_URL + ":443/login", True),
    (get_token.DEFAULT_URL.replace("https:", "http:"), False),
    (get_token.DEFAULT_URL + ":8443", False),
    (get_token.DEFAULT_URL + ".example.org", False),
    (get_token.DEFAULT_URL.replace("https://", "https://user@"), False),
    ("about:blank", False),
])
def test_official_origin_allowlist(url, allowed):
    assert get_token.official_url(url) is allowed


def test_foreign_page_is_never_evaluated(tmp_path):
    path = tmp_path / ".env"
    path.write_text("EXISTING=preserve\n", encoding="utf-8")
    page = Mock(url="https://unrelated.invalid/login")
    assert not get_token.import_account(page, 0, True, path=path)
    page.evaluate.assert_not_called()
    page.remove_listener.assert_called_once_with("request", page.on.call_args.args[1])
    assert path.read_text(encoding="utf-8") == "EXISTING=preserve\n"


def test_account_change_discards_old_key_and_missing_fields(tmp_path, monkeypatch):
    monkeypatch.delenv("FANZHA_BASE_URL", raising=False)
    path = tmp_path / ".env"
    path.write_text("FANZHA_REFRESH_TOKEN=previous\nFANZHA_CHAT_KEY=previous-key\n", encoding="utf-8")
    page = Mock(url=get_token.DEFAULT_URL)
    page.evaluate.side_effect = [["account-a", "refresh-a"], ["account-b", ""], ["account-b", ""]]
    now = 0
    monkeypatch.setattr(get_token, "time", SimpleNamespace(monotonic=lambda: now))

    def next_poll(_delay):
        nonlocal now
        # The first event matches A before the tab switches to B. The second
        # arrives late from A after the import loop has already observed B.
        now += 1
        on_request = page.on.call_args.args[1]
        on_request(SimpleNamespace(
            url=get_token.DEFAULT_URL + get_token.CHAT_PATH, method="POST",
            frame=page.main_frame, headers={"authorization": "Bearer account-a", "x-chat-key": "key-a"},
        ))

    page.wait_for_timeout.side_effect = next_poll
    assert get_token.import_account(page, 2, True, path=path)
    assert now == 2
    assert dotenv_values(path) == {
        "FANZHA_ACCESS_TOKEN": "account-b", "FANZHA_REFRESH_TOKEN": "", "FANZHA_CHAT_KEY": "",
    }


def test_storage_read_checks_current_origin_and_top_frame_before_reading():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed to evaluate the browser-side guard")
    script = """
const assert = require('node:assert/strict');
const read = READ_ACCOUNT;
const allowed = 'https://approved.invalid';
global.window = {top: null};
window.top = window;
global.location = {origin: 'https://unrelated.invalid'};
global.localStorage = {getItem() { throw Error('Unexpected storage access'); }};
assert.equal(read(allowed), null);
location.origin = allowed;
window.top = {};
assert.equal(read(allowed), null);
window.top = window;
localStorage.getItem = (key) => {
    assert.equal(key, 'user');
    return JSON.stringify({accessToken: 'synthetic', token: 'unrelated'});
};
assert.deepEqual(read(allowed), ['synthetic', '']);
"""
    subprocess.run([node, "-"], input=script.replace("READ_ACCOUNT", get_token.READ_ACCOUNT),
                   text=True, check=True, timeout=10)
