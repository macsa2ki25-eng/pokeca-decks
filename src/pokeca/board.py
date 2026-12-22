"""盤面を確かめて、カードの絵で見せるリンクにする。

    site/board.html … 盤面をカードの絵で見せるページ。Claude が答えに付ける

「次の一手は？」の相談に答えるときに使う (docs/ASK.md)。
盤面を文字だけで考えると、エネルギーやダメカンを取りちがえる。だから先に
下の形で書き、カード名・残りHP・使えるワザ・カードの文をここで確かめる。

## 書き方 (YAML)

    - title: いまの盤面
      me:
        active: スボミー
        bench: [ドロンチ A 超, ドラメシヤ B, マシマシラ 悪 30]
        hand: [ドラパルトex, ボスの指令, 基本炎エネルギー]
        prizes: 6
      foe:
        active: スボミー
        bench: [ドロンチ X 炎, ドラメシヤ Y, マシマシラ]
        hand: 5          # 枚数だけ分かるとき
        prizes: 6
      stadium: 危ない廃墟
    - title: この番のあと
      moves: [ドロンチAをドラパルトexに進化, …]
      me: …

ポケモンは「名前 しるし エネルギー ダメージ +ついているカード 状態」。名前のほかは省ける。
カードの一覧に無いカードは、名前の前に全角の ？ を付ける (絵は出ない)。
"""

from __future__ import annotations

import base64
import json
import re
from collections import Counter
from dataclasses import dataclass, field

import yaml

from src.pokeca.ask import Versions
from src.pokeca.facts import SITE_URL
from src.pokeca.site import SECTION_ORDER

TYPES = "草炎水雷超闘悪鋼"  # 基本エネルギー
STATES = ("どく", "やけど", "ねむり", "まひ", "こんらん")
POKEMON, TOOL, ENERGY = (SECTION_ORDER.index(s) for s in ("ポケモン", "ポケモンのどうぐ", "エネルギー"))


@dataclass
class Pokemon:
    card: int | str  # 版の番号。一覧に無いカードは「?名前」
    mark: str = ""  # 同じポケモンを見分ける A や X
    energy: str = ""  # 基本エネルギー。「炎超」
    damage: int = 0
    items: list[int | str] = field(default_factory=list)  # どうぐと特殊エネルギー
    state: str = ""


@dataclass
class Side:
    active: Pokemon | None = None
    bench: list[Pokemon] = field(default_factory=list)
    hand: list[int | str] | int | None = None
    prizes: int | None = None
    deck: int | None = None
    trash: list[int | str] = field(default_factory=list)


@dataclass
class Scene:
    title: str
    me: Side
    foe: Side
    stadium: int | str | None = None
    moves: list[str] = field(default_factory=list)


# ------------------------------------------------------------------
# 読む
# ------------------------------------------------------------------


def _card(word: str, versions: Versions) -> int | str:
    word = str(word).strip()
    return "?" + word[1:] if word[:1] in "?？" else versions.find(word)


def read_pokemon(text: str, versions: Versions) -> Pokemon:
    """「ドロンチ A 炎超 60 +ふうせん こんらん」"""
    words = str(text).split()
    # 「オーガポン いどのめんex」のように、空白の入る名前がある。長いほうから合わせる
    n = next(
        (
            n for n in range(len(words), 1, -1)
            if " ".join(words[:n]) in versions.by_name
        ),
        1,
    )
    out = Pokemon(_card(" ".join(words[:n]), versions))
    for word in words[n:]:
        if word in STATES:
            out.state = word
        elif re.fullmatch(r"[A-Z]", word):
            out.mark = word
        elif re.fullmatch(rf"[{TYPES}]+", word):
            out.energy += word
        elif re.fullmatch(r"\d+", word):
            out.damage = int(word)
        elif word.startswith("+"):
            out.items.append(_card(word[1:], versions))
        else:
            raise ValueError(f"「{text}」の「{word}」が読めない")
    return out


def _side(data: dict, versions: Versions) -> Side:
    hand = data.get("hand")
    return Side(
        active=read_pokemon(data["active"], versions) if data.get("active") else None,
        bench=[read_pokemon(x, versions) for x in data.get("bench") or []],
        hand=[_card(x, versions) for x in hand] if isinstance(hand, list) else hand,
        prizes=data.get("prizes"),
        deck=data.get("deck"),
        trash=[_card(x, versions) for x in data.get("trash") or []],
    )


