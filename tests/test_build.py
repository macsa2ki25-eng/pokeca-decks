"""ページ一式を書き出すところのテスト。"""

from __future__ import annotations

from click.testing import CliRunner

from src.pokeca import cli, scout
from tests.kit import CARDS, HAMMER, PLAIN, RAGING, League


def league():
    out = League()
    for day in ("2026-12-12", "2026-12-19"):
        out.final(day, "A店", ("ドラパルトex", HAMMER), ("タケルライコex", RAGING))
        out.final(day, "B店", ("タケルライコex", RAGING), ("ドラパルトex", PLAIN))
    return out


def test_週報と相談室とAI向けの資料を書き出す(tmp_path, monkeypatch):
    monkeypatch.setattr(scout, "SCOUT_DIR", tmp_path / "none")
    (tmp_path / "report-2026-01-05.html").write_text("前のシーズン", encoding="utf-8")
    (tmp_path / "report-muse-2026-12-14.html").write_text("残すもの", encoding="utf-8")
    data = league()
    files = cli.build_adult_pages(data.results, data.decklists, CARDS, tmp_path)
    for name in ("report.html", "consult.html", "data/cards.json", "data/decks.json", "data/env.json", "ai/latest.md"):
        assert name in files
        assert (tmp_path / name).read_text(encoding="utf-8") == files[name]
    # もう作らなくなった週のページは消し、手で置いたものは残す
    assert not (tmp_path / "report-2026-01-05.html").exists()
    assert (tmp_path / "report-muse-2026-12-14.html").exists()


def test_シティリーグの結果がまだ無ければ何も書かない(tmp_path):
    assert cli.build_adult_pages([], {}, CARDS, tmp_path) == {}
    assert list(tmp_path.iterdir()) == []


def test_ページに選手の名前の欄が無い(tmp_path):
    data = league()
    files = cli.build_adult_pages(data.results, data.decklists, CARDS, tmp_path)
    assert "player" not in files["data/decks.json"]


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
