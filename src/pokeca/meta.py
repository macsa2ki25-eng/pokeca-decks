"""シティリーグの環境を、数字だけで読む。

週報 (report.py) と相談室 (consult.py) が使う計算をここに集めてある。
文章は作らない。ここが返すのは、かならず「何件中の何件か」が付いた事実だけ。

## 分かること・分からないこと

集めているのは各店舗の **優勝と準優勝だけ**。

- 分かる: 入賞したデッキの中での割合、中身の変化、決勝でどちらが勝ったか
- 分からない: 何人が使って何人が負けたか。だから「勝率」は出せない。
  使う人が多いデッキは、強くなくても入賞が多くなる

## 比べるのは同じ環境の中だけ

新しいセットが出た日で区切り (environments.yaml)、またいで比べない。
新弾の前と後で「増えた・減った」を言っても、カードが増えただけなので。
"""

from __future__ import annotations

import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cached_property, lru_cache

import yaml

from src.pokeca.cardstore import load_cards
from src.pokeca.classify import deck_counts
from src.pokeca.models import EVENT_CITY, EVENT_GYM, DeckResult
from src.pokeca.stats import fisher, percent, stratified, trend
from src.pokeca.store import POKECA_DIR

ENVIRONMENTS_FILE = POKECA_DIR / "environments.yaml"
TYPES_FILE = POKECA_DIR / "deck_types.yaml"
FACES_FILE = POKECA_DIR / "deck_faces.yaml"

UNKNOWN = "名前を決められなかったデッキ"

# 1つのデッキの中で「採用が動いた」と言うための条件。
#   件数が少なすぎると、1件の違いで割合が大きくゆれる
MIN_NOW = 6
MIN_BEFORE = 8
#   たまたまなら20回に1回も出ない差。これより珍しければ「動いた」として出す。
#   0.10 でも試したが、週をでたらめに入れ替えた場合と件数が変わらず、
#   並べる意味がなかった
SIGNAL_P = 0.05
STRONG_P = 0.01
#   割合の差が小さいものは、本当でも役に立たない
SIGNAL_GAP = 0.20

# 発売されたセットの記号 (M7, M2a, SV11B)。プロモやデッキ商品 (M-P, MBG) は含めない
MAIN_SET = re.compile(r"^(?:M|SV)\d+[a-zA-Z]?$")


def set_order(code: str) -> tuple[int, int, str]:
    """セット記号を、発売順に並べるための値。SV8a < SV9 < M1 < M7 < M7a < M8"""
    match = MAIN_SET.match(code)
    if not match:
        return (-1, 0, "")
    series, number, rest = re.match(r"([A-Z]+)(\d+)(.*)", code).groups()
    return (["SV", "M"].index(series), int(number), rest)


# ------------------------------------------------------------------
# 環境の区切り
# ------------------------------------------------------------------


@dataclass(frozen=True)
class Environment:
    since: str
    name: str
    set_code: str = ""

    @property
    def label(self) -> str:
        return f"{self.name} 発売後"


def load_environments() -> list[Environment]:
    if not ENVIRONMENTS_FILE.exists():
        return []
    with ENVIRONMENTS_FILE.open(encoding="utf-8") as f:
        rows = yaml.safe_load(f) or []
    out = [
        Environment(str(r["since"]), str(r["name"]), str(r.get("set") or ""))
        for r in rows
        if r.get("since") and r.get("name")
    ]
    return sorted(out, key=lambda e: e.since)


def environments(
    results: list[DeckResult],
    decklists: dict[str, dict],
    cards: dict[str, dict],
    known: list[Environment] | None = None,
    min_decks: int = 3,
) -> list[Environment]:
    """書いてある区切りに、まだ書いていない新しいセットの区切りを足す。

    ``environments.yaml`` を直し忘れても、新弾をまたいで比べてしまわないため。
    最後に書いたセットより番号が新しい、本編のセットだけを見る。
    初めて出た日だけで決めると、シーズンの区切りで古い結果を消したあと、
    昔のセットまで全部「新しい」ことになってしまう。
    """
    known = load_environments() if known is None else known
    if not known:
        return []
    last = known[-1].since
    newest = max(set_order(e.set_code) for e in known)
    listed = {e.set_code for e in known}
    first: dict[str, str] = {}
    seen: Counter[str] = Counter()
    for r in results:
        deck = decklists.get(r.deck_code)
        if not deck or not r.date:
            continue
        codes = {cards.get(str(cid), {}).get("set") or "" for cid, _ in deck["cards"]}
        for code in codes:
            if code in listed or set_order(code) <= newest:
                continue
            seen[code] += 1
            if code not in first or r.date < first[code]:
                first[code] = r.date
    extra = [
        Environment(day, code, code)
        for code, day in first.items()
        if day > last and seen[code] >= min_decks
    ]
    return sorted([*known, *extra], key=lambda e: e.since)


