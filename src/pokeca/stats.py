"""数字が動いたとき、それが「たまたま」で済む幅かどうかを見る道具。

週報で「○○が増えている」と書く前に、必ずここを通す。
1週間に1つのデッキは10〜40件しか集まらないので、採用率は何もなくても
10〜20ポイントくらい平気でゆれる。24% が 43% になっても、分母が
13件と7件なら「たまたま」の範囲で、増えたとは言えない。

scipy は使わない。毎日の実行に大きなライブラリを足したくないのと、
ここで要るのは2つの検定だけなので、手で書いても数十行で済むため。
"""

from __future__ import annotations

import math
from functools import lru_cache


@lru_cache(maxsize=None)
def _log_factorial(n: int) -> float:
    return math.lgamma(n + 1)


def _log_choose(n: int, k: int) -> float:
    return _log_factorial(n) - _log_factorial(k) - _log_factorial(n - k)


@lru_cache(maxsize=500_000)
def fisher(a: int, n1: int, b: int, n2: int) -> float:
    """a/n1 と b/n2 が「同じ割合」だとしたら、これ以上の差が出る確率。

    フィッシャーの正確確率検定 (両側)。件数が少なくても使える。
    小さいほど「たまたま」とは言いにくい。
    """
    if not n1 or not n2:
        return 1.0
    total, hits = n1 + n2, a + b
    if hits == 0 or hits == total:
        return 1.0
    base = _log_choose(total, hits)

    def log_p(x: int) -> float:
        return _log_choose(n1, x) + _log_choose(n2, hits - x) - base

    observed = log_p(a)
    low, high = max(0, hits - n2), min(n1, hits)
    p = sum(
        math.exp(value)
        for value in map(log_p, range(low, high + 1))
        # 計算誤差で「同じ確率」を取りこぼさないよう、わずかに幅を持たせる
        if value <= observed + 1e-9
    )
    return min(1.0, p)


def _two_sided(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2))


def trend(hits: list[int], totals: list[int]) -> float:
    """週ごとの割合が、一方向に動き続けていると言えるか (コクラン・アーミテージ検定)。

    環境全体のシェアのように、分母が1週100件以上あるものに使う。
    """
    pairs = [(k, n) for k, n in zip(hits, totals)]
    total = sum(n for _, n in pairs)
    hit = sum(k for k, _ in pairs)
    if len(pairs) < 3 or total == 0 or hit in (0, total):
        return 1.0
    rate = hit / total
    center = sum(i * n for i, (_, n) in enumerate(pairs)) / total
    score = sum((i - center) * k for i, (k, _) in enumerate(pairs))
    spread = rate * (1 - rate) * sum(
        n * (i - center) ** 2 for i, (_, n) in enumerate(pairs)
    )
    if spread <= 0:
        return 1.0
    return _two_sided(score / math.sqrt(spread))


def stratified(tables: list[tuple[int, int, int, int]]) -> float:
    """デッキの種類ごとに分けて見たうえで、全体として増減しているか。

    カードの採用は、そのカードを使うデッキが増えただけでも増える。
    それを「みんなが入れ始めた」と読みちがえないよう、デッキごとに
    「何件入っていて当たり前か」を出し、そこからのずれだけを足し合わせる
    (コクラン・マンテル・ヘンツェル検定)。

    Args:
        tables: デッキごとの (今週の採用, 今週の件数, 以前の採用, 以前の件数)
    """
    observed = expected = variance = 0.0
    for a, n1, b, n2 in tables:
        total, hits = n1 + n2, a + b
        if total < 2 or not n1 or not n2 or hits in (0, total):
            continue
        observed += a
        expected += n1 * hits / total
        variance += n1 * n2 * hits * (total - hits) / (total**2 * (total - 1))
    if variance <= 0:
        return 1.0
    # 件数は整数なので、半分だけ控えめに見る (連続性の補正)
    gap = max(0.0, abs(observed - expected) - 0.5)
    return _two_sided(gap / math.sqrt(variance))


def percent(hits: int, total: int) -> int:
    """割合を整数の % で。四捨五入 (0.5 は切り上げ)。"""
    if not total:
        return 0
    return int(hits * 100 / total + 0.5)