def read(text: str, versions: Versions) -> list[Scene]:
    return [
        Scene(
            title=str(s.get("title") or "盤面"),
            me=_side(s.get("me") or {}, versions),
            foe=_side(s.get("foe") or {}, versions),
            stadium=_card(s["stadium"], versions) if s.get("stadium") else None,
            moves=[str(m) for m in s.get("moves") or []],
        )
        for s in yaml.safe_load(text)
    ]


# ------------------------------------------------------------------
# 確かめる
# ------------------------------------------------------------------


def _row(card: int | str, versions: Versions) -> dict:
    return {"id": card, "n": card[1:]} if isinstance(card, str) else versions.rows[card]


def problems(scene: Scene, versions: Versions) -> list[str]:
    """盤面としておかしいところ。写しまちがいに気づくため。"""
    out = []
    wide = scene.stadium is not None and _row(scene.stadium, versions)["n"] == "ゼロの大空洞"
    most = 8 if wide else 5  # ベンチに出せる数
    for who, side in (("自分", scene.me), ("相手", scene.foe)):
        if side.active is None:
            out.append(f"{who}のバトル場がいない")
        if len(side.bench) > most:
            out.append(f"{who}のベンチが{len(side.bench)}匹いる")
        if side.prizes is not None and not 0 <= side.prizes <= 6:
            out.append(f"{who}のサイドが{side.prizes}枚になっている")
        for p in [*([side.active] if side.active else []), *side.bench]:
            row = _row(p.card, versions)
            if row.get("s", POKEMON) != POKEMON:
                out.append(f"{who}の{row['n']}はポケモンではない")
            if p.damage % 10:
                out.append(f"{who}の{row['n']}のダメージが{p.damage}になっている")
            if row.get("h") and p.damage >= row["h"]:
                out.append(f"{who}の{row['n']}は{p.damage}ダメージできぜつしている（HP{row['h']}）")
            for item in p.items:
                if _row(item, versions).get("s", TOOL) not in (TOOL, ENERGY):
                    out.append(f"{_row(item, versions)['n']}は、ポケモンにつけるカードではない")
            if sum(_row(i, versions).get("s", ENERGY) == TOOL for i in p.items) > 1:
                out.append(f"{who}の{row['n']}に、どうぐが2枚以上ついている")
    return out


def payable(cost: str, energy: str) -> bool:
    """基本エネルギーだけで、ワザのエネルギーが足りるか。"""
    need, have = Counter(cost.replace("無", "")), Counter(energy)
    return len(energy) >= len(cost) and all(have[t] >= n for t, n in need.items())


def _about(p: Pokemon, versions: Versions) -> list[str]:
    row = _row(p.card, versions)
    items = [_row(i, versions) for i in p.items]
    left = f" 残りHP{row['h'] - p.damage}/{row['h']}" if row.get("h") else ""
    head = f"{row['n']}{p.mark}{left}"
    head += f" エネルギー{p.energy or 'なし'}"
    head += "".join(f" ＋{i['n']}" for i in items) + (f" {p.state}" if p.state else "")
    if "h" in row:
        head += f" にげる{row.get('r') or 0} 弱点{row.get('w') or 'なし'}"
    lines = [head]
    special = any(i.get("s") == ENERGY for i in items)
    lines += [f"  特性 {name}: {effect}" for name, effect in row.get("ab") or []]
    for cost, name, damage, effect in row.get("at") or []:
        state = "使える" if payable(cost, p.energy) else "特殊エネルギーしだい" if special else "エネルギー不足"
        lines.append(f"  ワザ {name}［{cost or 'なし'}］{damage} … {state}{'。' + effect if effect else ''}")
    lines += [f"  {i['n']}: {i['x']}" for i in items if i.get("x")]
    return lines


def sheet(scene: Scene, versions: Versions) -> str:
    """盤面と、出ているカードの文。手を考える前に、これを読む。"""
    out = [f"## {scene.title}", *scene.moves]
    for who, side in (("自分", scene.me), ("相手", scene.foe)):
        prizes = "?" if side.prizes is None else side.prizes
        out.append(f"\n【{who}】サイド残り{prizes}枚")
        for place, p in [("バトル場", side.active), *(("ベンチ", b) for b in side.bench)]:
            if p:
                first, *rest = _about(p, versions)
                out += [f"{place} {first}", *rest]
        if isinstance(side.hand, list):
            out.append("手札")
            for card in dict.fromkeys(side.hand):
                row = _row(card, versions)
                text = row.get("x") or "・".join(a[1] for a in row.get("at") or [])
                out.append(f"  {row['n']}×{side.hand.count(card)}{': ' + text if text else ''}")
        elif side.hand is not None:
            out.append(f"手札 {side.hand}枚")
    if scene.stadium is not None:
        row = _row(scene.stadium, versions)
        out.append(f"\nスタジアム {row['n']}: {row.get('x') or ''}")
    return "\n".join(out)