# ------------------------------------------------------------------
# デッキ
# ------------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class Deck:
    """入賞した1つのデッキ。"""

    code: str
    name: str
    date: str
    rank: int
    store: str = ""
    prefecture: str = ""
    venue: str = ""  # 同じ大会の優勝と準優勝を組にする手がかり
    counts: dict[str, int] = field(default_factory=dict)
    event: str = EVENT_CITY

    @property
    def family(self) -> str:
        """「ドラパルトex＋ノココッチ」→「ドラパルトex」。

        収集元の細かい名前の付け方は途中で変わるので、
        そこに頼ると「先週までの型が消えた」ように見えてしまう。
        型の違いは名前ではなく中身 (入っているカード) で見る。
        """
        return family_of(self.name)

    @property
    def week(self) -> str:
        return week_of(self.date)

    @cached_property
    def signature(self) -> tuple:
        return tuple(sorted(self.counts.items()))


def family_of(name: str) -> str:
    return re.split(r"[＋+]", name)[0].strip() if name else UNKNOWN


def week_of(day: str) -> str:
    """その日が入る週の月曜日。"""
    parsed = date.fromisoformat(day)
    return (parsed - timedelta(days=parsed.weekday())).isoformat()


def week_end(monday: str) -> str:
    return (date.fromisoformat(monday) + timedelta(days=6)).isoformat()


def city_decks(
    results: list[DeckResult], decklists: dict[str, dict], cards: dict[str, dict],
    *, event: str = EVENT_CITY,
) -> list[Deck]:
    """シティリーグの結果と60枚の中身を組にする。古い順。"""
    out = []
    for r in results:
        if r.event_type != event or r.deck_code not in decklists or not r.date:
            continue
        counts = deck_counts(decklists[r.deck_code], cards)
        if not counts:
            continue
        venue = ""
        if r.store_key:
            venue = f"{r.date}|{r.store_key}|{r.league}"
        elif r.event_url:
            venue = r.event_url
        out.append(
            Deck(
                code=r.deck_code, name=r.deck_name, date=r.date, rank=r.rank,
                store=r.store, prefecture=r.prefecture, venue=venue, counts=counts,
                event=event,
            )
        )
    out.sort(key=lambda d: (d.date, d.venue, d.rank, d.code))
    return out


def gym_decks(
    results: list[DeckResult], decklists: dict[str, dict], cards: dict[str, dict]
) -> list[Deck]:
    """ジムバトルの優勝。

    週報の件数や割合には入れない。新しい工夫がもう試されているかを調べるときだけ使う。
    """
    return city_decks(results, decklists, cards, event=EVENT_GYM)


def overlap(a: Deck | dict[str, int], b: Deck | dict[str, int]) -> int:
    """60枚のうち何枚が同じか。"""
    x = a.counts if isinstance(a, Deck) else a
    y = b.counts if isinstance(b, Deck) else b
    if len(x) > len(y):
        x, y = y, x
    return sum(min(n, y.get(card, 0)) for card, n in x.items())


# ------------------------------------------------------------------
# 週
# ------------------------------------------------------------------


@dataclass
class Week:
    """1週間ぶんの結果と、比べる相手 (同じ環境のそれより前)。"""

    start: str
    environment: Environment | None
    decks: list[Deck]
    before: list[Deck]  # 同じ環境の、この週より前
    earlier: list[Deck]  # 今シーズンの、この週より前すべて
    weeks: list[str]  # 同じ環境の週 (この週まで)。月曜日の並び
    left_out: int = 0  # 新弾の発売前だったので数えなかった件数
    gym: list[Deck] = field(default_factory=list)  # ジムバトルの優勝。今シーズン、この週まで

    @property
    def end(self) -> str:
        return week_end(self.start)

    @property
    def number(self) -> int:
        """この環境の何週目か。"""
        return len(self.weeks)

    def by_week(self) -> list[list[Deck]]:
        """同じ環境の週ごとの並び。最後がこの週。"""
        groups: dict[str, list[Deck]] = defaultdict(list)
        for d in [*self.before, *self.decks]:
            groups[d.week].append(d)
        return [groups[w] for w in self.weeks]


