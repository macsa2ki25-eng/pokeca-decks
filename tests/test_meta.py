"""週報の数え方のテスト。

ここが狂うと「増えている」「続いた」がうそになる。特に、
たまたまの動きを本物と言ってしまわないことを確かめる。
"""

from __future__ import annotations

import pytest

from src.pokeca import meta
from src.pokeca.meta import Environment
from src.pokeca.stats import fisher, percent, stratified, trend
from tests.kit import CARDS, HAMMER, PLAIN, RAGING, League

M7 = [Environment("2026-11-27", "ハドウシーカー", "M7")]


def decks_of(league):
    return meta.city_decks(league.results, league.decklists, CARDS)


# ------------------------------------------------------------------
# 検定
# ------------------------------------------------------------------


def test_フィッシャーの検定は教科書の値と合う():
    # 紅茶の実験 (3/4 と 1/4) の両側の値
    assert fisher(3, 4, 1, 4) == pytest.approx(0.4857, abs=1e-3)
    assert fisher(5, 10, 5, 10) == pytest.approx(1.0)
    assert fisher(0, 0, 3, 5) == 1.0


def test_一方向に動き続ける割合だけが小さい値になる():
    assert trend([10, 20, 35], [100, 100, 100]) < 0.01
    assert trend([20, 35, 20], [100, 100, 100]) > 0.5


def test_デッキの種類が増えただけなら採用が増えたとは言わない():
    # Aでは10割、Bでは0割のまま。Aの件数だけが増えた
    assert stratified([(30, 30, 10, 10), (0, 10, 0, 30)]) == pytest.approx(1.0)
    # どちらのデッキの中でも増えた
    assert stratified([(20, 30, 5, 30), (18, 30, 4, 30)]) < 0.001


def test_割合は四捨五入():
    assert percent(1, 8) == 13
    assert percent(0, 0) == 0


# ------------------------------------------------------------------
# 週と環境
# ------------------------------------------------------------------


def test_週は月曜から日曜まで():
    assert meta.week_of("2026-12-20") == "2026-12-14"
    assert meta.week_of("2026-12-14") == "2026-12-14"
    assert meta.week_end("2026-12-14") == "2026-12-20"


def test_セットの記号を発売順に並べられる():
    codes = ["M7", "SV8a", "M8", "M7a", "SV9", "M1L"]
    assert sorted(codes, key=meta.set_order) == ["SV8a", "SV9", "M1L", "M7", "M7a", "M8"]


def test_書いていない新しいセットは環境の区切りになる():
    cards = {**CARDS, "90": {**CARDS["4"], "name": "新しいポケモン", "set": "M8"}}
    league = League()
    for day in ("2027-01-23", "2027-01-24", "2027-01-24"):
        code = league.add(day, "ドラパルトex", PLAIN)
        league.decklists[code]["cards"].append(["90", 1])
    found = meta.environments(league.results, league.decklists, cards, known=M7)
    assert [(e.since, e.set_code) for e in found] == [("2026-11-27", "M7"), ("2027-01-23", "M8")]


def test_古い結果を消したあとも昔のセットを新しいと言わない():
    # 区切りより後の結果しか残っていないと、どのセットも「初めて見る」ことになる
    league = League()
    for day in ("2026-12-19", "2026-12-20", "2026-12-20", "2026-12-20"):
        league.add(day, "ドラパルトex", PLAIN)
    found = meta.environments(league.results, league.decklists, CARDS, known=M7)
    assert [e.set_code for e in found] == ["M7"]


def test_発売日をまたぐ週は発売前を数えない():
    league = League()
    league.add("2026-11-24", "ドラパルトex", PLAIN)
    league.add("2026-11-28", "ドラパルトex", PLAIN)
    week = meta.split_weeks(decks_of(league), M7)[-1]
    assert len(week.decks) == 1
    assert week.left_out == 1


# ------------------------------------------------------------------
# 動き
# ------------------------------------------------------------------


def two_weeks(before, now):
    """先週と今週のドラパルトex。(ハンマー入りの数, 全部の数) で渡す。"""
    league = League()
    for day, (hits, total) in (("2026-12-12", before), ("2026-12-19", now)):
        for i in range(total):
            league.add(day, "ドラパルトex", HAMMER if i < hits else PLAIN)
    return meta.split_weeks(decks_of(league), M7)[-1]


def test_大きく増えたカードは動いたと出る():
    week = two_weeks((5, 40), (30, 40))
    moves = {m.card: m for m in meta.all_moves(week)}
    move = moves["クラッシュハンマー"]
    assert move.up
    assert (move.now, move.before) == ((30, 40), (5, 40))


def test_少しの差は動いたと言わない():
    assert meta.all_moves(two_weeks((15, 40), (18, 40))) == []


def test_件数が少ない週は判断しない():
    assert meta.all_moves(two_weeks((0, 2), (2, 2))) == []


def test_たまたまの件数は毎回同じ値になる():
    week = two_weeks((5, 40), (30, 40))
    assert meta.chance_moves(week, rounds=30) == meta.chance_moves(week, rounds=30)


def test_いつも一緒に入るカードは1つの動きと数える():
    with_line = {**PLAIN, "リオル": 3, "ユキメノコ": 2, "基本炎エネルギー": 7}
    league = League()
    for day, hits in (("2026-12-12", 3), ("2026-12-19", 30)):
        for i in range(40):
            league.add(day, "ドラパルトex", with_line if i < hits else PLAIN)
    week = meta.split_weeks(decks_of(league), M7)[-1]
    moves = [m for m in meta.all_moves(week) if m.card in ("リオル", "ユキメノコ")]
    assert len(moves) == 1
    # 進化したほうを代表にする
    assert (moves[0].card, moves[0].also) == ("ユキメノコ", ["リオル"])


