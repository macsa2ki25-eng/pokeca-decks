"""カードの絵と、名前から引くための台帳。週報 (report.py) と分析 (study.py) の部品。

絵は公式サイトのものを、その場で読み込む。サイトには置かない。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from html import escape as e
from urllib.parse import quote

from src.pokeca import meta
from src.pokeca.meta import Deck
from src.pokeca.site import CARD_IMAGE_BASE, CARD_IMAGE_PREFIX, tidy

IMG = 'alt="" loading="lazy" decoding="async"'


@dataclass
class Pictures:
    """カード名とデッキ名から、公式のカード画像とHPを引く。"""

    of_card: dict[str, str] = field(default_factory=dict)
    of_deck: dict[str, str] = field(default_factory=dict)
    ids: dict[str, str] = field(default_factory=dict)  # 名前 → カードID
    hp: dict[str, int] = field(default_factory=dict)  # 名前 → HP
    # デッキコード → [(枚数, HP, 特性があるか)]。ポケモンだけ
    mons: dict[str, list[tuple[int, int, bool]]] = field(default_factory=dict)

    @classmethod
    def load(cls, decks: list[Deck], decklists: dict[str, dict], cards: dict[str, dict]) -> Pictures:
        """同じ名前のカードが何種類もあるときは、一番使われているものにする。"""
        used: Counter[str] = Counter()
        for deck in decklists.values():
            for card_id, count in deck["cards"]:
                used[str(card_id)] += count
        best: dict[str, tuple[int, str]] = {}
        for card_id, card in cards.items():
            name, image = card.get("name") or "", card.get("image") or ""
            if not name or not image.startswith(CARD_IMAGE_PREFIX):
                continue
            if name not in best or used[card_id] > best[name][0]:
                best[name] = (used[card_id], card_id)
        ids = {name: card_id for name, (_, card_id) in best.items()}
        info = {name: cards[card_id] for name, card_id in ids.items()}
        of_card = {
            name: CARD_IMAGE_BASE + quote(card["image"][len(CARD_IMAGE_PREFIX):]) for name, card in info.items()
        }

        groups: dict[str, list[Deck]] = defaultdict(list)
        for d in decks:
            groups[d.family].append(d)
        of_deck = {
            family: of_card[names[0]]
            for family, names in meta.main_pokemon(groups, info).items()
            if names and names[0] in of_card
        }
        mons = {
            d.code: [
                (count, int(card.get("hp") or 0), bool(card.get("abilities")))
                for card_id, count in decklists[d.code]["cards"]
                if (card := cards.get(str(card_id))) and card.get("section") == "ポケモン"
            ]
            for d in decks
        }
        hp = {name: int(card["hp"]) for name, card in info.items() if card.get("hp")}
        return cls(of_card, of_deck, ids, hp, mons)

    def art(self, url: str) -> str:
        """カードの絵のところだけを切り抜く。読めなければ、色だけが残る。"""
        inner = f'<img src="{e(url)}" {IMG} onerror="this.remove()">' if url else ""
        return f'<span class="art">{inner}</span>'

    def deck_art(self, family: str) -> str:
        return self.art(self.of_deck.get(family, ""))

    def whole(self, name: str, count: int) -> str:
        """カード1枚をまるごと。下に名前と枚数。"""
        url = self.of_card.get(name)
        image = f'<img src="{e(url)}" {IMG} onerror="this.remove()">' if url else ""
        return f"<li>{image}<span>{e(name)}</span><b>×{count}</b></li>"

    def image(self, name: str) -> str:
        """カードの絵。読めないときは名前を出す。"""
        url = self.of_card.get(name)
        if not url:
            return e(name)
        # 名前は alt にあるものを使う。スクリプトの中に名前を書くと、記号があったときにこわれる
        return (
            f'<img src="{e(url)}" alt="{e(name)}" loading="lazy" decoding="async"'
            ' onerror="this.replaceWith(this.alt)">'
        )

    def small(self, name: str, count: int = 0) -> str:
        """小さなカード。押すと、公式のカードの説明が開く。"""
        inside = self.image(name) + (f"<b>{count}</b>" if count else "")
        if name not in self.ids:
            return f'<span class="small">{inside}</span>'
        link = f"https://www.pokemon-card.com/card-search/details.php/card/{self.ids[name]}/regu/all"
        return f'<a class="small" href="{link}" target="_blank" rel="noopener">{inside}</a>'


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
