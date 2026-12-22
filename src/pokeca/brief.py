"""AIに読ませる資料を作る。

    site/ai/latest.md … 一番新しい、終わった週までの環境の数字

人が見る週報 (report.py) からは、細かい数字と注意書きをすべて外してある。
外したものはここに置く。Claude が相談に答えるときも、週報の一言を書くときも、
muse が次に何を探すかを決めるときも、まずこれを読む。
数字は週報とまったく同じ計算結果 (facts.Facts) から取る。
"""

from __future__ import annotations

from collections import Counter, defaultdict

from src.pokeca import facts, meta, scout
from src.pokeca.facts import MIN_WEEK, Facts, arrow, card_level, day, deck_url, moved_shares, place, swing, won
from src.pokeca.meta import UNKNOWN
from src.pokeca.site import SECTION_ORDER, tidy
from src.pokeca.stats import percent

# 採用枚数を出すデッキの、この環境での最低件数。
# 少ないデッキの「みんな入れている」は、同じ人の写しかもしれない
MIN_DECKS = 8
TOP = 12


NOTES = [
    "集めているのは優勝と準優勝だけ。何人が使って何人が負けたかは分からないので、勝率は出せない。",
    "比べるのは同じ環境の中だけ。新しいセットが出た日で区切り、またいで「増えた」とは言わない。",
    "「動いた」の基準。採用率が20ポイント以上変わり、偶然では20回に1回も出ない差だったもの。"
    "それでも数百枚を一度に調べているので、偶然で基準に達するものが必ず混ざる。その平均件数を必ず書いている。",
    "デッキ名は中身から決めている。シティリーグの結果には名前が付いていないため、"
    "同じシーズンのジムバトルのデッキと比べて名前を付けている。",
]


def points(f: Facts) -> list[str]:
    """数字から言えることだけを、短い文にする。"""
    out: list[str] = []
    week = f.week
    changed = moved_shares(f)

    top = f.shares[0]
    line = f"一番多かったのは{top.family}で{top.now}件（{top.percent}%）。"
    if top in changed:
        line += f"この環境で {arrow(top.history)} と{'増えて' if swing(top.history) > 0 else '減って'}きた。"
    elif top.last and top.last[1] >= MIN_WEEK:
        line += f"先週は{percent(*top.last)}%。"
    out.append(line)

    others = [s for s in changed if s is not top]
    if others:
        parts = [f"{s.family}（{arrow(s.history)}）" for s in others[:3]]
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
        cards = "、".join(f"{m.card}{'↑' if m.up else '↓'}" for m in same)
        out.append(
            f"同じデッキの中で採用が動いた週。基準に達したのは{len(f.moves)}件で、"
            f"何も変わっていなければ平均{f.moves_by_chance:.1f}件しか出ない。"
            f"中心は{lead.family}（{cards}）。"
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
            f"同じ60枚で一番多く入賞しているのは{c.deck.family}のリスト。"
            f"この環境で{c.total}回、うち優勝{c.wins}回。"
        )
    judged = [d for d in f.duels if d.games >= 8]
    ahead = [d for d in judged if d.wins > d.losses]
    line = ""
    if ahead:
        best = max(ahead, key=lambda d: (d.wins / d.games, d.games))
        line = f"この環境の決勝で一番よく勝っているのは{best.family}（{best.wins}勝{best.losses}敗）。"
    lead = next((d for d in judged if d.family == top.family), None)
    if lead and (not ahead or lead is not best):
        line += f"入賞が一番多い{lead.family}は、決勝では{lead.wins}勝{lead.losses}敗。"
    if line:
        out.append(line)
    return out


def _steps(history: list[tuple[int, int]]) -> str:
    return " → ".join(f"{k}/{n}" for k, n in history)


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    return [
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
        *("| " + " | ".join(row) + " |" for row in rows),
    ]


