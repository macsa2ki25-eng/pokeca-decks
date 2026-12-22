"""シティリーグの優勝・準優勝デッキを集めて子ども向けページを作る CLI。

    python -m src.pokeca.cli collect          # 収集して results.json を更新
    python -m src.pokeca.cli build            # site/ のページを全部作る
    python -m src.pokeca.cli scout-check      # muse が集めた話の形を確かめる
    python -m src.pokeca.cli deck-link        # 60枚を確かめて、絵で見せるリンクを出す
    python -m src.pokeca.cli board-link       # 盤面を確かめて、絵で見せるリンクを出す
    python -m src.pokeca.cli list --rank 1    # 親がターミナルで確認する用
    python -m src.pokeca.cli rank --days 7    # ランキングを表示
    python -m src.pokeca.cli sample           # サンプルデータを入れて動作確認
    python -m src.pokeca.cli inspect --source pokecabook   # 生データを保存
"""

from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import click
import yaml
from bs4 import BeautifulSoup
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from src.pokeca import aggregate, site
from src.pokeca.models import DeckResult
from src.pokeca.store import (
    POKECA_DIR,
    RESULTS_FILE,
    SITE_DIR,
    apply_aliases,
    apply_season,
    load_season,
    load_results,
    merge_results,
    now_jst,
    prune_results,
    sanitize_results,
    save_results,
)

console = Console()

INSPECT_DIR = POKECA_DIR / "_inspect"

# デッキ別ページは1記事あたり数百件の結果を含むので、記事数はこれくらいでよい
DECK_PAGE_LIMIT = 80


def _load_source(name: str):
    if name == "pokecabook":
        from src.pokeca.sources import pokecabook

        return pokecabook
    if name == "deckindex":
        from src.pokeca.sources import deckindex

        return deckindex
    raise click.BadParameter(f"不明な収集元: {name}")


# 結果そのものを持ってくる収集元。
#   pokecabook = シティリーグのまとめ記事 (順位・店舗・デッキコード)
#   deckindex  = デッキ別ページ (デッキ名付きのジムバトル優勝 + 名前の索引)
# 公式サイト (official) はリーグ区分を補うだけなのでここには含めない。
SOURCE_NAMES = ("pokecabook", "deckindex")


def _is_unreachable(exc: Exception) -> bool:
    """「サイトにつながらなかっただけ」かどうか。

    読み取り方が壊れたのと同じ扱いにすると、相手のサーバーが重かった日まで
    毎回赤くなる。そうなると本当に壊れた日の合図が埋もれる。
    """
    from src.pokeca import http
    from src.pokeca.sources import wp

    if isinstance(exc, http.Unreachable):
        return True
    if isinstance(exc, wp.NoRouteAvailable):
        return getattr(exc, "unreachable", False)
    return False


@click.group()
def main() -> None:
    """ポケカ シティリーグ 優勝デッキまとめ"""


# ------------------------------------------------------------------
# collect
# ------------------------------------------------------------------


@main.command("collect")
@click.option(
    "--source",
    type=click.Choice([*SOURCE_NAMES, "all"]),
    default="all",
    help="収集元。既定はすべて。",
)
@click.option("--limit", default=20, help="1回に見に行く記事・イベント数")
@click.option("--dry-run", is_flag=True, help="保存せず結果だけ表示")
@click.option(
    "--with-league",
    is_flag=True,
    help="公式イベントページを辿ってリーグ区分(オープン/シニア/ジュニア)を補う",
)
@click.option("--keep-days", default=180, help="何日ぶん残すか (0 で無制限)")
@click.option(
    "--deck-batch",
    default=25,
    help="1回に見に行くデッキ別ページの数 (0 で全部)。数日かけて一周する",
)
def cmd_collect(
    source: str,
    limit: int,
    dry_run: bool,
    with_league: bool,
    keep_days: int,
    deck_batch: int,
) -> None:
    """新着の優勝・準優勝デッキを集めて results.json に追記する。"""
    targets = SOURCE_NAMES if source == "all" else (source,)
    collected: list[DeckResult] = []
    failures: list[str] = []
    unreachable: list[str] = []

    for name in targets:
        module = _load_source(name)
        console.print(f"[cyan]{name}[/cyan] から収集中...")
        kwargs: dict = {"log": console.print}
        if name == "deckindex":
            # デッキ別ページは1枚が大きいので、日ごとに区切って巡回する
            kwargs["limit"] = DECK_PAGE_LIMIT
            kwargs["batch"] = deck_batch
        else:
            kwargs["limit"] = limit
        try:
            found = module.collect(**kwargs)
        except Exception as exc:  # 片方が落ちても、もう片方は生かす
            failures.append(f"{name}: {exc}")
            if _is_unreachable(exc):
                unreachable.append(name)
                console.print(f"  [yellow]つながりません[/yellow]: {exc}")
            else:
                console.print(f"  [red]失敗[/red]: {exc}")
            continue
        stamp = now_jst().isoformat(timespec="seconds")
        for record in found:
            record.collected_at = stamp
        console.print(f"  {len(found)} 件")
        collected.extend(found)

    if not collected:
        console.print("[yellow]新しく取れたデータがありません。[/yellow]")
        if failures and len(unreachable) == len(targets):
            # 全部が「つながらない」だった日。相手のサーバーの都合なので、
            # ここで失敗にすると毎回赤くなり、本当に壊れた日に気づけなくなる。
            # 記事は消えないので、次に動いたときにまとめて取れる。
            console.print(
                "[yellow]今日は収集元につながりませんでした。"
                "読み取り方の問題ではないので、次の実行にまわします。[/yellow]"
            )
            console.print(
                "[dim]データが古いままなら healthcheck が知らせます。[/dim]"
            )
            return
        if failures:
            console.print("[red]エラー:[/red] " + " / ".join(failures))
            sys.exit(1)
        return

    if with_league:
        from src.pokeca.sources import official

        # 同じイベントURLを何度も叩かないようキャッシュする
        cache: dict[str, str] = {}
        for record in collected:
            if record.league or not record.event_url:
                continue
            if record.event_url not in cache:
                cache[record.event_url] = official.fetch_league(record.event_url)
            record.league = cache[record.event_url]
        found = sum(1 for r in collected if r.league)
        console.print(f"リーグ区分を補完: {found}/{len(collected)} 件")

    collected = apply_aliases(collected)
    existing = load_results()

    if "pokecabook" in targets and "pokecabook" not in unreachable:
        collected.extend(_reread_articles(existing, collected))

    # 本物のデータが取れたら、動作確認用のサンプルは役目を終える。
    # 混ざったまま集計するとランキングが嘘になるので捨てる。
    samples = [r for r in existing if r.source == "sample"]
    if samples:
        existing = [r for r in existing if r.source != "sample"]
        console.print(f"[dim]サンプルデータ {len(samples)} 件を破棄しました。[/dim]")

    merged, added, updated = merge_results(existing, collected)

    console.print(
        f"[green]新規 {added} 件 / 補強 {updated} 件[/green] (合計 {len(merged)} 件)"
    )
    merged, fixed = sanitize_results(merged)
    if fixed:
        console.print(f"[dim]おかしいデッキ名 {fixed} 件を空にしました。[/dim]")

    # 今のシーズンより前の結果は落とす。収集元には前のシーズンの記事も
    # 残っているので、毎回ここで切らないと拾い直したものが戻ってくる。
    # 日付の直し (sanitize) のあとに切ること。直す前の日付で判定しないため
    merged, off_season = apply_season(merged)
    if off_season:
        console.print(f"[dim]シーズンより前の結果 {off_season} 件を落としました。[/dim]")

    named = sum(1 for r in merged if r.deck_name)
    console.print(f"デッキ名あり: {named}/{len(merged)} 件")
    events = Counter(r.event_type for r in merged)
    console.print(
        f"内訳: シティリーグ {events.get('city', 0)} 件 / "
        f"ジムバトル {events.get('gym', 0)} 件 / "
        f"デッキ {len({r.deck_key for r in merged if r.deck_name})} 種類"
    )

    before = len(merged)
    merged = prune_results(merged, keep_days=keep_days)
    if len(merged) < before:
        console.print(f"[dim]{before - len(merged)} 件の古いデータを削除しました。[/dim]")

    if dry_run:
        console.print("[yellow]--dry-run のため保存しませんでした。[/yellow]")
        return

    save_results(merged)
    console.print(f"保存しました: {RESULTS_FILE}")
    _prune_orphan_decklists(merged)

    if failures:
        console.print("[yellow]一部の収集元で失敗しています:[/yellow] " + " / ".join(failures))


