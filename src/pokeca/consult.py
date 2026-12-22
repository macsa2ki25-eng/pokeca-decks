"""デッキ相談室のページと、その材料を作る。

    site/consult.html      … 画面 (web/consult.js と web/consult.css を中に入れる)
    site/data/cards.json   … カードの中身 (公式の文)
    site/data/decks.json   … 今シーズンのシティリーグで入賞した60枚
    site/data/env.json     … 環境の数字 (週報と同じ計算結果)

## 役割の分け方

    このページ … 数えること・確率・見くらべ (まちがえてはいけないこと)
    AI         … その数字を見て、どう直すかを考えること

GitHub Pages には鍵を隠せる場所が無いので、ページの中から直接AIを呼ぶことはしない。
代わりに、60枚・公式の文・環境の数字・答え方の決まりをまとめた「相談文」を作って渡す。
AIが返してきた60枚は、またこのページに貼れば、枚数とカード名を確かめられる。

## 同じ名前のカード

ポケモンは、同じ名前でもワザがまるで違うカードがある (バチュル、リオルなど)。
ワザと特性が同じものを1つの「版」としてまとめ、デッキは版の番号で持つ。
トレーナーズとエネルギーは、同じ名前なら同じカードとして扱う。
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict

from src.pokeca import meta, odds, report
from src.pokeca.cardstore import has_text_gap
from src.pokeca.site import CARD_IMAGE_BASE, CARD_IMAGE_PREFIX, SECTION_ORDER

SITE_URL = "https://macsa2ki25-eng.github.io/pokeca-decks/"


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


# ------------------------------------------------------------------
# 渡す材料
# ------------------------------------------------------------------


def decks_payload(results, decklists: dict[str, dict], versions: Versions) -> dict:
    """今シーズンのシティリーグで入賞した60枚。新しい順。"""
    families: dict[str, int] = {}
    rows = []
    for r in results:
        if r.event_type != "city" or r.deck_code not in decklists or not r.date:
            continue
        cards: list[int] = []
        merged: dict[int, int] = {}
        for card_id, count in decklists[r.deck_code]["cards"]:
            number = versions.index.get(str(card_id))
            if number is not None:
                merged[number] = merged.get(number, 0) + count
        for number, count in merged.items():
            cards += [number, count]
        family = meta.family_of(r.deck_name)
        rows.append(
            [
                families.setdefault(family, len(families)),
                r.date, r.rank, r.store, r.prefecture, r.deck_code, cards,
            ]
        )
    rows.sort(key=lambda row: (row[1], -row[2], row[5]), reverse=True)
    return {"fam": list(families), "decks": rows}


def env_payload(
    facts: list[report.Facts], versions: Versions, cards: dict[str, dict], *, updated: str
) -> dict:
    """環境の数字。週報とまったく同じ計算結果から取る。"""
    newest = facts[-1]
    done = next((f for f in reversed(facts) if f.finished), newest)
    env = newest.week.environment
    decks = [*newest.week.before, *newest.week.decks]

    groups: dict[str, list[meta.Deck]] = defaultdict(list)
    for d in decks:
        groups[d.family].append(d)
    info = {name: _card_of(cards, versions, name) for name in versions.by_name}
    faces = meta.main_pokemon(groups, info)
    duels = {d.family: d for d in newest.duels}
    copied: dict[str, meta.Copied] = {}
    for c in newest.copied:
        copied.setdefault(c.deck.family, c)
    beat: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for winner, loser in reversed(meta.finals(decks)):
        if meta.UNKNOWN not in (winner.family, loser.family) and winner.family != loser.family:
            codes = beat[winner.family][loser.family]
            if len(codes) < 3 and winner.code not in codes:
                codes.append(winner.code)
    history = {s.family: s for s in done.shares}

    fam: dict[str, dict] = {}
    for family, mine in groups.items():
        if family == meta.UNKNOWN:
            continue
        entry: dict = {
            "env": len(mine),
            "win": sum(1 for d in mine if d.rank == 1),
            "face": [_common_version(mine, name, versions) for name in faces.get(family, [])],
        }
        share = history.get(family)
        if share and done.week.environment == env:
            entry["now"] = share.now
            entry["hist"] = [list(pair) for pair in share.history]
        duel = duels.get(family)
        if duel:
            entry["rec"] = [duel.wins, duel.losses, duel.mirrors]
            entry["vs"] = {name: list(pair) for name, pair in duel.against.items()}
        if family in beat:
            entry["beat"] = {name: codes for name, codes in beat[family].items()}
        if family in copied:
            c = copied[family]
            entry["top"] = [c.deck.code, c.total, c.wins]
        fam[family] = entry

    return {
        "updated": updated,
        "site": SITE_URL,
        "env": {"name": env.name if env else "", "since": env.since if env else decks[0].date},
        "total": len(decks),
        "week": {
            "start": done.week.start, "end": done.week.end,
            "total": len(done.week.decks), "same": done.week.environment == env,
        },
        "weeks": done.week.weeks,
        "fam": dict(sorted(fam.items(), key=lambda kv: (-kv[1]["env"], kv[0]))),
        "types": {
            k: [{"name": str(r["name"]), "cards": r["cards"]} for r in rules]
            for k, rules in meta.load_types().items()
        },
        "reach": {
            name: odds.options_of(rule)
            for name, rule in (odds.load_reach().get("探す") or {}).items()
        },
        "moves": [
            {
                "f": m.family, "c": report.card_level(m), "up": m.up,
                "h": [list(pair) for pair in m.history], "with": m.also,
            }
            for m in done.moves
        ]
        if done.week.environment == env
        else [],
        "chance": round(done.moves_by_chance, 1),
        "moved": done.moved,
    }


def _card_of(cards: dict[str, dict], versions: Versions, name: str) -> dict:
    return cards[versions.rows[versions.by_name[name][0]]["id"]]


def _common_version(decks: list[meta.Deck], name: str, versions: Versions) -> int:
    """そのデッキで実際に使われている版。

    Deck は名前でまとめた枚数しか持っていないので、版が1つしか無ければそれ、
    いくつもあるときは全体で一番使われている版にする。
    """
    return versions.by_name[name][0]


# ------------------------------------------------------------------
# ページ
# ------------------------------------------------------------------

BODY = """
<h1>デッキ相談室</h1>
<p class="sub" id="lead">60枚を、この環境で入賞したデッキと見くらべる。その結果を付けて、AIに相談できる。</p>
<p class="notice" id="status" role="status">デッキとカードを読み込んでいる…</p>

