"""Coverage-hardening for app/credential_vault.py (SD-08). The round-trip
happy path is already covered indirectly through connector tests (e.g.
test_gong_connector.py uses encrypt_value/mask_value); this file closes
the two gaps the module itself was missing:

- `_get_aesgcm` fails closed with a clear error when no encryption secret
  is configured at all (neither settings.encryption_secret nor the
  ENCRYPTION_SECRET env var) — this must never silently encrypt with an
  empty/derived-from-nothing key.
- `mask_value`'s short-secret branch (<=8 chars), which always returns a
  flat "****" rather than the first-3/last-4 form, so a short secret
  never leaks more of itself proportionally than a long one.

No production code changes.
"""
import pytest

from app.credential_vault import _get_aesgcm, mask_value


def test_get_aesgcm_raises_when_no_encryption_secret_is_configured(monkeypatch):
    """Both the settings field and the env var fallback must be empty for
    this to trigger — proves the fail-closed guard, not just a default."""
    monkeypatch.setattr("app.credential_vault.settings.encryption_secret", "")
    monkeypatch.delenv("ENCRYPTION_SECRET", raising=False)

    with pytest.raises(ValueError, match="ENCRYPTION_SECRET"):
        _get_aesgcm()


def test_get_aesgcm_falls_back_to_the_env_var_when_settings_secret_is_empty(monkeypatch):
    """The env var fallback itself must actually work, not just the error
    path when both are absent."""
    monkeypatch.setattr("app.credential_vault.settings.encryption_secret", "")
    monkeypatch.setenv("ENCRYPTION_SECRET", "env-fallback-secret")

    # Should not raise, and should produce a usable AESGCM instance.
    aesgcm = _get_aesgcm()
    assert aesgcm is not None


@pytest.mark.parametrize("short_secret", ["", "a", "1234567", "12345678"])
def test_mask_value_returns_a_flat_mask_for_secrets_of_8_chars_or_fewer(short_secret):
    """len(raw) <= 8 is the documented boundary: at and below it, nothing
    of the secret is exposed, unlike the first-3/last-4 form used for
    longer secrets."""
    assert mask_value(short_secret) == "****"


def test_mask_value_uses_first_3_last_4_for_longer_secrets():
    assert mask_value("sk-abcdefghij") == "sk-****ghij"
