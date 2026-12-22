"""シティリーグの週報ページを作る。

    site/report.html              … 一番新しい、終わった週
    site/report-2026-12-07.html   … 週ごと (月曜日の日付)

## 書き方の決まり

前は数字を全部のせていた。表と注意書きが14画面ぶん続いて「激しく見にくい」と
言われたので、作り直した。細かい数字はAI向けの資料 (brief.py) に置き、ここには

- カードの絵、大きな数字ひとつ、短い一文だけを出す
- 表は使わない。検定や偶然の話も書かない
- 実物のデッキ (公式の画像) を見せる
- 開いたときに見えるのは、スマホで4画面ぶんくらいまで

絵と画像は公式サイトのものを、その場で読み込む。
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from html import escape as e
from pathlib import Path
from urllib.parse import quote

from src.pokeca import facts as facts_
from src.pokeca import meta, scout
from src.pokeca.facts import MIN_WEEK, SITE_URL, Facts, day, deck_url, span, won
from src.pokeca.meta import UNKNOWN, Deck, Week
from src.pokeca.site import ASK_URL, CARD_IMAGE_BASE, CARD_IMAGE_PREFIX, tidy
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
# 絵
# ------------------------------------------------------------------


@dataclass
class Pictures:
    """カード名とデッキ名から、公式のカード画像を引く。"""

    of_card: dict[str, str] = field(default_factory=dict)
    of_deck: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, decks: list[Deck], decklists: dict[str, dict], cards: dict[str, dict]) -> Pictures:
        """同じ名前のカードが何種類もあるときは、一番使われている絵にする。"""
        used: Counter[str] = Counter()
        for deck in decklists.values():
            for card_id, count in deck["cards"]:
                used[str(card_id)] += count
        best: dict[str, tuple[int, str]] = {}
        info: dict[str, dict] = {}
        for card_id, card in cards.items():
            name, image = card.get("name") or "", card.get("image") or ""
            if not name or not image.startswith(CARD_IMAGE_PREFIX):
                continue
            if name not in best or used[card_id] > best[name][0]:
                best[name] = (used[card_id], image[len(CARD_IMAGE_PREFIX):])
                info[name] = card
        of_card = {name: CARD_IMAGE_BASE + quote(path) for name, (_, path) in best.items()}

        groups: dict[str, list[Deck]] = defaultdict(list)
        for d in decks:
            groups[d.family].append(d)
        faces = meta.main_pokemon(groups, info)
        of_deck = {
            family: of_card[names[0]] for family, names in faces.items() if names and names[0] in of_card
        }
        return cls(of_card, of_deck)

    def art(self, url: str) -> str:
        """カードの絵のところだけを切り抜く。読めなければ、色だけが残る。"""
        inner = (
            f'<img src="{e(url)}" alt="" loading="lazy" decoding="async" onerror="this.remove()">'
            if url else ""
        )
        return f'<span class="art">{inner}</span>'

    def deck_art(self, family: str) -> str:
        return self.art(self.of_deck.get(family, ""))

    def whole(self, name: str, count: int) -> str:
        """カード1枚をまるごと。下に名前と枚数。"""
        url = self.of_card.get(name)
        image = (
            f'<img src="{e(url)}" alt="" loading="lazy" decoding="async" onerror="this.remove()">'
            if url else ""
        )
        return f"<li>{image}<span>{e(name)}</span><b>×{count}</b></li>"


def wording(value, names) -> str:
    """人が書いた文を整える。

    YAML の折り返しで入った空白を取ると、「オーガポン いどのめんex」のような
    名前の空白まで消えるので、カード名だけ元に戻す。
    """
    text = tidy(str(value or ""))
    for name in names:
        if " " in name:
            text = text.replace(name.replace(" ", ""), name)
    return text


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


def picks(f: Facts, reading: dict, art: Pictures) -> str:
    """注目デッキ。人が選んだものがあればそれを、無ければ初めての組み合わせを出す。"""
    found: list[tuple[Deck, str, list[tuple[str, int]]]] = []
    fresh = {n.deck.code: n.cards for n in f.novelties}
    here = {d.code: d for d in f.week.decks}
    for p in reading.get("picks") or []:
        deck = here.get(str(p.get("code") or "")) if isinstance(p, dict) else None
        if deck:
            found.append((deck, wording(p.get("text"), art.of_card), fresh.get(deck.code, [])))
    title = "今週の注目デッキ"
    if not found:
        title = "初めて入賞した組み合わせ"
        ranked = sorted(f.novelties, key=lambda n: (n.deck.rank, -n.score))
        found = [(n.deck, "", n.cards) for n in ranked]
    if not found:
        return ""
    out = [f"<h2>{title}</h2>"]
    for deck, text, cards in found[:PICKS]:
        rank = '<span class="badge r1">優勝</span>' if deck.rank == 1 else '<span class="badge r2">準優勝</span>'
        where = " ".join(x for x in (day(deck.date), deck.prefecture) if x)
        news = "".join(art.whole(name, n) for name, n in cards[:4])
        out.append(
            f'<article>{rank}<span class="when">{e(where)}</span><h3>{e(deck.family)}</h3>'
            + (f"<p>{e(text)}</p>" if text else "")
            + (f'<p class="label">このデッキで初めて入賞したカード</p><ul class="fresh">{news}</ul>' if news else "")
            + f"{shot(deck)}</article>"
        )
    return "".join(out)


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
    *, notes: list[scout.Note], reading: dict,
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
            picks(f, reading, art),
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
    pages = {}
    for f in facts:
        html = render(
            f, weeks, latest, art, notes=notes or [], reading=(readings or {}).get(f.week.start) or {}
        )
        pages[f"report-{f.week.start}.html"] = html
        if f.week.start == latest:
            pages["report.html"] = html
    return pages