def split_weeks(
    decks: list[Deck], envs: list[Environment], gym: list[Deck] | None = None
) -> list[Week]:
    """結果のあった週だけを、古い順に返す。"""

    def env_at(day: str) -> Environment | None:
        current = None
        for e in envs:
            if e.since <= day:
                current = e
        return current

    out: list[Week] = []
    for start in sorted({d.week for d in decks}):
        env = env_at(week_end(start))
        since = env.since if env else ""
        whole = [d for d in decks if d.week == start]
        mine = [d for d in whole if d.date >= since]
        before = [d for d in decks if since <= d.date and d.week < start]
        out.append(
            Week(
                start=start,
                environment=env,
                decks=mine,
                before=before,
                earlier=[d for d in decks if d.week < start],
                weeks=sorted({d.week for d in [*before, *mine]}),
                left_out=len(whole) - len(mine),
                gym=[d for d in gym or [] if d.date <= week_end(start)],
            )
        )
    return [w for w in out if w.decks]


# ------------------------------------------------------------------
# どのデッキが入賞したか
# ------------------------------------------------------------------


@dataclass
class Share:
    family: str
    now: int
    total: int
    wins: int
    history: list[tuple[int, int]]  # 同じ環境の週ごとの (件数, その週の合計)。最後が今週
    p: float  # 前の週との違い / 3週以上あれば一方向の動き

    @property
    def percent(self) -> int:
        return percent(self.now, self.total)

    @property
    def last(self) -> tuple[int, int] | None:
        return self.history[-2] if len(self.history) > 1 else None

    @property
    def gap(self) -> float:
        """先週からの差 (0.05 なら 5ポイント増)。"""
        if not self.last or not self.last[1]:
            return 0.0
        return self.now / self.total - self.last[0] / self.last[1]


def shares(week: Week) -> list[Share]:
    groups = week.by_week()
    totals = [len(g) for g in groups]
    now = Counter(d.family for d in week.decks)
    wins = Counter(d.family for d in week.decks if d.rank == 1)
    names = {d.family for g in groups for d in g}
    per_week = [Counter(d.family for d in g) for g in groups]
    out = []
    for name in names:
        hits = [c[name] for c in per_week]
        if len(groups) >= 3:
            p = trend(hits, totals)
        elif len(groups) == 2:
            p = fisher(hits[1], totals[1], hits[0], totals[0])
        else:
            p = 1.0
        out.append(
            Share(name, now[name], len(week.decks), wins[name], list(zip(hits, totals)), p)
        )
    out.sort(key=lambda s: (s.family == UNKNOWN, -s.now, -sum(k for k, _ in s.history), s.family))
    return out


# ------------------------------------------------------------------
# 同じデッキの中で、採用がどう動いたか
# ------------------------------------------------------------------


@dataclass
class Move:
    """1つのデッキの中で、1枚のカードの採用が動いたこと。"""

    family: str
    card: str
    copies: int  # 「何枚以上入れているデッキ」を数えたか
    now: tuple[int, int]
    before: tuple[int, int]
    history: list[tuple[int, int]]
    p: float
    also: list[str] = field(default_factory=list)  # いつも一緒に入るので、同じ動きをしたカード

    @property
    def gap(self) -> float:
        return self.now[0] / self.now[1] - self.before[0] / self.before[1]

    @property
    def up(self) -> bool:
        return self.gap > 0

    @property
    def strong(self) -> bool:
        return self.p < STRONG_P

    @property
    def key(self) -> tuple[str, str]:
        return self.family, self.card


def _thresholds(decks: list[Deck]) -> dict[str, list[int]]:
    """カードごとに、入れている枚数の種類 (1枚以上・2枚以上…)。"""
    most: dict[str, Counter[int]] = defaultdict(Counter)
    for d in decks:
        for card, n in d.counts.items():
            if card.startswith("基本"):
                continue
            most[card][min(n, 4)] += 1
    out = {}
    for card, spread in most.items():
        total = len(decks)
        levels = []
        for k in range(1, 5):
            hits = sum(v for n, v in spread.items() if n >= k)
            # 全部に入っている・ほとんど入っていない段は、動きようがない
            if 2 <= hits <= total - 2:
                levels.append(k)
        if levels:
            out[card] = levels
    return out


