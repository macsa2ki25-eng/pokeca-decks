"""ページ一式を書き出すところのテスト。"""

from __future__ import annotations

import re

from click.testing import CliRunner

from src.pokeca import cli, scout, site
from tests.kit import CARDS, HAMMER, PLAIN, RAGING, League


def league():
    out = League()
    for day in ("2026-12-12", "2026-12-19"):
        out.final(day, "A店", ("ドラパルトex", HAMMER), ("タケルライコex", RAGING))
        out.final(day, "B店", ("タケルライコex", RAGING), ("ドラパルトex", PLAIN))
    return out


def test_週報と相談の入口とAI向けの資料を書き出す(tmp_path, monkeypatch):
    monkeypatch.setattr(scout, "SCOUT_DIR", tmp_path / "none")
    (tmp_path / "report-2026-01-05.html").write_text("前のシーズン", encoding="utf-8")
    (tmp_path / "report-muse-2026-12-14.html").write_text("残すもの", encoding="utf-8")
    data = league()
    files = cli.build_adult_pages(data.results, data.decklists, CARDS, tmp_path)
    for name in ("report.html", "consult.html", "deck.html", "board.html", "data/cards.json", "ai/latest.md"):
        assert name in files
        assert (tmp_path / name).read_text(encoding="utf-8") == files[name]
    # もう作らなくなった週のページは消し、手で置いたものは残す
    assert not (tmp_path / "report-2026-01-05.html").exists()
    assert (tmp_path / "report-muse-2026-12-14.html").exists()


def test_どのページも相手のサイトに自分のアドレスを伝えない(tmp_path, monkeypatch):
    """サイトのアドレスには、GitHub のアカウント名が入っている。"""
    monkeypatch.setattr(scout, "SCOUT_DIR", tmp_path / "none")
    data = league()
    files = cli.build_adult_pages(data.results, data.decklists, CARDS, tmp_path)
    pages = {name: text for name, text in files.items() if name.endswith(".html")}
    pages["index.html"] = site.build_html(site.build_data(data.results, decklists=data.decklists, cards=CARDS))
    assert len(pages) >= 6
    for name, text in pages.items():
        # 画像の読み込みが始まるより前に書いてあること
        before = text[: re.search(r"<style|<script|<img|<link", text).start()]
        assert '<meta name="referrer" content="no-referrer">' in before, name
        # ページの側の指定を、部品ごとの指定で上書きしない
        assert not re.search(r"referrerpolicy|crossorigin", text, re.IGNORECASE), name


def test_手で置いたページにもアドレスを伝えない指定が入る(tmp_path):
    line = '<meta name="referrer" content="no-referrer">'
    pages = {
        "a.html": '<!doctype html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n<title>あ</title></head><body></body></html>',
        "b.html": '<!DOCTYPE html><html><HEAD lang="ja"><title>い</title></HEAD></html>',
        "c.html": "<!doctype html>\n<title>う</title><p>頭が無い</p>",
        "d.html": "<p>宣言も無い</p>",
        "e.html": f"<!doctype html><head>{line}</head>",
    }
    for name, text in pages.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert cli.hide_address(tmp_path) == ["a.html", "b.html", "c.html", "d.html"]
    for name, text in pages.items():
        now = (tmp_path / name).read_text(encoding="utf-8")
        assert now.count(line) == 1 and now.replace(line + "\n", "") == text.replace(line + "\n", ""), name
        # 宣言より前に入れると、古い表示のしかたに変わってしまう
        assert now.lower().startswith("<!doctype") == text.lower().startswith("<!doctype"), name
    # 2回目は何もしない
    assert cli.hide_address(tmp_path) == []


def test_シティリーグの結果がまだ無ければ何も書かない(tmp_path):
    assert cli.build_adult_pages([], {}, CARDS, tmp_path) == {}
    assert list(tmp_path.iterdir()) == []


def test_museの書いた話に直すところがあれば知らせる(tmp_path, monkeypatch):
    monkeypatch.setattr(scout, "SCOUT_DIR", tmp_path)
    monkeypatch.setattr(cli, "load_results", lambda: league().results)
    note = tmp_path / "2026-12-14.yaml"
    note.write_text("week: 2026-12-14\nnotes:\n  - {claim: 出典が無い話}\n", encoding="utf-8")
    bad = CliRunner().invoke(cli.main, ["scout-check"])
    assert bad.exit_code == 1 and "url" in bad.output
    note.write_text(
        "week: 2026-12-14\nnotes:\n"
        "  - {claim: 出典がある話, source: {url: 'https://example.com/'}}\n",
        encoding="utf-8",
    )
    good = CliRunner().invoke(cli.main, ["scout-check"])
    assert good.exit_code == 0 and "載るもの 1件" in good.output


def test_週報が作れなくても子ども向けページは作る(tmp_path, monkeypatch):
    data = league()
    monkeypatch.setattr(cli, "SITE_DIR", tmp_path)
    monkeypatch.setattr(cli, "load_results", lambda: data.results)

    def broken(*_args):
        raise RuntimeError("こわれた")

    monkeypatch.setattr(cli, "build_adult_pages", broken)
    done = CliRunner().invoke(cli.main, ["build"])
    assert done.exit_code == 0
    assert (tmp_path / "index.html").exists()
    assert "作れませんでした" in done.output


def test_週報が結果より古いままなら気づける(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "SITE_DIR", tmp_path)
    monkeypatch.setattr(cli, "_last_updated", lambda: "2026/12/22 08:10")
    assert not cli._adult_pages_behind()
    (tmp_path / "ai").mkdir()
    (tmp_path / "ai" / "latest.md").write_text("データを集めた日時: 2026/12/21 10:42\n", encoding="utf-8")
    assert cli._adult_pages_behind()
    (tmp_path / "ai" / "latest.md").write_text("データを集めた日時: 2026/12/22 08:10\n", encoding="utf-8")
    assert not cli._adult_pages_behind()
