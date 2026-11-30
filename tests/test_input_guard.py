"""Il mascheramento dei dati sensibili (Presidio, senza chiamate di rete) e la configurazione vera."""

import json

import pytest

from backend.app.core.config import settings
from backend.app.core.input_guard import InputGuard

CONFIG = json.loads(open(settings.guardrails_config, encoding="utf-8").read())


@pytest.fixture(scope="module")
def pii_guard(tmp_path_factory):
    """Solo il controllo sui dati personali della configurazione vera (gli altri chiamano OpenAI)."""
    [pii] = [g for g in CONFIG["pre_flight"]["guardrails"] if g["name"] == "Contains PII"]
    path = tmp_path_factory.mktemp("guard") / "config.json"
    path.write_text(json.dumps({"version": 1, "pre_flight": {"version": 1, "guardrails": [pii]}}), encoding="utf-8")
    return InputGuard(path, openai_client=None)


@pytest.mark.parametrize("question", [
    "Do you accept Mastercard?",
    "What does error code E03 mean?",
    "What is the noise level in Turbo mode?",
    "Where is Chicago located in Illinois, USA?",
    "Is the support number +1 800 555 0142?",
    "I wrote from john.doe@example.com about order 123456789",
    "My router IP is 192.168.0.1",
    "Il manuale dell'aspirapolvere ZX-200 parla della modalita' automatica?",
])
def test_normal_words_are_not_masked(pii_guard, question):
    assert pii_guard.check(question, [], "NovaHome") == question


@pytest.mark.parametrize("question,secret", [
    ("My card 4111 1111 1111 1111 was charged twice", "4111"),
    ("Il mio IBAN e' IT60X0542811101000000123456", "IT60X0542811101000000123456"),
])
def test_sensitive_numbers_are_masked(pii_guard, question, secret):
    masked = pii_guard.check(question)
    assert secret not in masked and "<" in masked


def test_documents_can_never_be_altered_by_the_configuration():
    """Le entita' larghe scambiavano parole normali per dati personali: non devono tornare."""
    [pii] = [g for g in CONFIG["pre_flight"]["guardrails"] if g["name"] == "Contains PII"]
    risky = {"LOCATION", "NRP", "PHONE_NUMBER", "EMAIL_ADDRESS", "IP_ADDRESS", "US_DRIVER_LICENSE", "IT_DRIVER_LICENSE"}
    assert not risky & set(pii["config"]["entities"])
    assert not CONFIG.get("output", {}).get("guardrails")
