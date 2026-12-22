"""注目デッキの分析。

人が書くのは文だけ (data/pokeca/readings/*.yaml)。入れかえた枚数、残りHP、割合は、
手で書くとまちがえるので、ここで計算して、カードの絵と一緒に並べる。

何を書けば分析になるかは docs/STRENGTH.md にまとめてある。

    code     この週に入賞したデッキのコード
    kind     型の名前
    point    何で勝つ形かを1文で
    strong   強いところ。[{title, text, cards: [名前], hp: [{card, when, by: [[何で, いくつ]]}]}]
             hp は「どれだけのっているか」の帯。最後に書いたものを目立たせる
    works    効く相手。{title, what: 特性 | HP120以下}
    versus   くらべる型。{code, name, text, sides: [こちらのカード, 向こうのカード], rows: [[こちら, 向こう]]}
             入れかえた枚数は自動で出る
    weak     弱いところ。文の並び
    use      使うなら
    face     当たったら
    note     何件の話か
"""

from __future__ import annotations

import re
from collections import Counter
from html import escape as e

from src.pokeca.meta import UNKNOWN, Deck
from src.pokeca.pictures import Pictures, wording
from src.pokeca.stats import percent

FACES = 3  # 1つの見出しに並べるカード
RIVALS = 8  # 効く相手に並べるデッキ


def swap(deck: Deck, other: Deck) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    """(入れたカード, 抜いたカード)。もとの60枚の並び順。"""
    into = [(name, n - other.counts.get(name, 0)) for name, n in deck.counts.items()]
    out = [(name, n - deck.counts.get(name, 0)) for name, n in other.counts.items()]
    return [x for x in into if x[1] > 0], [x for x in out if x[1] > 0]


def bar(row: dict, art: Pictures) -> str:
    """HPのうち、どれだけダメージがのるか。倒れるか、あといくつ残るか。"""
    card = str(row.get("card") or "")
    hp = int(row.get("hp") or art.hp.get(card) or 0)
    parts = [(str(label), int(n)) for label, n in row.get("by") or []]
    if not hp or not parts:
        return ""
    total = sum(n for _, n in parts)
    full = max(hp, total)
    pieces = "".join(
        f'<i{" class=key" if i == len(parts) - 1 else ""} style="width:{100 * n / full:.1f}%">{n}</i>'
        for i, (_, n) in enumerate(parts)
    )
    words = " ＋ ".join(
        f"<b>{e(label)}</b>" if i == len(parts) - 1 else e(label) for i, (label, _) in enumerate(parts)
    )
    when = f" <small>{e(str(row['when']))}</small>" if row.get("when") else ""
    end = "<strong>倒れる</strong>" if total >= hp else f"<span>あと{hp - total}</span>"
    return (
        f'<div class="hp"><p><span>{e(card)}（HP{hp}）{when}</span>{end}</p>'
        f'<div class="track">{pieces}</div><p class="sum">{words}</p></div>'
    )


def target(what: str):
    """「特性」「HP120以下」を、ポケモン1匹に当てはまるかどうかの式にする。"""
    if what == "特性":
        return lambda hp, ability: ability
    found = re.fullmatch(r"HP(\d+)以下", what)
    return (lambda hp, ability: 0 < hp <= int(found[1])) if found else None


def works(spec: dict, decks: list[Deck], art: Pictures) -> str:
    """どのデッキに効きやすいか。入賞したデッキの、ポケモンの枚数で数える。"""
    what = str(spec.get("what") or "")
    fits = target(what)
    if not fits:
        return ""
    many = [name for name, _ in Counter(d.family for d in decks if d.family != UNKNOWN).most_common(RIVALS)]
    rows = []
    for family in many:
        mons = [m for d in decks if d.family == family for m in art.mons.get(d.code, [])]
        total = sum(n for n, _, _ in mons)
        if total:
            rows.append((percent(sum(n for n, hp, ability in mons if fits(hp, ability)), total), family))
    lines = "".join(
        f'<li><span>{e(family)}</span><i><i style="width:{rate}%"></i></i><b>{rate}%</b></li>'
        for rate, family in sorted(rows, key=lambda r: -r[0])
    )
    label = "特性を持つカード" if what == "特性" else f"{what}のカード"
    return (
        f'<h4>{e(str(spec.get("title") or "効く相手"))}</h4>'
        f'<p class="hint">入賞したデッキのポケモンのうち、{e(label)}の割合。</p><ul class="works">{lines}</ul>'
        if lines else ""
    )


