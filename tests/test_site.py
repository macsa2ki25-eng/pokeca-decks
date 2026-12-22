"""トップページ「きょうのポケカ」に埋め込むデータのテスト。

見た目と動き (web/top.css, web/top.js) は、Chromium で実際に開いて確かめている。
ここで固定するのは「何を、どの順番で出すか」の判断のほう。
"""

from __future__ import annotations

import json
import re
from collections import Counter

import pytest

from src.pokeca import analysis, odds, site
from src.pokeca.models import DeckResult

DRAPA = "ドラパルトex"
CARDS = {
    "1": {"name": "ドラメシヤ", "image": site.CARD_IMAGE_PREFIX + "SV6/001_A.jpg"},
    "2": {"name": "ドロンチ", "image": site.CARD_IMAGE_PREFIX + "SV6/002_B.jpg"},
    # カードのページに文を出すので、本物と同じ形で持たせる
    "3": {
        "name": "マシマシラ",
        "image": "",
        "section": "ポケモン",
        "hp": 110,
        "type": "超",
        "stage": "たね",
        "weakness": "悪×2",
        "abilities": [
            {"name": "アドレナブレイン", "effect": "このポケモンに悪エネルギーがついているなら、自分の番に1回使える。"}
        ],
        "attacks": [{"name": "サイコトリップ", "cost": ["超", "無"], "damage": "60", "effect": ""}],
        "detail": True,
    },
    "4": {"name": "ナンジャモ", "section": "サポート", "text": "手札を山札にもどす。"},
    "5": {"name": DRAPA, "section": "ポケモン", "stage": "2進化", "image": site.CARD_IMAGE_PREFIX + "SV6/003_C.jpg"},
    "6": {"name": "バシャーモex", "section": "ポケモン", "stage": "2進化", "image": site.CARD_IMAGE_PREFIX + "SVM/004_D.jpg"},
    "9": {"name": "ルギアVSTAR"},
}
# ドラパルト6件。マシマシラは4件、ナンジャモは2件にだけ入っている
LISTS = {
    "d1": {"1": 4, "2": 4, "3": 1, "4": 2, "5": 3},
    "d2": {"1": 4, "2": 4, "3": 2, "4": 1, "5": 3},
    "d3": {"1": 4, "2": 3, "3": 1, "5": 3},
    "d4": {"1": 4, "2": 4, "3": 1, "5": 3},
    "d5": {"1": 3, "2": 4, "5": 3},
    "d6": {"1": 4, "2": 4, "5": 3},
}


def result(code: str, name: str = DRAPA, date: str = "2026-10-09", rank: int = 1, event: str = "city", **more):
    return DeckResult(
        date=date, store=more.pop("store", "てすと"), rank=rank, deck_name=name,
        event_type=event, deck_code=code, **more,
    )


def build(extra_results=(), extra_lists=None) -> dict:
    lists = {**LISTS, **(extra_lists or {})}
    return site.build_data(
        [*(result(code) for code in LISTS), *extra_results],
        decklists={c: {"cards": [[i, n] for i, n in d.items()], "total": sum(d.values())} for c, d in lists.items()},
        cards=CARDS,
    )


def names(data: dict) -> list[str]:
    return [d["name"] for d in data["decks"]]


def inside(data: dict, name: str = DRAPA) -> dict:
    return data["inside"][names(data).index(name)]


def card(data: dict, name: str) -> dict:
    return next(c for c in data["cards"] if c["name"] == name)


def used(data: dict, name: str = DRAPA) -> dict[str, list[int]]:
    """カードの名前 → [一番多い枚数, 入れていたデッキの数]"""
    return {data["cards"][i]["name"]: rest for g in inside(data, name)["groups"] for i, *rest in g["cards"]}


# ------------------------------------------------------------------
# 結果の並べ方
# ------------------------------------------------------------------


def test_新しい日が先で_同じ日なら優勝が先():
    """前のページは、準優勝が優勝より先に並んでいた。"""
    rows = [
        result("a", date="2026-10-01"),
        result("b", date="2026-10-03", rank=2, store="あ"),
        result("c", date="2026-10-03", store="い"),
    ]
    assert [r.deck_code for r in site.pick_wins(rows)] == ["c", "b", "a"]


def test_種類ごとに_数の上限がある():
    rows = [result(f"c{i}", date=f"2026-10-{i + 1:02d}") for i in range(9)]
    rows += [result(f"g{i}", date=f"2026-10-{i + 1:02d}", event="gym") for i in range(2)]
    kinds = Counter(site.kind_of(r) for r in site.pick_wins(rows, per_kind=3, per_deck=0))
    assert kinds == {"c1": 3, "g1": 2}


