import pytest

from core.basics import plain

RAW = [
    "429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota'}}",
    "gemini-3.8-flash: 504 DEADLINE_EXCEEDED. Deadline expired before operation could complete.",
    "no model answered: gemini: 503 UNAVAILABLE; ollama: timed out",
    "ConnectError: [Errno 11001] getaddrinfo failed", "The cheaper models could not finish: 429",
]
FINE = ["Na disku je slobodno 504 GB, ser.", "Trenutno je pokrenuto 429 procesa, ser.", "Sastanak je u 5:03.",
        "SYS: Face Lock je uključen.", "Soba 503 je slobodna.", "Isteklo je vreme za kuvanje."]


@pytest.mark.parametrize("text", RAW)
def test_provider_errors_never_reach_the_user(text):
    said = plain.sorry(text)
    assert plain.is_raw(text) and not plain.is_raw(said)
    assert said.startswith("Ne mogu sada, ser, evo zašto: ")
    for word in ("429", "503", "504", "gemini", "Errno", "DEADLINE"):
        assert word not in said
    assert not plain.is_raw(plain.clean(text)) and not plain.is_raw(plain.instruction(text))


@pytest.mark.parametrize("text", FINE)
def test_ordinary_sentences_are_left_alone(text):
    assert plain.clean(text) == text and plain.log_line(text) == text and plain.instruction(text) == text


def test_the_reason_is_the_real_one():
    assert "kvota" in plain.reason(RAW[0])
    assert "na vreme" in plain.reason(RAW[1])
    assert "veze" in plain.reason(RAW[3])
    assert plain.reason("") == plain.DEFAULT


def test_the_log_keeps_the_label_and_loses_the_error():
    line = plain.log_line("ERR: Background task failed — izveštaj: 504 DEADLINE_EXCEEDED")
    assert line.startswith("ERR: ") and "504" not in line
    assert plain.log_line(None) is None


def test_what_the_user_or_the_assistant_said_is_not_rewritten():
    said = "You: šta znači 429 RESOURCE_EXHAUSTED"
    assert plain.log_line(said) == said
