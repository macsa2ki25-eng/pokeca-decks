"""週報と相談のテストで使う、小さなカードとデッキ。

本物のデータは毎日変わるので使わない。変わった日にテストが止まると、
毎朝の更新まで一緒に止まってしまう。
"""

from __future__ import annotations

from src.pokeca.models import DeckResult
from src.pokeca.site import CARD_IMAGE_PREFIX as IMAGE  # 公式のデッキページに書かれている形のまま


def mon(name, stage="たね", hp=70, kind="竜", *, weak="", ab=(), at=(("無", "たたく", "10", ""),), set_="M5"):
    return {
        "name": name, "section": "ポケモン", "stage": stage, "hp": hp, "type": kind,
        "weakness": weak, "retreat": 1, "set": set_, "image": f"{IMAGE}{set_}/{name}.jpg",
        "abilities": [{"name": n, "cost": [], "damage": "", "effect": t} for n, t in ab],
        "attacks": [{"name": n, "cost": list(c), "damage": d, "effect": t} for c, n, d, t in at],
    }


def other(name, section, text="", set_="M5", **more):
    return {
        "name": name, "section": section, "text": text, "set": set_,
        "image": f"{IMAGE}{set_}/{name}.jpg", "abilities": [], "attacks": [], **more,
    }


CARDS = {
    "1": mon("ドラメシヤ"),
    "2": mon("ドロンチ", "1\xa0進化", 90, ab=[("ていさつしれい", "山札を上から2枚見る。")]),
    "3": mon("ドラパルトex", "2\xa0進化", 320, at=[("炎超", "ファントムダイブ", "200", "ダメカン6個を、ベンチにのせる。")]),
    "4": mon("マシマシラ", hp=110, kind="超", weak="悪×2"),
    "5": mon("タケルライコex", hp=240, kind="竜", at=[("雷闘", "きょくらいごう", "70×", "")]),
    "6": mon("ニャースex", hp=170, kind="無", weak="闘×2"),
    "7": mon("リオル", hp=80, kind="闘", weak="超×2"),
    "8": mon("リオル", hp=60, kind="闘", weak="超×2", at=[("闘", "けたぐり", "20", "")]),
    "9": mon("ユキメノコ", "1\xa0進化", 90, "水", weak="鋼×2"),
    # 同じカードが刷り直されたもの
    "11": mon("ドラメシヤ", set_="M2a"),
    "20": other("ハイパーボール", "グッズ", "手札を2枚トラッシュ。ポケモンを1枚選ぶ。"),
    "21": other("なかよしポフィン", "グッズ", "HPが70以下のたねポケモンを2枚まで選ぶ。"),
    "22": other("ポケパッド", "グッズ", "ルールを持たないポケモンを1枚選ぶ。"),
    "23": other("クラッシュハンマー", "グッズ", "コインを投げる。"),
    "24": other("夜のタンカ", "グッズ", "トラッシュから1枚選ぶ。"),
    "25": other("アンフェアスタンプ", "グッズ", "手札を山札にもどす。", set_="ACE", number="SPEC"),
    "30": other("ボスの指令", "サポート", "相手のベンチを入れ替える。"),
    "31": other("リーリエの決心", "サポート", "山札を6枚引く。"),
    "40": other("危ない廃墟", "スタジアム", "ダメカンを2個のせる。"),
    "50": other("基本炎エネルギー", "エネルギー"),
    "51": other("基本超エネルギー", "エネルギー"),
}
ID = {c["name"]: i for i, c in reversed(CARDS.items())}

HAMMER = {
    "ドラメシヤ": 4, "ドロンチ": 4, "ドラパルトex": 3, "マシマシラ": 2, "ニャースex": 1,
    "ハイパーボール": 4, "なかよしポフィン": 4, "ポケパッド": 4, "クラッシュハンマー": 4,
    "夜のタンカ": 3, "アンフェアスタンプ": 1, "ボスの指令": 4, "リーリエの決心": 4, "危ない廃墟": 4,
    "基本炎エネルギー": 8, "基本超エネルギー": 6,
}
PLAIN = {**{k: v for k, v in HAMMER.items() if k != "クラッシュハンマー"}, "基本炎エネルギー": 12}
RAGING = {
    "タケルライコex": 4, "ニャースex": 4, "リオル": 4, "ハイパーボール": 4, "夜のタンカ": 4,
    "ボスの指令": 4, "リーリエの決心": 4, "基本炎エネルギー": 32,
}


class League:
    """結果と60枚を1件ずつ積み上げる。"""

    def __init__(self):
        self.results: list[DeckResult] = []
        self.decklists: dict[str, dict] = {}

    def add(self, date, name, counts, rank=1, store="", event="city", pref="東京"):
        code = f"code{len(self.results):03d}"
        self.results.append(
            DeckResult(
                date=date, store=store, rank=rank, deck_name=name, event_type=event,
                prefecture=pref, deck_code=code, source="pokecabook",
            )
        )
        self.decklists[code] = {"cards": [[ID[n], k] for n, k in counts.items() if k]}
        return code

    def final(self, date, store, winner, loser):
        """1つの会場の優勝と準優勝。winner / loser は (名前, 60枚)。"""
        return self.add(date, *winner, 1, store), self.add(date, *loser, 2, store)
