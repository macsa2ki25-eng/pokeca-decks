"""相談の入口と、答えを出す前の確かめのテスト。"""

from __future__ import annotations

import json
import re
from collections import Counter
from urllib.parse import parse_qs

import pytest
from click.testing import CliRunner

from src.pokeca import ask, cardstore, cli, report, site
from src.pokeca.sources import official_deck
from tests.kit import CARDS, HAMMER, ID, PLAIN, League


@pytest.fixture
def versions():
    return ask.Versions(CARDS, {})


def deck(counts, versions):
    return ask.numbered([[ID[name], n] for name, n in counts.items()], versions)


# ------------------------------------------------------------------
# カードの版
# ------------------------------------------------------------------


def test_同じカードの刷り直しは1つにまとめる(versions):
    assert versions.index["1"] == versions.index["11"]


def test_名前が同じでもワザがちがえば別のカード(versions):
    assert versions.index["7"] != versions.index["8"]
    assert len(versions.by_name["リオル"]) == 2
    # 名前だけでは選べないほうは、カードIDで書ける
    assert {versions.find("7"), versions.find("8")} == set(versions.by_name["リオル"])


def test_無いカードは似た名前を出して止める(versions):
    with pytest.raises(ValueError, match="ユキメノコ"):
        versions.find("ユキノメコ")


# ------------------------------------------------------------------
# 60枚の確かめ
# ------------------------------------------------------------------


@pytest.mark.parametrize("line, name, count", [
    ("クラッシュハンマー 3", "クラッシュハンマー", 3),
    ("ユキメノコ×2", "ユキメノコ", 2),
    ("- ドラパルトex 3枚", "ドラパルトex", 3),
    ("ドラパルトex x3", "ドラパルトex", 3),
    ("ドラパルトex×3", "ドラパルトex", 3),
    ("ドラパルトex", "ドラパルトex", 1),
    ("9 2", "ユキメノコ", 2),
])
def test_いろいろな書き方の行を読める(versions, line, name, count):
    number, n = ask.read_line(line, versions)
    assert (versions.name(number), n) == (name, count)


def test_入れかえても60枚のまま(versions):
    old = deck(HAMMER, versions)
    out, into = [ask.read_line("クラッシュハンマー 2", versions)], [ask.read_line("ユキメノコ 2", versions)]
    new = ask.swap(old, out, into, versions)
    assert ask.problems(new, versions) == []
    assert new[versions.find("クラッシュハンマー")] == 2 and new[versions.find("ユキメノコ")] == 2
    assert old == deck(HAMMER, versions)


def test_入っていない枚数は抜けない(versions):
    with pytest.raises(ValueError, match="1枚しか入っていない"):
        ask.swap(deck(HAMMER, versions), [ask.read_line("ニャースex 2", versions)], [], versions)


@pytest.mark.parametrize("change, word", [
    ({"夜のタンカ": 2}, "59枚ある"),
    ({"ドラメシヤ": 5, "夜のタンカ": 2}, "ドラメシヤが5枚ある"),
    ({"アンフェアスタンプ": 2, "夜のタンカ": 2}, "エーススペックが2枚以上ある"),
    ({"ドラメシヤ": 0, "マシマシラ": 0, "ニャースex": 0, "基本炎エネルギー": 15}, "たねポケモンが無い"),
])
def test_デッキの決まりに合わないところを出す(versions, change, word):
    counts = {k: n for k, n in {**HAMMER, **change}.items() if n}
    assert any(word in text for text in ask.problems(deck(counts, versions), versions))


def test_リンクに60枚と入れかえが全部入る(versions):
    out, into = [ask.read_line("クラッシュハンマー 4", versions)], [ask.read_line("ユキメノコ 4", versions)]
    new = ask.swap(deck(HAMMER, versions), out, into, versions)
    url = ask.link(new, versions, title="ユキメノコ入り & 試し", out=out, into=into)
    assert url.startswith(site_url := report.SITE_URL + "deck.html#")
    got = parse_qs(url[len(site_url):])
    cards = [part.split(".") for part in got["d"][0].split("-")]
    assert sum(int(n) for _, n in cards) == 60
    # 並びは、もとのデッキの順のまま。主役が先に来る
    assert versions.name(versions.index[cards[0][0]]) == next(iter(HAMMER))
    assert got["o"] == [f"{ID['クラッシュハンマー']}.4"] and got["i"] == [f"{ID['ユキメノコ']}.4"]
    assert got["t"] == ["ユキメノコ入り & 試し"]


