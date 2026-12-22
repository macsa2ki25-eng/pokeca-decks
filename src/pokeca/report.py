"""シティリーグの週報ページを作る。

    site/report.html              … 一番新しい、終わった週
    site/report-2026-12-07.html   … 週ごと (月曜日の日付)

数字はすべて meta.py が results.json から計算したもの。手で書いた数字は無い。
文章も、数字に当てはめて作っている。だから毎日作り直しても食いちがわない。

人 (Claude) が書いた「読みどころ」と、muse が見つけてきた「目撃情報」は、
別のファイルから読んで、数字とは分けて載せる。

## 書き方の決まり

- 割合には必ず「何件中の何件か」を付ける
- 「増えた」と書くのは、たまたまでは説明しにくいときだけ
- たまたまでも出てしまう件数を、必ず並べて書く
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from html import escape as e
from pathlib import Path
from urllib.parse import quote

from src.pokeca import meta, scout
from src.pokeca.meta import UNKNOWN, Deck, Move, Week
from src.pokeca.models import EVENT_GYM
from src.pokeca.stats import percent

WEB_DIR = Path(__file__).resolve().parent / "web"
WEEKDAYS = "月火水木金土日"

# 表に並べる週の数。スマホの幅で読める限界
MAX_COLUMNS = 6
# 分布の棒に名前を出すデッキの数
TOP_FAMILIES = 12


# ------------------------------------------------------------------
# 小さな部品
# ------------------------------------------------------------------


def css() -> str:
    return (WEB_DIR / "adult.css").read_text(encoding="utf-8")


def day(iso: str) -> str:
    """2026-12-19 → 12/19"""
    parsed = date.fromisoformat(iso)
    return f"{parsed.month}/{parsed.day}"


def day_long(iso: str) -> str:
    """2026-12-19 → 12/19（土）"""
    return f"{day(iso)}（{WEEKDAYS[date.fromisoformat(iso).weekday()]}）"


def span(week: Week) -> str:
    return f"{day(week.start)}〜{day(week.end)}"


def ratio(pair: tuple[int, int]) -> str:
    return f"{percent(*pair)}%（{pair[0]}/{pair[1]}）"


def nav(current: str) -> str:
    items = [
        ("index.html", "きょうのポケカ"),
        ("report.html", "週報"),
        ("consult.html", "デッキ相談室"),
    ]
    links = "".join(
        f'<a href="{href}"{" aria-current=page" if key == current else ""}>{label}</a>'
        for href, label in items
        for key in [href.split(".")[0]]
    )
    return f'<header class="top"><nav aria-label="ページ">{links}</nav></header>'


def page(title: str, current: str, body: str, *, head: str = "", script: str = "") -> str:
    return (
        '<!doctype html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n'
        f"<title>{e(title)}</title>\n<style>\n{css()}</style>\n{head}</head>\n<body>\n"
        f"{nav(current)}\n<main>\n{body}\n</main>\n"
        + (f"<script>{script}</script>\n" if script else "")
        + "</body>\n</html>\n"
    )


def weeks_table(
    rows: list[tuple[str, list[tuple[int, int]]]],
    weeks: list[str],
    *,
    head: str,
    scale: float = 1.0,
    label: str = "",
) -> str:
    """左に名前、右へ行くほど新しい週。割合を濃さで、件数を数字で示す表。

    Args:
        rows: (名前のHTML, 週ごとの (件数, 分母))
        scale: 一番濃くする割合。分布のように小さい割合ばかりの表で使う
    """
    shown = weeks[-MAX_COLUMNS:]
    heads = "".join(f"<th scope=col>{day(w)}〜</th>" for w in shown)
    body = []
    for name, history in rows:
        cells = []
        for hits, total in history[-MAX_COLUMNS:]:
            if not total:
                cells.append('<td class="none">–</td>')
                continue
            depth = min(1.0, hits / total / scale) * 0.42
            cells.append(
                f'<td style="--a:{depth:.2f}"><b>{percent(hits, total)}%</b>'
                f"<span>{hits}/{total}</span></td>"
            )
        body.append(f"<tr><th scope=row>{name}</th>{''.join(cells)}</tr>")
    caption = f' aria-label="{e(label)}"' if label else ""
    wide = "46%" if len(shown) <= 3 else "36%" if len(shown) <= 4 else "29%"
    return (
        f'<table class="weeks"{caption} style="--name:{wide}">'
        f'<thead><tr><th class="name" scope=col>{e(head)}</th>{heads}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table>"
    )


def depth_cell(pair: tuple[int, int]) -> str:
    """割合を濃さで示す1マス。"""
    if not pair[1]:
        return '<td class="none">–</td>'
    return (
        f'<td style="--a:{pair[0] / pair[1] * 0.42:.2f}"><b>{percent(*pair)}%</b>'
        f"<span>{pair[0]}/{pair[1]}</span></td>"
    )


def mark(up: bool, strong: bool = False) -> str:
    word = "増えた" if up else "減った"
    if strong:
        word = "はっきり" + word
    return f'<span class="mark" style="color:var(--{"up" if up else "down"})">{word}</span>'


def consult_url(code: str) -> str:
    return f"consult.html#code={quote(code)}"


def deck_url(code: str) -> str:
    return f"https://www.pokemon-card.com/deck/confirm.html/deckID/{quote(code)}/"


def deck_shot(deck: Deck, note: str = "") -> str:
    """実物の60枚。公式が作るデッキ画像をそのまま読み込む。"""
    code = quote(deck.code)
    return (
        f'<img class="shot" loading="lazy" decoding="async" onerror="this.remove()"'
        f' alt="{e(deck.name or "デッキ")}の60枚"'
        f' src="https://www.pokemon-card.com/deck/deckView.php/deckID/{code}.png">'
        f"{note}"
        f'<div class="actions"><a class="btn" href="{consult_url(deck.code)}">相談室で開く</a>'
        f'<a class="btn" href="{deck_url(deck.code)}" target="_blank" rel="noopener">公式で見る</a></div>'
    )


def place(deck: Deck) -> str:
    """いつ・どこで・何位か。"""
    rank = "優勝" if deck.rank == 1 else "準優勝"
    where = f"{deck.prefecture} {deck.store}".strip()
    return f"{day_long(deck.date)} {where} {rank}".replace("  ", " ")


def won(deck: Deck) -> str:
    """「9/27 熊本 優勝」「10/18 ジムバトル優勝」。文の中に置く短い形。"""
    if deck.event == EVENT_GYM:
        return f"{day(deck.date)} ジムバトル優勝"
    rank = "優勝" if deck.rank == 1 else "準優勝"
    return " ".join(x for x in (day(deck.date), deck.prefecture, rank) if x)


def won_link(deck: Deck) -> str:
    """その60枚を開くリンク。相談室に入っているのはシティリーグの分だけ。"""
    if deck.event == EVENT_GYM:
        return f'<a href="{e(deck_url(deck.code))}" target="_blank" rel="noopener">{e(won(deck))}</a>'
    return f'<a href="{e(consult_url(deck.code))}">{e(won(deck))}</a>'


def card_level(move: Move) -> str:
    """「スグリ」「エネルギーつけかえ（4枚）」。何枚以上を数えたか。"""
    if move.copies <= 1:
        return move.card
    return f"{move.card}（{move.copies}枚{'' if move.copies >= 4 else '以上'}）"


# ------------------------------------------------------------------
# 1週間ぶんの材料をまとめて計算する
# ------------------------------------------------------------------

# 分母がこれより小さい週の割合は、文の中では使わない。
# 12件しかない週は1件で8ポイント動くので、並べると大きく動いて見える
MIN_WEEK = 30


@dataclass
class Facts:
    """1つの週報に載せる計算結果。ページとAI向けの資料の両方で使う。"""

    week: Week
    previous: Week | None  # 同じ環境の先週
    shares: list[meta.Share]
    moves: list[Move]
    moves_by_chance: float
    tides: list[meta.Tide]
    tides_by_chance: float
    novelties: list[meta.Novelty]
    copied: list[meta.Copied]
    duels: list[meta.Duel]
    verdicts: list[meta.Verdict]
    tally: Counter = field(default_factory=Counter)
    finished: bool = True

    @property
    def moved(self) -> bool:
        """「中身が動いた週」と言ってよいか。

        たまたまで出る件数の2倍以上、しかも差が4件以上あるときだけ。
        """
        return (
            len(self.moves) >= self.moves_by_chance * 2
            and len(self.moves) - self.moves_by_chance >= 4
        )

    @property
    def maybe_moved(self) -> bool:
        """たまたまより多めには出ているが、言い切れるほどではない。"""
        return (
            not self.moved
            and len(self.moves) >= max(3, self.moves_by_chance * 1.5)
        )

    @property
    def small(self) -> bool:
        """入賞の件数が少なくて、割合を読むのに向かない週。"""
        return len(self.week.decks) < MIN_WEEK


def gather(weeks: list[Week], today: str) -> list[Facts]:
    out: list[Facts] = []
    tally: Counter = Counter()
    for i, week in enumerate(weeks):
        previous = weeks[i - 1] if i and weeks[i - 1].environment == week.environment else None
        verdicts = meta.check_moves(out[i - 1].moves, week.decks) if previous else []
        tally.update(v.result for v in verdicts)
        out.append(
            Facts(
                week=week,
                previous=previous,
                shares=meta.shares(week),
                moves=meta.all_moves(week),
                moves_by_chance=meta.chance_moves(week),
                tides=meta.tides(week),
                tides_by_chance=meta.chance_tides(week),
                novelties=meta.novelties(week),
                copied=meta.copied(week),
                duels=meta.duels([*week.before, *week.decks]),
                verdicts=verdicts,
                tally=Counter(tally),
                finished=week.end < today,
            )
        )
    return out


# ------------------------------------------------------------------
# 要点 (数字に当てはめて作る文)
# ------------------------------------------------------------------


def arrow(history: list[tuple[int, int]]) -> str:
    """「32% → 26% → 26%」。長いときは最初と最後だけを残す。"""
    steps = [f"{percent(*pair)}%" for pair in history if pair[1] >= MIN_WEEK]
    if len(steps) > 5:
        steps = [*steps[:2], "…", *steps[-2:]]
    return " → ".join(steps)


def swing(history: list[tuple[int, int]]) -> float:
    """最初の週と最後の週の、割合の差。"""
    steps = [k / n for k, n in history if n >= MIN_WEEK]
    return steps[-1] - steps[0] if len(steps) > 1 else 0.0


def moved_shares(f: Facts) -> list[meta.Share]:
    """入賞の割合が動いたと言えるデッキ。

    数件しか入賞していないデッキは、割合が動いても読み取れることが無いので外す。
    """
    return [
        s for s in f.shares
        if s.family != UNKNOWN
        and s.p < 0.05
        and sum(k for k, _ in s.history) >= 12
        and abs(swing(s.history)) >= 0.04
    ]


def points(f: Facts) -> list[str]:
    """数字から言えることだけを、短い文にする。"""
    out: list[str] = []
    week = f.week
    changed = moved_shares(f)

    top = f.shares[0]
    line = f"一番多かったのは<b>{e(top.family)}</b>で{top.now}件（{top.percent}%）。"
    if top in changed:
        line += f"この環境で {arrow(top.history)} と{'増えて' if swing(top.history) > 0 else '減って'}きた。"
    elif top.last and top.last[1] >= MIN_WEEK:
        line += f"先週は{percent(*top.last)}%。"
    out.append(line)

    others = [s for s in changed if s is not top]
    if others:
        parts = [f"<b>{e(s.family)}</b>（{arrow(s.history)}）" for s in others[:3]]
        sure = all(s.p < 0.01 for s in others[:3])
        out.append(
            "ほかに入賞の割合が動いたのは" + "、".join(parts) + "。"
            + ("" if sure else "まだ偶然でも起こりうる幅なので、来週も見る。")
        )
    elif f.previous and top not in changed:
        out.append("入賞の割合が、はっきり増えた・減ったと言えるデッキは無い。")

    if not week.before:
        out.append("新しい環境になって最初の週。採用の増減は、来週から比べられるようになる。")
    elif f.moved:
        lead = f.moves[0]
        same = [m for m in f.moves if m.family == lead.family][:3]
        cards = "、".join(f"{e(m.card)}{'↑' if m.up else '↓'}" for m in same)
        out.append(
            f"同じデッキの中で採用が動いた週。基準に達したのは{len(f.moves)}件で、"
            f"何も変わっていなければ平均{f.moves_by_chance:.1f}件しか出ない。"
            f"中心は<b>{e(lead.family)}</b>（{cards}）。"
        )
    elif f.maybe_moved:
        out.append(
            f"同じデッキの中の採用は、少し動いた気配がある。基準に達したのは{len(f.moves)}件で、"
            f"何も変わっていなくても平均{f.moves_by_chance:.1f}件は出る。どれが本物かは来週にならないと分からない。"
        )
    elif f.moves:
        out.append(
            f"同じデッキの中の採用は、動いたとは言えない。基準に達したものは{len(f.moves)}件あるが、"
            f"何も変わっていなくても平均{f.moves_by_chance:.1f}件は出る。"
        )
    else:
        out.append("同じデッキの中で、採用が動いたと言えるカードは無い。")

    if f.novelties:
        wins = sum(1 for n in f.novelties if n.deck.rank == 1)
        out.append(
            f"今までの入賞リストに無かったカードを入れたデッキが{len(f.novelties)}件入賞した"
            f"（うち優勝{wins}件）。"
        )
    if f.copied:
        c = f.copied[0]
        out.append(
            f"同じ60枚で一番多く入賞しているのは<b>{e(c.deck.family)}</b>のリスト。"
            f"この環境で{c.total}回、うち優勝{c.wins}回。"
        )
    judged = [d for d in f.duels if d.games >= 8]
    ahead = [d for d in judged if d.wins > d.losses]
    line = ""
    if ahead:
        best = max(ahead, key=lambda d: (d.wins / d.games, d.games))
        line = f"この環境の決勝で一番よく勝っているのは<b>{e(best.family)}</b>（{best.wins}勝{best.losses}敗）。"
    lead = next((d for d in judged if d.family == top.family), None)
    if lead and (not ahead or lead is not best):
        line += f"入賞が一番多い{e(lead.family)}は、決勝では{lead.wins}勝{lead.losses}敗。"
    if line:
        out.append(line)
    return out


# ------------------------------------------------------------------
# 節ごとのHTML
# ------------------------------------------------------------------


def section_shares(f: Facts) -> str:
    rows = [s for s in f.shares if s.now and s.family != UNKNOWN]
    top, rest = rows[:TOP_FAMILIES], rows[TOP_FAMILIES:]
    biggest = max((s.now for s in top), default=1)
    bars = "".join(
        f'<li><span class="n">{e(s.family)}</span>'
        f'<span class="track"><span class="fill" style="width:{s.now / biggest * 100:.1f}%"'
        f' title="優勝{s.wins}・準優勝{s.now - s.wins}"></span></span>'
        f'<span class="v"><b>{s.now}</b> {s.percent}%</span></li>'
        for s in top
    )
    html = [
        "<h2>入賞したデッキの分布</h2>",
        f'<p class="sub">優勝と準優勝、合わせて{len(f.week.decks)}件の内訳。'
        "使う人が多いデッキは入賞も増えるので、強さの順ではない。</p>",
        f'<ul class="bars">{bars}</ul>',
    ]
    if rest:
        unknown = next((s.now for s in f.shares if s.family == UNKNOWN), 0)
        words = "、".join(f"{e(s.family)} {s.now}" for s in rest)
        if unknown:
            words += f"、名前を決められなかったデッキ {unknown}"
        html.append(f'<p class="small">ほかに: {words}</p>')
    if len(f.week.weeks) > 1:
        table = [
            (e(s.family), s.history) for s in f.shares if s.family != UNKNOWN
        ][:TOP_FAMILIES]
        html.append("<h3>週ごとの割合</h3>")
        html.append(
            weeks_table(table, f.week.weeks, head="デッキ", scale=0.4, label="デッキごとの週別の割合")
        )
    return "\n".join(html)


def types_block(week: Week, family: str) -> str:
    rules = meta.load_types().get(family)
    if not rules:
        return ""
    history = meta.type_history(week, family, rules)
    if len(history) < 2:
        return ""
    names = [str(r["name"]) for r in rules]
    totals = [sum(col) for col in zip(*(counts for _, counts in history))]

    def color(name: str) -> str:
        return f"c{names.index(name) + 1}" if name in names[:4] else "c0"

    legend = "".join(f'<li><i class="{color(n)}"></i>{e(n)}</li>' for n, _ in history)
    bars = []
    shown = list(zip(week.weeks, range(len(week.weeks))))[-MAX_COLUMNS:]
    for start, i in shown:
        if not totals[i]:
            continue
        segs = []
        for name, counts in history:
            n = counts[i]
            if not n:
                continue
            # 数字が入りきらない細い区切りには書かない。値は下の表にある
            text = str(n) if n / totals[i] >= 0.1 else ""
            dark = " dark" if color(name) == "c4" else ""
            segs.append(
                f'<span class="seg {color(name)}{dark}" style="--n:{n}"'
                f' title="{e(name)} {n}/{totals[i]}">{text}</span>'
            )
        bars.append(f'<span class="w">{day(start)}〜</span><span class="bar">{"".join(segs)}</span>')
    table = weeks_table(
        [(e(n), list(zip(counts, totals))) for n, counts in history],
        week.weeks, head="型", scale=1.0, label=f"{family}の型の内訳",
    )
    rule = "、".join(
        f"{r['name']}＝{'・'.join(f'{c}{n}枚以上' if int(n) > 1 else c for c, n in r['cards'].items())}入り"
        for r in rules
    )
    return (
        f"<h4>型の内訳</h4><ul class=legend>{legend}</ul>"
        f'<div class="split" role="img" aria-label="{e(family)}の型の内訳。数字は下の表と同じ">{"".join(bars)}</div>'
        f'<details class="more"><summary>割合の表と、型の分け方</summary>{table}'
        f'<p class="small">上から順に当てはめている: {e(rule)}。どれにも合わなければ「そのほか」。</p></details>'
    )


def duel_line(duel: meta.Duel) -> str:
    """相手ごとの勝ち負け。3戦以上した相手だけ。"""
    rows = sorted(duel.against.items(), key=lambda kv: (-sum(kv[1]), kv[0]))
    shown = [(name, w, l) for name, (w, l) in rows if w + l >= 3]
    if not shown:
        return ""
    good = [f"{e(n)} {w}勝{l}敗" for n, w, l in shown if w > l]
    bad = [f"{e(n)} {w}勝{l}敗" for n, w, l in shown if w < l]
    even = [f"{e(n)} {w}勝{l}敗" for n, w, l in shown if w == l]
    parts = []
    if good:
        parts.append(f"<li><b>勝ち越し</b>: {'、'.join(good)}</li>")
    if bad:
        parts.append(f"<li><b>負け越し</b>: {'、'.join(bad)}</li>")
    if even:
        parts.append(f"<li><b>五分</b>: {'、'.join(even)}</li>")
    return f'<ul class="points">{"".join(parts)}</ul>'


def together(cards: list[str]) -> str:
    """いつも一緒に入るカード。"""
    if not cards:
        return ""
    names = "・".join(e(c) for c in cards[:3]) + ("ほか" if len(cards) > 3 else "")
    return f"<br><small>{names}も一緒</small>"


def moves_table(moves: list[Move], weeks: list[str], *, with_family: bool) -> str:
    rows = []
    for m in moves:
        name = e(card_level(m)) + together(m.also)
        if with_family:
            name = f"{name}<br><small>{e(m.family)}</small>"
        rows.append((f"{name}{mark(m.up, m.strong)}", m.history))
    return weeks_table(rows, weeks, head="カード", label="採用の週ごとの変化")


def sample_deck(f: Facts, family: str) -> tuple[Deck, str] | None:
    """そのデッキの見本。この環境で一番くり返し入賞した60枚、無ければ直近の優勝。"""
    for c in f.copied:
        if c.deck.family == family:
            return c.deck, f"この環境で一番多く入賞している同じ60枚（{c.total}回、優勝{c.wins}回）"
    mine = [d for d in [*f.week.before, *f.week.decks] if d.family == family]
    winners = [d for d in mine if d.rank == 1] or mine
    if not winners:
        return None
    deck = winners[-1]
    return deck, f"一番新しい{'優勝' if deck.rank == 1 else '入賞'}デッキ（{e(place(deck))}）"


def section_decks(f: Facts) -> str:
    week = f.week
    picked = [s for s in f.shares if s.family != UNKNOWN and s.now >= 5][:10]
    if not picked:
        return ""
    duels = {d.family: d for d in f.duels}
    out = [
        "<h2>デッキごとに見る</h2>",
        '<p class="sub">今週5件以上入賞したデッキ。開くと、型の内訳と、'
        "入れるかどうかが分かれているカードが出る。</p>",
    ]
    for i, s in enumerate(picked):
        inside = [types_block(week, s.family)]
        mine = [m for m in f.moves if m.family == s.family]
        if mine:
            inside.append("<h4>採用が動いたカード</h4>")
            inside.append(moves_table(mine, week.weeks, with_family=False))
        keys = meta.key_cards(week, s.family)
        if keys:
            inside.append("<h4>入れるかどうかが分かれているカード</h4>")
            inside.append(
                weeks_table(
                    [(e(c) + together(also), h) for c, also, h in keys],
                    week.weeks, head="カード",
                )
            )
        duel = duels.get(s.family)
        if duel and duel.games:
            rules = meta.load_types().get(s.family)
            by_type = (
                meta.type_duels([*week.before, *week.decks], s.family, rules) if rules else []
            )
            inside.append(
                f"<h4>この環境の決勝: {duel.wins}勝{duel.losses}敗"
                + (f"（ほかに同じデッキどうしが{duel.mirrors}回）" if duel.mirrors else "")
                + "</h4>"
            )
            if len(by_type) > 1:
                words = "、".join(f"{e(n)} {w}勝{l}敗" for n, w, l in by_type)
                inside.append(f"<p>型ごとに見ると、{words}。</p>")
            inside.append(duel_line(duel))
        sample = sample_deck(f, s.family)
        if sample:
            deck, why = sample
            inside.append(f"<h4>見本</h4><p class=small>{why}</p>{deck_shot(deck)}")
        last = f"、先週{percent(*s.last)}%" if s.last else ""
        out.append(
            f"<details class=deck{' open' if i == 0 else ''}><summary><b>{e(s.family)}</b>"
            f"<small>{s.now}件・{s.percent}%{last}・うち優勝{s.wins}</small></summary>"
            f'<div class="inside">{"".join(inside)}</div></details>'
        )
    return "\n".join(out)


def section_novelties(f: Facts) -> str:
    out = ["<h2>初めて入賞した工夫</h2>"]
    if not f.novelties:
        out.append(
            "<p>今週は、同じデッキのこれまでの入賞リストに無かったカードを入れたものは無かった。</p>"
        )
        return "\n".join(out)
    out.append(
        '<p class="sub">今シーズン、同じデッキの入賞リストに一度も入っていなかったカードを'
        "入れて入賞したデッキ。まだ1件なので「強い」とは言えない。流行る前の工夫も、偶然勝っただけの工夫も混ざっている。</p>"
    )

    def one(n: meta.Novelty) -> str:
        d = n.deck
        cards = "".join(f"<li>{e(c)} ×{k}</li>" for c, k in n.cards)
        first = ' <span class="tag first">優勝</span>' if d.rank == 1 else ""
        near = (
            f"これまでで一番近い入賞リストとは{n.same}枚が同じ。" if n.nearest else ""
        )
        return (
            f'<div class="card"><h3 style="margin-top:0">{e(d.family)}{first}</h3>'
            f'<p class="small">{e(place(d))}</p><ul class="fresh">{cards}</ul>'
            f'<p class="small" style="margin-top:8px">これまでの{n.seen}件には入っていなかった。{near}</p>'
            f"{deck_shot(d)}</div>"
        )

    out.extend(one(n) for n in f.novelties[:5])
    rest = f.novelties[5:]
    if rest:
        out.append(
            f'<details class="more"><summary>残り{len(rest)}件を見る</summary>'
            + "".join(one(n) for n in rest[:15])
            + "</details>"
        )
    return "\n".join(out)


def section_copied(f: Facts) -> str:
    rows = f.copied[:5]
    if not rows:
        return ""
    out = [
        "<h2>みんなが使っている同じ60枚</h2>",
        '<p class="sub">1枚もちがわない60枚が、この環境で3回以上入賞しているもの。'
        "そのまま写して使う人が多い60枚なので、練習の相手に向いている。</p>",
    ]
    for i, c in enumerate(rows):
        now = f"今週も{c.now}回。" if c.now else "今週は無し。"
        inner = (
            f"<p class=small>初めて入賞したのは{day(c.first)}。{now}</p>{deck_shot(c.deck)}"
        )
        out.append(
            f"<details class=deck{' open' if i == 0 else ''}><summary><b>{e(c.deck.family)}</b>"
            f"<small>入賞{c.total}回・優勝{c.wins}回</small></summary>"
            f'<div class="inside">{inner}</div></details>'
        )
    return "\n".join(out)


def section_duels(f: Facts) -> str:
    rows = [d for d in f.duels if d.games >= 5]
    if not rows:
        return ""
    bars = "".join(
        f'<div class="duel"><span class="n">{e(d.family)}</span>'
        f'<span class="bar" aria-hidden="true"><i class="won" style="--n:{d.wins}"></i>'
        f'<i class="lost" style="--n:{d.losses}"></i></span>'
        f'<span class="v">{d.wins}勝{d.losses}敗</span></div>'
        for d in rows[:12]
    )
    pairs = len(meta.finals([*f.week.before, *f.week.decks]))
    return (
        "<h2>決勝の直接対決</h2>"
        f'<p class="sub">優勝と準優勝は決勝で当たっている。この環境の{pairs}試合を数えた。'
        "同じデッキどうしは除く。決勝まで残ったデッキだけの記録なので、普段の相性とは限らない。"
        "相手ごとの成績は、上の「デッキごとに見る」の中にある。</p>"
        f"{bars}"
    )


def section_changes(f: Facts) -> str:
    week = f.week
    if not week.before:
        return ""
    out = ["<h2>採用の動き</h2>"]
    n, c = len(f.moves), f.moves_by_chance
    out.append(
        f"<p>同じデッキの中で、今週と「この環境の先週まで」の採用を比べた。"
        f"基準に達したのは<b>{n}件</b>。週をでたらめに入れ替えても<b>平均{c:.1f}件</b>は出るので、"
        + (
            f"今週は本当に動いた週と言える。ただし、この中の{round(c)}件くらいは偶然と思って読む。</p>"
            if f.moved
            else "少し動いた気配はある。どれが本物かは、来週も続くかで見分ける。</p>"
            if f.maybe_moved
            else "この中から本物を選び出すことはできない。来週も続くかを見たいものとして置いておく。</p>"
            if n
            else "今週は何も動いていない。</p>"
        )
    )
    if f.moves:
        table = moves_table(f.moves[:14], week.weeks, with_family=True)
        out.append(
            table
            if f.moved
            else f'<details class="more"><summary>基準に達した{n}件を見る</summary>{table}</details>'
        )
    tides = f.tides
    if tides:
        real = len(tides) >= f.tides_by_chance * 2 and len(tides) - f.tides_by_chance >= 3
        out.append("<h3>デッキの種類をまたいだ動き</h3>")
        out.append(
            f"<p>どのデッキが増えたかの影響を差し引いて、それでも採用が動いたカードは{len(tides)}枚"
            f"（偶然でも平均{f.tides_by_chance:.1f}枚は出る）。</p>"
        )
        rows = []
        for t in tides[:10]:
            where = "、".join(
                f"{e(name)} {percent(*old)}→{percent(*now)}%" for name, now, old in t.where[:1]
            )
            rows.append((f"{e(t.card)}<br><small>{where}</small>{mark(t.gap > 0)}", t.history))
        table = weeks_table(rows, week.weeks, head="カード", label="環境全体の採用の変化")
        out.append(
            table
            if real
            else f'<details class="more"><summary>{len(tides)}枚を見る</summary>{table}</details>'
        )
    return "\n".join(out)


def section_verdicts(f: Facts) -> str:
    if not f.verdicts:
        return ""
    now = Counter(v.result for v in f.verdicts)
    judged = sum(n for k, n in now.items() if k != "件数不足")
    total = sum(n for k, n in f.tally.items() if k != "件数不足")
    rows = []
    for v in f.verdicts[:14]:
        m = v.move
        tone = {"続いた": "up", "戻った": "down"}.get(v.result, "")
        rows.append(
            f"<tr><th scope=row>{e(card_level(m))}{together(m.also)}<br><small>{e(m.family)}</small></th>"
            f"{depth_cell(m.before)}{depth_cell(m.now)}{depth_cell(v.now)}"
            f'<td class="none"><b class="{tone}">{v.result}</b></td></tr>'
        )
    return (
        "<h2>先週の動きは続いたか</h2>"
        f'<p class="sub">先週「採用が動いた」と出したものの答え合わせ。判定できた{judged}件のうち'
        f"続いたのは{now['続いた']}件。今シーズンの合計では{total}件中{f.tally['続いた']}件"
        f"（{percent(f.tally['続いた'], total)}%）。</p>"
        '<table class="weeks" style="--name:33%"><thead><tr><th class="name" scope=col>カード</th>'
        "<th scope=col>それまで</th><th scope=col>先週</th><th scope=col>今週</th><th scope=col>結果</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
        '<p class="small">先週動いた幅の半分以上が残っていれば「続いた」、それより小さければ「弱まった」。</p>'
    )


def scout_card(n: scout.Note, check: scout.Check, table: str) -> str:
    """1件の話と、数字での裏取り。"""
    tone = {"合っている": "up", "逆": "down"}.get(check.verdict, "")
    src = e(n.source_title or "出典")
    if n.source_url:
        src = f'<a href="{e(n.source_url)}" target="_blank" rel="noopener">{src}</a>'
    when = f"（{day(n.source_date)}）" if n.source_date else ""
    return (
        f'<div class="card"><p><b>{e(scout.about(n))}</b>'
        f' <span class="tag {tone}">{e(check.label)}</span></p>'
        f"<p>{e(n.claim)}{f' {e(n.why)}' if n.why else ''}</p>"
        + (f'<p>入賞した60枚: {"、".join(map(won_link, check.found))}</p>' if check.found else "")
        + f'<p class="small">出典: {src}{when}</p>{table}</div>'
    )


def section_scout(f: Facts, notes: list[scout.Note]) -> str:
    """muse が集めた話。今週の分と、前に集めた話のその後。"""
    week = f.week
    mine = [n for n in notes if n.week == week.start]
    later = [(n, c) for n in notes if (c := scout.follow(n, week)) is not None]
    if not mine and not later:
        return ""
    out = ["<h2>よそで見かけた話と、数字での裏取り</h2>"]
    if mine:
        out.append(
            '<p class="sub">noteや動画、海外のサイトで言われていることを muse が集め、'
            "このサイトの入賞データで確かめたもの。数字と合わない話も、消さずに載せている。</p>"
        )
        cards = []
        for n in mine:
            check = scout.check(n, week)
            table = (
                weeks_table([(e(check.what), check.history)], week.weeks, head="このサイトの数字")
                if check.history
                else ""
            )
            cards.append(scout_card(n, check, table))
        out.extend(cards[:3])
        if len(cards) > 3:
            out.append(
                f'<details class="more"><summary>残り{len(cards) - 3}件を見る</summary>'
                + "".join(cards[3:])
                + "</details>"
            )
    if later:
        good = sum(1 for _, c in later if c.verdict == "合っている")
        bad = sum(1 for _, c in later if c.verdict == "逆")
        out.append("<h3>前に集めた話の、その後</h3>")
        out.append(
            f"<p>この環境で前の週までに集めた{len(later)}件のうち、そのとおりになったのは{good}件"
            + (f"、逆になったのは{bad}件" if bad else "")
            + "。</p>"
        )
        rows = []
        for n, c in later:
            about = n.card or n.deck
            deck = f"<br><small>{e(n.deck)}</small>" if n.card and n.deck else ""
            tone = {"合っている": "up", "逆": "down"}.get(c.verdict, "")
            then, after = c.history or [(0, 0), (0, 0)]
            rows.append(
                f"<tr><th scope=row>{e(about)}{deck}</th>"
                f"{depth_cell(then)}{depth_cell(after)}"
                f'<td class="none"><b class="{tone}">{e(c.verdict)}</b></td></tr>'
            )
        out.append(
            '<table class="weeks" style="--name:40%"><thead><tr>'
            '<th class="name" scope=col>話に出たもの</th><th scope=col>そのとき</th>'
            "<th scope=col>そのあと</th><th scope=col>結果</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>"
        )
    return "\n".join(out)


NOTES = [
    ("集めているのは優勝と準優勝だけ。", "何人が使って何人が負けたかは分からないので、勝率は出せない。"),
    ("比べるのは同じ環境の中だけ。", "新しいセットが出た日で区切り、またいで「増えた」とは言わない。"),
    (
        "「動いた」の基準。",
        "採用率が20ポイント以上変わり、偶然では20回に1回も出ない差だったもの。"
        "それでも数百枚を一度に調べているので、偶然で基準に達するものが必ず混ざる。その平均件数を必ず書いている。",
    ),
    (
        "デッキ名は中身から決めている。",
        "シティリーグの結果には名前が付いていないため、同じシーズンのジムバトルのデッキと比べて名前を付けている。",
    ),
]
# AI向けの資料 (brief.py) にも同じ注意を載せる
SITE_NOTE = [a + b for a, b in NOTES]
READING = (
    '<h2>この週報の読み方</h2><div class="card"><ul class="points">'
    + "".join(f"<li><b>{a}</b>{b}</li>" for a, b in NOTES)
    + "</ul></div>"
)


# YAMLの折り返しで、文のあいだに入る空白
FOLD = re.compile(r"(?<=[。、）])\s+")


def section_reading(reading: dict | None) -> str:
    """人が書いた「読みどころ」。数字とは分けて、だれが書いたかを出す。"""
    if not reading:
        return ""
    paragraphs = "".join(
        f"<p>{e(FOLD.sub('', str(p).strip()))}</p>" for p in reading.get("text") or []
    )
    if not paragraphs:
        return ""
    by = e(str(reading.get("by") or ""))
    written = reading.get("date")
    credit = f'<p class="small">書いたのは{by}{f"（{day(str(written))}）" if written else ""}。数字は書いた日のもの。</p>'
    return f'<h2>読みどころ</h2><div class="card">{paragraphs}{credit if by else ""}</div>'


def week_links(all_weeks: list[Week], current: str, latest: str) -> str:
    """ほかの週へのリンク。環境ごとに分けて並べる。"""
    groups: list[tuple[str, list[str]]] = []
    for w in reversed(all_weeks):
        label = w.environment.label if w.environment else ""
        text = f"{day(w.start)}〜"
        href = "report.html" if w.start == latest else f"report-{w.start}.html"
        item = f"<li><b>{text}</b></li>" if w.start == current else f'<li><a href="{href}">{text}</a></li>'
        if not groups or groups[-1][0] != label:
            groups.append((label, []))
        groups[-1][1].append(item)
    return "".join(
        f'<p class="small" style="margin:10px 0 4px">{e(label)}</p><ul class="weeklist">{"".join(items)}</ul>'
        for label, items in groups
    )


def render(
    f: Facts,
    all_weeks: list[Week],
    latest: str,
    *,
    updated: str,
    notes: list[scout.Note],
    reading: dict | None,
) -> str:
    week = f.week
    wins = sum(1 for d in week.decks if d.rank == 1)
    env = (
        f"{e(week.environment.name)}環境で{week.number}週目のシティリーグ"
        if week.environment
        else "シティリーグ"
    )
    status = ""
    if not f.finished:
        status = (
            '<p class="notice">まだ途中の週。日曜の結果が入るのは、早くて月曜の朝。</p>'
        )
    elif week.start == latest and all_weeks[-1].start > latest:
        running = all_weeks[-1]
        status = (
            f'<p class="notice">今週（{span(running)}）はまだ途中。'
            f'<a href="report-{running.start}.html">ここまでの{len(running.decks)}件を見る</a></p>'
        )
    if f.small:
        status += (
            f'<p class="notice">この週に集まったのは{len(week.decks)}件だけ。'
            "1件で割合が大きく変わるので、割合は参考程度に。</p>"
        )
    if week.left_out:
        status += (
            f'<p class="notice">この週の途中で{e(week.environment.name)}が発売された。'
            f"発売前の{week.left_out}件は数に入れていない。</p>"
        )
    body = "\n".join(
        part
        for part in (
            f"<h1>シティリーグ週報<br>{span(week)}</h1>",
            f'<p class="sub">{env}。優勝{wins}件と準優勝{len(week.decks) - wins}件。'
            f"データは{e(updated)}に集めたもの。</p>",
            status,
            f'<div class="card"><ul class="points">{"".join(f"<li>{p}</li>" for p in points(f))}</ul></div>',
            section_reading(reading),
            section_shares(f),
            section_decks(f),
            section_novelties(f),
            section_copied(f),
            section_duels(f),
            section_changes(f),
            section_verdicts(f),
            section_scout(f, notes),
            READING,
            "<h2>ほかの週</h2>",
            week_links(all_weeks, week.start, latest),
            '<footer>データの元は<a href="https://pokecabook.com/" target="_blank" rel="noopener">ポケカブック</a>と'
            '<a href="https://www.pokemon-card.com/" target="_blank" rel="noopener">ポケモンカードゲーム公式サイト</a>。'
            "デッキの画像は公式サイトのものをその場で読み込んでいる。家族用の個人的なまとめで、公式とは関係ない。</footer>",
        )
        if part
    )
    return page(f"シティリーグ週報 {span(week)}", "report", body)


def build(
    results, decklists, cards, *, today: str, updated: str,
    notes: list[scout.Note] | None = None, readings: dict[str, dict] | None = None,
) -> tuple[dict[str, str], list[Facts]]:
    """全部の週のページを作る。

    Returns:
        ({ファイル名: HTML}, 週ごとの計算結果 (古い順))
    """
    decks = meta.city_decks(results, decklists, cards)
    weeks = meta.split_weeks(
        decks, meta.environments(results, decklists, cards),
        meta.gym_decks(results, decklists, cards),
    )
    if not weeks:
        return {}, []
    facts = gather(weeks, today)
    done = [f for f in facts if f.finished] or facts
    latest = done[-1].week.start
    pages = {}
    for f in facts:
        html = render(
            f, weeks, latest, updated=updated, notes=notes or [],
            reading=(readings or {}).get(f.week.start),
        )
        pages[f"report-{f.week.start}.html"] = html
        if f.week.start == latest:
            pages["report.html"] = html
    return pages, facts
