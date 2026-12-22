"""muse が見つけてきた話を受け取って、数字で確かめる。

役割分担 (docs/MUSE.md):

    muse    … note・動画・海外サイトを巡回して、見つけた話を短く書く
    ここ    … その話が、このサイトの入賞データと合っているかを計算する

muse には「増えている」かどうかの判断をさせない。最初の週報には
「ミアレシティが24%から43%に急増」とあったが、件数が書かれておらず、
このサイトで数えると 2/11 → 3/17 → 2/10 で、増えたとは言えなかった。
話を集めるのと、それが本当かを確かめるのは、別の仕事として分ける。

置き場所は ``data/pokeca/scout/*.yaml``。形が崩れているものは
載せずに理由を出す (ページ作りは止めない)。
"""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

import yaml

from src.pokeca import meta
from src.pokeca.models import EVENT_CITY
from src.pokeca.stats import fisher
from src.pokeca.store import POKECA_DIR

SCOUT_DIR = POKECA_DIR / "scout"
READINGS_DIR = POKECA_DIR / "readings"

# 記事の文を写さず自分の言葉で書かせるための上限。
# 長く書けるようにすると、本文の貼り付けになりやすい
MAX_CLAIM = 80
MAX_WHY = 80

EXPECT = ("up", "down", "new", "none")


@dataclass(frozen=True)
class Note:
    week: str  # 対象の週 (月曜日)
    claim: str
    card: str = ""
    deck: str = ""
    expect: str = "none"  # up=増えそう / down=減りそう / new=まだ誰も入賞していない工夫
    why: str = ""
    source_title: str = ""
    source_url: str = ""
    source_date: str = ""
    lang: str = "ja"
    by: str = "muse"
    # このサイトの入賞デッキに一度も出てきていない名前。
    # 本当に新しい工夫ほどここに入るので、載せないのではなく印を付ける
    unseen: tuple[str, ...] = ()


@dataclass
class Check:
    verdict: str  # 合っている / 逆 / まだ / 不明
    label: str
    what: str = ""
    history: list[tuple[int, int]] | None = None
    found: list[meta.Deck] = field(default_factory=list)  # その工夫で入賞した60枚


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _find(name: str, known: list[str]) -> str:
    """表記ゆれを吸収して、このサイトでの名前に直す。無ければ空。"""
    if not name:
        return ""
    table = {_plain(k).replace(" ", "").lower(): k for k in known}
    return table.get(_plain(name).replace(" ", "").lower(), "")


def _suggest(name: str, known: list[str]) -> str:
    near = difflib.get_close_matches(name, known, n=3, cutoff=0.4)
    return f"近い名前: {'、'.join(near)}" if near else ""


def _iso(value) -> str:
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        return ""