# 入っているデッキがこれだけ重なっていれば、同じ1つの工夫とみなす
SAME_BUNDLE = 0.8


def bundles(decks: list[Deck]) -> dict[str, int]:
    """いつも一緒に入るカードをまとめる。カード名 → 束の番号。

    バシャーモexが増えれば、アチャモもワカシャモも同じだけ増える。
    1つの出来事を3件と数えないため。
    """
    sets: dict[str, int] = defaultdict(int)
    for i, d in enumerate(decks):
        for card in d.counts:
            if not card.startswith("基本"):
                sets[card] |= 1 << i
    # ほぼ全部に入っているカードは、束の手がかりにならない
    total = len(decks)
    names = sorted(sets, key=lambda c: (-sets[c].bit_count(), c))
    parent = {c: c for c in names}

    def root(c: str) -> str:
        while parent[c] != c:
            c = parent[c]
        return c

    for i, a in enumerate(names):
        size_a = sets[a].bit_count()
        if size_a > total - 2 or size_a < 2:
            continue
        for b in names[i + 1:]:
            size_b = sets[b].bit_count()
            if size_b < size_a * SAME_BUNDLE:
                break
            both = (sets[a] & sets[b]).bit_count()
            if both / (size_a + size_b - both) >= SAME_BUNDLE:
                parent[root(b)] = root(a)
    number: dict[str, int] = {}
    return {c: number.setdefault(root(c), len(number)) for c in names}


def _stage_number(card: dict) -> int:
    """たね=0 / 1進化=1 / 2進化=2。公式の表記は間に特殊な空白が入っている。"""
    stage = card.get("stage") or ""
    return int(stage[0]) if stage[:1] in ("1", "2") else 0


@lru_cache(maxsize=1)
def _stages() -> dict[str, int]:
    """カード名 → 進化の段階。束の代表を選ぶときだけ使う。"""
    return {
        c["name"]: _stage_number(c) + (1 if c.get("stage") else 0)
        for c in load_cards().values()
        if c.get("name")
    }


def _leader(cards: list[str]) -> str:
    """束を代表させるカード。ポケモンex、次に一番進化したもの、無ければ先頭。"""
    stages = _stages()
    return max(cards, key=lambda c: (c.endswith("ex"), stages.get(c, 0), -cards.index(c)))


def _is_signal(a: int, n1: int, b: int, n2: int) -> bool:
    if abs(a / n1 - b / n2) < SIGNAL_GAP:
        return False
    return fisher(a, n1, b, n2) < SIGNAL_P


def family_moves(week: Week, family: str) -> list[Move]:
    """1つのデッキの中で動いたカード。動きの大きい順。"""
    now = [d for d in week.decks if d.family == family]
    before = [d for d in week.before if d.family == family]
    if len(now) < MIN_NOW or len(before) < MIN_BEFORE:
        return []
    groups = [[d for d in g if d.family == family] for g in week.by_week()]

    def hits(decks: list[Deck], card: str, k: int) -> int:
        return sum(1 for d in decks if d.counts.get(card, 0) >= k)

    out = []
    for card, levels in _thresholds([*now, *before]).items():
        best: Move | None = None
        for k in levels:
            a, b = hits(now, card, k), hits(before, card, k)
            if not _is_signal(a, len(now), b, len(before)):
                continue
            p = fisher(a, len(now), b, len(before))
            if best is None or p < best.p - 1e-12:
                best = Move(
                    family, card, k, (a, len(now)), (b, len(before)),
                    [(hits(g, card, k), len(g)) for g in groups], p,
                )
        if best:
            out.append(best)

    # いつも一緒に入るカードは1件にまとめる
    bundle = bundles([*now, *before])
    groups_of: dict[tuple[int, bool], list[Move]] = defaultdict(list)
    for m in out:
        groups_of[(bundle.get(m.card, -1), m.up)].append(m)
    merged = []
    for same in groups_of.values():
        same.sort(key=lambda m: (m.p, m.card))
        lead_name = _leader([m.card for m in same])
        lead = next(m for m in same if m.card == lead_name)
        lead.also = [m.card for m in same if m is not lead]
        merged.append(lead)
    merged.sort(key=lambda m: (m.p, -abs(m.gap), m.card))
    return merged


