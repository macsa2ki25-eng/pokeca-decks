"""週報・AI向けの資料・muse が集めた話のテスト。"""

from __future__ import annotations

import re

import pytest

from src.pokeca import brief, meta, report, scout
from src.pokeca.meta import Environment
from tests.kit import CARDS, HAMMER, PLAIN, RAGING, League

M7 = [Environment("2026-11-27", "ハドウシーカー", "M7")]
TODAY = "2026-12-22"
NOTE = {
    "card": "クラッシュハンマー", "deck": "ドラパルトex", "expect": "up",
    "claim": "増えているという話。",
    "source": {"title": "記事", "url": "https://example.com/a", "date": "2026-12-20"},
}


@pytest.fixture(autouse=True)
def fixed_rules(monkeypatch):
    """手で書く設定ファイルが変わっても、テストの結果が変わらないようにする。"""
    monkeypatch.setattr(meta, "load_environments", lambda: M7)
    monkeypatch.setattr(
        meta, "load_types",
        lambda: {"ドラパルトex": [{"name": "ハンマー型", "cards": {"クラッシュハンマー": 3}}]},
    )


def season(now=(18, 40), before=(16, 40)):
    """2週ぶん。(ハンマー入りの数, ドラパルトexの数) で渡す。"""
    league = League()
    for day, (hits, total) in (("2026-12-12", before), ("2026-12-19", now)):
        for i in range(total):
            league.add(day, "ドラパルトex", HAMMER if i < hits else PLAIN, 1 + i % 2, f"店{i // 2}")
        for i in range(10):
            league.add(day, "タケルライコex", RAGING, 1 + i % 2, f"別の店{i // 2}")
    return league


def make(league, **more):
    return report.build(
        league.results, league.decklists, CARDS, today=TODAY, updated="2026/12/21 10:42", **more
    )


