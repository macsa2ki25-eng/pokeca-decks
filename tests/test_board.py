"""盤面を読んで、確かめて、絵で見せるリンクにする (board.py)。"""

from __future__ import annotations

import base64
import json
import re

import pytest
from click.testing import CliRunner

from src.pokeca import ask, board, cardstore, cli, site
from tests.kit import mon, other

CARDS = {
    "1": mon("ドロンチ", "1\xa0進化", 90, ab=[("ていさつしれい", "山札を上から2枚見る。")], at=[("炎超", "リューズヘッド", "70", "")]),
    "2": mon("オーガポン いどのめんex", hp=210, kind="水", weak="雷×2",
             at=[("無", "しのびなき", "20", ""), ("水無無", "げきりゅうポンプ", "100", "")]),
    "3": other("ふうせん", "ポケモンのどうぐ", "にげるためのエネルギーを2個ぶん少なくする。"),
    "4": other("ボスの指令", "サポート", "相手のベンチポケモンを1匹選ぶ。"),
    "5": other("ゼロの大空洞", "スタジアム", "ベンチに8匹まで出せる。"),
    "6": other("基本炎エネルギー", "エネルギー"),
    "7": other("ミストエネルギー", "エネルギー", "無エネルギー1個ぶんとしてはたらく。"),
}


@pytest.fixture
def versions():
    return ask.Versions(CARDS, {})


def scene(versions, me="active: ドロンチ", foe="active: ドロンチ", more=""):
    text = f"- title: いまの盤面\n  me: {{{me}}}\n  foe: {{{foe}}}\n{more}"
    return board.read(text, versions)


def test_ポケモンの行を読む(versions):
    p = board.read_pokemon("ドロンチ A 炎超 60 +ふうせん こんらん", versions)
    assert versions.rows[p.card]["n"] == "ドロンチ"
    assert (p.mark, p.energy, p.damage, p.state) == ("A", "炎超", 60, "こんらん")
    assert [versions.rows[i]["n"] for i in p.items] == ["ふうせん"]


def test_空白の入る名前も読める(versions):
    p = board.read_pokemon("オーガポン いどのめんex 水水 30", versions)
    assert versions.rows[p.card]["n"] == "オーガポン いどのめんex"
    assert (p.energy, p.damage) == ("水水", 30)


def test_分からない言葉や名前で止まる(versions):
    with pytest.raises(ValueError, match="ほのお"):
        board.read_pokemon("ドロンチ ほのお", versions)
    with pytest.raises(ValueError):
        board.read_pokemon("いないポケモン", versions)
    # 一覧に無いカードは ？ を付けて、名前だけで出せる
    p = board.read_pokemon("？まだ無いカード 炎 20", versions)
    assert (p.card, p.energy, p.damage) == ("?まだ無いカード", "炎", 20)


@pytest.mark.parametrize(("cost", "energy", "ok"), [
    ("", "", True), ("無", "", False), ("無", "悪", True), ("炎超", "炎", False), ("炎超", "超炎", True),
    ("炎超", "炎炎", False), ("水無無", "水水", False), ("水無無", "水炎超", True), ("水無無", "炎炎炎", False),
])
def test_ワザのエネルギーが足りるか(cost, energy, ok):
    assert board.payable(cost, energy) is ok


def test_ありえない盤面を教える(versions):
    s, = scene(
        versions,
        "active: ドロンチ 90, bench: [ドロンチ, ドロンチ, ドロンチ, ドロンチ, ドロンチ, ドロンチ 15], prizes: 7",
        "bench: [ボスの指令, ドロンチ +ボスの指令]",
    )
    text = "\n".join(board.problems(s, versions))
    assert "自分のドロンチは90ダメージできぜつしている（HP90）" in text
    assert "自分のベンチが6匹いる" in text
    assert "ダメージが15になっている" in text
    assert "自分のサイドが7枚になっている" in text
    assert "相手のバトル場がいない" in text
    assert "相手のボスの指令はポケモンではない" in text
    assert "ボスの指令は、ポケモンにつけるカードではない" in text


def test_ゼロの大空洞ならベンチは8匹まで(versions):
    bench = "active: ドロンチ, bench: [" + ", ".join(["ドロンチ"] * 8) + "]"
    s, = scene(versions, bench, more="  stadium: ゼロの大空洞")
    assert board.problems(s, versions) == []
    s, = scene(versions, bench)
    assert board.problems(s, versions) == ["自分のベンチが8匹いる"]