def all_moves(week: Week) -> list[Move]:
    out: list[Move] = []
    for family in {d.family for d in week.decks} - {UNKNOWN}:
        out.extend(family_moves(week, family))
    out.sort(key=lambda m: (m.p, -abs(m.gap), m.family, m.card))
    return out


def chance_moves(week: Week, rounds: int = 200, seed: int = 7) -> float:
    """本当は何も変わっていなくても、この基準だと何件「動いた」と出てしまうか。

    今週のデッキと以前のデッキをまぜて、でたらめに分け直す。
    中身と週の関係が無くなるので、それでも出た動きはすべて「たまたま」。
    これを何度もくり返した平均を返す。

    週報には必ずこの数を並べて書く。「兆し12件」だけ見せると、
    全部が本物に見えてしまうため。
    """
    rng = random.Random(seed)
    total = 0
    # 並べ替えておかないと、くじの使われ方が毎回変わって同じ数にならない
    for family in sorted({d.family for d in week.decks} - {UNKNOWN}):
        now = [d for d in week.decks if d.family == family]
        before = [d for d in week.before if d.family == family]
        n1, n2 = len(now), len(before)
        if n1 < MIN_NOW or n2 < MIN_BEFORE:
            continue
        pool = [*now, *before]
        # カードごとに「入っているデッキ」をビットの並びで持つと、
        # 分け直したあとの件数が1回の掛け合わせで数えられる
        bundle = bundles(pool)
        masks: list[tuple[int, list[tuple[int, int]]]] = []
        for card, levels in _thresholds(pool).items():
            row = []
            for k in levels:
                bits = 0
                for i, d in enumerate(pool):
                    if d.counts.get(card, 0) >= k:
                        bits |= 1 << i
                row.append((bits, bits.bit_count()))
            masks.append((bundle.get(card, -1), row))
        # 0 = 動いていない / 1 = 増えた / -1 = 減った
        verdict: dict[tuple[int, int], int] = {}
        for _ in range(rounds):
            pick = 0
            for i in rng.sample(range(n1 + n2), n1):
                pick |= 1 << i
            found: set[tuple[int, int]] = set()
            for group, row in masks:
                for bits, hits in row:
                    a = (bits & pick).bit_count()
                    key = (a, hits)
                    if key not in verdict:
                        moved = _is_signal(a, n1, hits - a, n2)
                        verdict[key] = 0 if not moved else 1 if a / n1 > (hits - a) / n2 else -1
                    if verdict[key]:
                        found.add((group, verdict[key]))
                        break
            total += len(found)
    return total / rounds


# ------------------------------------------------------------------
# 環境全体で、採用がどう動いたか
# ------------------------------------------------------------------


@dataclass
class Tide:
    """デッキの種類をまたいで、1枚のカードの採用が動いたこと。"""

    card: str
    now: tuple[int, int]
    before: tuple[int, int]
    history: list[tuple[int, int]]
    p: float
    where: list[tuple[str, tuple[int, int], tuple[int, int]]]  # 動きの大きいデッキ

    @property
    def gap(self) -> float:
        return self.now[0] / self.now[1] - self.before[0] / self.before[1]


def tides(week: Week, limit_p: float = 0.05, min_uses: int = 6) -> list[Tide]:
    """デッキの種類の増減を差し引いても、増えた・減ったと言えるカード。"""
    if not week.before:
        return []
    now_by: dict[str, list[Deck]] = defaultdict(list)
    old_by: dict[str, list[Deck]] = defaultdict(list)
    for d in week.decks:
        now_by[d.family].append(d)
    for d in week.before:
        old_by[d.family].append(d)
    both = [f for f in now_by if f in old_by]

    uses: Counter[str] = Counter()
    for d in [*week.decks, *week.before]:
        uses.update(c for c in d.counts if not c.startswith("基本"))

    groups = week.by_week()
    out = []
    for card, n in uses.items():
        if n < min_uses:
            continue
        tables, where = [], []
        for f in both:
            a = sum(1 for d in now_by[f] if card in d.counts)
            b = sum(1 for d in old_by[f] if card in d.counts)
            if a or b:
                tables.append((a, len(now_by[f]), b, len(old_by[f])))
                where.append((f, (a, len(now_by[f])), (b, len(old_by[f]))))
        p = stratified(tables)
        if p >= limit_p:
            continue
        a = sum(1 for d in week.decks if card in d.counts)
        b = sum(1 for d in week.before if card in d.counts)

        def push(row) -> float:
            _, (x, n1), (y, n2) = row
            return abs(x - n1 * (x + y) / (n1 + n2))

        where.sort(key=push, reverse=True)
        out.append(
            Tide(
                card, (a, len(week.decks)), (b, len(week.before)),
                [(sum(1 for d in g if card in d.counts), len(g)) for g in groups],
                p, where[:3],
            )
        )
    out.sort(key=lambda t: (t.p, -abs(t.gap), t.card))
    return out