def test_めずらしいデッキは_古くても実物が残る():
    """新しい順だけで拾うと、流行っているデッキで埋まって、
    数の少ないデッキを開いたときに実物が1つも出てこない。"""
    rows = [result(f"d{i}", date="2026-10-20", store=str(i)) for i in range(30)]
    rows += [result(f"x{i}", "ルギアVSTAR", date="2026-09-27", store=str(i)) for i in range(5)]
    picked = Counter(r.deck_name for r in site.pick_wins(rows, per_kind=10, per_deck=3))
    assert picked == {DRAPA: 10, "ルギアVSTAR": 3}


def test_結果の1件には_日付と種類とデッキと場所が入る():
    data = build([result("x1", "ルギアVSTAR", "2026-10-10", 2, prefecture="東京", store="カード店")])
    date, kind, deck, place, code = data["wins"][0]
    assert (date, kind, place, code) == ("2026-10-10", "c2", "東京 カード店", "x1")
    assert names(data)[deck] == "ルギアVSTAR"


def test_名前の分からないデッキは_番号をマイナス1にする():
    """名無しに番号を振ると、べつのデッキのページにつながってしまう。"""
    data = build([result("x1", "", "2026-10-10")])
    assert data["wins"][0][2] == -1
    assert "" not in names(data)


def test_デッキコードが無ければ_元のページのアドレスを持つ():
    data = build([result("", date="2026-10-10", source_url="https://example.com/a")])
    assert data["wins"][0][5] == "https://example.com/a"
    assert all(len(w) == 5 for w in data["wins"][1:])


def test_回数は_載せなかった結果も数える():
    rows = [result(f"d{i}", store=str(i)) for i in range(site.WINS_PER_KIND + 30)]
    data = site.build_data(rows)
    assert len(data["wins"]) == site.WINS_PER_KIND
    assert data["rank"]["c"][2] == [[0, site.WINS_PER_KIND + 30, 0]]
    assert data["rank"]["g"][2] == []


# ------------------------------------------------------------------
# 60枚と、カードの番号
# ------------------------------------------------------------------


def test_実物の60枚は_カードの番号と枚数で持つ():
    """同じ名前が何万回も出てくるので、名前のまま入れるとページが重くなる。"""
    data = build()
    row = data["lists"]["d1"]
    assert {data["cards"][i]["name"]: n for i, n in zip(row[::2], row[1::2])} == {
        "ドラメシヤ": 4, "ドロンチ": 4, "マシマシラ": 1, "ナンジャモ": 2, DRAPA: 3,
    }


def test_集めたデッキの全部のカードが_探せる():
    """デッキのページに出していないカードも、カードの画面では見つかること。"""
    data = build([result("x1", "ルギアVSTAR")], {"x1": {"9": 4}})
    assert {c["name"] for c in data["cards"]} >= {"ドラメシヤ", "ナンジャモ", "ルギアVSTAR"}


def test_カードは_よく使われている順():
    assert [c["name"] for c in build()["cards"]][-2:] == ["マシマシラ", "ナンジャモ"]


def test_どのデッキによく入っているかが分かる():
    data = build()
    # [デッキの番号, このカードを入れていた件数, そのデッキの全件数]。
    # 3つめが無いと「そのデッキの何%が入れているか」が出せない
    assert card(data, "マシマシラ")["top"] == [[names(data).index(DRAPA), 4, 6]]


def test_カードの文と種類が入る():
    row = card(build(), "マシマシラ")
    assert row["sec"] == "ポケモン"
    assert row["txt"].splitlines() == [
        "HP110　超　たね　弱点 悪×2",
        "【アドレナブレイン】このポケモンに悪エネルギーがついているなら、自分の番に1回使える。",
        "超無　サイコトリップ　60",
    ]


def test_カードの絵は_共通のところを落として持つ():
    """URLの共通部分は1回だけ持つ。1枚ごとに持つとページが重くなる。"""
    data = build()
    assert data["base"] + card(data, "ドラメシヤ")["img"] == (
        "https://www.pokemon-card.com/assets/images/card_images/large/SV6/001_A.jpg"
    )


def test_絵の無いカードも_消えない():
    data = build()
    assert card(data, "マシマシラ")["img"] == ""
    assert used(data)["マシマシラ"][1] == 4


# ------------------------------------------------------------------
# デッキの中身
# ------------------------------------------------------------------


def test_勝った数の少ないデッキは_中身を出さない():
    """2件しかないデッキの「採用率100%」は、ただの偶然でしかない。"""
    data = build([result("x1", "ルギアVSTAR")], {"x1": {"9": 4}})
    assert inside(data)["decks"] == 6
    assert names(data).index("ルギアVSTAR") not in data["inside"]