# ------------------------------------------------------------------
# リンクにする
# ------------------------------------------------------------------


def packed(scenes: list[Scene], versions: Versions, *, title: str = "") -> dict:
    """web/board.js が読む形。"""

    def ident(card: int | str) -> str:
        return card[1:] if isinstance(card, str) else versions.rows[card]["id"]

    def pokemon(p: Pokemon) -> list:
        return [ident(p.card), p.mark, p.energy, p.damage, [ident(i) for i in p.items], p.state]

    def half(side: Side) -> dict:
        out = {
            "a": pokemon(side.active) if side.active else None,
            "b": [pokemon(p) for p in side.bench],
            "h": [ident(c) for c in side.hand] if isinstance(side.hand, list) else side.hand,
            "p": side.prizes, "k": side.deck, "x": [ident(c) for c in side.trash],
        }
        return {k: v for k, v in out.items() if v not in (None, [])}

    return {
        "t": title or "次の一手",
        "s": [
            {
                k: v for k, v in {
                    "t": s.title, "v": s.moves, "m": half(s.me), "f": half(s.foe),
                    "s": ident(s.stadium) if s.stadium is not None else None,
                }.items() if v not in (None, [])
            }
            for s in scenes
        ],
    }


# アドレスに盤面が無いまま board.html を開いたときに見せる。60枚の数も合わせてある
SAMPLE = """
- title: いまの盤面
  me:
    active: スボミー
    bench: [ドロンチ A 超, ドラメシヤ B, マシマシラ 悪]
    hand: [ドラパルトex, ボスの指令, 基本炎エネルギー]
    prizes: 6
    deck: 38
    trash: [なかよしポフィン, ハイパーボール, ハイパーボール, ポケパッド, リーリエの決心, 夜のタンカ]
  foe:
    active: スボミー 10
    bench: [ドロンチ X 炎, ドラメシヤ Y, マシマシラ]
    hand: 5
    prizes: 6
    deck: 40
    trash: [なかよしポフィン, なかよしポフィン, リーリエの決心]
- title: この番のあと
  moves:
    - ドロンチAの「ていさつしれい」で1枚引く（進化する前に使う）
    - ドロンチAに炎エネルギーをつけて、ドラパルトexに進化
    - ボスの指令で、エネルギーのついたドロンチXをバトル場に呼ぶ
    - スボミーをにげて（エネルギー0個）、ドラパルトexを前に出す
    - ファントムダイブ。200でドロンチXを倒す。ダメカンは、残り20のスボミーに2個、ドラメシヤYに4個
    - サイドを2枚取る。相手はマシマシラを前に出した、とします
  me:
    active: ドラパルトex A 超炎
    bench: [スボミー, ドラメシヤ B, マシマシラ 悪]
    hand: 3
    prizes: 4
    deck: 37
    trash: [なかよしポフィン, ハイパーボール, ハイパーボール, ポケパッド, リーリエの決心, 夜のタンカ, ボスの指令]
  foe:
    active: マシマシラ
    bench: [ドラメシヤ Y 40]
    hand: 5
    prizes: 6
    deck: 40
    trash: [なかよしポフィン, なかよしポフィン, リーリエの決心, ドロンチ, ドラメシヤ, 基本炎エネルギー, スボミー]
"""


def sample(versions: Versions) -> dict | None:
    """見本の盤面。使っているカードが一覧から消えたら、出さない。"""
    try:
        return packed(read(SAMPLE, versions), versions, title="盤面の見本")
    except ValueError:
        return None


def link(scenes: list[Scene], versions: Versions, *, title: str = "") -> str:
    """盤面を絵で見せるページのアドレス。中身はすべてアドレスに入っていて、どこにも保存されない。"""
    data = json.dumps(packed(scenes, versions, title=title), ensure_ascii=False, separators=(",", ":"))
    code = base64.urlsafe_b64encode(data.encode("utf-8")).decode("ascii").rstrip("=")
    return f"{SITE_URL}board.html#b={code}"