def test_先週の動きが戻ったら続いたとは言わない():
    moves = meta.all_moves(two_weeks((5, 40), (30, 40)))
    moves = [m for m in moves if m.card == "クラッシュハンマー"]
    league = League()
    for i in range(40):
        league.add("2026-12-26", "ドラパルトex", HAMMER if i < 5 else PLAIN)
    assert [v.result for v in meta.check_moves(moves, decks_of(league))] != ["続いた"]
    league = League()
    for i in range(40):
        league.add("2026-12-26", "ドラパルトex", HAMMER if i < 31 else PLAIN)
    assert [v.result for v in meta.check_moves(moves, decks_of(league))] == ["続いた"]


# ------------------------------------------------------------------
# 工夫・同じ60枚・決勝
# ------------------------------------------------------------------


def test_初めて入ったカードだけを工夫として出す():
    league = League()
    for i in range(10):
        league.add("2026-12-12", "ドラパルトex", PLAIN)
    new = {**PLAIN, "ユキメノコ": 4, "基本炎エネルギー": 8}
    code = league.add("2026-12-19", "ドラパルトex", new)
    league.add("2026-12-19", "ドラパルトex", PLAIN)
    week = meta.split_weeks(decks_of(league), M7)[-1]
    found = meta.novelties(week)
    assert [n.deck.code for n in found] == [code]
    assert found[0].cards == [("ユキメノコ", 4)]
    assert found[0].seen == 10


def test_1枚もちがわない60枚を数える():
    league = League()
    for _ in range(3):
        league.add("2026-12-19", "ドラパルトex", HAMMER)
    league.add("2026-12-19", "ドラパルトex", PLAIN)
    found = meta.copied(meta.split_weeks(decks_of(league), M7)[-1])
    assert [(c.total, c.wins) for c in found] == [(3, 3)]


def test_決勝は同じ会場の優勝と準優勝だけを組にする():
    league = League()
    league.final("2026-12-19", "A店", ("ドラパルトex", HAMMER), ("タケルライコex", RAGING))
    league.final("2026-12-19", "B店", ("タケルライコex", RAGING), ("ドラパルトex", PLAIN))
    league.final("2026-12-19", "C店", ("ドラパルトex", HAMMER), ("ドラパルトex", PLAIN))
    # 店が分からないものは、だれと当たったか分からない
    league.add("2026-12-19", "ドラパルトex", HAMMER, 1, "")
    league.add("2026-12-19", "タケルライコex", RAGING, 2, "")
    decks = decks_of(league)
    assert len(meta.finals(decks)) == 3
    table = {d.family: d for d in meta.duels(decks)}
    dragapult = table["ドラパルトex"]
    assert (dragapult.wins, dragapult.losses, dragapult.mirrors) == (1, 1, 1)
    assert dragapult.against["タケルライコex"] == [1, 1]


def test_型は名前ではなく中身で決まる():
    rules = [{"name": "ハンマー型", "cards": {"クラッシュハンマー": 3}}]
    assert meta.type_of(HAMMER, rules) == "ハンマー型"
    assert meta.type_of({**HAMMER, "クラッシュハンマー": 2}, rules) == "そのほか"
    league = League()
    league.final("2026-12-19", "A店", ("ドラパルトex", HAMMER), ("タケルライコex", RAGING))
    league.final("2026-12-19", "B店", ("タケルライコex", RAGING), ("ドラパルトex", PLAIN))
    assert meta.type_duels(decks_of(league), "ドラパルトex", rules) == [("ハンマー型", 1, 0), ("そのほか", 0, 1)]


def test_型ごとの勝敗を足すとデッキの勝敗になる():
    rules = [{"name": "ハンマー型", "cards": {"クラッシュハンマー": 3}}]
    league = League()
    league.final("2026-12-19", "A店", ("ドラパルトex", HAMMER), ("タケルライコex", RAGING))
    league.final("2026-12-19", "B店", ("タケルライコex", RAGING), ("ドラパルトex", PLAIN))
    league.final("2026-12-19", "C店", ("ドラパルトex", HAMMER), ("", RAGING))
    league.final("2026-12-19", "D店", ("", RAGING), ("ドラパルトex", PLAIN))
    decks = decks_of(league)
    whole = next(d for d in meta.duels(decks) if d.family == "ドラパルトex")
    types = meta.type_duels(decks, "ドラパルトex", rules)
    assert (whole.wins, whole.losses) == (sum(w for _, w, _ in types), sum(x for _, _, x in types))


def test_主役はデッキの名前になっているポケモン():
    league = League()
    for _ in range(4):
        league.add("2026-12-19", "ドラパルトex", HAMMER)
        league.add("2026-12-19", "タケルライコex", RAGING)
    groups = {}
    for d in decks_of(league):
        groups.setdefault(d.family, []).append(d)
    info = {c["name"]: c for c in CARDS.values()}
    faces = meta.main_pokemon(groups, info, known={})
    assert faces["ドラパルトex"][0] == "ドラパルトex"
    assert faces["タケルライコex"][0] == "タケルライコex"
    assert "ドラメシヤ" not in faces["ドラパルトex"]