<section id="pick" hidden>
  <div id="mine"></div>
  <h2>入賞デッキから始める</h2>
  <p class="sub" id="pickNote"></p>
  <div class="faces" id="faces"></div>
  <h2>自分の60枚を入れる</h2>
  <details class="more" id="pasteBox"><summary>カード名の一覧を貼り付ける</summary>
    <p class="small">「ドラパルトex 3」のように、1行に1枚ずつ。AIの答えをそのまま貼ってもよい。</p>
    <textarea id="paste" rows="8" placeholder="ドラメシヤ 4&#10;ドロンチ 4&#10;ドラパルトex 3"></textarea>
    <div class="actions"><button class="btn main" id="pasteGo" type="button">この60枚を開く</button></div>
    <div id="pasteResult"></div>
  </details>
  <details class="more" id="codeBox"><summary>デッキコードで開く</summary>
    <p class="small">このサイトが集めた入賞デッキなら、コードだけで開く。</p>
    <div class="row"><input id="code" type="text" inputmode="latin" autocapitalize="off" autocomplete="off"
      spellcheck="false" placeholder="xxxxxx-xxxxxx-xxxxxx" aria-label="デッキコード">
    <button class="btn" id="codeGo" type="button">開く</button></div>
    <div id="codeResult"></div>
  </details>
</section>

<section id="deck" hidden>
  <h2 id="deckTitle"></h2>
  <p class="sub" id="deckFrom"></p>
  <div id="rules"></div>
  <div class="tiles" id="grid"></div>
  <div id="log"></div>
  <div class="actions">
    <button class="btn" id="other" type="button">デッキを替える</button>
    <button class="btn" id="save" type="button">名前を付けて保存</button>
    <button class="btn" id="share" type="button">リンクを作る</button>
  </div>
  <p class="small" id="deckNote" role="status"></p>
  <h3>カードを足す</h3>
  <input id="find" type="search" placeholder="カードの名前（一部でよい）" aria-label="足すカードの名前" autocomplete="off">
  <p class="small" id="findNote"></p>
  <div class="tiles" id="hits"></div>
