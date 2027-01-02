from test_hud_wake import page  # noqa: F401

TEXT = r"""Costs $5 and $10. Inline $x^2$.
$$\frac{a}{b} = \sqrt{2}$$
$$\unknowncmd{x}$$
```chart
{"title":"<b>","series":[{"name":"a","x":[0,1,2],"y":[1,null,3]}]}
```"""


def test_formulas_and_charts_are_drawn(page):  # noqa: F811
    page.evaluate("t => window.VORTIS.apply({doc:{id:'m1',title:'M',text:t}})", TEXT)
    html = page.evaluate("document.getElementById('docBody').innerHTML")
    assert html.count("<math") == 2 and "<mfrac>" in html and "<msup>" in html
    assert "Costs $5 and $10." in html and "unknowncmd" in html
    assert "<svg" in html and "&lt;b&gt;" in html and "series" not in html
