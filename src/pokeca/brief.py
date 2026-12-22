"""AIに読ませる資料を作る。

    site/ai/latest.md … 一番新しい、終わった週までの環境の数字

相談室の「相談文」に入りきらないものを、1つのURLで読めるようにする。
Claude が読みどころを書くときも、muse が次に何を探すかを決めるときも、
まずこれを読む。数字は週報とまったく同じ計算結果 (report.Facts) から取る。
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from src.pokeca import meta, report, scout
from src.pokeca.report import SITE_NOTE, Facts, day, percent, place
from src.pokeca.site import SECTION_ORDER

# 採用枚数を出すデッキの、この環境での最低件数。
# 少ないデッキの「みんな入れている」は、同じ人の写しかもしれない
MIN_DECKS = 8
TOP = 12


def _plain(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html).replace("&amp;", "&").replace("&#x27;", "'")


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


def build(
    facts: list[Facts], cards: dict[str, dict], *,
    updated: str, notes: list[scout.Note], problems: list[str],
) -> str:
    done = next((f for f in reversed(facts) if f.finished), facts[-1])
    week = done.week
    env = week.environment
    decks = [*week.before, *week.decks]
    sections = {c["name"]: c.get("section", "") for c in cards.values() if c.get("name")}
    rules = meta.load_types()

    out = [
        f"# シティリーグ週報 {report.span(week)}（AI向け）",
        "",
        f"データを集めた日時: {updated}",
        f"環境: {env.name if env else '—'}（{env.since if env else ''}から）。"
        f"この週の入賞 {len(week.decks)}件、環境の合計 {len(decks)}件。",
        "",
        "## 読むときの注意",
        "",
        *(f"- {line}" for line in SITE_NOTE),
        "",
        "## 今週の要点",
        "",
        *(f"- {_plain(p)}" for p in report.points(done)),
        "",
        "## 週ごとの入賞の割合",
        "",
    ]
    shown = [s for s in done.shares if s.family != meta.UNKNOWN][:TOP]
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

    out += ["", "## 同じデッキの中で採用が動いたカード", ""]
    out.append(
        f"基準に達したのは{len(done.moves)}件。何も変わっていなくても平均{done.moves_by_chance:.1f}件は出る。"
        + ("この週は動いたと言ってよい。" if done.moved else "この週は動いたとは言えない。")
    )
    for m in done.moves:
        also = f"（{'・'.join(m.also)}も一緒）" if m.also else ""
        out.append(f"- {m.family} / {report.card_level(m)}{also}: {_steps(m.history)} {'増' if m.up else '減'}")

    out += ["", "## 初めて入賞した工夫", "", "同じデッキの入賞リストに、今シーズン一度も無かったカード。1件だけの例。", ""]
    for n in done.novelties:
        names = "、".join(f"{c}×{k}" for c, k in n.cards)
        out.append(f"- {n.deck.family}: {names}。{place(n.deck)}。{report.deck_url(n.deck.code)}")

    if done.copied:
        out += ["", "## 1枚もちがわずに何度も入賞している60枚", ""]
        for c in done.copied[:6]:
            out.append(f"- {c.deck.family}: 入賞{c.total}回・優勝{c.wins}回（今週{c.now}回）。{report.deck_url(c.deck.code)}")
            out += deck_lines(c.deck.counts, sections)

    out += ["", "## 主なデッキの採用枚数（この環境の入賞デッキ）", ""]
    groups: dict[str, list[meta.Deck]] = defaultdict(list)
    for d in decks:
        groups[d.family].append(d)
    for family, mine in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if family == meta.UNKNOWN or len(mine) < MIN_DECKS:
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
        out += usage(mine, sections)
        out.append("")

    mine = [n for n in notes if n.week == week.start]
    later = [(n, c) for n in notes if (c := scout.follow(n, week)) is not None]
    if mine or later:
        out += ["## よそで見かけた話と、このサイトの数字", ""]
        for n in mine:
            c = scout.check(n, week)
            numbers = f" [{_steps(c.history)}]" if c.history else ""
            lists = "、".join(f"{report.won(d)} {d.code}" for d in c.found)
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
