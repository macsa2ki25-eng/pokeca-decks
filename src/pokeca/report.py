"""シティリーグの週報ページを作る。

    site/report.html              … 一番新しい、終わった週
    site/report-2026-12-07.html   … 週ごと (月曜日の日付)

## 書き方の決まり

前は数字を全部のせていた。表と注意書きが14画面ぶん続いて「激しく見にくい」と
言われたので、作り直した。細かい数字はAI向けの資料 (brief.py) に置き、ここには

- カードの絵、大きな数字ひとつ、短い一文だけを出す
- 表は使わない。検定や偶然の話も書かない
- 実物のデッキ (公式の画像) を見せる
- 順位と相性は、開いたときにスマホで4画面ぶんくらいまで
- 注目デッキだけは、読んで分かる分析を書く (study.py)。それでも絵と帯を先に出す

絵と画像は公式サイトのものを、その場で読み込む。
"""

from __future__ import annotations

import re
from html import escape as e
from pathlib import Path
from urllib.parse import quote

from src.pokeca import facts as facts_
from src.pokeca import meta, scout, study
from src.pokeca.facts import MIN_WEEK, SITE_URL, Facts, day, deck_url, span, won
from src.pokeca.meta import UNKNOWN, Deck, Week
from src.pokeca.pictures import Pictures, wording
from src.pokeca.site import ASK_URL
from src.pokeca.stats import percent

WEB_DIR = Path(__file__).resolve().parent / "web"

TOP = 10  # 順位に並べるデッキの数
PICKS = 3  # 注目デッキの数
RIVALS = 3  # 負け越している相手の数
# 先週からこれだけ割合が変わったら、矢印を付ける (2.5ポイント)
NOTABLE = 0.025
# 決勝の負けが勝ちよりこれだけ多い相手を出す。2勝3敗くらいでは何も言えない
BEHIND = 3


# ------------------------------------------------------------------
# 名前と、実物のデッキ
# ------------------------------------------------------------------


def unbroken(text: str, names: list[str]) -> str:
    """文の中のデッキ名を、途中で折り返さないようにする。"""
    out = e(text)
    for name in sorted({e(n) for n in names}, key=len, reverse=True):
        out = re.sub(rf"(?<!>){re.escape(name)}(?![^<]*</span>)", f'<span class="nb">{name}</span>', out)
    return out


def split_name(name: str) -> str:
    """「シロナのガブリアスex」は「シロナの」のあとで折り返す。"""
    return e(name).replace("の", "の<wbr>", 1) if len(name) > 8 else e(name)


def shot(deck: Deck) -> str:
    """実物の60枚。公式が作るデッキ画像と、レシピへのリンク。"""
    return (
        f'<img class="shot" loading="lazy" decoding="async" onerror="this.remove()"'
        f' alt="{e(deck.name or "デッキ")}の60枚"'
        f' src="https://www.pokemon-card.com/deck/deckView.php/deckID/{quote(deck.code)}.png">'
        f'<a class="go" href="{e(deck_url(deck.code))}" target="_blank" rel="noopener">'
        "レシピ（60枚）を見る →</a>"
    )


# ------------------------------------------------------------------
# ページの枠
# ------------------------------------------------------------------


def nav(current: str) -> str:
    items = [
        ("index", "index.html", "きょうのポケカ"),
        ("report", "report.html", "週報"),
        ("consult", ASK_URL, "Claudeに相談"),
    ]
    links = "".join(
        f'<a href="{url}"{" aria-current=page" if key == current else ""}>{label}</a>'
        for key, url, label in items
    )
    return f'<nav class="top" aria-label="ページ">{links}</nav>'


def page(title: str, current: str, body: str, *, head: str = "", script: str = "") -> str:
    css = (WEB_DIR / "report.css").read_text(encoding="utf-8")
    return (
        '<!doctype html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n'
        f"<title>{e(title)}</title>\n<style>\n{css}</style>\n{head}</head>\n<body>\n"
        f"{nav(current)}\n<main>\n{body}\n</main>\n"
        + (f"<script>{script}</script>\n" if script else "")
        + "</body>\n</html>\n"
    )


def week_switch(weeks: list[Week], current: str, latest: str) -> str:
    """「‹ 12/14〜12/20 ›」。前後の週へ動く。"""
    starts = [w.start for w in weeks]
    i = starts.index(current)

    def to(j: int, mark: str, label: str) -> str:
        if not 0 <= j < len(starts):
            return "<span></span>"
        href = "report.html" if starts[j] == latest else f"report-{starts[j]}.html"
        return f'<a href="{href}" aria-label="{label}">{mark}</a>'

    return (
        f'<div class="switch">{to(i - 1, "‹", "前の週")}'
        f"<b>{span(weeks[i])}</b>{to(i + 1, '›', '次の週')}</div>"
    )