def chance_tides(week: Week, rounds: int = 40, seed: int = 7) -> float:
    """何も変わっていなくても、上の基準に何枚が達してしまうか。

    デッキの種類ごとに、今週と以前をまぜて分け直して数える。
    """
    if not week.before:
        return 0.0
    rng = random.Random(seed)
    groups: dict[str, list[Deck]] = defaultdict(list)
    for d in [*week.decks, *week.before]:
        groups[d.family].append(d)
    size = Counter(d.family for d in week.decks)
    total = 0
    for _ in range(rounds):
        now: list[Deck] = []
        before: list[Deck] = []
        for name, decks in groups.items():
            shuffled = rng.sample(decks, len(decks))
            now.extend(shuffled[: size[name]])
            before.extend(shuffled[size[name]:])
        mixed = Week(week.start, week.environment, now, before, [], week.weeks)
        total += len(tides(mixed))
    return total / rounds


# ------------------------------------------------------------------
# 初めて入賞した工夫
# ------------------------------------------------------------------


@dataclass
class Novelty:
    deck: Deck
    cards: list[tuple[str, int]]  # この種類のデッキで初めて見たカードと枚数
    seen: int  # 同じ種類のデッキを、これまで何件見てきたか
    nearest: Deck | None
    same: int  # 一番近いこれまでのデッキと、何枚同じか

    @property
    def score(self) -> float:
        """どれだけ目新しいか。

        同じデッキをたくさん見てきたうえでの「初めて」ほど重く見る。
        8件しか知らないデッキの初めてと、400件見てきたデッキの初めては重さがちがう。
        """
        trust = min(1.0, self.seen / 40)
        return (len(self.cards) * 2 + max(0, 54 - self.same) / 2) * (0.4 + 0.6 * trust)


def novelties(week: Week, min_seen: int = 8, max_same: int = 57) -> list[Novelty]:
    """今週の入賞デッキのうち、これまでに無かったものが入っているデッキ。

    「初めて見た」と言えるのは、同じ種類のデッキをある程度見てきたときだけ。
    まだ数件しか無いデッキでは、何が入っていても初めてになってしまう。
    """
    known: dict[str, set[str]] = defaultdict(set)
    seen: Counter[str] = Counter()
    for d in week.earlier:
        known[d.family].update(d.counts)
        seen[d.family] += 1

    out = []
    for d in week.decks:
        if d.family == UNKNOWN or seen[d.family] < min_seen:
            continue
        fresh = [
            (card, n)
            for card, n in d.counts.items()
            if card not in known[d.family] and not card.startswith("基本")
        ]
        if not fresh:
            continue
        nearest = max(week.earlier, key=lambda e: overlap(d, e), default=None)
        same = overlap(d, nearest) if nearest else 0
        if same > max_same:
            continue
        fresh.sort(key=lambda pair: (-pair[1], pair[0]))
        out.append(Novelty(d, fresh, seen[d.family], nearest, same))
    out.sort(key=lambda n: (-n.score, n.deck.rank, n.deck.date, n.deck.code))
    return out


# ------------------------------------------------------------------
# みんなが使っている同じ60枚
# ------------------------------------------------------------------


@dataclass
class Copied:
    deck: Deck  # 一番新しいもの (リンク用)
    total: int
    wins: int
    now: int  # 今週の入賞
    first: str  # 初めて入賞した日


def copied(week: Week, min_total: int = 3) -> list[Copied]:
    """同じ環境で、1枚もちがわない60枚が何度も入賞しているもの。"""
    groups: dict[tuple, list[Deck]] = defaultdict(list)
    for d in [*week.before, *week.decks]:
        groups[d.signature].append(d)
    out = []
    for same in groups.values():
        if len(same) < min_total:
            continue
        out.append(
            Copied(
                deck=same[-1],
                total=len(same),
                wins=sum(1 for d in same if d.rank == 1),
                now=sum(1 for d in same if d.week == week.start),
                first=same[0].date,
            )
        )
    out.sort(key=lambda c: (-c.total, -c.wins, c.deck.family))
    return out


