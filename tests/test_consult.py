"""デッキ相談室のテスト。

画面の計算は JavaScript で書いてある。Python 側の「実質枚数」と
食いちがうと、同じサイトの中で違う数字が出てしまうので、突き合わせる。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from src.pokeca import consult, meta, odds, report
from src.pokeca.meta import Environment
from tests.kit import CARDS, HAMMER, ID, PLAIN, RAGING, League

M7 = [Environment("2026-11-27", "ハドウシーカー", "M7")]
SCRIPT = report.WEB_DIR / "consult.js"

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node が無い")


@pytest.fixture(autouse=True)
def fixed_rules(monkeypatch):
    monkeypatch.setattr(meta, "load_environments", lambda: M7)
    monkeypatch.setattr(
        meta, "load_types",
        lambda: {"ドラパルトex": [{"name": "ハンマー型", "cards": {"クラッシュハンマー": 3}}]},
    )


def league():
    out = League()
    for day in ("2026-12-12", "2026-12-19"):
        out.final(day, "A店", ("ドラパルトex", HAMMER), ("タケルライコex", RAGING))
        out.final(day, "B店", ("タケルライコex", RAGING), ("ドラパルトex", PLAIN))
        out.final(day, "C店", ("ドラパルトex＋バシャーモex", HAMMER), ("タケルライコex", RAGING))
    return out


def build(data=None):
    data = data or league()
    _, facts = report.build(data.results, data.decklists, CARDS, today="2026-12-22", updated="今日")
    return consult.build(data.results, data.decklists, CARDS, facts, updated="今日")


# ------------------------------------------------------------------
# 渡す材料
# ------------------------------------------------------------------


def test_同じカードの刷り直しは1つにまとめる():
    versions = consult.Versions(CARDS, {})
    assert versions.index["1"] == versions.index["11"]


def test_名前が同じでもワザがちがえば別のカード():
    versions = consult.Versions(CARDS, {})
    assert versions.index["7"] != versions.index["8"]
    assert len(versions.by_name["リオル"]) == 2


def test_60枚は版の番号と枚数の並びで渡す():
    data = league()
    files = build(data)
    cards = json.loads(files["data/cards.json"])["cards"]
    decks = json.loads(files["data/decks.json"])
    assert decks["fam"] and len(decks["decks"]) == len(data.results)
    # 新しい順
    assert [d[1] for d in decks["decks"]] == sorted((d[1] for d in decks["decks"]), reverse=True)
    for row in decks["decks"]:
        flat = row[6]
        assert sum(flat[1::2]) == 60
        assert all(0 <= v < len(cards) for v in flat[::2])


def test_環境の数字は週報と同じ():
    env = json.loads(build()["data/env.json"])
    dragapult = env["fam"]["ドラパルトex"]
    # 「ドラパルトex＋バシャーモex」も同じデッキとして数える
    assert dragapult["env"] == 6
    assert dragapult["rec"] == [4, 2, 0]
    assert dragapult["vs"]["タケルライコex"] == [4, 2]
    assert dragapult["top"][1:] == [4, 4]
    assert len(dragapult["beat"]["タケルライコex"]) == 3
    assert env["env"] == {"name": "ハドウシーカー", "since": "2026-11-27"}
    assert env["week"]["total"] == 6


def test_ページは中身が変わると新しい材料を読みにいく():
    one = re.search(r'DATA_VERSION="(\w+)"', build()["consult.html"]).group(1)
    assert one == re.search(r'DATA_VERSION="(\w+)"', build()["consult.html"]).group(1)
    data = league()
    data.add("2026-12-20", "ドラパルトex", PLAIN)
    assert one != re.search(r'DATA_VERSION="(\w+)"', build(data)["consult.html"]).group(1)


def test_画面が使う部品はすべてページにある():
    html = build()["consult.html"]
    script = SCRIPT.read_text(encoding="utf-8")
    used = set(re.findall(r'\$\("(\w+)"\)', script))
    made = set(re.findall(r'id="(\w+)"', html))
    assert used - made == set()


# ------------------------------------------------------------------
# 画面の計算 (node で動かす)
# ------------------------------------------------------------------


def run(code: str, data=None):
    """consult.js の計算だけを読み込んで動かし、返した値を受け取る。"""
    program = (
        f"const C=require({json.dumps(str(SCRIPT))});"
        f"const D=JSON.parse(require('fs').readFileSync(0,'utf8'));"
        f"const lookup=new Map((D&&D.names||[]).map(n=>[C.plain(n),n]));"
        f"process.stdout.write(JSON.stringify((()=>{{{code}}})()));"
    )
    done = subprocess.run(
        ["node", "-e", program], input=json.dumps(data), capture_output=True, text=True, check=True
    )
    return json.loads(done.stdout)


NAMES = sorted({c["name"] for c in CARDS.values()} | {"ポケギア3.0", "オーガポン いどのめんex"})


def parse(text):
    return run(
        "const p=C.parseList(D.text,lookup);"
        "return {cards:Object.fromEntries(p.cards),unknown:Object.fromEntries(p.unknown)};",
        {"names": NAMES, "text": text},
    )


@needs_node
def test_引ける確率はPythonと同じ():
    pairs = [(k, n) for k in (1, 3, 4, 12, 17) for n in (6, 7, 8, 9)]
    got = run("return D.pairs.map(([k,n])=>C.atLeastOne(k,n));", {"pairs": pairs})
    assert got == pytest.approx([odds.at_least_one(k, 60, n) for k, n in pairs])


@needs_node
def test_実質枚数はPythonと同じ():
    reach = odds.load_reach()
    rules = {n: odds.options_of(r) for n, r in reach["探す"].items()}
    info = {row["n"]: row for row in reversed(consult.Versions(CARDS, {}).rows)}
    decks = [HAMMER, PLAIN, RAGING]
    got = run(
        "return D.decks.map(d=>{const m=new Map(Object.entries(d));const o={};"
        "for(const t of m.keys())for(const s of [true,false]){"
        "o[t+s]=Object.fromEntries([...C.reachTo(t,m,n=>D.info[n],D.rules,s)].map(([n,r])=>[n,r.copies]));}"
        "return o;});",
        {"decks": decks, "rules": rules, "info": info},
    )
    by_name = {CARDS[i]["name"]: CARDS[i] for i in ID.values()}
    for deck, result in zip(decks, got):
        for target in deck:
            for ok, key in ((True, "true"), (False, "false")):
                want = odds.reach_to(target, deck, by_name, reach, allow_supporter=ok).counts
                assert result[target + key] == want, (target, ok)


@needs_node
@pytest.mark.parametrize(
    "line, name, count",
    [
        ("ドラパルトex 3", "ドラパルトex", 3),
        ("ドラパルトex 3枚", "ドラパルトex", 3),
        ("ドラパルトex ×3", "ドラパルトex", 3),
        ("3x ドラパルトex", "ドラパルトex", 3),
        ("- **ドラパルトｅｘ**：３枚", "ドラパルトex", 3),
        ("| ドラパルトex | 3 |", "ドラパルトex", 3),
        ("ドラパルトex (SV6 081/101) 3枚", "ドラパルトex", 3),
        ("炎エネルギー 6", "基本炎エネルギー", 6),
        ("ポケギア3.0 2", "ポケギア3.0", 2),
        ("オーガポンいどのめんex 1", "オーガポン いどのめんex", 1),
    ],
)
def test_いろいろな書き方の行を読める(line, name, count):
    assert parse(line)["cards"] == {name: count}


@needs_node
def test_AIの答えをそのまま貼っても60枚だけを読む():
    text = """良いところは初動です。ドラメシヤは4枚で十分です。