# ------------------------------------------------------------------
# 中身
# ------------------------------------------------------------------


def change(f: Facts, s: meta.Share) -> str:
    """先週とくらべてどうか。up / down / 空。"""
    if f.small or not s.last or s.last[1] < MIN_WEEK or abs(s.gap) < NOTABLE:
        return ""
    return "up" if s.gap > 0 else "down"


def lead(f: Facts) -> str:
    """その週を一言で。人が書いた一言が無い週に出す。"""
    rows = f.named
    if not rows:
        return ""
    top = rows[0]
    before = max((s.last[0] for s in f.shares if s.family != UNKNOWN and s.last), default=0)
    again = "今週も" if top.last and before and top.last[0] == before else ""
    text = f"{top.family}が{again}1位。" if f.finished else f"いまのところ{top.family}が1位。"
    if f.small:
        return text
    rising = [s for s in facts_.moved_shares(f) if s is not top and facts_.swing(s.history) > 0]
    if rising and len(f.week.weeks) >= 3:
        s = rising[0]
        return text + f"{s.family}は{facts_.arrow(s.history)}と増えています。"
    up = [s.family for s in rows[1:TOP] if change(f, s) == "up"][:2]
    if up:
        text += f"{'と'.join(up)}が先週より増えました。"
    return text


def sample(f: Facts, family: str) -> tuple[str, Deck] | None:
    """そのデッキの見本。一番くり返し入賞した60枚、無ければ一番新しい優勝。"""
    for c in f.copied:
        if c.deck.family == family:
            return f"同じ60枚で{c.total}回入賞（優勝{c.wins}回）", c.deck
    mine = [d for d in [*f.week.before, *f.week.decks] if d.family == family]
    winners = [d for d in mine if d.rank == 1] or mine
    return (won(winners[-1]), winners[-1]) if winners else None


def ranking(f: Facts, art: Pictures) -> str:
    """入賞が多い順。押すと、そのデッキの60枚が開く。"""
    rows = f.named[:TOP]
    if not rows:
        return ""
    out = []
    # 同じ「6%」なのに4位と7位に分かれると、おかしく見える。見える数字で順位を付ける
    shown = [s.now if f.small else s.percent for s in rows]
    for i, s in enumerate(rows):
        number = f"{s.now}<small>件</small>" if f.small else f"{s.percent}<small>%</small>"
        was = ""
        if not f.small and s.last and s.last[1] >= MIN_WEEK:
            tone = change(f, s)
            sign = {"up": "↑", "down": "↓"}.get(tone, "")
            was = f'<span class="was {tone}">先週{percent(*s.last)}%{sign}</span>'
        found = sample(f, s.family)
        inside = f"<p>{e(found[0])}</p>{shot(found[1])}" if found else ""
        out.append(
            f'<li{" class=first" if i == 0 else ""}><details><summary>{art.deck_art(s.family)}'
            f'<span class="no">{shown.index(shown[i]) + 1}</span>'
            f'<span class="name">{split_name(s.family)}{was}</span>'
            f'<span class="pct">{number}</span></summary>'
            f'<div class="inside">{inside}</div></details></li>'
        )
    return (
        "<h2>入賞が多かったデッキ</h2>"
        f'<p class="hint">優勝と準優勝の{len(f.week.decks)}件。押すとデッキが見られます。</p>'
        f'<ol class="rank">{"".join(out)}</ol>'
    )


def rivals(f: Facts, art: Pictures) -> str:
    """一番多いデッキが、決勝で負け越している相手。何を相手に練習するかを決めるため。"""
    if not f.named:
        return ""
    family = f.named[0].family
    duel = next((d for d in f.duels if d.family == family), None)
    lost = [
        (name, w, l) for name, (w, l) in (duel.against if duel else {}).items()
        if l - w >= BEHIND
    ]
    if not lost:
        return ""
    lost.sort(key=lambda r: (r[1] - r[2], r[0]))
    lines = "".join(
        f'<li>{art.deck_art(name)}<span class="name">{split_name(name)}</span>'
        f'<span class="score">{w}勝{l}敗</span></li>'
        for name, w, l in lost[:RIVALS]
    )
    since = max(
        min(d.date for d in [*f.week.before, *f.week.decks]),
        f.week.environment.since if f.week.environment else "",
    )
    return (
        f"<h2>{e(family)}が負け越している相手</h2>"
        f'<p class="hint">{day(since)}からの、決勝で当たったときの成績です。</p>'
        f'<ul class="versus">{lines}</ul>'
    )