def _reread_articles(
    existing: list[DeckResult], collected: list[DeckResult]
) -> list[DeckResult]:
    """店名が分からないままの記事を、1日に数本だけ読み直す。

    読めた記事は「読んだ日」を今日にしておく。それでも店名が取れなければ
    記事のほうに書かれていないということなので、毎日取りに行き続けない。
    """
    from src.pokeca.sources import pokecabook

    just_read = {pokecabook.article_of(r) for r in collected}
    urls = pokecabook.to_revisit(existing, just_read)
    if not urls:
        return []
    found, seen = pokecabook.revisit(urls, log=console.print)
    stamp = now_jst().isoformat(timespec="seconds")
    for record in found:
        record.collected_at = stamp
    for record in existing:
        if not record.store and pokecabook.article_of(record) in seen:
            record.collected_at = stamp
    console.print(f"  店名を取り直すために {len(seen)} 記事を読み直しました")
    return found


def _prune_orphan_decklists(results: list[DeckResult]) -> None:
    """どの結果からも指されていないデッキの中身 (60枚) を消す。

    結果が1件も無いときは何もしない。
    読み込みに失敗して空になったときに、中身まで全部消してしまわないため。
    """
    from src.pokeca.cardstore import load_decklists, prune_decklists, save_decklists

    keep = {r.deck_code for r in results if r.deck_code}
    if not keep:
        return
    decklists = load_decklists()
    kept, dropped = prune_decklists(decklists, keep)
    if dropped:
        save_decklists(kept)
        console.print(f"[dim]使われなくなったデッキの中身 {dropped} 件を削除しました。[/dim]")


@main.command("season")
@click.option("--apply", "do_apply", is_flag=True, help="実際に消す (付けなければ数えるだけ)")
def cmd_season(do_apply: bool) -> None:
    """今のシーズンより前の結果を消す。

    season.yaml を書きかえたあと、次の収集を待たずに反映したいときに使う。
    まずは --apply なしで、何件消えるかを確かめる。
    """
    season = load_season()
    if not season:
        console.print("[yellow]season.yaml が無いか、日付が読めません。何もしません。[/yellow]")
        return

    results = load_results()
    kept, dropped = apply_season(results, season)

    table = Table(title="シーズンの区切り")
    table.add_column("大会")
    table.add_column("この日から残す")
    table.add_column("今ある", justify="right")
    table.add_column("消える", justify="right", style="red")
    table.add_column("残る", justify="right", style="green")
    labels = {"city": "シティリーグ", "gym": "ジムバトル"}
    for event in sorted({r.event_type for r in results} | set(season)):
        before = sum(1 for r in results if r.event_type == event)
        after = sum(1 for r in kept if r.event_type == event)
        table.add_row(
            labels.get(event, event), season.get(event, "(区切りなし)"),
            str(before), str(before - after), str(after),
        )
    console.print(table)

    if not do_apply:
        console.print("[dim]--apply を付けると実際に消します。[/dim]")
        return
    if not kept:
        console.print("[red]全部消えてしまうので中止しました。日付を確かめてください。[/red]")
        sys.exit(1)

    save_results(kept)
    console.print(f"[green]{dropped} 件を消しました。[/green] 残り {len(kept)} 件")
    _prune_orphan_decklists(kept)


# ------------------------------------------------------------------
# build
# ------------------------------------------------------------------


def _last_updated() -> str:
    """結果を集めた日時。「2026/12/21 10:42」"""
    try:
        raw = json.loads(RESULTS_FILE.read_text(encoding="utf-8")).get("updated_at", "")
        return datetime.fromisoformat(raw).strftime("%Y/%m/%d %H:%M")
    except (OSError, ValueError, AttributeError):
        return now_jst().strftime("%Y/%m/%d %H:%M")


def _load_scout(results, cards):
    """muse が集めた話。形がおかしいものは、理由を画面に出して飛ばす。"""
    from src.pokeca import scout

    names, families = scout.known_names(results, cards)
    return scout.load(names, families, today=now_jst().date().isoformat())


def build_adult_pages(results, decklists, cards, folder: Path) -> dict[str, str]:
    """週報・相談の入口・AI向けの資料を作って書き出す。

    Returns:
        {folder からの道: 中身}。シティリーグの中身がまだ1件も無ければ空
    """
    from src.pokeca import ask, brief, facts, report, scout, study

    notes, problems = _load_scout(results, cards)
    for text in problems:
        console.print(f"  [yellow]scout[/yellow] {escape(text)}")
    weeks = facts.load(results, decklists, cards, today=now_jst().date().isoformat())
    if not weeks:
        return {}
    decks = [d for f in weeks for d in f.week.decks]
    readings = scout.load_readings()
    art = report.Pictures.load(decks, decklists, cards)
    known = {d.code: d for d in decks}
    for f in weeks:
        here = {d.code: d for d in f.week.decks}
        for text in study.problems(f.week.start, readings.get(f.week.start) or {}, here, known, art):
            console.print(f"  [yellow]readings[/yellow] {escape(text)}")
    files = {
        **report.build(weeks, art, notes=notes, readings=readings),
        **ask.build(decklists, cards),
        "ai/latest.md": brief.build(
            weeks, cards, updated=_last_updated(), notes=notes, problems=problems, readings=readings
        ),
    }
    for name, text in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    # シーズンの区切りで消えた週のページを残さない
    for old in folder.glob("report-[0-9]*.html"):
        if old.name not in files:
            old.unlink()
    return files