def test_考えるのに要る数字と文を並べる(versions):
    s, = scene(versions, "active: オーガポン いどのめんex 水 60, hand: [ボスの指令, ボスの指令]", "active: ドロンチ 炎超, hand: 4")
    text = board.sheet(s, versions)
    assert "残りHP150/210" in text and "弱点雷×2" in text
    assert "しのびなき［無］20 … 使える" in text
    assert "げきりゅうポンプ［水無無］100 … エネルギー不足" in text
    assert "ボスの指令×2: 相手のベンチポケモンを1匹選ぶ。" in text
    assert "特性 ていさつしれい: 山札を上から2枚見る。" in text
    assert "手札 4枚" in text


def test_特殊エネルギーは人が文を読んで決める(versions):
    s, = scene(versions, "active: オーガポン いどのめんex 水 +ミストエネルギー")
    text = board.sheet(s, versions)
    assert "げきりゅうポンプ［水無無］100 … 特殊エネルギーしだい" in text
    assert "ミストエネルギー: 無エネルギー1個ぶんとしてはたらく。" in text


def test_リンクに盤面が全部入る(versions):
    scenes = scene(
        versions, "active: ドロンチ A 炎 30 +ふうせん, hand: [ボスの指令], prizes: 4, trash: [基本炎エネルギー]",
        "active: ？まだ無いカード, hand: 5", "  stadium: ゼロの大空洞\n  moves: [ていさつしれいを使う]",
    )
    url = board.link(scenes, versions)
    head, code = url.split("board.html#b=")
    assert head.startswith("https://")
    data = json.loads(base64.urlsafe_b64decode(code + "=" * (-len(code) % 4)))
    one = data["s"][0]
    assert one["m"]["a"] == ["1", "A", "炎", 30, ["3"], ""]
    assert (one["m"]["h"], one["m"]["p"], one["m"]["x"]) == (["4"], 4, ["6"])
    assert (one["f"]["a"][0], one["f"]["h"]) == ("まだ無いカード", 5)
    assert (one["s"], one["v"]) == ("5", ["ていさつしれいを使う"])


def test_まちがった盤面ではリンクを出さない(tmp_path, monkeypatch):
    monkeypatch.setattr(cardstore, "load_cards", lambda: CARDS)
    monkeypatch.setattr(cardstore, "load_decklists", dict)
    path = tmp_path / "b.yaml"
    path.write_text("- title: いま\n  me: {active: ドロンチ 90}\n  foe: {active: ドロンチ}\n", encoding="utf-8")
    result = CliRunner().invoke(cli.main, ["board-link", str(path)])
    assert result.exit_code == 1 and "きぜつしている" in result.output and "board.html" not in result.output
    path.write_text("- title: いま\n  me: {active: ドロンチ 80}\n  foe: {active: ドロンチ}\n", encoding="utf-8")
    result = CliRunner().invoke(cli.main, ["board-link", str(path)])
    assert result.exit_code == 0 and "board.html#b=" in result.output


def test_見本の盤面はおかしいところが無い():
    cards = [
        mon("スボミー", hp=30), mon("ドロンチ", "1\xa0進化", 90), mon("ドラメシヤ", hp=70), mon("マシマシラ", hp=110),
        mon("ドラパルトex", "2\xa0進化", 320), other("ボスの指令", "サポート"), other("リーリエの決心", "サポート"),
        other("基本炎エネルギー", "エネルギー"),
        *(other(name, "グッズ") for name in ("なかよしポフィン", "ハイパーボール", "ポケパッド", "夜のタンカ")),
    ]
    versions = ask.Versions({str(n): card for n, card in enumerate(cards, 1)}, {})
    assert [board.problems(s, versions) for s in board.read(board.SAMPLE, versions)] == [[], []]
    assert board.sample(versions)["t"] == "盤面の見本"


def test_見本のカードが一覧から消えてもページは作れる(versions):
    assert board.sample(versions) is None
    assert "const SAMPLE = null;" in ask.build({}, CARDS)["board.html"]


def test_絵で見せるページの部品がそろっている():
    html = ask.build({}, CARDS)["board.html"]
    script = html[html.index("<script>"):]
    for name in set(re.findall(r'\$\("(\w+)"\)', script)):
        assert f'id="{name}"' in html
    # 特殊エネルギーの見分けは、区分の最後がエネルギーであることに頼っている
    assert re.search(r'SECTIONS = \[[^\]]*"エネルギー"\]', html)
    assert f'BACK = "{site.CARD_BACK}"' in html