def words(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<style.*?</style>|<[^>]+>", " ", html, flags=re.S))


# ------------------------------------------------------------------
# 週報
# ------------------------------------------------------------------


def test_週ごとのページと最新のページができる():
    pages, facts = make(season())
    assert set(pages) == {"report.html", "report-2026-12-07.html", "report-2026-12-14.html"}
    assert pages["report.html"] == pages["report-2026-12-14.html"]
    assert [f.week.start for f in facts] == ["2026-12-07", "2026-12-14"]


def test_途中の週は最新にしないで案内だけ出す():
    league = season()
    league.add("2026-12-22", "ドラパルトex", HAMMER, 1, "平日の店")
    pages, _ = make(league)
    assert pages["report.html"] == pages["report-2026-12-14.html"]
    assert "report-2026-12-21.html" in pages["report.html"]
    assert "まだ途中の週" in pages["report-2026-12-21.html"]


def test_動いていない週に増えたとは書かない():
    pages, facts = make(season())
    assert facts[-1].moves == []
    text = words(pages["report.html"])
    assert "採用が動いたと言えるカードは無い" in text
    assert "増えてきた" not in text


def test_大きく動いた週は偶然の件数と並べて書く():
    pages, facts = make(season(now=(36, 40), before=(4, 40)))
    assert facts[-1].moves
    text = words(pages["report.html"])
    assert "クラッシュハンマー" in text
    assert re.search(r"平均\s*\d+\.\d\s*件", text)


def test_デッキの画像と相談室へのリンクが付く():
    pages, _ = make(season())
    html = pages["report.html"]
    assert "deckView.php/deckID/" in html
    assert "consult.html#code=" in html
    # 画像が出せないときに、壊れた絵のしるしを残さない
    assert html.count('class="shot"') == html.count("this.remove()")


def test_結果が無ければページを作らない():
    assert report.build([], {}, CARDS, today=TODAY, updated="") == ({}, [])


def test_読みどころは文のあいだの空白を消して載せる():
    reading = {"2026-12-14": {"by": "Claude", "date": "2026-12-22", "text": ["1つめ。 2つめ。 3% → 9%"]}}
    pages, _ = make(season(), readings=reading)
    assert "1つめ。2つめ。3% → 9%" in pages["report.html"]
    assert "読みどころ" not in pages["report-2026-12-07.html"]


def test_文字はそのままHTMLにしない():
    note = {**NOTE, "claim": "<script>alert(1)</script>"}
    good, _ = scout.read_note(
        note, week="2026-12-14", by="muse", cards=["クラッシュハンマー"], decks=["ドラパルトex"], today=TODAY
    )
    pages, _ = make(season(), notes=[good])
    assert "<script>alert" not in pages["report.html"]
    assert "&lt;script&gt;" in pages["report.html"]


# ------------------------------------------------------------------
# muse が集めた話
# ------------------------------------------------------------------


def read(**change):
    raw = {k: v for k, v in {**NOTE, **change}.items() if v is not None}
    return scout.read_note(
        raw, week="2026-12-14", by="muse",
        cards=["クラッシュハンマー", "ユキメノコ"], decks=["ドラパルトex"], today=TODAY,
    )


def test_正しく書かれた話は載る():
    note, problems = read()
    assert problems == []
    assert (note.card, note.deck, note.expect) == ("クラッシュハンマー", "ドラパルトex", "up")


def test_表記のゆれは正式な名前に直す():
    note, _ = read(deck="ドラパルトｅｘ")
    assert note.deck == "ドラパルトex"


def test_まだ入賞していないカードも載せて確認だけ頼む():
    note, problems = read(card="だれも使っていないカード", expect="new")
    assert note.unseen == ("だれも使っていないカード",)
    assert len(problems) == 1 and problems[0].startswith("確認:")
    _, facts = make(season())
    assert scout.check(note, facts[-1].week).verdict == "まだ"


def with_newcomer(day, event="city", rank=1):
    """ユキメノコを入れたドラパルトexが、その日に1件だけ入賞したシーズン。"""
    league = season()
    code = league.add(day, "ドラパルトex", {**PLAIN, "ユキメノコ": 1}, rank, "店", event=event)
    return code, league


@pytest.mark.parametrize(
    "day, event, verdict, words_, link",
    [
        ("2026-12-19", "city", "合っている", "この環境で1件が入賞", "consult.html#code="),
        ("2026-09-27", "city", "合っている", "前の環境で1件が入賞していた", "consult.html#code="),
        ("2026-10-18", "gym", "まだ", "ジムバトルで1件が優勝", "deckID/"),
    ],
)
def test_新しい工夫は前の環境とジムバトルまで調べる(day, event, verdict, words_, link):
    note, _ = read(card="ユキメノコ", expect="new")
    code, league = with_newcomer(day, event)
    pages, facts = make(league, notes=[note])
    found = scout.check(note, facts[-1].week)
    assert found.verdict == verdict and words_ in found.label
    assert [d.code for d in found.found] == [code]
    assert f"{link}{code}" in pages["report.html"]


def test_だれも入賞していない工夫はそう書く():
    note, _ = read(card="ユキメノコ", expect="new")
    pages, facts = make(season(), notes=[note])
    found = scout.check(note, facts[-1].week)
    assert found.label == "今シーズンまだ1件も入賞していない" and found.found == []
    assert "入賞した60枚" not in pages["report.html"]


def test_ジムバトルは週報の件数に入れない():
    _, plain = make(season())
    _, league = with_newcomer("2026-12-19", "gym")
    _, mixed = make(league)
    assert len(mixed[-1].week.decks) == len(plain[-1].week.decks)


@pytest.mark.parametrize(
    "change, word",
    [
        ({"claim": ""}, "claim"),
        ({"claim": "長" * 81}, "80字"),
        ({"why": "長" * 81}, "80字"),
        ({"expect": "すごい"}, "expect"),
        ({"source": {"title": "URLが無い"}}, "url"),
        ({"source": {"url": "javascript:alert(1)"}}, "url"),
        ({"source": {**NOTE["source"], "date": "2027-01-01"}}, "未来"),
        ({"source": {**NOTE["source"], "date": "12/20"}}, "date"),
    ],
)
def test_形が崩れた話は理由を付けて載せない(change, word):
    note, problems = read(**change)
    assert note is None
    assert any(word in p for p in problems)


def test_話が数字と合うかを確かめる():
    note, _ = read()
    _, up = make(season(now=(36, 40), before=(4, 40)))
    assert scout.check(note, up[-1].week).verdict == "合っている"
    _, flat = make(season())
    assert scout.check(note, flat[-1].week).verdict == "まだ"
    _, down = make(season(now=(4, 40), before=(36, 40)))
    assert scout.check(note, down[-1].week).verdict == "逆"


def test_前の週の話は次の週に答え合わせする(tmp_path):
    folder = tmp_path / "scout"
    folder.mkdir()
    (folder / "2026-12-07.yaml").write_text(
        "week: 2026-12-07\nnotes:\n"
        "  - {card: クラッシュハンマー, deck: ドラパルトex, expect: up, claim: 増えそうという話。,"
        " source: {url: 'https://example.com/a'}}\n",
        encoding="utf-8",
    )
    notes, problems = scout.load(["クラッシュハンマー"], ["ドラパルトex"], today=TODAY, folder=folder)
    assert problems == []
    pages, facts = make(season(now=(36, 40), before=(4, 40)), notes=notes)
    assert scout.follow(notes[0], facts[-1].week).verdict == "合っている"
    assert "その後" in pages["report.html"]


def scouted(tmp_path, text, name="2026-12-14.yaml"):
    (tmp_path / name).write_text(text, encoding="utf-8")
    return scout.load(["ユキメノコ"], ["ドラパルトex"], today=TODAY, folder=tmp_path)


SOURCE = "    source: {title: t, url: 'https://example.com/a', date: 2026-12-18}\n"


@pytest.mark.parametrize("claim", [
    "使い方: 先に置いてから進化する。",
    "[未確認] 準備を遅らせる案。",
    '"強い"と"速い"を両立する案。',
    "#1の相手に当てる案。",
    "*ダメカン*を乗せる案。",
])
def test_文の中の記号で全部を落とさない(tmp_path, claim):
    notes, problems = scouted(
        tmp_path,
        f"week: 2026-12-14\nnotes:\n  - card: ユキメノコ\n    claim: {claim}\n{SOURCE}"
        f"  - card: ユキメノコ\n    claim: 使い方: 2件め。\n{SOURCE}",
    )
    assert problems == []
    assert [n.claim for n in notes] == [claim, "使い方: 2件め。"]


def test_コードの囲いが残っていても読む(tmp_path):
    notes, problems = scouted(
        tmp_path, f"```yaml\nweek: 2026-12-14\nnotes:\n  - claim: 話。\n{SOURCE}```\n"
    )
    assert problems == [] and len(notes) == 1


def test_直してほしい所は行と直し方で伝える(tmp_path):
    notes, problems = scouted(tmp_path, "week: 2026-12-14\nnotes:\n\t- claim: 話。\n")
    assert notes == [] and "3行目" in problems[0]
    _, problems = scouted(tmp_path, "week: 2026-12-14\nnotes: 特になし\n")
    assert len(problems) == 1 and "並べる" in problems[0]
    _, problems = scouted(
        tmp_path, f"week: 2026-12-14\nnotes:\n  - card: [あ, い]\n    claim: 話。\n{SOURCE}"
    )
    assert len(problems) == 1 and "2件に分けて" in problems[0]


def test_週のまちがいに気づかせる(tmp_path):
    def written(week):
        return scouted(tmp_path, f"week: {week}\nnotes:\n  - claim: 話。\n{SOURCE}")

    notes, problems = written("2026-12-21")
    assert len(notes) == 1 and "まだ終わっていない" in problems[0] and "確認:" in problems[0]
    notes, problems = written("2026-12-28")
    assert notes == [] and "まだ来ていない" in problems[0]
    notes, problems = written("2026-12-14")
    assert len(notes) == 1 and problems == []


def test_週は月曜日で書く(tmp_path):
    (tmp_path / "x.yaml").write_text("week: 2026-12-15\nnotes: []\n", encoding="utf-8")
    (tmp_path / "y.yaml").write_text("week: [\n", encoding="utf-8")
    notes, problems = scout.load([], [], today=TODAY, folder=tmp_path)
    assert notes == [] and len(problems) == 2


# ------------------------------------------------------------------
# AI向けの資料
# ------------------------------------------------------------------


def test_AI向けの資料に件数と注意と連絡がのる():
    _, facts = make(season(now=(36, 40), before=(4, 40)))
    text = brief.build(facts, CARDS, updated="2026/12/21 10:42", notes=[], problems=["x.yaml: 直す"])
    assert "勝率は出せない" in text
    assert "| ドラパルトex |" in text and "(40/50)" in text
    assert "x.yaml: 直す" in text
    # 「ポケギア3.0」が1枚、のように数字がつながって読めなくならないように
    assert "ドラメシヤ×4" in text
    assert "<b>" not in text