def hide_address(folder: Path) -> list[str]:
    """手で置いたページにも、アドレスを相手のサイトに伝えない1行を入れる。直した名前を返す。"""
    fixed = []
    for path in sorted(folder.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        if 'name="referrer"' in text:
            continue
        # 画像より前、できるだけ頭に。<head> が無いページでも、宣言のすぐ後なら効く
        spot = re.search(r"<head[^>]*>\n?", text, re.IGNORECASE) or re.match(
            r"\s*<!doctype[^>]*>\n?", text, re.IGNORECASE
        )
        at = spot.end() if spot else 0
        path.write_text(text[:at] + site.NO_REFERRER + text[at:], encoding="utf-8")
        fixed.append(path.name)
    return fixed


@main.command("build")
@click.option("--out", type=click.Path(path_type=Path), default=None, help="出力先HTML")
@click.option("--body-only", is_flag=True, help="body の中身だけ出力する")
def cmd_build(out: Path | None, body_only: bool) -> None:
    """results.json から全部のページを生成する。

    --out か --body-only を付けたときは、子ども向けページだけを作る。
    """
    from src.pokeca.cardstore import load_cards, load_decklists

    results = load_results()
    is_sample = bool(results) and all(r.source == "sample" for r in results)
    decklists, cards = load_decklists(), load_cards()
    # デッキの中身をまだ持っていなければ、従来どおり一覧とランキングだけになる
    data = site.build_data(
        results,
        is_sample=is_sample,
        decklists=decklists,
        cards=cards,
    )
    html = site.build_html(data, standalone=not body_only)

    target = out or (SITE_DIR / "index.html")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")

    console.print(f"[green]生成しました[/green]: {target} ({len(html.encode()):,} バイト)")
    console.print(f"  結果 {len(results)} 件 / デッキ {len(data['decks'])} 種類")
    console.print(
        f"  載せた結果 {len(data['wins'])} 件 / 中身を載せたデッキ {len(data['inside'])} 種類 / カード {len(data['cards'])} 枚"
    )
    if is_sample:
        console.print("[yellow]※ サンプルデータで生成しています。[/yellow]")
    if out is None and not body_only and not is_sample:
        try:
            files = build_adult_pages(results, decklists, cards, SITE_DIR)
        except Exception:
            # 週報が作れなくても、子ども向けページの公開は止めない。
            # 前の日のページが残り、healthcheck が日時のずれを見つけて知らせる
            console.print_exception()
            console.print("[red]週報を作れませんでした。前のページのままです。[/red]")
        else:
            size = sum(len(text.encode("utf-8")) for text in files.values())
            console.print(f"  週報・AI向けの資料など {len(files)} 個 ({size:,} バイト)")
    if out is None and not body_only:
        for name in hide_address(SITE_DIR):
            console.print(f"  {name} に、アドレスを伝えない指定を足しました")


def _adult_pages_behind() -> bool:
    """週報とAI向けの資料が、いまの結果から作られたものになっていないか。"""
    brief_file = SITE_DIR / "ai" / "latest.md"
    if not brief_file.exists():
        return False
    return f"データを集めた日時: {_last_updated()}" not in brief_file.read_text(encoding="utf-8")


@main.command("scout-check")
def cmd_scout_check() -> None:
    """muse が集めた話 (data/pokeca/scout/*.yaml) の形を確かめる。"""
    from src.pokeca.cardstore import load_cards

    notes, problems = _load_scout(load_results(), load_cards())
    for text in problems:
        console.print(f"[yellow]{escape(text)}[/yellow]")
    blocked = [p for p in problems if "確認:" not in p]
    console.print(f"載るもの {len(notes)}件 / 直さないと載らないところ {len(blocked)}か所")
    if blocked:
        sys.exit(1)


# ------------------------------------------------------------------
# list / rank
# ------------------------------------------------------------------


@main.command("list")
@click.option("--rank", type=click.Choice(["1", "2", "all"]), default="all")
@click.option("--event", type=click.Choice(["city", "gym", "all"]), default="all")
@click.option("--deck", default="", help="デッキ名で絞り込み (部分一致)")
@click.option("--limit", default=30)
def cmd_list(rank: str, event: str, deck: str, limit: int) -> None:
    """保存済みの結果を一覧表示する (親の確認用)。"""
    results = load_results()
    if rank != "all":
        results = [r for r in results if r.rank == int(rank)]
    if event != "all":
        results = [r for r in results if r.event_type == event]
    if deck:
        results = [r for r in results if deck.lower() in r.deck_name.lower()]

    if not results:
        console.print("[yellow]該当するデータがありません。[/yellow]")
        return

    scope = {"city": "シティリーグ", "gym": "ジムバトル"}.get(event, "すべての大会")
    table = Table(title=f"{scope} 結果 ({len(results)} 件)")
    table.add_column("開催日", style="cyan")
    table.add_column("大会", style="dim")
    table.add_column("順位")
    table.add_column("デッキ", style="bold")
    table.add_column("店舗", style="dim")
    table.add_column("コード", style="dim")

    for record in results[:limit]:
        table.add_row(
            record.date,
            record.event_label,
            record.rank_label,
            record.deck_name or "[dim](名前なし)[/dim]",
            f"{record.prefecture} {record.store}".strip() or "-",
            record.deck_code or "-",
        )
    console.print(table)


@main.command("rank")
@click.option("--days", default=7, help="集計期間 (0 で全期間)")
@click.option("--event", type=click.Choice(["city", "gym", "all"]), default="all")
def cmd_rank(days: int, event: str) -> None:
    """デッキ別の優勝回数ランキングを表示する。"""
    results = load_results()
    if event != "all":
        results = [r for r in results if r.event_type == event]
    ranked = aggregate.deck_ranking(results, days=days)
    if not ranked:
        console.print("[yellow]集計できるデータがありません。[/yellow]")
        return

    label = "全期間" if days <= 0 else f"直近 {days} 日"
    scope = {"city": "シティリーグ", "gym": "ジムバトル"}.get(event, "すべての大会")
    table = Table(title=f"デッキランキング ({scope} / {label})")
    table.add_column("#", justify="right")
    table.add_column("デッキ", style="bold")
    table.add_column("優勝", justify="right", style="yellow")
    table.add_column("準優勝", justify="right", style="cyan")

    for entry in ranked[:20]:
        table.add_row(
            str(entry["position"]),
            entry["deck_name"],
            str(entry["first"]),
            str(entry["second"]),
        )
    console.print(table)


# ------------------------------------------------------------------
# デッキの中身を見る
# ------------------------------------------------------------------


def _load_corpus():
    """大会結果と60枚の中身を突き合わせたものを返す。"""
    from src.pokeca import analysis
    from src.pokeca.cardstore import load_cards, load_decklists

    decklists = load_decklists()
    if not decklists:
        console.print(
            "[yellow]デッキの中身をまだ持っていません。"
            "先に fetch-decks を実行してください。[/yellow]"
        )
        sys.exit(1)
    return analysis.build_corpus(load_results(), decklists, load_cards())


def _resolve_deck(corpus, name: str):
    """デッキ名の一部から、対象のデッキ群を絞る。

    子どもが「ドラパルト」とだけ打っても引けるように、部分一致で探す。
    """
    from src.pokeca import analysis

    keys = {d.deck_key: d.deck_name for d in corpus}
    hits = [k for k in keys if name in k or name in keys[k]]
    if not hits:
        console.print(f"[yellow]「{name}」に当てはまるデッキがありません。[/yellow]")
        counts = Counter(d.deck_name for d in corpus)
        console.print("[dim]例: " + " / ".join(n for n, _ in counts.most_common(8)) + "[/dim]")
        sys.exit(1)
    # 一番件数の多いものを採る
    counts = Counter(d.deck_key for d in corpus if d.deck_key in hits)
    key = counts.most_common(1)[0][0]
    return key, keys[key], analysis.select(corpus, deck_key=key)


def _share(row: dict) -> str:
    return f"{row['decks']}/{row['total']} ({row['share'] * 100:.0f}%)"


@main.command("cards")
@click.argument("deck_name")
@click.option("--event", type=click.Choice(["city", "gym", "all"]), default="all")
def cmd_cards(deck_name: str, event: str) -> None:
    """あるデッキ名の中身が、勝っているデッキ同士でどう違うかを見る。

    「ほぼ全部に入っているカード」と「入れる人と入れない人がいるカード」を
    分けて出す。同じドラパルトでも中身がどう違うのか、はここに出る。
    """
    from src.pokeca import analysis

    corpus = _load_corpus()
    if event != "all":
        corpus = analysis.select(corpus, event_type=event)
    key, label, decks = _resolve_deck(corpus, deck_name)

    groups = analysis.core_and_flex(analysis.adoption(decks))
    console.print(f"\n[bold]{label}[/bold]  {len(decks)} デッキぶんの中身から\n")
    for title, rows in groups.items():
        if not rows:
            continue
        table = Table(title=title)
        table.add_column("カード", style="bold")
        table.add_column("入れているデッキ", justify="right")
        table.add_column("平均", justify="right", style="cyan")
        table.add_column("枚数の内訳", style="dim")
        for row in rows[:30]:
            spread = " ".join(f"{n}枚:{c}件" for n, c in row["distribution"].items())
            table.add_row(row["name"], _share(row), f"{row['average']:.1f}", spread)
        console.print(table)


@main.command("decks-with")
@click.argument("card_name")
def cmd_decks_with(card_name: str) -> None:
    """あるカードを使っているデッキを探す。

    「マシマシラを使ったデッキにはどんなデッキがあるのか」に答える。
    """
    from src.pokeca import analysis

    corpus = _load_corpus()
    index = analysis.card_index(corpus)
    hits = analysis.find_cards(index, card_name)
    if not hits:
        console.print(f"[yellow]「{card_name}」を使っているデッキはありません。[/yellow]")
        return

    for name, data in hits[:5]:
        table = Table(title=f"{name}  ({data['decks']} デッキ / 平均 {data['average']:.1f}枚)")
        table.add_column("デッキ", style="bold")
        table.add_column("件数", justify="right")
        for deck_name, count in list(data["archetypes"].items())[:15]:
            table.add_row(deck_name, str(count))
        console.print(table)


@main.command("variants")
@click.argument("deck_name")
def cmd_variants(deck_name: str) -> None:
    """同じデッキ名の中にある「型」を、分かれ目のカードで分けて出す。"""
    from src.pokeca import analysis

    corpus = _load_corpus()
    key, label, decks = _resolve_deck(corpus, deck_name)
    groups = analysis.variants(decks)
    if not groups:
        console.print(
            f"[yellow]{label} は {len(decks)} デッキしか無いか、"
            "中身がほとんど同じで、型に分けられません。[/yellow]"
        )
        return

    table = Table(title=f"{label} の型  ({len(decks)} デッキ)")
    table.add_column("入っているカード", style="bold")
    table.add_column("件数", justify="right")
    table.add_column("割合", justify="right", style="cyan")
    table.add_column("デッキコードの例", style="dim")
    for group in groups:
        table.add_row(
            " + ".join(group["cards"]) or "(どれも入れない)",
            str(group["decks"]),
            f"{group['share'] * 100:.0f}%",
            " ".join(group["examples"]),
        )
    console.print(table)

    left = analysis.variant_coverage(decks, groups)
    if left:
        console.print(
            f"[dim]残り {left} デッキは、この分け方ではどれにも当てはまらなかった。"
            "型はこれで全部、という意味ではない。[/dim]"
        )


@main.command("check")
@click.argument("deck_code")
@click.option("--against", default="", help="比べる相手のデッキ名 (省略すると一番近いものを探す)")
def cmd_check(deck_code: str, against: str) -> None:
    """自分のデッキを、勝っているデッキと見比べる。

    公式サイトで作ったデッキのコードを渡すと、そのデッキと勝っている
    デッキの中身の違いを並べる。

    強い・弱いは言わない。勝っているデッキが何を入れているか、自分と
    どこが違うかを出すところまで。そこから先は本人が決めること。
    """
    from src.pokeca import analysis
    from src.pokeca.cardstore import expand, load_cards, load_decklists
    from src.pokeca.sources import official_deck

    cards = load_cards()
    mine = load_decklists().get(deck_code)
    if mine:
        # 保存済みのデッキはIDと枚数だけなので、カード表で名前を補う
        entries = expand(mine, cards)
    else:
        fetched, reason = official_deck.fetch_decklist(deck_code)
        if not fetched:
            console.print(f"[red]デッキを読めませんでした[/red]: {reason}")
            sys.exit(1)
        entries = fetched["cards"]

    counts: dict[str, int] = {}
    for card in entries:
        if card.get("name"):
            counts[card["name"]] = counts.get(card["name"], 0) + card.get("count", 0)

    corpus = _load_corpus()
    if against:
        key, label, decks = _resolve_deck(corpus, against)
    else:
        # 同じカードを一番多く共有しているデッキ名を相手に選ぶ
        overlap: Counter[str] = Counter()
        for deck in corpus:
            shared = sum(min(counts.get(n, 0), c) for n, c in deck.counts.items())
            overlap[deck.deck_key] = max(overlap[deck.deck_key], shared)
        if not overlap:
            console.print("[yellow]比べられるデッキがありません。[/yellow]")
            sys.exit(1)
        key = overlap.most_common(1)[0][0]
        label = next(d.deck_name for d in corpus if d.deck_key == key)
        decks = analysis.select(corpus, deck_key=key)

    report = analysis.compare(counts, decks)
    console.print(
        f"\n[bold]{deck_code}[/bold] を "
        f"[bold]{label}[/bold] の勝ちデッキ {report['total']} 件と見比べます\n"
    )

    if report["missing"]:
        table = Table(title="勝っているデッキによく入っていて、自分には無いカード")
        table.add_column("カード", style="bold")
        table.add_column("入れているデッキ", justify="right")
        table.add_column("平均", justify="right", style="cyan")
        for row in report["missing"][:20]:
            table.add_row(row["name"], _share(row), f"{row['average']:.1f}")
        console.print(table)

    if report["different"]:
        table = Table(title="枚数がちがうカード")
        table.add_column("カード", style="bold")
        table.add_column("自分", justify="right")
        table.add_column("勝ちデッキの平均", justify="right", style="cyan")
        for row in report["different"][:20]:
            table.add_row(row["name"], str(row["yours"]), f"{row['average']:.1f}")
        console.print(table)

    if report["extra"]:
        names = "  ".join(f"{r['name']}×{r['yours']}" for r in report["extra"][:20])
        console.print(f"\n[bold]自分だけが入れているカード[/bold]\n  {names}")
        console.print(
            "[dim]勝っているデッキに無いから弱い、ということではない。"
            "何のために入れたのかを説明できるかどうかが大事。[/dim]"
        )


@main.command("deck-link")
@click.option("--code", default="", help="もとにするデッキのコード")
@click.option("--list", "list_file", type=click.Path(exists=True, path_type=Path), default=None,
              help="60枚を1行に1種類ずつ書いたファイル (--code の代わり)")
@click.option("--out", "out_", multiple=True, help="抜くカード。例: --out 'クラッシュハンマー 3'")
@click.option("--in", "in_", multiple=True, help="入れるカード。例: --in 'ユキワラシ 2'")
@click.option("--title", default="", help="ページの見出し")
def cmd_deck_link(code: str, list_file: Path | None, out_, in_, title: str) -> None:
    """60枚を組みかえ、決まりに合うかを確かめて、絵で見せるリンクを出す。

    Claude が相談に答えるときに使う (docs/ASK.md)。
    名前が同じでワザのちがうカードは、名前の代わりにカードIDで書ける。
    """
    from src.pokeca import ask
    from src.pokeca.cardstore import load_cards, load_decklists
    from src.pokeca.sources import official_deck

    cards, decklists = load_cards(), load_decklists()
    unseen: dict[str, dict] = {}  # まだだれも入賞していないカード
    try:
        entries = decklists.get(code, {}).get("cards")
        if code and not entries:
            fetched, reason = official_deck.fetch_decklist(code)
            if not fetched:
                raise ValueError(f"デッキを読めなかった: {reason}")
            unseen = {str(c["id"]): c for c in fetched["cards"] if str(c["id"]) not in cards}
            entries = [[c["id"], c["count"]] for c in fetched["cards"]]
        versions = ask.Versions({**cards, **unseen}, decklists)
        if list_file:
            lines = list_file.read_text(encoding="utf-8").splitlines()
            deck: Counter[int] = Counter()
            for number, count in (ask.read_line(x, versions) for x in lines if x.strip()):
                deck[number] += count
        else:
            deck = ask.numbered(entries or [], versions)
        out = [ask.read_line(x, versions) for x in out_]
        into = [ask.read_line(x, versions) for x in in_]
        deck = ask.swap(deck, out, into, versions)
    except ValueError as error:
        console.print(f"[red]{escape(str(error))}[/red]")
        sys.exit(1)
    for number, count in sorted(deck.items(), key=lambda kv: (versions.rows[kv[0]]["s"], kv[0])):
        click.echo(f"{versions.name(number)} {count}")
    wrong = ask.problems(deck, versions)
    for text in wrong:
        console.print(f"[red]{escape(text)}[/red]")
    if wrong:
        sys.exit(1)
    click.echo("\n" + ask.link(deck, versions, title=title, out=out, into=into, unseen=set(unseen)))


@main.command("board-link")
@click.argument("file", type=click.Path(exists=True, path_type=Path))
@click.option("--title", default="", help="ページの見出し")
def cmd_board_link(file: Path, title: str) -> None:
    """盤面を確かめ、出ているカードの文を並べて、絵で見せるリンクを出す。

    Claude が「次の一手は？」に答えるときに使う (docs/ASK.md)。書き方は board.py にある。
    """
    from src.pokeca import ask, board
    from src.pokeca.cardstore import load_cards, load_decklists

    versions = ask.Versions(load_cards(), load_decklists())
    try:
        scenes = board.read(file.read_text(encoding="utf-8"), versions)
    except (ValueError, TypeError, AttributeError, yaml.YAMLError) as error:
        console.print(f"[red]{escape(str(error))}[/red]")
        sys.exit(1)
    wrong = []
    for scene in scenes:
        click.echo(board.sheet(scene, versions) + "\n")
        wrong += [f"{scene.title}: {text}" for text in board.problems(scene, versions)]
    for text in wrong:
        console.print(f"[red]{escape(text)}[/red]")
    if wrong:
        sys.exit(1)
    click.echo(board.link(scenes, versions, title=title))


# ------------------------------------------------------------------
# fetch-decks / fetch-cards
# ------------------------------------------------------------------


@main.command("fetch-decks")
@click.option("--limit", default=200, help="1回に取りに行くデッキ数 (0 で全部)")
def cmd_fetch_decks(limit: int) -> None:
    """優勝・準優勝デッキの中身 (60枚) を取得して保存する。

    デッキの中身は一度確定したら変わらないので、すでに持っているものは
    取りに行かない。初回だけ時間がかかり、以後は新着ぶんだけで済む。
    """
    from src.pokeca.cardstore import load_decklists, save_decklists
    from src.pokeca.sources import official_deck

    known = load_decklists()
    codes = [r.deck_code for r in load_results() if r.deck_code]
    todo = [c for c in dict.fromkeys(codes) if c not in known]
    if limit > 0:
        todo = todo[:limit]

    if not todo:
        console.print(f"[green]すべて取得済みです[/green] ({len(known)} デッキ)")
        return

    console.print(f"取得対象: {len(todo)} デッキ (保有 {len(known)})")
    console.print(f"[dim]1.5秒間隔なので約 {len(todo) * 1.5 / 60:.0f} 分かかります[/dim]")

    ok = failed = 0
    unconfirmed: set[str] = set()
    for index, code in enumerate(todo, start=1):
        deck, reason = official_deck.fetch_decklist(code)
        if deck:
            known[code] = deck
            unconfirmed.update(official_deck.unconfirmed_sections(deck))
            ok += 1
        else:
            failed += 1
            if failed <= 3:
                console.print(f"  [red]失敗[/red] {code}: {reason}")
        # 最初の10件が全滅なら、続けても同じことを繰り返すだけ。
        # 相手のサーバーに無駄なアクセスをかけないうちに止める。
        if index == 10 and ok == 0:
            console.print(
                "[red]10件連続で失敗したため中止します。"
                "上の理由を見て取得方法を直してください。[/red]"
            )
            sys.exit(1)
        if index % 25 == 0 or index == len(todo):
            console.print(f"  {index}/{len(todo)}  成功 {ok} / 失敗 {failed}")
            save_decklists(known)  # 途中で落ちても取得ぶんは残す

    save_decklists(known)
    console.print(f"[green]完了[/green]: {ok} デッキを追加 (合計 {len(known)})")
    if failed:
        console.print(f"[yellow]{failed} デッキは60枚揃わず取得できませんでした[/yellow]")
    if unconfirmed:
        # 公式の入力欄のうち意味を確かめていないものに、実際にカードが入っていた。
        # 区分名が仮のままなので、実物を見て直す手がかりを残す。
        console.print(
            f"[yellow]まだ意味の分からない欄にカードが入っていました: "
            f"{', '.join(sorted(unconfirmed))}[/yellow]"
        )
        console.print(
            "[dim]official_deck.SECTION_FIELDS の区分名を実物に合わせて直してください。[/dim]"
        )


@main.command("fetch-cards")
@click.option("--limit", default=300, help="1回に取りに行くカード数 (0 で全部)")
@click.option(
    "--refresh",
    is_flag=True,
    help="取得済みのカードも取り直す (読み取り方を直したときに使う)",
)
@click.option(
    "--gaps",
    is_flag=True,
    help="効果文にすき間があるカードだけ取り直す (マークが落ちているぶん)",
)
def cmd_fetch_cards(limit: int, refresh: bool, gaps: bool) -> None:
    """デッキに入っているカードの内容 (HP・ワザ・特性) を取得して保存する。

    公式のカードは数千枚あるが、取りに行くのは優勝デッキに実際に
    出てくるカードだけ。カードの内容は変わらないので取得は一度きり。
    """
    from src.pokeca.cardstore import load_cards, load_decklists, needs_detail, save_cards
    from src.pokeca.sources import official_card

    decklists = load_decklists()
    if not decklists:
        console.print("[yellow]先に fetch-decks を実行してください。[/yellow]")
        sys.exit(1)

    known = load_cards()
    # 名前だけ入っているカードは「取得済み」ではない。ワザや特性が
    # 入っているかどうかで判断する。
    if refresh:
        # 読み取り方を直したときは、取得済みでも中身が古い。全部取り直す。
        from src.pokeca.cardstore import card_ids_in

        todo = sorted(card_ids_in(decklists))
    elif gaps:
        # マークが落ちたカードだけ取り直す。全部取り直すより桁違いに速い。
        from src.pokeca.cardstore import gapped_ids

        todo = gapped_ids(decklists, known)
    else:
        todo = needs_detail(decklists, known)
    have = sum(1 for c in known.values() if c.get("detail"))
    if limit > 0:
        todo = todo[:limit]

    if not todo:
        console.print(f"[green]すべて取得済みです[/green] ({have} カード)")
        return

    console.print(f"取得対象: {len(todo)} カード (保有 {have})")
    console.print(f"[dim]1.5秒間隔なので約 {len(todo) * 1.5 / 60:.0f} 分かかります[/dim]")

    ok = failed = 0
    for index, card_id in enumerate(todo, start=1):
        card, reason = official_card.fetch_card(card_id)
        if card:
            # デッキページ経由で入っている情報 (収録セット・区分・画像) は
            # 消さずに残す
            known[card_id] = {**known.get(card_id, {}), **card, "detail": True}
            ok += 1
        else:
            failed += 1
            if failed <= 3:
                console.print(f"  [red]失敗[/red] {card_id}: {reason}")
        if index == 10 and ok == 0:
            console.print(
                "[red]10件連続で失敗したため中止します。"
                "上の理由を見て取得方法を直してください。[/red]"
            )
            sys.exit(1)
        if index % 25 == 0 or index == len(todo):
            console.print(f"  {index}/{len(todo)}  成功 {ok} / 失敗 {failed}")
            save_cards(known)

    save_cards(known)
    detailed = sum(1 for c in known.values() if c.get("detail"))
    console.print(f"[green]完了[/green]: {ok} カードを追加 (合計 {detailed})")
    if failed:
        console.print(
            f"[yellow]{failed} カードは取得できませんでした "
            "(次回の実行で取り直します)[/yellow]"
        )


@main.command("name-decks")
@click.option("--dry-run", is_flag=True, help="保存せず、付く名前だけ表示する")
@click.option("--check", is_flag=True, help="手本を1件ずつ抜いて当てさせ、精度を出す")
def cmd_name_decks(dry_run: bool, check: bool) -> None:
    """名前の無い結果 (シティリーグ) に、デッキの中身から名前を付ける。

    シティリーグは収集元がデッキ名を出さないので、同じシーズンの
    ジムバトル (名前と中身がそろっている) を手本にして当てる。
    中身をまだ取っていない結果は、次の実行に回る。
    """
    from src.pokeca import classify
    from src.pokeca.cardstore import load_cards, load_decklists

    results = load_results()
    decklists = load_decklists()
    cards = load_cards()

    if check:
        namer = classify.build_namer(results, decklists, cards)
        right, wrong, skipped, mistakes = classify.leave_one_out(namer)
        decided = right + wrong
        console.print(
            f"手本 {len(namer.examples)} 件: 当たり {right} / はずれ {wrong} / "
            f"決めなかった {skipped}"
        )
        if decided:
            console.print(
                f"  名前を付けたうちの正解 {right / decided:.1%} / "
                f"名前を付けた割合 {decided / len(namer.examples):.1%}"
            )
        for (truth, guessed), n in mistakes.most_common():
            console.print(f"  [yellow]{truth} → {guessed}[/yellow] {n}件")
        return

    named, undecided = classify.name_decks(results, decklists, cards)
    guessed = Counter(r.deck_name for r in results if r.deck_name_guessed)
    console.print(f"中身から名前を付けた: {named} 件 / 決められなかった: {undecided} 件")
    for name, n in guessed.most_common():
        console.print(f"  {name} {n}")
    waiting = sum(
        1 for r in results if not r.deck_name and r.deck_code and r.deck_code not in decklists
    )
    if waiting:
        console.print(f"[dim]中身をまだ取っていない {waiting} 件は次の実行に回します[/dim]")
    if dry_run:
        console.print("[yellow]--dry-run のため保存しません[/yellow]")
        return
    save_results(results)


# ------------------------------------------------------------------
# probe
# ------------------------------------------------------------------

PROBE_TARGETS = [
    ("robots.txt", "https://pokecabook.com/robots.txt"),
    ("REST: カテゴリ", "https://pokecabook.com/wp-json/wp/v2/categories?slug=city-league"),
    ("REST: 記事", "https://pokecabook.com/wp-json/wp/v2/posts?per_page=1"),
    ("RSS: サイト全体", "https://pokecabook.com/feed/"),
    ("RSS: シティリーグ", "https://pokecabook.com/archives/category/tournament/city-league/feed/"),
    ("RSS: デッキ別", "https://pokecabook.com/archives/category/deck-recipe/feed/"),
    ("HTML: 一覧", "https://pokecabook.com/archives/category/tournament/city-league"),
    ("HTML: 記事", "https://pokecabook.com/archives/320777"),
    ("HTML: デッキ一覧", "https://pokecabook.com/archives/1417"),
]


# カードごとに1行ずつ並ぶ索引データ。件数だけ分かればよく、全部出すと
# ログが埋まるので折りたたむ。
INDEX_ASSIGN_RE = re.compile(r"^\s*PCGDECK\.(\w+)\[\s*(\d+)\s*\]\s*=")
WRAP_WIDTH = 165


def _emit(text: str, indent: str = "  ") -> None:
    """長い行を折り返して素の print で出す。

    rich は角括弧をマークアップとして解釈してしまううえ、幅で切り捨てる。
    調査結果は1文字も落としたくないので、ここだけは console を使わない。
    """
    for i in range(0, len(text), WRAP_WIDTH):
        print(f"{indent}{text[i : i + WRAP_WIDTH]}")


def _dump_scripts(html: str) -> None:
    """<script> を順に出す。索引データだけは件数にまとめる。"""
    soup = BeautifulSoup(html, "html.parser")
    for n, tag in enumerate(soup.find_all("script"), 1):
        src = tag.get("src")
        body = tag.string or tag.get_text() or ""
        if src:
            print(f"\n-- script {n}: src={src}")
            continue
        if not body.strip():
            continue
        print(f"\n-- script {n}: インライン {len(body):,} 文字")

        folded: Counter[str] = Counter()
        samples: dict[str, str] = {}
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            match = INDEX_ASSIGN_RE.match(line)
            if match:
                # PCGDECK.searchItemName[47847]='...' のような索引行
                folded[match.group(1)] += 1
                samples.setdefault(match.group(1), stripped)
                continue
            _emit(stripped)
        for name, count in folded.most_common():
            print(f"  [索引 {count}件] PCGDECK.{name}[...] 例:")
            _emit(samples[name][:400], indent="      ")


def _dump_form_fields(html: str) -> None:
    """input / textarea / select をそのまま出す。

    JSが組み立てる画面でも、元になる値はたいてい hidden で埋まっている。
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["input", "textarea", "select"]):
        attrs = " ".join(f'{k}="{v}"' for k, v in tag.attrs.items())
        _emit(f"<{tag.name} {attrs}>")
        inner = tag.get_text(strip=True)
        if inner:
            _emit(f"    中身({len(inner)}文字): {inner[:600]}", indent="  ")


@main.command("dump-official")
@click.option("--deck-code", default="", help="調べるデッキコード (既定は保存済みの先頭)")
def cmd_dump_official(deck_code: str) -> None:
    """公式のデッキページの素のレスポンスを、そのまま調べて表示する。

    ブラウザで保存したHTMLはJavaScript実行後のDOMなので、実際に返ってくる
    HTMLとは別物。カード表がJSで組み立てられている場合、データの在り処は
    素のHTMLの中にある。それを突き止めるための調査用。

    前回の調査で「外部APIは無く、カード名とIDは素のHTMLに直接書かれている」
    ことまでは分かった。足りないのは **枚数** なので、インラインJSと
    フォームの値を余さず出す。
    """
    from src.pokeca import http
    from src.pokeca.sources import official_deck

    if not deck_code:
        codes = [r.deck_code for r in load_results() if r.deck_code]
        deck_code = codes[0] if codes else ""
    if not deck_code:
        console.print("[yellow]デッキコードがありません。[/yellow]")
        sys.exit(1)

    routes = [
        ("result.html", official_deck.deck_url(deck_code)),
        # 「デッキ一覧画像を表示する」ボタンの飛び先。
        # サーバ側で組み立てていれば、こちらの方が素直に読める。
        ("thumbs.html", f"{official_deck.BASE}/deck/thumbs.html/deckID/{deck_code}/"),
    ]

    for label, url in routes:
        print(f"\n{'=' * 70}\n=== {label}  {url}\n{'=' * 70}")
        try:
            html = http.get_text(url, respect_robots=False)
        except Exception as exc:
            print(f"  取得できず: {type(exc).__name__} {exc}")
            continue
        print(f"HTML {len(html):,} 文字 / cardName_ {html.count('cardName_')}箇所 / 「枚」 {html.count('枚')}箇所")

        print("\n■ インラインJS")
        _dump_scripts(html)

        print("\n■ フォームの値 (input / textarea / select)")
        _dump_form_fields(html)

        path = INSPECT_DIR / f"official-{label}-{deck_code}.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")
        print(f"\n全文を保存: {path}")


@main.command("dump-card")
@click.option("--card-id", default="50452", help="調べるカードID")
def cmd_dump_card(card_id: str) -> None:
    """カード詳細ページが素のGETで読めるかを確かめる。

    デッキの中身とカードの内容は別々の経路。片方が駄目でも、もう片方は
    生きているかもしれないので、分けて確認できるようにしておく。
    """
    from src.pokeca import http
    from src.pokeca.sources import official_card

    url = official_card.card_url(card_id)
    print(f"=== カード詳細 {url}")
    try:
        html = http.get_text(url, respect_robots=False)
    except Exception as exc:
        print(f"  取得できず: {type(exc).__name__} {exc}")
        sys.exit(1)

    print(f"HTML {len(html):,} 文字 / RightBox {html.count('RightBox')}箇所 / h4 {html.count('<h4')}箇所")
    card = official_card.parse_card(html, card_id)
    for line in json.dumps(card, ensure_ascii=False, indent=1).splitlines():
        _emit(line)

    path = INSPECT_DIR / f"official-card-{card_id}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    print(f"\n全文を保存: {path}")


@main.command("check-images")
@click.option("--count", default=5, help="確かめる枚数")
def cmd_check_images(count: int) -> None:
    """カード画像が外から引けるかを確かめる。

    子ども向けページはカード画像を公式から直接読み込んでいる。断られると
    画面は空枠が並ぶだけになり、しかもエラーは出ないので気付けない。
    引けなくなったらここで分かるようにしておく。
    """
    from src.pokeca import http
    from src.pokeca.cardstore import load_cards
    from src.pokeca.site import CARD_BACK, CARD_IMAGE_BASE, CARD_IMAGE_PREFIX

    paths = [
        card["image"][len(CARD_IMAGE_PREFIX):]
        for card in load_cards().values()
        if (card.get("image") or "").startswith(CARD_IMAGE_PREFIX)
    ]
    if not paths:
        console.print("[yellow]カード画像のURLをまだ持っていません。[/yellow]")
        return

    # カードの裏は、引けなければ自分で描いた絵に替わる。止めずに、知らせるだけ
    try:
        back = http.get(CARD_BACK, respect_robots=False)
        console.print(f"  カードの裏: {back.status_code} {back.headers.get('Content-Type')} {len(back.content):,}バイト")
    except Exception as exc:
        console.print(f"  カードの裏: 引けない ({type(exc).__name__})")

    ok = 0
    for path in paths[:count]:
        url = CARD_IMAGE_BASE + path
        try:
            response = http.get(url, respect_robots=False)
            kind = (response.headers.get("Content-Type") or "").split(";")[0]
            size = len(response.content)
            good = response.status_code == 200 and kind.startswith("image")
            ok += good
            mark = "[green]OK[/green]" if good else "[red]NG[/red]"
            console.print(f"  {mark} {response.status_code} {kind} {size:,}バイト  {path}")
        except Exception as exc:
            console.print(f"  [red]NG[/red] {type(exc).__name__} {exc}  {path}")

    tried = len(paths[:count])
    if ok == tried:
        console.print(f"[green]カード画像は外から読める[/green] ({ok}/{tried})")
    else:
        console.print(
            f"[red]カード画像が読めません ({ok}/{tried})[/red]\n"
            "[dim]直リンクを断られている可能性がある。"
            "ページは空枠が並ぶだけになるので、画像をやめる判断が要る。[/dim]"
        )
        sys.exit(1)


@main.command("probe-official")
@click.option("--deck-code", default="", help="調べるデッキコード (既定は保存済みの先頭)")
def cmd_probe_official(deck_code: str) -> None:
    """公式サイトが素のGETで何を返すか調べる。

    ブラウザで保存したHTMLはJavaScriptが動いた後のDOMなので、
    素のGETでは中身が空、ということが起こりうる。
    実際に何が返っているのかをここで確かめる。
    """
    from src.pokeca import http
    from src.pokeca.sources import official_card, official_deck

    if not deck_code:
        codes = [r.deck_code for r in load_results() if r.deck_code]
        if not codes:
            console.print("[yellow]デッキコードがありません。[/yellow]")
            sys.exit(1)
        deck_code = codes[0]

    # カード画像は子ども向けページに直接並べるので、外から引けるかが重要。
    # 引けないなら、そもそも画像を載せる設計自体が成り立たない。
    from src.pokeca.cardstore import load_cards
    from src.pokeca.site import CARD_IMAGE_BASE, CARD_IMAGE_PREFIX

    image_url = ""
    for card in load_cards().values():
        path = card.get("image") or ""
        if path.startswith(CARD_IMAGE_PREFIX):
            image_url = CARD_IMAGE_BASE + path[len(CARD_IMAGE_PREFIX):]
            break

    targets = [
        ("デッキ result.html", official_deck.deck_url(deck_code)),
        ("デッキ confirm.html", official_deck.deck_url_fallback(deck_code)),
        ("カード詳細", official_card.card_url("50452")),
        ("robots.txt", "https://www.pokemon-card.com/robots.txt"),
    ]
    if image_url:
        targets.append(("カード画像", image_url))

    for label, url in targets:
        console.print(f"\n[cyan]{label}[/cyan]  {url}")
        try:
            allowed = http.can_fetch(url)
            console.print(f"  robots.txt の許可: {allowed}")
            response = http.get(url, respect_robots=False)
            kind = (response.headers.get("Content-Type") or "").split(";")[0]
            if not kind.startswith("text") and "html" not in kind:
                # 画像などはそのまま出せない。届いたかどうかだけ分かればよい。
                console.print(
                    f"  HTTP {response.status_code} / {kind} / "
                    f"{len(response.content):,} バイト"
                )
                continue
            body = response.text
            console.print(f"  HTTP {response.status_code} / {len(body):,} 文字")
            markers = {
                "cardName_ (カード表)": body.count("cardName_"),
                "PCGDECK (JS)": body.count("PCGDECK"),
                "ポケモン (": body.count("ポケモン ("),
                "RightBox (カード詳細)": body.count("RightBox"),
            }
            for name, count in markers.items():
                mark = "[green]✓[/green]" if count else "[red]✗[/red]"
                console.print(f"    {mark} {name}: {count}")
            head = " ".join(body[:220].split())
            console.print(f"  [dim]冒頭: {head}[/dim]")
        except Exception as exc:
            console.print(f"  [red]{type(exc).__name__}[/red]: {exc}")


@main.command("probe")
def cmd_probe() -> None:
    """どの取得経路が使えるかを調べる。

    REST API が閉じられている等で収集できないとき、これを実行すると
    どこまで届いているのかが1回で分かる。
    """
    import requests

    from src.pokeca import http

    table = Table(title="取得経路の疎通確認")
    table.add_column("経路")
    table.add_column("状態", justify="right")
    table.add_column("種類", style="dim")
    table.add_column("サイズ", justify="right", style="dim")

    for label, url in PROBE_TARGETS:
        try:
            response = http.get(url, respect_robots=False)
            status = f"[green]{response.status_code}[/green]"
            kind = (response.headers.get("Content-Type") or "").split(";")[0]
            size = f"{len(response.content):,}"
        except requests.HTTPError as exc:
            code = exc.response.status_code if exc.response is not None else "?"
            status, kind, size = f"[red]{code}[/red]", "-", "-"
        except Exception as exc:
            status, kind, size = "[red]失敗[/red]", type(exc).__name__, "-"
        table.add_row(label, status, kind, size)

    console.print(table)
    console.print(
        "\n[dim]200 が並んでいる経路が使えます。"
        "collect は REST → RSS → HTML の順に自動で切り替えます。[/dim]"
    )


# ------------------------------------------------------------------
# healthcheck
# ------------------------------------------------------------------


@main.command("healthcheck")
@click.option("--max-age-days", default=10, help="最新データがこの日数より古ければ異常")
def cmd_healthcheck(max_age_days: int) -> None:
    """収集が止まっていないか確認する (異常なら終了コード 1)。

    収集元のHTML構造が変わるとパーサーが黙って空振りする。
    「エラーは出ないのにデータだけ増えない」状態に気づくための番人。
    """
    results = [r for r in load_results() if r.source != "sample"]
    if not results:
        console.print("[red]本物のデータが1件もありません。[/red]")
        sys.exit(1)

    latest = max(r.date for r in results if r.date)
    try:
        age = (date.today() - date.fromisoformat(latest)).days
    except ValueError:
        console.print(f"[red]最新日付を解釈できません: {latest}[/red]")
        sys.exit(1)

    console.print(f"最新の開催日: {latest} ({age} 日前) / 全 {len(results)} 件")

    # 公式がデッキ名を変えることがある。
    # 実際「オーガポンバレット」は「プリズムバレット」に変わり、
    # 書いた解説がどのデッキにも当たらなくなって、ページから静かに消えていた。
    # エラーは出ないので、ここで気づけるようにしておく。
    from src.pokeca.store import load_deck_notes

    written = set(((load_deck_notes() or {}).get("decks") or {}))
    known = {r.deck_name for r in results if r.deck_name}
    orphans = sorted(written - known)
    if orphans:
        console.print(
            f"[yellow]解説を書いたのに、その名前のデッキが1件もありません: "
            f"{', '.join(orphans)}[/yellow]"
        )
        console.print(
            "[dim]公式がデッキ名を変えた可能性があります。"
            "deck_notes.yaml と reach.yaml の名前を直してください。[/dim]"
        )

    if age > max_age_days:
        console.print(
            f"[red]{max_age_days} 日以上更新されていません。"
            "収集元の構造が変わった可能性があります。[/red]"
        )
        sys.exit(1)
    if _adult_pages_behind():
        console.print(
            "[red]週報が、集めた結果より古いままです。"
            "build のログに出ているエラーを確かめてください。[/red]"
        )
        sys.exit(1)
    console.print("[green]正常です。[/green]")


# ------------------------------------------------------------------
# inspect
# ------------------------------------------------------------------


@main.command("inspect")
@click.option("--source", type=click.Choice([*SOURCE_NAMES, "official"]), default="pokecabook")
@click.option("--url", default="", help="個別ページを直接指定したいとき")
def cmd_inspect(source: str, url: str) -> None:
    """収集元の生データを保存して構造を確認する。

    パーサーが空振りしたときは、まずこれを実行して
    data/pokeca/_inspect/ に落ちたファイルを開いて構造を確かめる。
    """
    from src.pokeca import http

    INSPECT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = now_jst().strftime("%Y%m%d-%H%M%S")

    if url:
        text = http.get_text(url)
        path = INSPECT_DIR / f"{source}-{stamp}.html"
        path.write_text(text, encoding="utf-8")
        console.print(f"保存: {path} ({len(text):,} 文字)")
        return

    if source in SOURCE_NAMES:
        module = _load_source(source)
        fetch = getattr(module, "fetch_posts", None) or module.fetch_deck_posts
        posts = fetch(limit=3, log=console.print)
        for index, post in enumerate(posts, start=1):
            path = INSPECT_DIR / f"{source}-{stamp}-{index}.html"
            path.write_text(post.content_html, encoding="utf-8")
            console.print(
                f"保存: {path.name} ({len(post.content_html):,} 文字) "
                f"[dim]{post.published} {post.title[:40]}[/dim]"
            )
        if not posts:
            console.print("[yellow]記事を取得できませんでした。probe を試してください。[/yellow]")
        return

    # 公式サイトは収集済みレコードが持つイベントURLを1件だけ見に行く
    events = [r.event_url for r in load_results() if r.event_url]
    if not events:
        console.print(
            "[yellow]イベントURLを持つレコードがありません。"
            "先に collect を実行してください。[/yellow]"
        )
        return
    target = events[0]
    text = http.get_text(target)
    path = INSPECT_DIR / f"official-event-{stamp}.html"
    path.write_text(text, encoding="utf-8")
    console.print(f"保存: {path} ({len(text):,} 文字) <- {target}")


# ------------------------------------------------------------------
# sample
# ------------------------------------------------------------------

SAMPLE_STORES = [
    ("東京", "バトロコ高田馬場"),
    ("岐阜", "宝島 岐阜本店"),
    ("香川", "ゲームアーク 丸亀店"),
    ("広島", "カードボックス 福山店"),
    ("福井", "Super KaBoS + GEO 鯖江店"),
    ("新潟", "トイニティ長岡E・PLAZA店"),
    ("大阪", "カードキングダム 難波店"),
    ("北海道", "ホビーステーション 札幌店"),
]

SAMPLE_DECKS = [
    "ドラパルトex",
    "リザードンex",
    "サーナイトex",
    "パオジアンex",
    "ミライドンex",
    "ロストバレット",
    "ピジョットex",
    "タケルライコex",
]

SAMPLE_LEAGUES = ["オープン", "オープン", "オープン", "シニア", "ジュニア"]


@main.command("sample")
@click.option("--days", default=21, help="何日ぶんのサンプルを作るか")
@click.option("--force", is_flag=True, help="既存の results.json を上書きする")
def cmd_sample(days: int, force: bool) -> None:
    """動作確認用のサンプルデータを作る。

    本物の収集が動くまでのあいだ、子どもにページを見せて
    使い勝手を確かめるためのダミーデータ。source は "sample" にしてあるので
    本物のデータと混ざっても後から見分けられる。
    """
    existing = load_results()
    if existing and not force:
        real = [r for r in existing if r.source != "sample"]
        if real:
            console.print(
                "[red]本物のデータが入っています。"
                "上書きするなら --force を付けてください。[/red]"
            )
            sys.exit(1)

    rng = random.Random(20260811)
    today = date.today()
    records: list[DeckResult] = []
    stamp = now_jst().isoformat(timespec="seconds")

    for offset in range(days):
        held = today - timedelta(days=offset)
        # 平日は開催が少なく、土日に集中する実態にざっくり寄せる
        count = rng.choice([0, 1, 1, 2]) if held.weekday() < 5 else rng.choice([3, 4, 5])
        for _ in range(count):
            pref, store = rng.choice(SAMPLE_STORES)
            league = rng.choice(SAMPLE_LEAGUES)
            picked = rng.sample(SAMPLE_DECKS, 2)
            for rank, deck in enumerate(picked, start=1):
                records.append(
                    DeckResult(
                        date=held.isoformat(),
                        store=store,
                        rank=rank,
                        deck_name=deck,
                        prefecture=pref,
                        league=league,
                        source="sample",
                        source_url="https://pokecabook.com/",
                        collected_at=stamp,
                    )
                )

    # 同じ店・同じ日・同じリーグが重複したぶんは落とす
    deduped: dict[str, DeckResult] = {r.slot_id: r for r in records}
    save_results(list(deduped.values()))
    console.print(f"[green]サンプル {len(deduped)} 件を作成しました[/green]: {RESULTS_FILE}")
    console.print("次は: python -m src.pokeca.cli build")


@main.command("odds")
@click.option("--deck", required=True, help="デッキ名 (例: メガドリュウズex)")
@click.option("--card", required=True, help="引きたいカード名")
@click.option("--draws", default=8, help="何枚めくるか (最初の手札7枚と、番のはじめに引く1枚で8枚)")
@click.option("--first/--second", default=False, help="先攻なら1番めにサポートが使えない")
def cmd_odds(deck: str, card: str, draws: int, first: bool) -> None:
    """引きたいカードにたどりつける確率を出す。

        python -m src.pokeca.cli odds --deck メガドリュウズex --card プレシャスキャリー

    デッキに1枚しか入っていなくても、そのカードを持ってこられるカードが
    たくさん入っていれば、実際にはずっと高い確率で手に入る。
    その「実質枚数」を数えてから確率を出す。
    """
    import statistics
    from collections import Counter

    from src.pokeca import odds as odds_mod
    from src.pokeca.cardstore import load_cards, load_decklists

    cards = load_cards()
    decklists = load_decklists()
    results = load_results()
    by_name = odds_mod.cards_by_name(cards)
    rules = odds_mod.load_reach()

    codes = {
        r.deck_code
        for r in results
        if r.deck_name == deck and r.deck_code and r.deck_code in decklists
    }
    if not codes:
        console.print(f"[yellow]{deck} の中身つきデッキが見つかりません[/yellow]")
        sys.exit(1)

    totals: list[int] = []
    sample: odds_mod.Reach | None = None
    for code in codes:
        entry = decklists[code]
        items = entry if isinstance(entry, list) else entry.get("cards", [])
        counts: Counter = Counter()
        for card_id, copies in items:
            counts[str(card_id)] += copies
        deck_counts = odds_mod.deck_counts_of(dict(counts), cards)
        if sum(deck_counts.values()) != 60:
            continue
        reach = odds_mod.reach_to(
            card, deck_counts, by_name, rules, allow_supporter=not first
        )
        totals.append(reach.total)
        if sample is None or reach.total > sample.total:
            sample = reach

    if not totals:
        console.print("[yellow]60枚そろったデッキがありません[/yellow]")
        sys.exit(1)

    naive = odds_mod.at_least_one(4, 60, draws)
    console.print(f"[bold]{deck}[/bold] で [bold]{card}[/bold] にたどりつく ({len(totals)}デッキ)")
    console.print(f"  実質枚数: 平均 {statistics.mean(totals):.1f} / 中央値 {statistics.median(totals):.0f} / 最大 {max(totals)}")
    best = max(totals)
    console.print(
        f"  最初の{draws}枚で1枚以上: "
        f"平均 {statistics.mean([odds_mod.at_least_one(t, 60, draws) for t in totals]) * 100:.1f}% "
        f"/ 一番よい形 {odds_mod.at_least_one(best, 60, draws) * 100:.1f}%"
    )
    console.print(f"  [dim](参考: ふつうに4枚入れただけなら {naive * 100:.1f}%)[/dim]")
    if sample:
        console.print("  一番よい形のたどり方:")
        for line in sample.lines(8):
            console.print(f"    {line}")


if __name__ == "__main__":
    main()