def read_note(
    raw: dict, *, week: str, by: str, cards: list[str], decks: list[str], today: str
) -> tuple[Note | None, list[str]]:
    """1件ぶんを読む。

    Returns:
        (載せるもの, 伝えること)。載せられないときは None と、直してほしいこと。
        名前がこのサイトに無いだけなら載せて、「確認:」で始まる一言を付ける
    """
    problems: list[str] = []
    asks: list[str] = []
    unseen: list[str] = []
    if not isinstance(raw, dict):
        return None, ["1件ずつ「- card: …」の形で書く"]

    claim, why = _plain(raw.get("claim")), _plain(raw.get("why"))
    if not claim:
        problems.append("claim (どんな話か) が無い")
    if len(claim) > MAX_CLAIM:
        problems.append(f"claim が{len(claim)}字ある。{MAX_CLAIM}字までに、自分の言葉で短く")
    if len(why) > MAX_WHY:
        problems.append(f"why が{len(why)}字ある。{MAX_WHY}字まで")

    names = {"card": "", "deck": ""}
    for key, known in (("card", cards), ("deck", decks)):
        if isinstance(raw.get(key), (list, dict)):
            problems.append(f"{key} は1件に1つだけ。2つあるなら、2件に分けて書く")
            continue
        name = _plain(raw.get(key))
        if not name:
            continue
        names[key] = _find(name, known) or name
        if not _find(name, known):
            unseen.append(name)
            asks.append(
                f"確認: {key}「{name}」は、このサイトの入賞デッキにまだ出ていない。"
                f"正式な名前か確かめる。{_suggest(name, known)}"
            )

    expect = str(raw.get("expect") or "none")
    if expect not in EXPECT:
        problems.append(f"expect は {' / '.join(EXPECT)} のどれか")

    source = raw.get("source") or {}
    if not isinstance(source, dict):
        source = {}
    url = str(source.get("url") or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        problems.append("source の url が無い。出典を開けない話は載せない")
    source_date = _iso(source.get("date")) if source.get("date") else ""
    if source.get("date") and not source_date:
        problems.append("source の date は 2026-12-20 の形")
    if source_date and source_date > today:
        problems.append("source の date が未来になっている")

    if problems:
        return None, problems
    return (
        Note(
            week=week, claim=claim, card=names["card"], deck=names["deck"],
            expect=expect, why=why,
            source_title=_plain(source.get("title")) or parsed.netloc,
            source_url=url, source_date=source_date,
            lang=str(source.get("lang") or "ja"), by=by, unseen=tuple(unseen),
        ),
        asks,
    )


_TEXT_LINE = re.compile(
    r"^(\s*(?:-\s+)?(?:card|deck|expect|claim|why|title|url|lang|by))\s*[:：]\s*(\S.*?)\s*$"
)


def _reads_alone(value: str) -> bool:
    """その値だけなら、1つの言葉や文として読めるか。"""
    try:
        found = yaml.safe_load(f"x: {value}")
    except yaml.YAMLError:
        return False
    return isinstance(found, dict) and not isinstance(found["x"], (dict, list, type(None)))


def read_yaml(text: str):
    """YAMLを読む。読めなければ、文を引用符で囲んで一度だけ読み直す。

    文の中に「: 」があったり、「[」や「"」で始まったりすると、YAML としては読めない。
    文章を書けば普通に起きることなので、1か所のために全部を落とさない。
    """
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError:
        lines = []
        for line in text.splitlines():
            hit = _TEXT_LINE.match(line)
            if line.strip().startswith("```"):
                line = ""  # 行番号がずれないよう、消さずに空ける
            elif hit and not _reads_alone(hit[2]):
                line = f"{hit[1]}: {json.dumps(hit[2], ensure_ascii=False)}"
            lines.append(line)
        return yaml.safe_load("\n".join(lines))


def load(
    cards: list[str], decks: list[str], *, today: str, folder: Path | None = None
) -> tuple[list[Note], list[str]]:
    """置いてある全部を読む。

    Returns:
        (載せられるもの, 伝えること (「ファイル名 3件目: …」の形))。
        「確認:」が付いたものは載っている。付いていないものは載せていない
    """
    folder = folder or SCOUT_DIR
    notes: list[Note] = []
    problems: list[str] = []
    if not folder.exists():
        return notes, problems
    for path in sorted([*folder.glob("*.yaml"), *folder.glob("*.yml")]):
        try:
            data = read_yaml(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            where = f"{mark.line + 1}行目のあたり。" if mark else ""
            problems.append(
                f"{path.name}: YAMLとして読めない。{where}"
                '字下げは半角の空白で、docs/MUSE.md の例にそろえる。文は " で囲む'
            )
            continue
        if not isinstance(data, dict):
            problems.append(f"{path.name}: week と notes を持つ形で書く")
            continue
        week = _iso(data.get("week"))
        if not week or date.fromisoformat(week).weekday() != 0:
            problems.append(f"{path.name}: week は対象の週の月曜日 (例 2026-12-21)")
            continue
        if week > today:
            problems.append(f"{path.name}: week の {week} は、まだ来ていない週")
            continue
        raws = data.get("notes") or []
        if not isinstance(raws, list):
            problems.append(f"{path.name}: notes の下に「- card: …」を1件ずつ並べる")
            continue
        if raws and (date.fromisoformat(week) + timedelta(days=7)).isoformat() > today:
            problems.append(
                f"{path.name}: 確認: {week} の週はまだ終わっていない。"
                "終わったばかりの週の話なら、week を1つ前の月曜日にする"
            )
        by = _plain(data.get("by")) or "muse"
        for i, raw in enumerate(raws, start=1):
            note, bad = read_note(
                raw, week=week, by=by, cards=cards, decks=decks, today=today
            )
            if note:
                notes.append(note)
            problems.extend(f"{path.name} {i}件目: {text}" for text in bad)
    return notes, problems


def known_names(results, cards: dict[str, dict]) -> tuple[list[str], list[str]]:
    """(公式のカード名, このサイトのデッキ名)。"""
    names = sorted({c["name"] for c in cards.values() if c.get("name")})
    decks = sorted({meta.family_of(r.deck_name) for r in results if r.deck_name})
    return names, decks


# ------------------------------------------------------------------
# 数字で確かめる
# ------------------------------------------------------------------


def _has(deck: meta.Deck, note: Note) -> bool:
    """話に出てきたカードやデッキに当てはまるか。"""
    if note.card:
        return (not note.deck or deck.family == note.deck) and note.card in deck.counts
    return deck.family == note.deck


def _debut(note: Note, week: meta.Week, history: list[tuple[int, int]]) -> Check:
    """まだ見ない工夫だという話。今シーズン、もう入賞していないかを調べる。

    この環境だけを見て「まだ1件も入賞していない」と書いたことがあった。
    実際は、しんかジャマー入りのドラパルトexが前の環境のシティで優勝していた。
    前の環境と、結果が先に出やすいジムバトルまで見る。
    """
    here = [d for d in [*week.before, *week.decks] if _has(d, note)]
    codes = {d.code for d in here}
    past = [d for d in week.earlier if _has(d, note) and d.code not in codes]
    gym = [d for d in week.gym if _has(d, note)]
    found = sorted([*here, *past, *gym], key=lambda d: d.date, reverse=True)
    found.sort(key=lambda d: (d.event != EVENT_CITY, d.rank))
    if here:
        verdict, label = "合っている", f"この環境で{len(here)}件が入賞"
    elif past:
        verdict, label = "合っている", f"前の環境で{len(past)}件が入賞していた"
    elif gym:
        verdict, label = "まだ", f"シティではまだ。ジムバトルで{len(gym)}件が優勝"
    else:
        verdict, label = "まだ", "今シーズンまだ1件も入賞していない"
    return Check(verdict, label, _what(note), history, found[:3])


def _count(decks: list[meta.Deck], note: Note) -> tuple[int, int]:
    """(当てはまる件数, 分母)。"""
    if note.card:
        pool = [d for d in decks if not note.deck or d.family == note.deck]
        return sum(1 for d in pool if note.card in d.counts), len(pool)
    return sum(1 for d in decks if d.family == note.deck), len(decks)


def about(note: Note) -> str:
    """何についての話か。「ドータクン・ドラパルトex」"""
    return "・".join(x for x in (note.card, note.deck) if x) or "全体"


def _what(note: Note) -> str:
    if note.card and note.deck:
        return f"{note.deck}の中の{note.card}"
    return note.card or f"{note.deck}の割合"


def _judge(note: Note, now: tuple[int, int], before: tuple[int, int]) -> tuple[str, str]:
    """「増えそう」「減りそう」という話が、数字と合っているか。"""
    if now[1] < meta.MIN_NOW or before[1] < meta.MIN_BEFORE:
        return "不明", "件数が少なくて分からない"
    gap = now[0] / now[1] - before[0] / before[1]
    if fisher(now[0], now[1], before[0], before[1]) >= 0.05:
        return "まだ", "数字にはまだ出ていない"
    if (gap > 0) == (note.expect == "up"):
        return "合っている", f"数字でも{'増えて' if gap > 0 else '減って'}いる"
    return "逆", f"数字は逆に{'増えて' if gap > 0 else '減って'}いる"


def check(note: Note, week: meta.Week) -> Check:
    """その週までの入賞データと照らし合わせる。"""
    if not note.card and not note.deck:
        return Check("不明", "数字では確かめられない話")
    if note.unseen:
        return Check("まだ", "このサイトの入賞デッキにはまだ出ていない", "・".join(note.unseen))
    history = [_count(g, note) for g in week.by_week()]
    what = _what(note)
    if note.expect == "new":
        return _debut(note, week, history)
    if note.expect == "none":
        return Check("不明", "数字を並べておく", what, history)
    if not week.before:
        return Check("不明", "環境の1週目なので比べられない", what, history)
    verdict, label = _judge(note, _count(week.decks, note), _count(week.before, note))
    return Check(verdict, label, what, history)


def follow(note: Note, week: meta.Week) -> Check | None:
    """前に集めた話が、そのあと本当になったか。

    話が出た週までと、それより後を比べる。環境が変わったら打ち切る。
    """
    if note.expect not in ("up", "down", "new") or note.week >= week.start:
        return None
    if note.week not in week.weeks:
        return None
    if note.unseen:
        return Check("まだ", "そのあとも入賞なし", _what(note))
    decks = [*week.before, *week.decks]
    then = [d for d in decks if d.week <= note.week]
    after = [d for d in decks if d.week > note.week]
    history = [_count(then, note), _count(after, note)]
    if note.expect == "new":
        hits = history[1][0]
        if hits:
            return Check("合っている", f"そのあと{hits}件が入賞", _what(note), history)
        return Check("まだ", "そのあとも入賞なし", _what(note), history)
    verdict, label = _judge(note, history[1], history[0])
    return Check(verdict, label, _what(note), history)


def hit_rate(notes: list[Note], week: meta.Week) -> Counter:
    """前に集めた話の、当たり・はずれの数。"""
    return Counter(
        c.verdict for n in notes if (c := follow(n, week)) is not None
    )


# ------------------------------------------------------------------
# 人が書いた「読みどころ」
# ------------------------------------------------------------------


def load_readings(folder: Path | None = None) -> dict[str, dict]:
    """週 (月曜日) → {"by", "date", "text": [段落]}。"""
    folder = folder or READINGS_DIR
    out: dict[str, dict] = {}
    if not folder.exists():
        return out
    for path in sorted(folder.glob("*.yaml")):
        week = _iso(path.stem)
        if not week:
            continue
        try:
            data = read_yaml(path.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            continue
        if isinstance(data, dict) and data.get("text"):
            out[week] = data
    return out
