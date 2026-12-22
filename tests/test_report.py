"""週報・AI向けの資料・muse が集めた話のテスト。"""

from __future__ import annotations

import re

import pytest

from src.pokeca import brief, facts, meta, report, scout, study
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
    weeks = facts.load(league.results, league.decklists, CARDS, today=TODAY)
    decks = [d for f in weeks for d in f.week.decks]
    art = report.Pictures.load(decks, league.decklists, CARDS)
    return report.build(weeks, art, **more), weeks


def paper(weeks, *, notes=(), problems=(), readings=None) -> str:
    """AI向けの資料。"""
    return brief.build(
        weeks, CARDS, updated="2026/12/21 10:42", notes=list(notes), problems=list(problems), readings=readings
    )


def words(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<style.*?</style>|<[^>]+>", " ", html, flags=re.S))


@pytest.mark.parametrize("name, pieces", [
    ("シロナのガブリアスex", ["シロナの", "ガブリアスex"]),
    ("メガルカリオZex", ["メガ", "ルカリオZex"]),
    ("ドラパルトex＋バシャーモex", ["ドラパルトex\u2060＋", "バシャーモex"]),  # 「＋」は行の終わり
    ("おまつりおんど", ["おまつりおんど"]),
])
def test_長い名前は言葉の切れ目で折り返す(name, pieces):
    assert report.split_name(name).split("<wbr>") == pieces


def test_文の中の名前は途中で折り返さない():
    names = ["ドラパルトex", "ヤドキング", "ドラパルトex＋バシャーモex"]
    text = report.unbroken("ドラパルトex＋バシャーモexとヤドキングが増えました。ドラパルトexは1位。", names)
    assert re.findall(r'<span class="nb">(.*?)</span>', text) == ["ドラパルトex＋バシャーモexと", "ヤドキングが", "ドラパルトexは"]


# ------------------------------------------------------------------
# 週報
# ------------------------------------------------------------------


def test_週ごとのページと最新のページができる():
    pages, weeks = make(season())
    assert set(pages) == {"report.html", "report-2026-12-07.html", "report-2026-12-14.html"}
    assert pages["report.html"] == pages["report-2026-12-14.html"]
    assert [f.week.start for f in weeks] == ["2026-12-07", "2026-12-14"]


def test_途中の週は最新にしないで集計中と出す():
    league = season()
    league.add("2026-12-22", "ドラパルトex", HAMMER, 1, "平日の店")
    pages, _ = make(league)
    assert pages["report.html"] == pages["report-2026-12-14.html"]
    assert "report-2026-12-21.html" in pages["report.html"]
    assert "集計中" in words(pages["report-2026-12-21.html"])
    assert "いまのところ" in words(pages["report-2026-12-21.html"])
    assert "集計中" not in words(pages["report.html"])


def test_結果が無ければページを作らない():
    assert facts.load([], {}, CARDS, today=TODAY) == []
    assert report.build([], report.Pictures()) == {}


def test_絵と大きな数字だけで見せる():
    """前の週報は表と注意書きばかりで「激しく見にくい」と言われた。もどさない。"""
    pages, _ = make(season(now=(36, 40), before=(4, 40)))
    for html in pages.values():
        text = words(html)
        assert "<table" not in html
        assert not re.search("偶然|検定|基準に達した|採用率", text)
        assert len(text) < 1500
        # 画像が出せないときに、壊れた絵のしるしを残さない
        images = re.findall(r"<img[^>]*>", html)
        assert images and all("onerror=" in tag for tag in images)


def test_順位は見えている数字で付ける():
    league = League()
    for i in range(20):
        league.add("2026-12-19", "ドラパルトex", HAMMER, 1 + i % 2, f"店{i // 2}")
    for name, count in (("タケルライコex", 10), ("メガルカリオex", 10), ("ヤドキング", 5)):
        for i in range(count):
            league.add("2026-12-19", name, RAGING, 1 + i % 2, f"{name}{i // 2}")
    html = make(league)[0]["report.html"]
    assert re.findall(r'class="no">(\d+)<', html) == ["1", "2", "2", "4"]
    assert re.findall(r'class="pct">(\d+)<small>%', html) == ["44", "22", "22", "11"]


def test_先週とくらべるのは動いたときだけ目立たせる():
    calm = make(season())[0]["report.html"]
    assert "先週80%" in calm and "↑" not in calm and "↓" not in calm
    league = season()
    for i in range(30):
        league.add("2026-12-19", "タケルライコex", RAGING, 1 + i % 2, f"もっと別の店{i // 2}")
    moved = make(league)[0]["report.html"]
    assert 'class="was up">先週20%↑' in moved and 'class="was down">先週80%↓' in moved


def test_件数の少ない週は割合を出さない():
    league = League()
    for i in range(6):
        league.add("2026-12-19", "ドラパルトex", HAMMER, 1 + i % 2, f"店{i // 2}")
    html = make(league)[0]["report.html"]
    assert 'class="pct">6<small>件' in html and "%" not in words(html)


def test_実物の60枚と公式のレシピを見せる():
    pages, weeks = make(season())
    html = pages["report.html"]
    code = weeks[-1].copied[0].deck.code
    assert f"deckView.php/deckID/{code}.png" in html
    assert f'href="https://www.pokemon-card.com/deck/confirm.html/deckID/{code}/"' in html
    assert "同じ60枚で" in html


def test_負け越している相手は差がはっきりしたものだけ():
    def against(lost, won):
        league = League()
        for i in range(lost):
            league.final("2026-12-19", f"店{i}", ("タケルライコex", RAGING), ("ドラパルトex", HAMMER))
        for i in range(won):
            league.final("2026-12-18", f"店{i}", ("ドラパルトex", HAMMER), ("タケルライコex", RAGING))
        # ドラパルトexを一番多くする
        league.final("2026-12-17", "店", ("ドラパルトex", HAMMER), ("ドラパルトex", PLAIN))
        return words(make(league)[0]["report.html"])

    assert "ドラパルトexが負け越している相手" in against(5, 2) and "2勝5敗" in against(5, 2)
    assert "負け越している" not in against(4, 3)


def test_人が書いた一言と注目デッキを載せる():
    league = season()
    code = league.add("2026-12-19", "ドラパルトex", {**PLAIN, "ユキメノコ": 1}, 1, "店")
    reading = {
        "headline": "1つめ。 2つめ。",
        "picks": [
            {"code": code, "kind": "ユキメノコ型", "point": "回数を 減らす形。"},
            {"code": "この週に無いコード", "point": "出してはいけない。"},
        ],
    }
    pages, _ = make(league, readings={"2026-12-14": reading})
    text = words(pages["report.html"])
    assert "1つめ。2つめ。" in text and "回数を減らす形。" in text and "ユキメノコ型" in text
    assert "今週の注目デッキ" in text and "出してはいけない" not in text
    assert "今週の注目デッキ" not in words(pages["report-2026-12-07.html"])


def study_of(**pick):
    """ドラパルトex にユキメノコを足して入賞した週の、注目デッキの分析。"""
    league = season()
    usual = next(r.deck_code for r in league.results if r.deck_name == "ドラパルトex")  # ハンマー入り
    code = league.add("2026-12-19", "ドラパルトex", {**PLAIN, "ユキメノコ": 2, "基本炎エネルギー": 10}, 1, "店")
    pick = {"code": code, **pick}
    if "versus" in pick:
        pick["versus"] = {"code": usual, **pick["versus"]}
    pages, weeks = make(league, readings={"2026-12-14": {"picks": [pick]}})
    html = pages["report.html"]
    return html[html.index("今週の注目デッキ"):], pick, weeks, league


def test_入れかえた枚数は60枚をくらべて出す():
    html, *_ = study_of(versus={"name": "ハンマー型", "text": "ちがいの話。"})
    text = words(html)
    assert "ハンマー型との違い ちがいの話。 入れた 4枚 2 2 抜いた 4枚 4" in text
    swaps = re.findall(r'<div class="swap">.*?</div>', html)
    assert ['alt="ユキメノコ"' in s for s in swaps] == [True, False]
    assert ['alt="クラッシュハンマー"' in s for s in swaps] == [False, True]


@pytest.mark.parametrize("by, end", [
    ([["ダイブ", 200], ["6個", 60], ["ユキメノコ", 60]], "倒れる"),
    ([["ダイブ", 200], ["6個", 60], ["廃墟", 20]], "あと40"),
])
def test_倒れるかどうかは計算で出す(by, end):
    row = {"card": "ドラパルトex", "by": by}  # HP320
    html, *_ = study_of(strong=[{"title": "見出し", "text": "文。", "hp": [row]}])
    assert f"ドラパルトex（HP320） {end}" in words(html)


def test_効く相手は入賞したデッキの枚数から数える():
    html, *_ = study_of(works={"title": "効く相手", "what": "特性"})
    # ドラパルトexのポケモンは、特性を持つドロンチ4枚と、持たないカードが10枚
    rates = dict(re.findall(r"<li><span>(.*?)</span>.*?<b>(\d+)%</b></li>", html))
    assert rates == {"ドラパルトex": "29", "タケルライコex": "0"}
    small = dict(re.findall(r"<li><span>(.*?)</span>.*?<b>(\d+)%</b></li>", study_of(works={"what": "HP80以下"})[0]))
    assert small["タケルライコex"] == "33"  # 12枚のうち、リオル4枚


def test_2枚のカードを並べて見くらべる():
    html, *_ = study_of(versus={"sides": ["ユキメノコ", "危ない廃墟"], "rows": [["毎回", "1回だけ"]]})
    assert "ユキメノコ 危ない廃墟 毎回 1回だけ" in words(re.search(r'<div class="sides">.*?</p></div>', html)[0])


def test_たたんだところには結論と見出しだけを出しリンクは置かない():
    html, *_ = study_of(point="結論。", strong=[{"title": "見出し", "text": "くわしい文。", "cards": ["ユキメノコ"]}])
    top = html[html.index("<summary>"):html.index("</summary>")]
    assert "結論。" in top and "見出し" in top and "分析を読む" in top
    assert "くわしい文" not in top and "<a " not in top


def test_分析の書きまちがいを知らせる():
    bad = {"sides": ["ユキメノコ", "無いカード"]}
    _, pick, weeks, league = study_of(
        versus=bad, works={"what": "つよさ"}, strong=[{"title": "", "cards": ["まちがい"], "hp": [{"card": "これも"}]}]
    )
    decks = {d.code: d for f in weeks for d in f.week.decks}
    art = report.Pictures.load(list(decks.values()), league.decklists, CARDS)
    here = {d.code: d for d in weeks[-1].week.decks}
    found = "\n".join(study.problems("2026-12-14", {"picks": [pick, {"code": "無い"}]}, here, decks, art))
    for word in ("無いカード", "つよさ", "まちがい", "これも", "この週に無いデッキコード 無い"):
        assert word in found
    good = {"code": pick["code"], "strong": [{"cards": ["ユキメノコ"]}]}
    assert study.problems("2026-12-14", {"picks": [good]}, here, decks, art) == []


def test_人が書かない週は初めての組み合わせを出す():
    league = season()
    league.add("2026-12-19", "ドラパルトex", {**PLAIN, "危ない廃墟": 0, "ユキメノコ": 4}, 1, "店")
    text = words(make(league)[0]["report.html"])
    assert "初めて入賞した組み合わせ" in text and "ユキメノコ ×4" in text
    assert "ドラパルトexが 今週も1位。" in text


def test_カード名の空白は消さない():
    names = ["オーガポン いどのめんex", "ユキメノコ"]
    assert report.wording("オーガポン いどのめんexと ユキメノコ。", names) == "オーガポン いどのめんexとユキメノコ。"
    assert report.wording(None, names) == ""


def test_文字はそのままHTMLにしない():
    note = {**NOTE, "expect": "new", "claim": "<script>alert(1)</script>"}
    good, _ = scout.read_note(
        note, week="2026-12-14", by="muse", cards=["クラッシュハンマー"], decks=["ドラパルトex"], today=TODAY
    )
    reading = {"headline": "<b>ドラパルトex</b>の週"}
    html = make(season(), notes=[good], readings={"2026-12-14": reading})[0]["report.html"]
    assert "<script>alert" not in html and "&lt;script&gt;" in html
    assert "<b>ドラパルトex" not in html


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
    _, weeks = make(season())
    assert scout.check(note, weeks[-1].week).verdict == "まだ"


def with_newcomer(day, event="city", rank=1):
    """ユキメノコを入れたドラパルトexが、その日に1件だけ入賞したシーズン。"""
    league = season()
    code = league.add(day, "ドラパルトex", {**PLAIN, "ユキメノコ": 1}, rank, "店", event=event)
    return code, league


@pytest.mark.parametrize(
    "day, event, verdict, label, state",
    [
        ("2026-12-19", "city", "合っている", "この環境で1件が入賞", "12/19 東京 優勝"),
        ("2026-09-27", "city", "合っている", "前の環境で1件が入賞していた", "9/27 東京 優勝"),
        ("2026-10-18", "gym", "まだ", "ジムバトルで1件が優勝", "10/18 ジムバトル優勝"),
    ],
)
def test_新しい工夫は前の環境とジムバトルまで調べる(day, event, verdict, label, state):
    note, _ = read(card="ユキメノコ", expect="new")
    code, league = with_newcomer(day, event)
    pages, weeks = make(league, notes=[note])
    found = scout.check(note, weeks[-1].week)
    assert found.verdict == verdict and label in found.label
    assert [d.code for d in found.found] == [code]
    text = words(pages["report.html"])
    assert "よそで話題の組み合わせ" in text and state in text
    assert 'href="https://example.com/a"' in pages["report.html"]


def test_だれも入賞していない工夫はそう書く():
    note, _ = read(card="ユキメノコ", expect="new")
    pages, weeks = make(season(), notes=[note])
    found = scout.check(note, weeks[-1].week)
    assert found.label == "今シーズンまだ1件も入賞していない" and found.found == []
    assert "入賞はまだ" in words(pages["report.html"])


def test_週報に出す話は新しい工夫だけ():
    """増えた・減ったの話と、このサイト自身を出典にした話は、AI向けの資料にだけ載せる。"""
    up, _ = read()
    own, _ = read(card="ユキメノコ", expect="new", source={**NOTE["source"], "url": facts.SITE_URL + "x.html"})
    pages, _ = make(season(), notes=[up, own])
    assert "よそで話題" not in words(pages["report.html"])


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
    _, weeks = make(season(now=(36, 40), before=(4, 40)))
    assert scout.follow(notes[0], weeks[-1].week).verdict == "合っている"
    assert "（12/7の週の話）" in paper(weeks, notes=notes)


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
    _, weeks = make(season(now=(36, 40), before=(4, 40)))
    text = paper(weeks, problems=["x.yaml: 直す"])
    assert "勝率は出せない" in text
    assert "| ドラパルトex |" in text and "(40/50)" in text
    assert "x.yaml: 直す" in text
    # 「ポケギア3.0」が1枚、のように数字がつながって読めなくならないように
    assert "ドラメシヤ×4" in text


def test_週報から外した細かい数字はAI向けの資料に残す():
    _, weeks = make(season(now=(36, 40), before=(4, 40)))
    assert weeks[-1].moves
    text = paper(weeks)
    assert re.search(r"基準に達したのは\d+件。何も変わっていなくても平均\d+\.\d件は出る", text)
    assert re.search(r"ドラパルトex / クラッシュハンマー.*: 4/40 → 36/40 増", text)
    assert "ハンマー型の週ごとの件数: 4 → 36" in text


def test_動いていない週に増えたとは書かない():
    _, weeks = make(season())
    assert weeks[-1].moves == []
    text = paper(weeks)
    assert "採用が動いたと言えるカードは無い" in text and "増えてきた" not in text


def test_Claudeのメモは週報に出さずAI向けの資料にだけ載せる():
    readings = {"2026-12-14": {"memo": ["来週は ここを見る。"]}}
    pages, weeks = make(season(), readings=readings)
    assert "来週" not in words(pages["report.html"])
    assert "- 来週はここを見る。" in paper(weeks, readings=readings)