# ------------------------------------------------------------------
# 決勝の直接対決
# ------------------------------------------------------------------


@dataclass
class Duel:
    family: str
    wins: int = 0
    losses: int = 0
    mirrors: int = 0
    against: dict[str, list[int]] = field(default_factory=dict)  # 相手 → [勝ち, 負け]

    @property
    def games(self) -> int:
        return self.wins + self.losses


def finals(decks: list[Deck]) -> list[tuple[Deck, Deck]]:
    """同じ大会の (優勝, 準優勝)。この2つは決勝で当たっている。"""
    venues: dict[str, list[Deck]] = defaultdict(list)
    for d in decks:
        if d.venue:
            venues[d.venue].append(d)
    out = []
    for group in venues.values():
        first = [d for d in group if d.rank == 1]
        second = [d for d in group if d.rank == 2]
        if len(first) == 1 and len(second) == 1:
            out.append((first[0], second[0]))
    return out


def duels(decks: list[Deck]) -> list[Duel]:
    """決勝の勝ち負けを、デッキごとにまとめる。多く戦った順。

    「勝率」ではない。決勝まで残ったもの同士の1戦だけを見た数。
    """
    table: dict[str, Duel] = {}

    def of(name: str) -> Duel:
        return table.setdefault(name, Duel(name))

    for winner, loser in finals(decks):
        a, b = winner.family, loser.family
        if UNKNOWN in (a, b):
            continue
        if a == b:
            of(a).mirrors += 1
            continue
        of(a).wins += 1
        of(b).losses += 1
        of(a).against.setdefault(b, [0, 0])[0] += 1
        of(b).against.setdefault(a, [0, 0])[1] += 1
    return sorted(table.values(), key=lambda d: (-d.games, d.family))


# ------------------------------------------------------------------
# 先週の「兆し」の答え合わせ
# ------------------------------------------------------------------


@dataclass
class Verdict:
    move: Move
    now: tuple[int, int]
    result: str  # 続いた / 弱まった / 戻った / 件数不足


def check_moves(moves: list[Move], after: list[Deck]) -> list[Verdict]:
    """ある週に出した「兆し」が、次の週も続いたか。

    その前までの割合から、兆しの出た週の割合まで動いた幅を 1 として、
    次の週が半分以上のところに残っていれば「続いた」とする。
    """
    out = []
    for m in moves:
        decks = [d for d in after if d.family == m.family]
        hits = sum(1 for d in decks if d.counts.get(m.card, 0) >= m.copies)
        if len(decks) < MIN_NOW:
            out.append(Verdict(m, (hits, len(decks)), "件数不足"))
            continue
        base = m.before[0] / m.before[1]
        kept = (hits / len(decks) - base) / m.gap
        result = "続いた" if kept >= 0.5 else "弱まった" if kept > 0 else "戻った"
        out.append(Verdict(m, (hits, len(decks)), result))
    return out


# ------------------------------------------------------------------
# 型 (中身で分ける)
# ------------------------------------------------------------------


def load_types() -> dict[str, list[dict]]:
    if not TYPES_FILE.exists():
        return {}
    with TYPES_FILE.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def type_of(counts: dict[str, int], rules: list[dict]) -> str:
    """上から順に当てはめて、最初に合った型の名前を返す。"""
    for rule in rules:
        needs = rule.get("cards") or {}
        if all(counts.get(card, 0) >= int(n) for card, n in needs.items()):
            return str(rule["name"])
    return "そのほか"


def type_history(week: Week, family: str, rules: list[dict]) -> list[tuple[str, list[int]]]:
    """型ごとの、週ごとの件数。書いてある順。"""
    groups = [[d for d in g if d.family == family] for g in week.by_week()]
    names = [str(r["name"]) for r in rules] + ["そのほか"]
    counted = [Counter(type_of(d.counts, rules) for d in g) for g in groups]
    return [(n, [c[n] for c in counted]) for n in names if any(c[n] for c in counted)]


