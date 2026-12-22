"""1週間ぶんの計算結果をまとめる。

週報 (report.py) と AI向けの資料 (brief.py) が、同じ数字を使うための置き場所。
数え方そのものは meta.py にある。ここは順番に呼んで束ねるだけ。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import quote

from src.pokeca import meta
from src.pokeca.meta import UNKNOWN, Deck, Move, Week
from src.pokeca.models import EVENT_GYM
from src.pokeca.stats import percent

SITE_URL = "https://macsa2ki25-eng.github.io/pokeca-decks/"
WEEKDAYS = "月火水木金土日"

# 分母がこれより小さい週の割合は使わない。
# 12件しかない週は1件で8ポイント動くので、並べると大きく動いて見える
MIN_WEEK = 30


# ------------------------------------------------------------------
# 日付や大会の書き方
# ------------------------------------------------------------------


def day(iso: str) -> str:
    """2026-12-19 → 12/19"""
    parsed = date.fromisoformat(iso)
    return f"{parsed.month}/{parsed.day}"


def day_long(iso: str) -> str:
    """2026-12-19 → 12/19（土）"""
    return f"{day(iso)}（{WEEKDAYS[date.fromisoformat(iso).weekday()]}）"


def span(week: Week) -> str:
    return f"{day(week.start)}〜{day(week.end)}"


def deck_url(code: str) -> str:
    return f"https://www.pokemon-card.com/deck/confirm.html/deckID/{quote(code)}/"


def place(deck: Deck) -> str:
    """いつ・どこで・何位か。店の名前まで。"""
    rank = "優勝" if deck.rank == 1 else "準優勝"
    where = f"{deck.prefecture} {deck.store}".strip()
    return f"{day_long(deck.date)} {where} {rank}".replace("  ", " ")


def won(deck: Deck) -> str:
    """「9/27 熊本 優勝」「10/18 ジムバトル優勝」"""
    if deck.event == EVENT_GYM:
        return f"{day(deck.date)} ジムバトル優勝"
    rank = "優勝" if deck.rank == 1 else "準優勝"
    return " ".join(x for x in (day(deck.date), deck.prefecture, rank) if x)


def card_level(move: Move) -> str:
    """「スグリ」「エネルギーつけかえ（4枚）」。何枚以上を数えたか。"""
    if move.copies <= 1:
        return move.card
    return f"{move.card}（{move.copies}枚{'' if move.copies >= 4 else '以上'}）"


# ------------------------------------------------------------------
# 1週間ぶんの計算結果
# ------------------------------------------------------------------


@dataclass
class Facts:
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

    @property
    def named(self) -> list[meta.Share]:
        """名前の付いたデッキだけ。多い順。"""
        return [s for s in self.shares if s.family != UNKNOWN and s.now]


def gather(weeks: list[Week], today: str) -> list[Facts]:
    """週ごとの計算結果。古い順。"""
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


def load(
    results, decklists: dict[str, dict], cards: dict[str, dict], *, today: str
) -> list[Facts]:
    """結果と60枚の中身から、全部の週を計算する。"""
    decks = meta.city_decks(results, decklists, cards)
    weeks = meta.split_weeks(
        decks, meta.environments(results, decklists, cards),
        meta.gym_decks(results, decklists, cards),
    )
    return gather(weeks, today)


def newest_done(facts: list[Facts]) -> Facts:
    """一番新しい、終わった週。まだ1週も終わっていなければ、いまの週。"""
    return next((f for f in reversed(facts) if f.finished), facts[-1])


# ------------------------------------------------------------------
# 割合の動き
# ------------------------------------------------------------------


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


def arrow(history: list[tuple[int, int]]) -> str:
    """「32% → 26% → 26%」。長いときは最初と最後だけを残す。"""
    steps = [f"{percent(*pair)}%" for pair in history if pair[1] >= MIN_WEEK]
    if len(steps) > 5:
        steps = [*steps[:2], "…", *steps[-2:]]
    return " → ".join(steps)