def deck_lines(counts: dict[str, int], sections: dict[str, str]) -> list[str]:
    """60枚を、種類ごとに1行で。「ポケモン: ドラメシヤ×4、ドロンチ×4」"""
    groups: dict[str, list[str]] = defaultdict(list)
    for name, count in counts.items():
        groups[sections.get(name, "")].append(f"{name}×{count}")
    return [f"  - {s}: {'、'.join(groups[s])}" for s in SECTION_ORDER if groups.get(s)]


def usage(decks: list[meta.Deck], sections: dict[str, str]) -> list[str]:
    """みんなが入れているカードと、分かれているカード。"""
    total = len(decks)
    spread: dict[str, Counter[int]] = defaultdict(Counter)
    for d in decks:
        for name, count in d.counts.items():
            spread[name][count] += 1
    order = {s: i for i, s in enumerate(SECTION_ORDER)}
    fixed, split = [], []
    for name, sizes in spread.items():
        hits = sum(sizes.values())
        common = "・".join(
            f"{k}枚{percent(n, total)}%" for k, n in sizes.most_common(3) if n / total >= 0.05
        )
        row = (order.get(sections.get(name, ""), 9), -hits, name, f"{name}（{hits}/{total}。{common}）")
        if hits / total >= 0.8:
            fixed.append(row)
        elif hits / total >= 0.15:
            split.append(row)
    return [
        "- 8割以上が入れている: " + "、".join(r[3] for r in sorted(fixed)),
        "- 入れるかどうかが分かれている: "
        + ("、".join(r[3] for r in sorted(split, key=lambda r: (r[1], r[2]))) or "なし"),
    ]


def adoption(f: Facts) -> list[str]:
    """採用がどう動いたか。デッキの中・デッキをまたいだ動き・先週の動きのその後。"""
    out = ["", "## 同じデッキの中で採用が動いたカード", ""]
    out.append(
        f"基準に達したのは{len(f.moves)}件。何も変わっていなくても平均{f.moves_by_chance:.1f}件は出る。"
        + ("この週は動いたと言ってよい。" if f.moved else "この週は動いたとは言えない。")
    )
    for m in f.moves:
        also = f"（{'・'.join(m.also)}も一緒）" if m.also else ""
        out.append(f"- {m.family} / {card_level(m)}{also}: {_steps(m.history)} {'増' if m.up else '減'}")

    if f.tides:
        out += ["", "## デッキの種類をまたいで採用が動いたカード", ""]
        out.append(
            f"どのデッキが増えたかの影響を差し引いたもの。{len(f.tides)}枚あり、"
            f"何も変わっていなくても平均{f.tides_by_chance:.1f}枚は出る。"
        )
        for t in f.tides[:TOP]:
            where = "、".join(f"{name} {_steps([old, now])}" for name, now, old in t.where[:2])
            out.append(f"- {t.card}: {_steps(t.history)} {'増' if t.gap > 0 else '減'}（{where}）")

    judged = [v for v in f.verdicts if v.result != "件数不足"]
    if judged:
        out += ["", "## 先週「動いた」と出したものの、その後", ""]
        for v in judged:
            out.append(
                f"- {v.move.family} / {card_level(v.move)}: "
                f"{_steps([v.move.before, v.move.now, v.now])} {v.result}"
            )
    return out


