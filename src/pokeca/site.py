"""子ども向けのトップページ「きょうのポケカ」(site/index.html) を作る。

前の形は、しぼりこみのボタンが10個以上並び、その下に勝ったデッキが160個つづく
1枚のページだった (スマホで7万ピクセル)。「使いづらい」「見にくい」ので、4つに分けた。

- きょう    いま強いデッキの上位3つと、新しい結果
- デッキ    優勝した回数の順。押すと、そのデッキのページ
- カード    絵で探す。押すと、そのカードのページ
- かくりつ  引きたいカードが来る確率

決まりごと:

- 先に中身を見せる。1つの画面で選ぶことは、1つか2つまで
- デッキもカードも絵で出す。どこで押しても、同じページに着く
- 漢字は使い、むずかしいものだけルビを振る (data/pokeca/ruby.yaml)
- 記事や画像は転載しない。絵は公式サイトのものを、その場で読み込む
- 1ファイルで完結させる。見た目は web/top.css、動きは web/top.js

ここにあるのは、ページに入れるデータを組み立てるところ。
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from src.pokeca import aggregate, analysis, meta, odds
from src.pokeca.models import EVENT_CITY, EVENT_GYM, DeckResult
from src.pokeca.store import load_deck_notes, load_ruby, now_jst

WEB_DIR = Path(__file__).resolve().parent / "web"

# Claudeに相談するページ。書いて送ると Claude に届く (docs/ASK.md)
ASK_URL = "https://claude.ai/artifact/Jy9GPhqmAyE1MaF269dC4S"

# カード画像のURLは長く、1枚ぶんの半分以上を占める。
# 共通部分を落として持ち、表示するときに組み立て直す。
CARD_IMAGE_BASE = "https://www.pokemon-card.com/assets/images/card_images/large/"
CARD_IMAGE_PREFIX = "/assets/images/card_images/large/"
# カードの裏。盤面で、山札とサイドに使う。引けないときは、似た絵を自分で描く
CARD_BACK = "https://www.pokemon-card.com/assets/images/noimage/poke_ura.jpg"

# 60枚を並べる順番。実物のレシピと同じ並びにする
SECTION_ORDER = (
    "ポケモン",
    "ポケモンのどうぐ",
    "グッズ",
    "サポート",
    "スタジアム",
    "エネルギー",
)

# 採用率のグループ名。子どもが読める言い方にする。
GROUP_LABELS = {
    "確定枠": "かならず入っている",
    "よく入る": "よく入っている",
    "選択枠": "人によってちがう",
}
# 1つのデッキで見せるカードの数の上限。1枚積みの端まで出すと、読み切れない。
MAX_CARDS_PER_DECK = 45
# 中身を出すのに必要な最低デッキ数。
# 2〜3件しかないものの「採用率100%」は、ただの偶然でしかない。
MIN_DECKS_FOR_CONTENTS = 5
# 中身を出すデッキの種類。多い順に。読み方を書いたデッキは、順位が落ちても残す
DECKS_WITH_CONTENTS = 24

# 優勝した回数を数える期間 (日数)。1週間・1か月・ぜんぶ
PERIODS = (7, 30, 0)
# ページに載せる結果の数。全部 (2500件) 載せると、ページが重くなる。
WINS_PER_KIND = 120  # 新しい順に、シティリーグ優勝・準優勝・ジムバトルのそれぞれ
WINS_PER_DECK = 15  # それと別に、デッキごとに新しいほうから


# ------------------------------------------------------------------
# 文の整え方と、ページの上のリンク (ほかのページでも使う)
# ------------------------------------------------------------------

# YAML の折り返しは行を空白でつなぐので、日本語の文の途中に空白が入る。
#   「320を 削り切るしかない」
# 日本語どうしに挟まれた空白と、句読点のあとの空白だけを消す。
# 英数字の前後の空白は残す。
_JOIN_SPACE = re.compile(r"(?<=[^\x00-\x7F])[ \t]+(?=[^\x00-\x7F])|(?<=[。、）])[ \t]+")


def tidy(value):
    """ノートの文字列から、折り返しで入った余分な空白を取る。"""
    if isinstance(value, str):
        return _JOIN_SPACE.sub("", value.strip())
    if isinstance(value, list):
        return [tidy(v) for v in value]
    if isinstance(value, dict):
        # 引用はカードの原文そのままなので、整形しない
        return {k: (v if k == "引用" else tidy(v)) for k, v in value.items()}
    return value


def nav(current: str) -> str:
    """どのページの一番上にも置く、同じ3つのリンク。"""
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


# ------------------------------------------------------------------
# カード
# ------------------------------------------------------------------


def best_printings(decklists: dict[str, dict], cards: dict[str, dict]) -> dict[str, dict]:
    """カード名 → 一番多く使われている版のカード。

    同じ名前でも、ワザや特性がまるで違うカードがある。たとえば「モグリュー」は
    【ほりまくり】を持つものと「なかまをよぶ」を持つものがあり、メガドリュウズexの
    デッキは178件すべてが後者を使っている。前者を出すと、誰も使っていないカードを
    見せることになる。使われた数が同じなら、ワザや特性まで取れているほうを取る。
    """
    used: Counter[str] = Counter()
    for deck in decklists.values():
        used.update({str(card_id) for card_id, _ in deck["cards"]})
    best: dict[str, tuple] = {}
    for card_id, card in cards.items():
        name = card.get("name")
        if not name:
            continue
        rank = (used[str(card_id)], 1 if card.get("detail") else 0)
        if name not in best or rank > best[name][0]:
            best[name] = (rank, card)
    return {name: card for name, (_, card) in best.items()}


def card_text(card: dict) -> str:
    """カードに書いてあること。HP・特性・ワザ・文を1行ずつ。"""
    lines: list[str] = []
    if card.get("hp"):
        head = ["HP" + str(card["hp"])]
        head += [part for part in (card.get("type"), card.get("stage")) if part]
        head.append("弱点 " + (card.get("weakness") or "なし"))
        lines.append("　".join(head))
    for ability in card.get("abilities") or []:
        lines.append(f"【{ability['name']}】{ability.get('effect') or ''}")
    for attack in card.get("attacks") or []:
        # 空の欄をそのまま並べると、間が不自然に空いて読みにくくなる
        parts = ["".join(attack.get("cost") or []) or "―", attack["name"]]
        parts += [part for part in (attack.get("damage"), attack.get("effect")) if part]
        lines.append("　".join(parts))
    if card.get("text"):
        lines.append(card["text"])
    return "\n".join(lines)


def _picture(card: dict) -> str:
    image = card.get("image") or ""
    return image[len(CARD_IMAGE_PREFIX):] if image.startswith(CARD_IMAGE_PREFIX) else ""


class CardTable:
    """カードに番号を付けて持つ。

    同じ名前が何万回も出てくる。名前のまま入れると、ページが1MB増える。
    """

    def __init__(self, info: dict[str, dict]):
        self.info = info
        self.rows: list[dict] = []
        self.number: dict[str, int] = {}

    def add(self, name: str, top: list | None = None) -> int:
        if name not in self.number:
            card = self.info.get(name, {})
            self.number[name] = len(self.rows)
            self.rows.append(
                {
                    "name": name,
                    "sec": card.get("section", ""),
                    "img": _picture(card),
                    "txt": card_text(card),
                    # [デッキの番号, このカードを入れていた件数, そのデッキの全件数]。
                    # 3つめが無いと「そのデッキの何%が入れているか」が出せない
                    "top": top or [],
                }
            )
        return self.number[name]


# ------------------------------------------------------------------
# デッキ
# ------------------------------------------------------------------


def deck_faces(corpus: list[analysis.DeckEntry], info: dict[str, dict]) -> dict[str, list[str]]:
    """デッキの名前 → 顔にするカード。「○○＋△△」は2枚、ほかは1枚。"""
    groups: dict[str, list] = defaultdict(list)
    for deck in corpus:
        groups[deck.deck_name].append(deck)
    out = {}
    for name, faces in meta.main_pokemon(groups, info).items():
        pair = [part for part in re.split("[＋+]", name) if part in info]
        out[name] = pair[:2] if len(pair) > 1 else faces[:1]
    return out


def _copies(row: dict) -> int:
    """何枚入れている人が一番多いか。平均より、デッキを組むときにそのまま使える。"""
    spread = row.get("distribution") or {}
    return max(spread, key=lambda n: spread[n]) if spread else 0


def _types(decks: list[analysis.DeckEntry], rules: list[dict], cards: CardTable) -> list[list]:
    """[型の名前, 目印のカード, 件数]。人が決めた型 (deck_types.yaml) があるデッキだけ。

    前は、入れるかどうかが半々のカードで自動で分けていた。「リーリエの決心と
    夜のタンカが入っている形」のような、意味の無い分け方が多いのでやめた。
    """
    counted = Counter(meta.type_of(d.counts, rules) for d in decks)
    rows = [
        [str(rule["name"]), cards.add(next(iter(rule["cards"]))), counted[str(rule["name"])]]
        for rule in rules
        if counted[str(rule["name"])]
    ]
    rows.sort(key=lambda row: -row[2])
    return rows + [["そのほか", -1, counted["そのほか"]]] if rows and counted["そのほか"] else rows


def deck_contents(
    name: str,
    decks: list[analysis.DeckEntry],
    cards: CardTable,
    *,
    note: dict | None = None,
    names: dict[str, dict] | None = None,
    reach: dict | None = None,
    types: list[dict] | None = None,
) -> dict:
    """1つのデッキの中身。どのカードを何枚入れて、最初に何が引けるか。"""
    groups, left = [], MAX_CARDS_PER_DECK
    for label, rows in analysis.core_and_flex(analysis.adoption(decks)).items():
        rows = rows[:left]
        left -= len(rows)
        if rows:
            # [カードの番号, 一番多い枚数, 入れていたデッキの数]
            packed = [[cards.add(r["name"]), _copies(r), r["decks"]] for r in rows]
            groups.append({"label": GROUP_LABELS.get(label, label), "cards": packed})
    first = odds.startup_odds(name, [d.counts for d in decks if d.total == 60], names or {}, reach or {"始動": {}})
    return {
        "decks": len(decks),
        "note": tidy(note or {}),
        "types": _types(decks, types or [], cards),
        "groups": groups,
        "odds": [
            {
                "card": cards.add(row["card"]),
                "why": row["why"],
                "plain": [row["copies"], row["p_plain"]],
                "reach": [row["effective"], row["p_reach"]],
                "by": [[cards.add(n), copies] for n, copies in row["cards"]],
            }
            for row in first
        ],
    }


# ------------------------------------------------------------------
# 結果
# ------------------------------------------------------------------


def kind_of(record: DeckResult) -> str:
    """c1 = シティリーグ優勝、c2 = シティリーグ準優勝、g1 = ジムバトル優勝。"""
    return f"{'g' if record.event_type == EVENT_GYM else 'c'}{record.rank}"


def pick_wins(
    results: list[DeckResult], per_kind: int = WINS_PER_KIND, per_deck: int = WINS_PER_DECK
) -> list[DeckResult]:
    """ページに載せる結果。新しい順。同じ日の中では、優勝が先。

    新しいものだけにすると、流行っているデッキで埋まって、数の少ないデッキの実物が
    1つも見られなくなる。だから、種類ごとと、デッキごとの両方から取る。
    """
    rows = sorted(results, key=lambda r: (r.rank, r.store_key))
    rows.sort(key=lambda r: r.date, reverse=True)
    kinds: Counter[str] = Counter()
    decks: Counter[str] = Counter()
    out = []
    for r in rows:
        kinds[kind_of(r)] += 1
        decks[r.deck_key] += 1
        if kinds[kind_of(r)] <= per_kind or (r.deck_name and decks[r.deck_key] <= per_deck):
            out.append(r)
    return out


def build_data(
    results: list[DeckResult],
    *,
    is_sample: bool = False,
    decklists: dict[str, dict] | None = None,
    cards: dict[str, dict] | None = None,
) -> dict:
    """ページに埋め込む JSON を組み立てる。

    回数は、載せない結果も入れた全件から数える。
    decklists と cards が無ければ、結果と順位だけのページになる。
    """
    decklists, cards = decklists or {}, cards or {}
    info = best_printings(decklists, cards)
    corpus = analysis.build_corpus(results, decklists, cards)
    table = CardTable(info)

    choices = aggregate.deck_choices(results)
    number = {d["deck_key"]: i for i, d in enumerate(choices)}
    by_deck: dict[str, list] = defaultdict(list)
    for deck in corpus:
        by_deck[deck.deck_key].append(deck)

    # よく使われているカードから順に番号を付ける
    total = Counter(deck.deck_name for deck in corpus)
    key_of = {deck.deck_name: deck.deck_key for deck in corpus}
    index = analysis.card_index(corpus)
    for name, use in sorted(index.items(), key=lambda kv: (-kv[1]["decks"], kv[0])):
        top = [[number[key_of[n]], count, total[n]] for n, count in list(use["archetypes"].items())[:8]]
        table.add(name, top)

    faces = deck_faces(corpus, info)
    decks = [
        {"name": d["deck_name"], "art": [p for c in faces.get(d["deck_name"], []) if (p := _picture(info.get(c, {})))]}
        for d in choices
    ]

    notes = (load_deck_notes() or {}).get("decks") or {}
    reach, names, types = odds.load_reach(), odds.cards_by_name(cards), meta.load_types()
    inside = {}
    for i, d in enumerate(choices):
        name, mine = d["deck_name"], by_deck[d["deck_key"]]
        if len(mine) >= MIN_DECKS_FOR_CONTENTS and (i < DECKS_WITH_CONTENTS or name in notes):
            inside[i] = deck_contents(
                name, mine, table, note=notes.get(name), names=names, reach=reach, types=types.get(name)
            )

    wins, lists = [], {}
    for r in pick_wins(results):
        place = " ".join(part for part in (r.prefecture, r.store, r.league) if part)
        row = [r.date, kind_of(r), number.get(r.deck_key, -1) if r.deck_name else -1, place, r.deck_code]
        # デッキコードが無いものは、元のページを開く
        wins.append(row if r.deck_code else [*row, r.source_url])
        deck = decklists.get(r.deck_code)
        if not deck:
            continue
        counts: dict[str, int] = {}
        for card_id, copies in deck["cards"]:
            name = (cards.get(str(card_id)) or {}).get("name")
            if name:
                counts[name] = counts.get(name, 0) + copies
        # [カードの番号, 枚数, カードの番号, 枚数, …]
        lists[r.deck_code] = [n for name, copies in counts.items() for n in (table.add(name), copies)]

    now = now_jst()
    return {
        "updated": f"{now.month}月{now.day}日 {now:%H:%M}",
        "sample": is_sample,
        "base": CARD_IMAGE_BASE,
        "decks": decks,
        # 種類 → 期間 (PERIODS の順) → [デッキの番号, 優勝, 準優勝]
        "rank": {
            key: [
                [
                    [number[row["deck_key"]], row["first"], row["second"]]
                    for row in aggregate.deck_ranking([r for r in results if r.event_type == event], days=days)
                ]
                for days in PERIODS
            ]
            for key, event in (("c", EVENT_CITY), ("g", EVENT_GYM))
        },
        # [日付, 種類, デッキの番号, 場所, デッキコード]
        "wins": wins,
        "perKind": WINS_PER_KIND,
        "lists": lists,
        "inside": inside,
        "cards": table.rows,
        "ruby": load_ruby(),
    }


# ------------------------------------------------------------------
# ページ
# ------------------------------------------------------------------


# カードの画像を読み込むときもリンクを押したときも、このページのアドレスを
# 相手のサイトに伝えない。アドレスに GitHub のアカウント名が入っているため
NO_REFERRER = '<meta name="referrer" content="no-referrer">\n'

# どのページも、この形で始まる
HEAD = (
    '<!doctype html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
    '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n'
    f"{NO_REFERRER}"
)


def build_html(data: dict, *, standalone: bool = True) -> str:
    """ページのHTMLを組み立てる。

    Args:
        standalone: True なら <!doctype html> から始まる完全なHTMLを返す
            (GitHub Pages 用)。False なら body の中身だけを返す。
    """
    css = "".join((WEB_DIR / name).read_text(encoding="utf-8") for name in ("report.css", "top.css"))
    # カードの文に < があっても、スクリプトの外に出ないようにする
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    script = (WEB_DIR / "top.js").read_text(encoding="utf-8").replace("__DATA__", payload, 1)
    inner = (
        f"<style>\n{css}</style>\n{nav('index')}\n"
        '<main id="view" tabindex="-1"><noscript>このページは、JavaScriptを使います。</noscript></main>\n'
        '<nav class="tabs" id="tabs" aria-label="メニュー"></nav>\n'
        f"<script>\n{script}</script>"
    )
    if not standalone:
        return f"<title>きょうのポケカ</title>\n{inner}\n"
    return (
        HEAD
        + '<meta name="apple-mobile-web-app-capable" content="yes">\n'
        '<meta name="theme-color" content="#FFF7EC">\n'
        "<title>きょうのポケカ</title>\n</head>\n<body>\n"
        f"{inner}\n</body>\n</html>\n"
    )
