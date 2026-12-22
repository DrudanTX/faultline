import subprocess
from pathlib import Path

import pytest
import stripe
from fastapi.testclient import TestClient

from examples.pay_rails.run import REVISION, verify_checkout
from faultline.api import app
from faultline.artifacts import Store, redact
from faultline.scenarios import load_scenario
from faultline.stripe_sandbox import StripeSandbox


@pytest.mark.parametrize("key", ["sk_live_synthetic", "rk_live_synthetic", "sk_test_ bad", "sk_test_"])
def test_unsafe_keys_rejected_before_sdk_construction(monkeypatch, key):
    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected SDK construction")

    monkeypatch.setattr(stripe, "StripeClient", unexpected)
    with pytest.raises(ValueError, match="sandbox"):
        StripeSandbox(key)


def test_stripe_errors_do_not_expose_credentials_and_telemetry_is_disabled(monkeypatch):
    monkeypatch.setattr(stripe, "enable_telemetry", True)
    adapter = StripeSandbox("sk_test_fixture")
    assert not stripe.enable_telemetry

    def rejected():
        raise stripe.AuthenticationError("secret-shaped input should not appear")

    with pytest.raises(ValueError, match=r"^Stripe sandbox request failed \(AuthenticationError\)$"):
        adapter._request(rejected)


def test_invalid_request_does_not_echo_input_or_expose_cdn_docs():
    client = TestClient(app, base_url="http://localhost")
    response = client.post("/api/explorations", json={"target": "secret-shaped input"})
    assert response.status_code == 422
    assert "secret-shaped input" not in response.text
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 200


def test_yaml_rejects_anchors_and_aliases(tmp_path):
    path = tmp_path / "scenario.yml"
    path.write_text("version: 1\nname: &value example\nactions: [*value]")
    with pytest.raises(ValueError, match="Invalid YAML"):
        load_scenario(path)


def test_pay_rejects_modified_checkout_even_at_the_pinned_revision(monkeypatch):
    responses = iter([(REVISION + "\n"), b" M test/dummy/config/application.rb"])
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: next(responses))
    with pytest.raises(ValueError, match="clean checkout"):
        verify_checkout(Path("pay"))


def test_new_evidence_store_is_private(tmp_path):
    path = tmp_path / "private" / "runs.db"
    db = Store(path).connection()
    db.close()
    assert path.stat().st_mode & 0o077 == 0
    assert path.parent.stat().st_mode & 0o077 == 0


def test_error_text_redacts_test_live_and_signing_secrets():
    assert redact("sk_test_mock rk_live_mock whsec_mock") == "[redacted] [redacted] [redacted]"