</section>

<section id="check" hidden>
  <h2>診断</h2>
  <div id="groups"></div>
  <div id="near"></div>
  <div id="diff"></div>
  <h3>引ける確率</h3>
  <div id="open"></div>
  <div class="card" id="drawBox">
    <label for="want">ほしいカード</label>
    <select id="want"></select>
    <div class="seg" id="when" role="group" aria-label="いつまでに"></div>
    <div id="draw"></div>
  </div>
  <h3>この環境の相手</h3>
  <p class="sub" id="fieldNote"></p>
  <div id="field"></div>
</section>

<section id="ask" hidden>
  <h2>AIに相談する</h2>
  <p class="sub">いまの60枚、上の診断、カードの公式の文を1つの相談文にまとめる。Claudeやmuseなどのチャットに、そのまま貼り付ける。</p>
  <div class="seg wrap" id="theme" role="group" aria-label="相談の種類"></div>
  <div id="themeMore"></div>
  <label for="free" id="freeLabel">困っていること・やってみたいこと</label>
  <textarea id="free" rows="4"></textarea>
  <div class="actions">
    <button class="btn main" id="copy" type="button">相談文をコピーする</button>
    <button class="btn" id="send" type="button" hidden>ほかのアプリに送る</button>
  </div>
  <div id="copied" role="status"></div>
  <details class="more"><summary id="packetHead">送る内容を見る</summary><pre id="packet"></pre></details>
  <h3>AIが出した60枚を確かめる</h3>
  <p class="sub">答えの中の60枚を貼ると、枚数と、実際にあるカードかどうかを調べて、いまの60枚との違いを出す。</p>
  <textarea id="answer" rows="6" placeholder="AIの答えをそのまま貼る" aria-label="AIが出した60枚"></textarea>
  <div class="actions"><button class="btn" id="answerGo" type="button">確かめる</button></div>
  <div id="answerResult" role="status"></div>
</section>

<dialog id="sheet" aria-label="カードの中身"><div id="sheetBody"></div></dialog>
<div class="bar" id="bar" hidden>
  <span class="count"><b id="total">0</b>枚<small id="totalNote"></small></span>
  <a href="#deck">デッキ</a><a href="#check">診断</a><a href="#ask">相談</a>
</div>
<footer>カードの文と画像は<a href="https://www.pokemon-card.com/" target="_blank" rel="noopener">ポケモンカードゲーム公式サイト</a>のもの。
入賞の記録は<a href="https://pokecabook.com/" target="_blank" rel="noopener">ポケカブック</a>から集めている。
作りかけのデッキは、この端末の中にだけ保存される。家族用の個人的なまとめで、公式とは関係ない。</footer>
"""


def _dump(data) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def build(results, decklists, cards, facts: list[report.Facts], *, updated: str) -> dict[str, str]:
    """相談室のファイル一式。{site/ からの道: 中身}"""
    if not facts:
        return {}
    versions = Versions(cards, decklists)
    files = {
        "data/cards.json": _dump({"base": CARD_IMAGE_BASE, "cards": versions.rows}),
        "data/decks.json": _dump(decks_payload(results, decklists, versions)),
        "data/env.json": _dump(env_payload(facts, versions, cards, updated=updated)),
    }
    # 中身が変わったときだけ新しい道にする。古い控えを読まれないように
    mark = hashlib.md5("".join(files.values()).encode("utf-8")).hexdigest()[:10]
    css = (report.WEB_DIR / "consult.css").read_text(encoding="utf-8")
    script = (report.WEB_DIR / "consult.js").read_text(encoding="utf-8")
    files["consult.html"] = report.page(
        "デッキ相談室", "consult", BODY,
        head=f'<style>{css}</style>\n',
        script=f'const DATA_VERSION="{mark}";\n{script}',
    )
    return files