def test_カードを_使われ方で分ける():
    data = build()
    groups = {g["label"]: [data["cards"][c[0]]["name"] for c in g["cards"]] for g in inside(data)["groups"]}
    assert {"ドラメシヤ", "ドロンチ"} <= set(groups["かならず入っている"])
    assert "ナンジャモ" in groups["人によってちがう"]  # 6件中2件でも消さない


def test_枚数は_平均ではなく一番多いもの():
    """デッキを組むときに、そのまま使えるほう。"""
    assert used(build())["ドラメシヤ"] == [4, 6]  # 4枚が5件、3枚が1件


def _entries() -> list[analysis.DeckEntry]:
    results = [result(code) for code in LISTS]
    lists = {c: {"cards": [[i, n] for i, n in d.items()], "total": sum(d.values())} for c, d in LISTS.items()}
    return analysis.build_corpus(results, lists, CARDS)


def test_型は_人が決めたものだけ_多い順に出す():
    """半々のカードで自動で分けると、意味の無い分け方ばかりになる。"""
    table = site.CardTable({})
    rules = [{"name": "ナンジャモ型", "cards": {"ナンジャモ": 1}}, {"name": "マシマシラ型", "cards": {"マシマシラ": 2}}]
    got = site.deck_contents(DRAPA, _entries(), table, types=rules)["types"]
    assert [[name, n] for name, _, n in got] == [["ナンジャモ型", 2], ["そのほか", 4]]
    assert table.rows[got[0][1]]["name"] == "ナンジャモ"
    assert site.deck_contents(DRAPA, _entries(), table)["types"] == []


def test_最初に引ける確率は_足りないカードを絵で出せる(monkeypatch):
    monkeypatch.setattr(
        odds, "startup_odds",
        lambda *_: [{"card": "ドラメシヤ", "why": "進化のもと", "copies": 4, "effective": 8,
                     "p_plain": 44, "p_reach": 71, "cards": [("ドラメシヤ", 4), ("ドロンチ", 4)]}],
    )
    table = site.CardTable({})
    row = site.deck_contents(DRAPA, _entries(), table)["odds"][0]
    assert (row["plain"], row["reach"]) == ([4, 44], [8, 71])
    assert [(table.rows[i]["name"], n) for i, n in row["by"]] == [("ドラメシヤ", 4), ("ドロンチ", 4)]


def test_デッキの顔は_名前のポケモン():
    both = f"{DRAPA}＋バシャーモex"
    data = build(
        [result(f"b{i}", both, store=str(i)) for i in range(2)],
        {f"b{i}": {"1": 4, "5": 3, "6": 2} for i in range(2)},
    )
    faces = {d["name"]: d["art"] for d in data["decks"]}
    assert faces[DRAPA] == ["SV6/003_C.jpg"]
    assert faces[both] == ["SV6/003_C.jpg", "SVM/004_D.jpg"]  # 「○○＋△△」は2枚


# ------------------------------------------------------------------
# ページ
# ------------------------------------------------------------------


def test_デッキの中身をまだ取っていなくても_ページは作れる():
    data = site.build_data([result("d1")])
    assert (data["inside"], data["cards"], data["lists"]) == ({}, [], {})
    assert data["wins"] and data["rank"]["c"][2] == [[0, 1, 0]]
    assert "</html>" in site.build_html(data)


def test_結果が1つも無くても_ページは作れる():
    assert "</html>" in site.build_html(site.build_data([]))


def test_ページに_全部入っている():
    html = site.build_html(build())
    assert "__DATA__" not in html and "ドラメシヤ" in html
    for part in ('<main id="view"', 'id="tabs"', 'href="report.html"', site.ASK_URL, "viewport-fit=cover"):
        assert part in html
    # 外から読むのは、公式の絵だけ
    assert "<link" not in html
    assert set(re.findall(r'src="(https?://[^/"]+)', html)) == {"https://www.pokemon-card.com"}


def test_カードの種類の名前が_動きのほうと同じ():
    """片方だけに足すと、その種類のカードが60枚の画面で「そのほか」になる。"""
    script = (site.WEB_DIR / "top.js").read_text(encoding="utf-8")
    listed = json.loads(re.search(r"const SECTIONS = (\[.*?\]);", script).group(1))
    assert set(listed) == set(site.SECTION_ORDER)


@pytest.mark.parametrize("bad", ["</script><b>", "<!--<script>"])
def test_カードの文が_ページをこわさない(bad):
    data = build()
    card(data, "ナンジャモ")["txt"] = bad
    html = site.build_html(data)
    assert html.count("</script>") == 1 and "<!--" not in html
    line = next(x for x in html.splitlines() if x.startswith("const D = "))
    again = json.loads(line.removeprefix("const D = ").removesuffix(";"))
    assert card(again, "ナンジャモ")["txt"] == bad


def test_本文だけでも作れる():
    html = site.build_html(build(), standalone=False)
    assert html.startswith("<title>") and "<html" not in html
