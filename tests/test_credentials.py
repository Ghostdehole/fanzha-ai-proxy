import pytest
from dotenv import dotenv_values

import get_token


@pytest.fixture(autouse=True)
def isolate_upstream(monkeypatch):
    monkeypatch.delenv("FANZHA_BASE_URL", raising=False)


@pytest.mark.parametrize("use_env", [False, True])
def test_refuse_untrusted_upstream_before_writing(tmp_path, monkeypatch, use_env):
    path = tmp_path / ".env"
    original = "PORT=8088\n"
    if use_env:
        monkeypatch.setenv("FANZHA_BASE_URL", "https://other.invalid")
    else:
        original += "FANZHA_BASE_URL=https://other.invalid\n"
    path.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError, match="FANZHA_BASE_URL"):
        get_token.write_credentials(path, "test-access")
    assert path.read_text(encoding="utf-8") == original


def test_switch_account_replaces_entire_group_and_keeps_other_settings(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "# local configuration\nPORT=8099\nFANZHA_ACCESS_TOKEN=old\n"
        "export FANZHA_REFRESH_TOKEN=old-refresh\n'FANZHA_REFRESH_TOKEN'=duplicate\n"
        "FANZHA_CHAT_KEY=old-key\nOTHER='line 1\nFANZHA_ACCESS_TOKEN=inside another value'\n",
        encoding="utf-8",
    )
    get_token.write_credentials(path, "new")
    assert dotenv_values(path) == {
        "PORT": "8099", "OTHER": "line 1\nFANZHA_ACCESS_TOKEN=inside another value",
        "FANZHA_ACCESS_TOKEN": "new", "FANZHA_REFRESH_TOKEN": "", "FANZHA_CHAT_KEY": "",
    }
    assert "# local configuration" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("invalid", ["a\nb", "a\rb", "a\tb", "a\x00b", "a\x7fb", "a b", "${HOME}"])
@pytest.mark.parametrize("field", [0, 1, 2])
def test_invalid_credential_leaves_env_intact(tmp_path, invalid, field):
    path = tmp_path / ".env"
    original = b"PORT=8088\n"
    path.write_bytes(original)
    values = ["access", "refresh", "key"]
    values[field] = invalid
    with pytest.raises(ValueError):
        get_token.write_credentials(path, *values)
    assert path.read_bytes() == original


def test_round_trip_special_characters(tmp_path):
    path = tmp_path / ".env"
    access = "test'credential\\part#end"
    get_token.write_credentials(path, access, "refresh", "key")
    assert dotenv_values(path)["FANZHA_ACCESS_TOKEN"] == access


def test_failed_replace_preserves_old_file_and_cleans_temp(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_bytes(b"PORT=8088\n")

    def deny_replace(*args):
        raise PermissionError

    monkeypatch.setattr(get_token.os, "replace", deny_replace)
    with pytest.raises(PermissionError):
        get_token.write_credentials(path, "access")
    assert path.read_bytes() == b"PORT=8088\n"
    assert list(tmp_path.iterdir()) == [path]
