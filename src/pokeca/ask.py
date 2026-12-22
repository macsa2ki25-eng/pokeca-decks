"""Claudeへの相談の、入口と道具。

    site/consult.html      … 相談ページ (claude.ai の上にある) への入口
    site/deck.html         … 60枚をカードの絵で見せるページ。Claude が答えに付ける
    site/board.html        … 盤面をカードの絵で見せるページ。中身は board.py で作る
    site/data/cards.json   … カードの中身 (公式の文)

相談ページは「書いて、Claudeに送る」だけ。考えるのも調べるのも Claude がする。
答え方は docs/ASK.md にある。

ここに置く道具は、Claude が答えを出す前に使うもの。60枚あるか、同じ名前が
5枚以上ないか、エーススペックが2枚ないかは、頭で数えるとまちがえるので計算で確かめる。

## 同じ名前のカード

ポケモンは、同じ名前でもワザがまるで違うカードがある (バチュル、リオルなど)。
ワザと特性が同じものを1つの「版」としてまとめ、デッキは版の番号で持つ。
トレーナーズとエネルギーは、同じ名前なら同じカードとして扱う。
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from collections import Counter, defaultdict
from urllib.parse import quote

from src.pokeca import meta, odds, report
from src.pokeca.cardstore import has_text_gap
from src.pokeca.facts import SITE_URL
from src.pokeca.site import ASK_URL, CARD_BACK, CARD_IMAGE_BASE, CARD_IMAGE_PREFIX, SECTION_ORDER


# ------------------------------------------------------------------
# カードの版
# ------------------------------------------------------------------


def _signature(card: dict) -> tuple:
    if card.get("section") != "ポケモン":
        return (card["name"],)
    # 効果の文は、同じカードでも刷られた時期で言い回しが少し違う。
    # ワザの名前・エネルギー・ダメージが同じなら同じカードとみなす
    return (
        card["name"],
        card.get("hp"),
        card.get("type"),
        tuple(
            (a["name"], "".join(a.get("cost") or []), a.get("damage") or "")
            for a in card.get("attacks") or []
        ),
        tuple(a["name"] for a in card.get("abilities") or []),
    )


class Versions:
    """カードID → 版の番号。版ごとに、代表にするカードを1つ選ぶ。"""

    def __init__(self, cards: dict[str, dict], decklists: dict[str, dict]):
        used: Counter[str] = Counter()
        for deck in decklists.values():
            for card_id, _ in deck["cards"]:
                used[str(card_id)] += 1
        groups: dict[tuple, list[str]] = defaultdict(list)
        for card_id, card in cards.items():
            if card.get("name") and card.get("section") in SECTION_ORDER:
                groups[_signature(card)].append(card_id)

        rows = []
        for ids in groups.values():
            # 一番使われているものを代表に。文に抜けがあるものは後回し
            ids.sort(key=lambda i: (has_text_gap(cards[i]), -used[i], -int(i)))
            rows.append((ids, sum(used[i] for i in ids)))
        rows.sort(key=lambda r: (-r[1], cards[r[0][0]]["name"], r[0][0]))

        self.rows: list[dict] = []
        self.index: dict[str, int] = {}
        self.by_name: dict[str, list[int]] = defaultdict(list)
        for number, (ids, _) in enumerate(rows):
            for card_id in ids:
                self.index[card_id] = number
            self.by_name[cards[ids[0]]["name"]].append(number)
            self.rows.append(self._row(ids, cards))

    @staticmethod
    def _row(ids: list[str], cards: dict[str, dict]) -> dict:
        card = cards[ids[0]]
        image = card.get("image") or ""
        row: dict = {
            "id": ids[0],
            "n": card["name"],
            "s": SECTION_ORDER.index(card["section"]),
        }
        if image.startswith(CARD_IMAGE_PREFIX):
            row["i"] = image[len(CARD_IMAGE_PREFIX):]
        if len(ids) > 1:
            row["ids"] = ids[1:]
        if card["section"] == "ポケモン":
            row["e"] = meta._stage_number(card)
            row["h"] = card.get("hp") or 0
            row["t"] = card.get("type") or ""
            row["w"] = card.get("weakness") or ""
            row["r"] = card.get("retreat") or 0
            if card.get("abilities"):
                row["ab"] = [[a["name"], a.get("effect") or ""] for a in card["abilities"]]
            if card.get("attacks"):
                row["at"] = [
                    ["".join(a.get("cost") or []), a["name"], a.get("damage") or "", a.get("effect") or ""]
                    for a in card["attacks"]
                ]
        if card.get("text"):
            row["x"] = card["text"]
        if any(odds.is_ace_spec(cards[i]) for i in ids):
            row["ace"] = 1
        return row

    def name(self, number: int) -> str:
        return self.rows[number]["n"]

    def find(self, word: str) -> int:
        """カードの名前か公式のカードIDから、版の番号を引く。

        名前が同じでワザのちがうカードがあるときは、一番使われているもの。
        ほかの版にしたいときは、カードIDで書く。
        """
        word = word.strip()
        if word in self.index:
            return self.index[word]
        if word in self.by_name:
            return self.by_name[word][0]
        near = difflib.get_close_matches(word, list(self.by_name), n=3, cutoff=0.5)
        raise ValueError(f"「{word}」というカードは無い" + (f"（{'、'.join(near)}？）" if near else ""))


# ------------------------------------------------------------------
# 60枚を組みかえて、確かめる
# ------------------------------------------------------------------


def read_line(line: str, versions: Versions) -> tuple[int, int]:
    """「クラッシュハンマー 3」「ユキワラシ×2」「48970 2」。枚数が無ければ1枚。"""
    # 名前の終わりが ex のカードが多い。「x」は、前に空白があるときだけ「かける」と読む
    m = re.fullmatch(r"\s*[-・]?\s*(.+?)(?:\s*×\s*|\s+[xX]?\s*)(\d{1,2})\s*枚?\s*", line)
    word, count = (m[1], int(m[2])) if m else (line.strip(" -・"), 1)
    return versions.find(word), count


def numbered(entries: list, versions: Versions) -> Counter[int]:
    """[[カードID, 枚数], ...] を {版の番号: 枚数} にする。並び順は公式のデッキのまま。"""
    out: Counter[int] = Counter()
    for card_id, count in entries:
        out[versions.index[str(card_id)]] += count
    return out


def swap(
    deck: Counter[int], out: list[tuple[int, int]], into: list[tuple[int, int]], versions: Versions
) -> Counter[int]:
    """抜いて、入れる。入っていないカードは抜けない。"""
    new = Counter(deck)
    for number, count in out:
        if new[number] < count:
            raise ValueError(f"{versions.name(number)}は{new[number]}枚しか入っていない")
        new[number] -= count
    for number, count in into:
        new[number] += count
    return +new


def problems(deck: Counter[int], versions: Versions) -> list[str]:
    """デッキの決まりに合わないところ。"""
    out = []
    total = sum(deck.values())
    if total != 60:
        out.append(f"{total}枚ある（60枚にする）")
    names: Counter[str] = Counter()
    for number, count in deck.items():
        names[versions.name(number)] += count
    for name, count in names.items():
        if count > 4 and not name.startswith("基本"):
            out.append(f"{name}が{count}枚ある（4枚まで）")
    aces = [(versions.name(n), k) for n, k in deck.items() if versions.rows[n].get("ace")]
    if sum(k for _, k in aces) > 1:
        out.append(f"エーススペックが2枚以上ある（{'、'.join(f'{n}×{k}' for n, k in aces)}）")
    if not any(versions.rows[n]["s"] == 0 and versions.rows[n].get("e") == 0 for n in deck):
        out.append("たねポケモンが無い")
    return out


def link(
    deck: Counter[int], versions: Versions, *, title: str = "",
    out: list[tuple[int, int]] = (), into: list[tuple[int, int]] = (), unseen: set[str] = frozenset(),
) -> str:
    """60枚を絵で見せるページのアドレス。中身はすべてアドレスに入っている。

    unseen は、まだだれも入賞していなくて data/cards.json に無いカードのID。
    絵と名前が出せるように、アドレスに一緒に入れる。
    """

    def packed(pairs) -> str:
        return "-".join(f"{versions.rows[n]['id']}.{k}" for n, k in pairs)

    rows = [versions.rows[n] for n in dict.fromkeys([*deck, *(n for n, _ in out)])]
    extra = [[r["id"], r["s"], r["n"], r.get("i", "")] for r in rows if r["id"] in unseen]
    parts = [
        ("d", packed(deck.items())), ("o", packed(out)), ("i", packed(into)), ("t", quote(title)),
        ("x", quote(json.dumps(extra, ensure_ascii=False, separators=(",", ":"))) if extra else ""),
    ]
    return f"{SITE_URL}deck.html#" + "&".join(f"{k}={v}" for k, v in parts if v)


# ------------------------------------------------------------------
# ページ
# ------------------------------------------------------------------

# 前に渡したリンク (consult.html#code=…) は、公式のレシピへ送る
CONSULT = """<h1 class="title">Claudeに相談</h1>
<p>聞きたいことを書いて送ると、Claudeが答えます。</p>
<p><a class="button" href="__ASK__">相談のページを開く</a></p>"""
CONSULT_SCRIPT = """const code = /(?:^#|&)code=([A-Za-z0-9-]{8,40})(?:&|$)/.exec(location.hash);
if (code) location.replace("https://www.pokemon-card.com/deck/confirm.html/deckID/" + code[1] + "/");"""

FOOTER = (
    '<footer>カードの画像は<a href="https://www.pokemon-card.com/" target="_blank" rel="noopener">公式サイト</a>のものです。'
    "家族用の個人的なまとめで、公式とは関係ありません。</footer>"
)
DECK = """<h1 class="title" id="title">デッキ</h1>
<p class="hint" id="total">読み込んでいます</p>
<div id="swap"></div>
<div id="list"></div>
"""
BOARD = """<h1 class="title" id="title">盤面</h1>
<div id="scenes">読み込んでいます</div>
<dialog id="zoom" aria-label="カード"></dialog>
"""


def build(decklists: dict[str, dict], cards: dict[str, dict]) -> dict[str, str]:
    """{site/ からの道: 中身}"""
    from src.pokeca import board  # board はこのファイルの Versions を使う。上で読むと輪になる

    versions = Versions(cards, decklists)
    data = json.dumps({"base": CARD_IMAGE_BASE, "cards": versions.rows}, ensure_ascii=False, separators=(",", ":"))
    # 中身が変わったときだけ新しい道にする。古い控えを読まれないように
    mark = hashlib.md5(data.encode("utf-8")).hexdigest()[:10]
    sections = json.dumps(list(SECTION_ORDER), ensure_ascii=False)

    sample = json.dumps(board.sample(versions), ensure_ascii=False, separators=(",", ":"))

    def drawn(title: str, body: str, script: str, more: str = "") -> str:
        """カードの材料を読み込んで、アドレスの中身を絵にするページ。"""
        parts = [(report.WEB_DIR / name).read_text(encoding="utf-8") for name in ("cards.js", script)]
        head = f'const CARDS = "data/cards.json?v={mark}", SECTIONS = {sections}, BACK = "{CARD_BACK}";'
        return report.page(title, "", body + FOOTER, script="\n".join(filter(None, [head, more, *parts])))

    return {
        "data/cards.json": data,
        "consult.html": report.page(
            "Claudeに相談", "consult", CONSULT.replace("__ASK__", ASK_URL), script=CONSULT_SCRIPT
        ),
        "deck.html": drawn("デッキ", DECK, "deck.js"),
        "board.html": drawn("盤面", BOARD, "board.js", f"const SAMPLE = {sample};"),
    }