def picks(f: Facts, reading: dict, art: Pictures, known: dict[str, Deck]) -> str:
    """注目デッキ。人が選んだものがあればその分析を、無ければ初めての組み合わせを出す。

    分析は1つでスマホ3画面ぶんある。結論と要点だけを先に見せ、押したら全部が開くようにする。
    """
    here = {d.code: d for d in f.week.decks}
    chosen = [
        (here[str(p["code"])], p) for p in reading.get("picks") or []
        if isinstance(p, dict) and str(p.get("code")) in here
    ]
    out = []
    if chosen:
        decks = [*f.week.before, *f.week.decks]
        for deck, p in chosen[:PICKS]:
            out.append(
                f"<article><details><summary>{heading(deck, p.get('kind'))}{study.gist(p, art)}"
                f'<span class="more">分析を読む</span></summary>'
                f"{study.render(p, deck, decks, known, art)}{shot(deck)}</details></article>"
            )
        return f'<h2>今週の注目デッキ</h2>{"".join(out)}'
    for n in sorted(f.novelties, key=lambda n: (n.deck.rank, -n.score))[:PICKS]:
        news = "".join(art.whole(name, count) for name, count in n.cards[:4])
        out.append(
            f"<article>{heading(n.deck)}"
            f'<p class="label">このデッキで初めて入賞したカード</p><ul class="fresh">{news}</ul>{shot(n.deck)}</article>'
        )
    return f'<h2>初めて入賞した組み合わせ</h2>{"".join(out)}' if out else ""


def heading(deck: Deck, kind: str | None = "") -> str:
    """「優勝 12/17 奈良」と、デッキの名前。"""
    rank = '<span class="badge r1">優勝</span>' if deck.rank == 1 else '<span class="badge r2">準優勝</span>'
    where = " ".join(x for x in (day(deck.date), deck.prefecture) if x)
    kind = f"<small>{e(str(kind))}</small>" if kind else ""
    return f'{rank}<span class="when">{e(where)}</span><h3>{e(deck.family)}{kind}</h3>'


def ideas(f: Facts, notes: list[scout.Note], art: Pictures) -> str:
    """muse が見つけた、まだ見ない組み合わせ。3つまで。"""
    mine = [
        n for n in notes
        if n.week == f.week.start and n.expect == "new" and not n.source_url.startswith(SITE_URL)
    ][:PICKS]
    if not mine:
        return ""
    out = []
    for n in mine:
        found = scout.check(n, f.week).found
        state = won(found[0]) if found else "入賞はまだ"
        url = art.of_card.get(n.card) or art.of_deck.get(n.deck, "")
        out.append(
            f'<li>{art.art(url)}<div><b>{e(scout.about(n))}</b><p>{e(n.claim)}</p>'
            f'<p class="hint">{e(state)}　<a href="{e(n.source_url)}" target="_blank" rel="noopener">'
            f"{e(n.source_title)}</a></p></div></li>"
        )
    return f'<h2>よそで話題の組み合わせ</h2><ul class="ideas">{"".join(out)}</ul>'


FOOTER = (
    '<footer>結果は<a href="https://pokecabook.com/" target="_blank" rel="noopener">ポケカブック</a>から集めています。'
    'カードとデッキの画像は<a href="https://www.pokemon-card.com/" target="_blank" rel="noopener">公式サイト</a>のものです。'
    "家族用の個人的なまとめで、公式とは関係ありません。</footer>"
)


def render(
    f: Facts, weeks: list[Week], latest: str, art: Pictures,
    *, notes: list[scout.Note], reading: dict, known: dict[str, Deck],
) -> str:
    state = "" if f.finished else " <small>集計中</small>"
    switch = week_switch(weeks, f.week.start, latest)
    headline = wording(reading.get("headline"), art.of_card) or lead(f)
    body = "\n".join(
        part
        for part in (
            f"<h1>シティリーグ週報{state}</h1>",
            switch,
            f'<p class="lead">{unbroken(headline, [s.family for s in f.named])}</p>' if headline else "",
            ranking(f, art),
            rivals(f, art),
            picks(f, reading, art, known),
            ideas(f, notes, art),
            switch,
            FOOTER,
        )
        if part
    )
    return page(f"シティリーグ週報 {span(f.week)}", "report", body)


def build(
    facts: list[Facts], art: Pictures,
    *, notes: list[scout.Note] | None = None, readings: dict[str, dict] | None = None,
) -> dict[str, str]:
    """全部の週のページを作る。{ファイル名: HTML}"""
    if not facts:
        return {}
    weeks = [f.week for f in facts]
    latest = facts_.newest_done(facts).week.start
    known = {d.code: d for w in weeks for d in w.decks}
    pages = {}
    for f in facts:
        html = render(
            f, weeks, latest, art,
            notes=notes or [], reading=(readings or {}).get(f.week.start) or {}, known=known,
        )
        pages[f"report-{f.week.start}.html"] = html
        if f.week.start == latest:
            pages["report.html"] = html
    return pages
