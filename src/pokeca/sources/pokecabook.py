"""ポケカブック (pokecabook.com) から優勝・準優勝デッキを拾う。

サイトが WordPress で動いているため、WP REST API (``/wp-json/wp/v2/``) で
記事本文を JSON として取得する。一覧ページのレイアウト変更に巻き込まれにくい。

実物の記事構造 (2026年5月時点、archives/320777 で確認済み):

    <div class="entry-content">
      <h2><span id="toc1">宝島　岐阜本店（岐阜）</span></h2>
      <p><a href="https://players.pokemon-card.com/event/detail/953108/result">大会結果</a></p>
      <figure class="wp-block-gallery">
        <figure class="wp-block-image">
          <a href="...jpg"><img src="...1_1_8YGKY8-wTd9K2-8Dacc4.jpg"></a>
          <figcaption>
            <a href="https://www.pokemon-card.com/deck/confirm.html/deckID/8YGKY8-wTd9K2-8Dacc4">優勝</a>
          </figcaption>
        </figure>
        ... 準優勝 / TOP4 / TOP8 / TOP16 が続く
      </figure>
      <h2>... 次の店舗 ...</h2>
    </div>

重要な性質:

- **デッキ名はどこにも書かれていない**。デッキの中身は画像で示されており、
  文字情報としては順位ラベルとデッキコードしか無い
- そのかわり **公式のデッキコードが全エントリーに付いている**。
  ここから実物の60枚レシピを開けるので、レシピへの導線はこれで完結する
- 公式イベントページのURLも各店舗に付いている (リーグ区分を補うのに使える)
- ``<h2>`` 内の ``<span id="tocN">`` を使うと元記事の該当店舗へ直接ジャンプできる

平日ぶんは1本の記事にまとまっていて、見出しが1段深い:

    <h2>シティリーグ12/8【火】</h2>      ← 日付。店名ではない
      <h3>〇〇店（東京）</h3>            ← 店名はこちら
      <h3>△△店（大阪）</h3>
    <h2>シティリーグ12/9【水】</h2>
      ...

以前は ``<h2>`` をすべて店名として読んでいたため、この記事の結果 247 件が
「シティリーグ12/8【火】」という店の、記事の初日の結果として入っていた。
見出しを上から順に読み、日付の見出しなら日付を切りかえるようにしてある。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from bs4 import BeautifulSoup, Tag

from src.pokeca.models import EVENT_CITY, DeckResult
from src.pokeca.sources import wp

BASE = "https://pokecabook.com"
API = f"{BASE}/wp-json/wp/v2"
CATEGORY_SLUG = "city-league"
CATEGORY_PATH = f"{BASE}/archives/category/tournament/city-league"
FEED_URL = f"{CATEGORY_PATH}/feed/"
INDEX_URL = CATEGORY_PATH

SOURCE_NAME = "pokecabook"

CONTENT_SELECTOR = ".entry-content"

# figcaption のラベル → 順位。TOP4 以降は追いかけない。
RANK_BY_CAPTION = {"優勝": 1, "準優勝": 2}

DECK_CODE_RE = re.compile(r"/deck/confirm\.html/deckID/([A-Za-z0-9\-]+)")
EVENT_ID_RE = re.compile(r"players\.pokemon-card\.com/event/detail/(\d+)/result")

# 「宝島　岐阜本店（岐阜）」→ 店舗名 と 都道府県。
# 同じ店が同じ日に2回開いたときは「〇〇店（大阪）-2」のように番号が付く
STORE_RE = re.compile(
    r"^(?P<store>.+?)\s*[（(](?P<pref>[^）)]{2,8})[）)]"
    r"\s*(?:[-－‐]\s*(?P<no>\d{1,2}))?\s*$"
)

PREFECTURES = frozenset(
    "北海道 青森 岩手 宮城 秋田 山形 福島 茨城 栃木 群馬 埼玉 千葉 東京 神奈川 "
    "新潟 富山 石川 福井 山梨 長野 岐阜 静岡 愛知 三重 滋賀 京都 大阪 兵庫 奈良 "
    "和歌山 鳥取 島根 岡山 広島 山口 徳島 香川 愛媛 高知 福岡 佐賀 長崎 熊本 "
    "大分 宮崎 鹿児島 沖縄".split()
)

# 日付だけの見出し。「シティリーグ12/8【火】」「12/8(火)」
HEADING_DATE = re.compile(
    r"^(?:シティリーグ)?\s*(\d{1,2})\s*[/／月]\s*(\d{1,2})\s*日?"
    r"\s*(?:[【\[(（][^】\])）]{1,3}[】\])）])?\s*$"
)

HEADINGS = ("h2", "h3", "h4")

# この日より前に読んで店名が空のままの記録は、読み方を直したので取り直す
READER_FIXED_ON = "2026-12-22"

# タイトルから開催日を拾う (「シティリーグ5/6【水】ベスト16デッキまとめ」)
TITLE_DATE = re.compile(r"(?<!\d)(\d{1,2})\s*[/／月]\s*(\d{1,2})")

LEAGUE_KEYWORDS = ("オープン", "マスター", "シニア", "ジュニア")


def _resolve_date(month: int, day: int, today: date) -> str:
    """月日から実際の開催日を決める。

    タイトルには「シティリーグ5/6【水】」のように年が書かれていない。
    大会結果が未来の日付になることはないので、今日を超えない範囲で
    一番新しい年を選ぶ。これで年末年始をまたぐ記事も正しく扱える。
    """
    for year in (today.year, today.year - 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate <= today:
            return candidate.isoformat()
    return ""


def extract_date_from_title(title: str, today: date) -> str:
    match = TITLE_DATE.search(title)
    if not match:
        return today.isoformat()
    return _resolve_date(int(match.group(1)), int(match.group(2)), today) or today.isoformat()


def _detect_league(text: str) -> str:
    for keyword in LEAGUE_KEYWORDS:
        if keyword in text:
            return keyword
    return ""


def split_store(heading: str) -> tuple[str, str]:
    """「宝島　岐阜本店（岐阜）」→ ("宝島 岐阜本店", "岐阜")。

    「〇〇店（大阪）-2」は番号を店名のほうに残す。同じ店の同じ日の大会が
    2つあるという意味なので、落とすと2つが混ざってしまう。
    """
    text = heading.replace("　", " ").strip()
    match = STORE_RE.match(text)
    if not match:
        return text, ""
    store = match.group("store").strip()
    if match.group("no"):
        store = f"{store}-{match.group('no')}"
    return store, match.group("pref").strip()


def _prefecture(text: str) -> str:
    """都道府県名として読めるものだけを返す (「大阪府」→「大阪」)。"""
    if text in PREFECTURES:
        return text
    if text[-1:] in ("都", "府", "県") and text[:-1] in PREFECTURES:
        return text[:-1]
    return ""


def heading_date(text: str, today: date) -> str:
    """日付だけの見出しなら "2026-12-08" の形で返す。店名なら空文字。"""
    match = HEADING_DATE.match(text.replace("　", " ").strip())
    if not match:
        return ""
    return _resolve_date(int(match.group(1)), int(match.group(2)), today)


def _event_url(href: str) -> str:
    match = EVENT_ID_RE.search(href or "")
    if not match:
        return ""
    return f"https://players.pokemon-card.com/event/detail/{match.group(1)}/result"


def _anchor_id(heading: Tag) -> str:
    """見出し内の <span id="tocN"> を拾って元記事への直リンクに使う。"""
    span = heading.find(id=True)
    return span.get("id", "") if span else ""


@dataclass
class _Block:
    """見出し1つぶんのまとまり。"""

    held: str  # 開催日
    store: str
    prefecture: str
    level: int  # 見出しの深さ (h2 なら 2)
    url: str
    event_url: str = ""
    found: list[tuple[int, str, str]] = field(default_factory=list)


def _blocks(content: Tag, held: str, source_url: str, today: date) -> list[_Block]:
    """見出しを上から順に読んで、店舗ごとのまとまりに分ける。"""
    blocks: list[_Block] = []
    current: _Block | None = None

    for node in content.find_all([*HEADINGS, "a", "figcaption"]):
        if node.name in HEADINGS:
            text = node.get_text(" ", strip=True)
            if not text:
                continue
            level = int(node.name[1])
            anchor = _anchor_id(node)
            url = f"{source_url}#{anchor}" if anchor and source_url else source_url

            day = heading_date(text, today)
            if day:
                # 平日のまとめ記事。ここから下はこの日の結果になる
                held = day
                current = _Block(held, "", "", level, url)
                blocks.append(current)
                continue

            store, inside = split_store(text)
            prefecture = _prefecture(inside)
            if not prefecture:
                # 店舗の見出しの中にある小見出しは店名ではない
                if current is not None and current.store and level > current.level:
                    continue
                # 「（旧〇〇店）」などを都道府県として読まない
                store = text.replace("　", " ").strip()
            current = _Block(held, store, prefecture, level, url)
            blocks.append(current)
            continue

        if current is None:
            continue

        if node.name == "a":
            if not current.event_url:
                current.event_url = _event_url(node.get("href", ""))
            continue

        rank = RANK_BY_CAPTION.get(node.get_text(" ", strip=True))
        if rank is None:
            continue
        link = node.find("a", href=True)
        code_match = DECK_CODE_RE.search(link["href"]) if link else None
        # 同じ <figure> の中にあるデッキ画像を拾う。
        # 一覧にそのまま並べて、タップしなくても中身が見えるようにする。
        figure = node.find_parent("figure")
        image = figure.find("img") if figure else None
        image_url = (image.get("src") or "") if image else ""
        current.found.append((rank, code_match.group(1) if code_match else "", image_url))

    return blocks


def parse_post(
    content_html: str, title: str, source_url: str, today: date
) -> list[DeckResult]:
    """1記事ぶんの本文HTMLから優勝・準優勝を抜き出す。

    Args:
        today: 収集日。タイトルに年が無いので、これを超えない範囲で
            一番新しい年を割り当てる。
    """
    soup = BeautifulSoup(content_html, "html.parser")
    content = soup.select_one(CONTENT_SELECTOR) or soup

    held = extract_date_from_title(title, today)
    league = _detect_league(title)

    records: list[DeckResult] = []
    for block in _blocks(content, held, source_url, today):
        event_url = block.event_url
        if not block.store and sum(1 for rank, _, _ in block.found if rank == 1) > 1:
            # 店名が読めず、何店舗ぶんかがひとまとめになっている。
            # 先頭の店の大会ページを全部に付けると、うその出典になる
            event_url = ""
        for rank, deck_code, image_url in block.found:
            records.append(
                DeckResult(
                    date=block.held,
                    store=block.store,
                    rank=rank,
                    # この記事にデッキ名は書かれていない。
                    # 名前は deckindex がデッキコード経由で後から埋める
                    deck_name="",
                    event_type=EVENT_CITY,
                    prefecture=block.prefecture,
                    league=league,
                    deck_code=deck_code,
                    image_url=image_url,
                    source=SOURCE_NAME,
                    source_url=block.url,
                    event_url=event_url,
                )
            )

    return records


# ------------------------------------------------------------------
# 取得
# ------------------------------------------------------------------


def fetch_posts(limit: int = 20, log=None) -> list[wp.Post]:
    """シティリーグカテゴリの新着記事を取得する。

    REST API → RSS → 記事一覧HTML の順に試す (src/pokeca/sources/wp.py)。
    """
    return wp.fetch_posts(
        api=API,
        slug=CATEGORY_SLUG,
        feed_url=FEED_URL,
        index_url=INDEX_URL,
        base=BASE,
        limit=limit,
        search="シティリーグ",
        log=log,
    )


def collect(limit: int = 20, log=None) -> list[DeckResult]:
    """新着記事を巡回して優勝・準優勝レコードを返す。"""
    out: list[DeckResult] = []
    for post in fetch_posts(limit=limit, log=log):
        # ジムバトルなど別の記事が混ざらないようにする
        if "シティリーグ" not in post.title:
            continue
        out.extend(parse_post(post.content_html, post.title, post.link, date.today()))
    return out


def article_of(record: DeckResult) -> str:
    """結果が載っていた記事のURL (見出しへの #tocN は落とす)。"""
    return (record.source_url or "").split("#")[0]


def to_revisit(
    existing: list[DeckResult], just_read: set[str] = frozenset(), limit: int = 3
) -> list[str]:
    """読み方を直す前に取り込んだせいで、店名が空のままの記事。

    新着の一覧 (RSS) に載るのは直近10記事だけなので、それより古い記事は
    こちらから取りに行かないと直らない。1日に数本ずつ、新しいほうから直す。

    Args:
        just_read: 今日の新着ですでに読んだ記事。もう一度は取りに行かない
    """
    urls = {
        article_of(r): r.date
        for r in sorted(existing, key=lambda r: r.date)
        if r.event_type == EVENT_CITY
        and not r.store
        and article_of(r).startswith(f"{BASE}/archives/")
        and article_of(r) not in just_read
        and (r.collected_at or "")[:10] < READER_FIXED_ON
    }
    newest_first = sorted(urls, key=lambda u: urls[u], reverse=True)
    return newest_first[:limit]


def revisit(urls: list[str], log=None) -> tuple[list[DeckResult], set[str]]:
    """記事を名指しで読み直す。

    Returns:
        (取れた結果, 読めた記事のURL)
    """
    out: list[DeckResult] = []
    seen: set[str] = set()
    for url in urls:
        try:
            post = wp.fetch_article(url)
        except Exception as exc:
            if log:
                log(f"  読み直せませんでした: {url} ({exc})")
            continue
        if post is None:
            continue
        seen.add(url)
        out.extend(parse_post(post.content_html, post.title, url, date.today()))
    return out, seen
