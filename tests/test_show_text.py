from plugins import show_text


class Player:
    def __init__(self):
        self.shown = []

    def show_content(self, title, text):
        self.shown.append((title, text))


def test_text_goes_straight_to_the_panel():
    p = Player()
    out = show_text.run({"title": "Plan učenja", "text": "## Blok 1\n- strane 35-44"}, p)
    assert p.shown == [("Plan učenja", "## Blok 1\n- strane 35-44")]
    assert out.startswith("It is on the screen")


def test_empty_text_is_refused_without_claiming_success():
    p = Player()
    assert show_text.run({"title": "x", "text": " "}, p).startswith("Nothing was shown")
    assert p.shown == []