def build(
    all_facts: list[Facts], cards: dict[str, dict], *,
    updated: str, notes: list[scout.Note], problems: list[str], readings: dict[str, dict] | None = None,
) -> str:
    done = facts.newest_done(all_facts)
    week = done.week
    env = week.environment
    decks = [*week.before, *week.decks]
    sections = {c["name"]: c.get("section", "") for c in cards.values() if c.get("name")}
    rules = meta.load_types()

    out = [
        f"# シティリーグ週報 {facts.span(week)}（AI向け）",
        "",
        f"データを集めた日時: {updated}",
        f"環境: {env.name if env else '—'}（{env.since if env else ''}から）。"
        f"この週の入賞 {len(week.decks)}件、環境の合計 {len(decks)}件。",
        "",
        "## 読むときの注意",
        "",
        *(f"- {line}" for line in NOTES),
        "",
        "## 今週の要点",
        "",
        *(f"- {p}" for p in points(done)),
        "",
        "## 週ごとの入賞の割合",
        "",
    ]
    shown = [s for s in done.shares if s.family != UNKNOWN][:TOP]
    out += _table(
        ["デッキ", *(f"{day(w)}〜" for w in week.weeks), "今週の優勝"],
        [
            [s.family, *(f"{percent(k, n)}% ({k}/{n})" for k, n in s.history), str(s.wins)]
            for s in shown
        ],
    )

    out += ["", "## 決勝の勝敗（この環境。同じデッキどうしは除く）", ""]
    for d in done.duels:
        against = "、".join(
            f"{name} {w}-{l}" for name, (w, l) in
            sorted(d.against.items(), key=lambda kv: (-sum(kv[1]), kv[0]))
        )
        if d.wins + d.losses >= 4:
            out.append(f"- {d.family}: {d.wins}勝{d.losses}敗。{against}")

    out += adoption(done)

    out += ["", "## 初めて入賞した工夫", "", "同じデッキの入賞リストに、今シーズン一度も無かったカード。1件だけの例。", ""]
    for n in done.novelties:
        names = "、".join(f"{c}×{k}" for c, k in n.cards)
        out.append(f"- {n.deck.family}: {names}。{place(n.deck)}。{deck_url(n.deck.code)}")

    if done.copied:
        out += ["", "## 1枚もちがわずに何度も入賞している60枚", ""]
        for c in done.copied[:6]:
            out.append(f"- {c.deck.family}: 入賞{c.total}回・優勝{c.wins}回（今週{c.now}回）。{deck_url(c.deck.code)}")
            out += deck_lines(c.deck.counts, sections)

    out += ["", "## 主なデッキの採用枚数（この環境の入賞デッキ）", ""]
    groups: dict[str, list[meta.Deck]] = defaultdict(list)
    for d in decks:
        groups[d.family].append(d)
    for family, mine in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if family == UNKNOWN or len(mine) < MIN_DECKS:
            continue
        out.append(f"### {family}（{len(mine)}件、優勝{sum(1 for d in mine if d.rank == 1)}件）")
        out.append("")
        if family in rules:
            types = Counter(meta.type_of(d.counts, rules[family]) for d in mine)
            fights = {name: (w, l) for name, w, l in meta.type_duels(decks, family, rules[family])}
            out.append(
                "- 型: " + "、".join(
                    f"{name} {k}件" + (f"（決勝{fights[name][0]}勝{fights[name][1]}敗）" if name in fights else "")
                    for name, k in types.most_common()
                )
            )
            for name, counts in meta.type_history(week, family, rules[family]):
                out.append(f"  - {name}の週ごとの件数: {' → '.join(map(str, counts))}")
        out += usage(mine, sections)
        out.append("")

    memo = ((readings or {}).get(week.start) or {}).get("memo") or []
    if memo:
        out += ["## Claudeのメモ（この週）", "", *(f"- {tidy(str(line))}" for line in memo), ""]

    mine = [n for n in notes if n.week == week.start]
    later = [(n, c) for n in notes if (c := scout.follow(n, week)) is not None]
    if mine or later:
        out += ["## よそで見かけた話と、このサイトの数字", ""]
        for n in mine:
            c = scout.check(n, week)
            numbers = f" [{_steps(c.history)}]" if c.history else ""
            lists = "、".join(f"{won(d)} {d.code}" for d in c.found)
            out.append(
                f"- {scout.about(n)}: {n.claim} → {c.label}{numbers}"
                + (f"（{lists}）" if lists else "")
                + f"。出典 {n.source_url}"
            )
        for n, c in later:
            numbers = f" [{_steps(c.history)}]" if c.history else ""
            out.append(
                f"- （{day(n.week)}の週の話）{scout.about(n)}: {n.claim} → {c.label}{numbers}"
            )
        out.append("")

    out += ["## museへの連絡", ""]
    out += [f"- {p}" for p in problems] or ["- 直してほしいところは無い。"]
    return "\n".join(out).rstrip() + "\n"
