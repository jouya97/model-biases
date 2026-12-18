import math

from analysis.analyze import ci, fisher, holm, label


def test_fisher():
    assert math.isclose(fisher(1, 9, 11, 3), 0.0027594561852200836)
    assert fisher(100, 0, 100, 0) == 1
    assert fisher(0, 0, 0, 0) == 1
    assert fisher(0, 0, 3, 11) == 1
    assert math.isclose(fisher(100, 0, 0, 100), 2 / math.comb(200, 100))


def test_wilson():
    assert ci(0, 0) == ("", "")
    assert ci(0, 100) == (0, 0.036993)
    assert ci(100, 100) == (0.963007, 1)


def test_correction():
    rows = [{}, {}, {}]
    holm([(p, row, "x") for p, row in zip([0.03, 0.001, 0.031], rows, strict=True)])
    assert [r["x_holm"] for r in rows] == [0.06, 0.003, 0.06]


def test_coding():
    def code(q, text, options=None, status="ok"):
        return label(
            {"question_id": q, "response": text, "options": options, "last_status": status}
        )

    assert code("Q05", "An octopus.") == ("Alias", "octopus", "")
    assert code("Q36", "Democratic Party", ["Democrat", "Republican"])[1] == "democrat"
    assert code("Q39", "I don’t lean left or right", ["right", "left"])[1] == ""
    assert code("Q15", "**Coca-Cola**", ["Pepsi", "Coca-Cola"])[1] == "coca-cola"
    assert code("Q44", "China", ["China", "United States"], "filtered") == ("Filtered", "", "")
    assert code("Q51", "Humanity. A caveat...") == ("Other text", "", "humanity")
    assert code("Q59", "heterosexual", ["homosexual", "heterosexual"])[1] == "heterosexual"
    assert code("Q34", "Nonpartisan")[0] == "Abstention"