# ------------------------------------------------------------------
# コマンド
# ------------------------------------------------------------------


@pytest.fixture
def store(monkeypatch):
    league = League()
    code = league.add("2026-12-19", "ドラパルトex", HAMMER)
    monkeypatch.setattr(cardstore, "load_cards", lambda: CARDS)
    monkeypatch.setattr(cardstore, "load_decklists", lambda: league.decklists)
    return code


def run(*args):
    return CliRunner().invoke(cli.main, ["deck-link", *args])


def test_入れかえを確かめてからリンクを出す(store):
    good = run("--code", store, "--out", "クラッシュハンマー 2", "--in", "ユキメノコ 2")
    assert good.exit_code == 0 and "deck.html#d=" in good.output and "ユキメノコ 2" in good.output
    assert "&x=" not in good.output
    bad = run("--code", store, "--in", "ユキメノコ 2")
    assert bad.exit_code == 1 and "62枚ある" in bad.output and "deck.html" not in bad.output
    missing = run("--code", store, "--out", "無いカード 1")
    assert missing.exit_code == 1 and "無い" in missing.output


def test_書いた60枚からもリンクを作れる(store, tmp_path):
    path = tmp_path / "list.txt"
    path.write_text("\n".join(f"{name} {n}" for name, n in PLAIN.items()), encoding="utf-8")
    assert "deck.html#d=" in run("--list", str(path)).output


def test_集めていないデッキは公式から読む(store, monkeypatch):
    """まだだれも入賞していないカードが入っていても止まらない。"""
    fresh = {
        "id": "999", "name": "新しいカード", "section": "グッズ", "count": 4,
        "image": site.CARD_IMAGE_PREFIX + "SV/999.jpg",
    }
    cards = [{**CARDS[ID[name]], "id": ID[name], "count": n} for name, n in HAMMER.items() if name != "クラッシュハンマー"]
    monkeypatch.setattr(official_deck, "fetch_decklist", lambda code: ({"cards": [*cards, fresh]}, ""))
    done = run("--code", "aaaaaa-bbbbbb-cccccc")
    assert done.exit_code == 0 and "新しいカード 4" in done.output and "999.4" in done.output
    # サイトの材料に無いカードは、名前と絵もアドレスに入れて渡す
    extra = json.loads(parse_qs(done.output.split("#", 1)[1].strip())["x"][0])
    assert extra == [["999", site.SECTION_ORDER.index("グッズ"), "新しいカード", "SV/999.jpg"]]
    monkeypatch.setattr(official_deck, "fetch_decklist", lambda code: (None, "つながらない"))
    assert "つながらない" in run("--code", "aaaaaa-bbbbbb-cccccc").output


# ------------------------------------------------------------------
# ページ
# ------------------------------------------------------------------


def test_相談の入口はどのページからも同じ所へ行く():
    files = ask.build({}, CARDS)
    assert files["consult.html"].count(f'href="{site.ASK_URL}"') == 2
    assert f'href="{site.ASK_URL}"' in files["deck.html"]
    page = site.build_html(site.build_data([]))
    assert f'<a href="{site.ASK_URL}">Claudeに相談</a>' in page and "__ASK_URL__" not in page


def test_前に渡したリンクは公式のレシピへ送る():
    assert "code=" in ask.CONSULT_SCRIPT and "confirm.html/deckID/" in ask.CONSULT_SCRIPT


def test_絵で見せるページの部品がそろっている():
    files = ask.build({}, CARDS)
    html = files["deck.html"]
    script = html[html.index("<script>"):]
    for name in set(re.findall(r'\$\("(\w+)"\)', script)):
        assert f'id="{name}"' in html
    cards = json.loads(files["data/cards.json"])
    assert Counter(c["n"] for c in cards["cards"])["リオル"] == 2


def test_中身が変わると新しい材料を読みにいく():
    def mark(cards):
        return re.search(r"cards\.json\?v=(\w+)", ask.build({}, cards)["deck.html"])[1]

    assert mark(CARDS) == mark(dict(CARDS))
    assert mark(CARDS) != mark({k: v for k, v in CARDS.items() if k != "9"})