抜く: ハイパーボール 1
入れる: ユキメノコ 1

## 直したあとの60枚
### ポケモン（2）
ドラメシヤ 4
ドロンチ 4
### サポート
ボスの指令 3
ナゾのカード 2

合計 13枚"""
    got = parse(text)
    assert got["cards"] == {"ドラメシヤ": 4, "ドロンチ": 4, "ボスの指令": 3}
    assert got["unknown"] == {"ナゾのカード": 2}


@needs_node
def test_デッキの決まりを確かめる():
    rows = {row["n"]: row for row in consult.Versions(CARDS, {}).rows}
    code = "return C.ruleCheck(D.map(([card,n])=>({card,n})));"
    good = run(code, [[rows[n], k] for n, k in HAMMER.items()])
    assert good["total"] == 60 and good["problems"] == []
    # 5枚・ACE SPEC 2枚・枚数ちがい。基本エネルギーは何枚でもよい
    bad = run(code, [[rows[n], k] for n, k in {**HAMMER, "ドラメシヤ": 5, "アンフェアスタンプ": 2}.items()])
    text = "。".join(bad["problems"])
    assert "ドラメシヤ" in text and "ACE SPEC" in text and "多い" in text


@needs_node
def test_多数派とのちがいを出す():
    decks = [HAMMER] * 9 + [PLAIN]
    mine = {**PLAIN, "ユキメノコ": 1, "ハイパーボール": 2}
    got = run(
        "const pool=D.decks.map(d=>({counts:new Map(Object.entries(d))}));"
        "const r=C.compare(new Map(Object.entries(D.mine)),pool);"
        "return {lacks:r.lacks.map(x=>x.name),rare:r.rare.map(x=>x.name),off:r.off.map(x=>x.name),total:r.total};",
        {"decks": decks, "mine": mine},
    )
    assert got["lacks"] == ["クラッシュハンマー"]
    assert got["rare"] == ["ユキメノコ"]
    assert "ハイパーボール" in got["off"]
    assert got["total"] == 10