def side_by_side(sides: list, rows: list, art: Pictures, say) -> str:
    """2枚のカードを並べて、ちがいを1行ずつ見くらべる。"""
    if len(sides) != 2 or not rows:
        return ""
    top = "".join(f"<div>{art.small(str(name))}<b>{e(str(name))}</b></div>" for name in sides)
    lines = "".join(f"<p>{say(cell)}</p>" for row in rows for cell in row[:2])
    return f'<div class="sides">{top}{lines}</div>'


def cards(label: str, rows: list[tuple[str, int]], art: Pictures) -> str:
    if not rows:
        return ""
    return (
        f'<p class="label">{label} {sum(n for _, n in rows)}枚</p>'
        f'<div class="swap">{"".join(art.small(name, n) for name, n in rows)}</div>'
    )


def gist(pick: dict, art: Pictures) -> str:
    """たたんであるときに見えるところ。結論と、強いところの見出しだけ。"""
    strong = pick.get("strong") or []
    names = [str(name) for s in strong for name in s.get("cards") or []]
    lines = "".join(f"<span>{e(wording(s.get('title'), art.of_card))}</span>" for s in strong)
    # summary の中にリンクを置くと、開くつもりで押したときに公式サイトへ飛んでしまう
    face = f'<span class="small">{art.image(names[0])}</span>' if names else ""
    return (
        f'<span class="point">{e(wording(pick.get("point"), art.of_card))}</span>'
        + (f'<span class="gist">{face}<span>{lines}</span></span>' if lines else "")
    )


def render(pick: dict, deck: Deck, decks: list[Deck], known: dict[str, Deck], art: Pictures) -> str:
    """1つのデッキの分析。decks はこの環境で入賞したデッキ、known はコードから引く表。"""

    def say(value) -> str:
        return e(wording(value, art.of_card))

    out = []
    items = []
    for s in pick.get("strong") or []:
        faces = "".join(art.small(str(name)) for name in (s.get("cards") or [])[:FACES])
        bars = "".join(bar(row, art) for row in s.get("hp") or [])
        items.append(
            f'<li><div class="head"><span class="faces">{faces}</span><b>{say(s.get("title"))}</b></div>'
            f'<p>{say(s.get("text"))}</p>{bars}</li>'
        )
    if items:
        out.append(f'<h4>何が強いか</h4><ul class="strong">{"".join(items)}</ul>')

    if isinstance(pick.get("works"), dict):
        out.append(works(pick["works"], decks, art))

    versus = pick.get("versus")
    if isinstance(versus, dict):
        other = known.get(str(versus.get("code") or ""))
        into, away = swap(deck, other) if other else ([], [])
        out.append(
            f'<h4>{say(versus.get("name") or "いつもの型")}との違い</h4>'
            + side_by_side(versus.get("sides") or [], versus.get("rows") or [], art, say)
            + (f'<p>{say(versus["text"])}</p>' if versus.get("text") else "")
            + cards("入れた", into, art) + cards("抜いた", away, art)
        )

    if pick.get("weak"):
        out.append(f'<h4>弱いところ</h4><ul class="weak">{"".join(f"<li>{say(w)}</li>" for w in pick["weak"])}</ul>')
    for key, title in (("use", "使うなら"), ("face", "当たったら")):
        if pick.get(key):
            out.append(f"<h4>{title}</h4><p>{say(pick[key])}</p>")
    if pick.get("note"):
        out.append(f'<p class="hint">{say(pick["note"])}</p>')
    return "".join(out)


def problems(week: str, reading: dict, here: dict[str, Deck], known: dict[str, Deck], art: Pictures) -> list[str]:
    """書きまちがい。そのまま出すと、絵や帯だけが黙って消える。"""
    found = []
    for i, pick in enumerate(reading.get("picks") or [], 1):
        where = f"{week} の {i}つめ"
        if str(pick.get("code")) not in here:
            found.append(f"{where}: この週に無いデッキコード {pick.get('code')}")
        versus = pick.get("versus") or {}
        if versus and str(versus.get("code")) not in known:
            found.append(f"{where}: くらべるデッキが見つからない {versus.get('code')}")
        if pick.get("works") and not target(str(pick["works"].get("what") or "")):
            found.append(f"{where}: works の what が読めない {pick['works'].get('what')}")
        names = list(versus.get("sides") or [])
        for s in pick.get("strong") or []:
            names += [*(s.get("cards") or []), *(row.get("card") for row in s.get("hp") or [])]
        found += [f"{where}: 知らないカード {name}" for name in names if name not in art.of_card]
    return found
