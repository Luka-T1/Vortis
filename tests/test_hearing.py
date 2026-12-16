from core import gemini


def test_serbian_and_english_are_expected_and_the_session_language_comes_first():
    assert gemini.hearing("models/gemini-3.1-flash-live-preview").language_codes == ["sr-RS", "en-US"]
    assert gemini.hearing("models/gemini-3.1-flash-live-preview", "de-DE").language_codes == ["de-DE", "sr-RS", "en-US"]
    assert gemini.hearing("models/gemini-2.5-flash-native-audio", "sr-RS") == {}