def type_duels(
    decks: list[Deck], family: str, rules: list[dict]
) -> list[tuple[str, int, int]]:
    """型ごとの決勝の (勝ち, 負け)。

    数えるのは duels() と同じ試合。足し算が合わないと、どちらかが間違いに見える。
    名前を決められなかったデッキは、実は同じデッキのことがあるので数えない。
    """
    table: dict[str, list[int]] = {}
    for winner, loser in finals(decks):
        if winner.family == loser.family or UNKNOWN in (winner.family, loser.family):
            continue
        for deck, slot in ((winner, 0), (loser, 1)):
            if deck.family == family:
                table.setdefault(type_of(deck.counts, rules), [0, 0])[slot] += 1
    order = [str(r["name"]) for r in rules] + ["そのほか"]
    return [(n, *table[n]) for n in order if n in table]


def key_cards(
    week: Week, family: str, limit: int = 7
) -> list[tuple[str, list[str], list[tuple[int, int]]]]:
    """入れるかどうかで分かれているカードと、週ごとの採用。半々に近い順。

    Returns:
        (カード名, いつも一緒に入るカード, 週ごとの (採用, 件数))
    """
    groups = [[d for d in g if d.family == family] for g in week.by_week()]
    pool = [d for g in groups for d in g]
    if len(pool) < MIN_BEFORE:
        return []
    uses = Counter(c for d in pool for c in d.counts if not c.startswith("基本"))
    total = len(pool)
    split = [c for c, n in uses.items() if 0.15 <= n / total <= 0.85]
    split.sort(key=lambda c: (abs(uses[c] / total - 0.5), c))
    bundle = bundles(pool)
    together: dict[int, list[str]] = defaultdict(list)
    for c in split:
        together[bundle[c]].append(c)
    out = []
    for same in together.values():
        lead = _leader(same)
        out.append(
            (
                lead,
                [c for c in same if c != lead],
                [(sum(1 for d in g if lead in d.counts), len(g)) for g in groups],
            )
        )
    return out[:limit]


# ------------------------------------------------------------------
# デッキの主役
# ------------------------------------------------------------------


def load_faces() -> dict[str, list[str]]:
    if not FACES_FILE.exists():
        return {}
    with FACES_FILE.open(encoding="utf-8") as f:
        return {str(k): [str(c) for c in v] for k, v in (yaml.safe_load(f) or {}).items()}


def _best_damage(card: dict) -> int:
    """ワザに書いてあるダメージの一番大きい数字。"""
    numbers = [
        int(m.group()) for a in card.get("attacks") or [] if (m := re.search(r"\d+", a.get("damage") or ""))
    ]
    return max(numbers, default=0)


def main_pokemon(
    groups: dict[str, list[Deck]],
    info: dict[str, dict],
    known: dict[str, list[str]] | None = None,
    limit: int = 3,
) -> dict[str, list[str]]:
    """デッキ → 主役のポケモン。

    デッキ名に入っているポケモンを一番に、次に、ほかのデッキには
    あまり入っていないポケモンexを選ぶ。どのデッキにも入っている
    ニャースexやキチキギスexは、主役ではないので外れる。

    Args:
        groups: デッキ名 → そのデッキの一覧
        info: カード名 → カードの中身
    """
    known = load_faces() if known is None else known
    usual: dict[str, set[str]] = {}
    for family, decks in groups.items():
        uses = Counter(c for d in decks for c in d.counts)
        usual[family] = {c for c, n in uses.items() if n / len(decks) >= 0.5}

    out: dict[str, list[str]] = {}
    for family, cards in usual.items():
        if family in known:
            out[family] = [c for c in known[family] if c in info][:limit]
            continue
        rows = []
        for name in cards:
            card = info.get(name) or {}
            if card.get("section") != "ポケモン":
                continue
            shared = sum(
                1
                for other, theirs in usual.items()
                if other != family and len(groups[other]) >= 4 and name in theirs
            )
            damage = _best_damage(card)
            score = (
                (6 if name in family or family in name else 0)
                + (3 if name.endswith("ex") and shared <= 3 else 0)
                + _stage_number(card)
                + (1 if damage >= 100 else 0)
                - (4 if shared >= 5 else 0)
                - (0 if damage or card.get("attacks") else 2)
            )
            rows.append((score, damage, name))
        rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
        picked = [name for score, _, name in rows if score >= 3][:limit]
        out[family] = picked or [name for _, _, name in rows[:1]]
    return out
