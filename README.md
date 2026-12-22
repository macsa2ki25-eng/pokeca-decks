# ポケカ 優勝デッキまとめ

ポケモンカードの大会結果から **優勝・準優勝のデッキだけ** を毎日自動で集めて、
8歳の子どもが一人で読めるページにする。

店舗ごとにページを行き来しなくても、1つのページで「いま何が勝っているか」が
分かるようにするのが目的。

## 子ども向けページ

Settings > Pages を有効にすると、ここに公開される。

**https://macsa2ki25-eng.github.io/pokeca-decks/**

下のメニューで、4つの画面を行き来する。

| 画面 | 見られること |
|---|---|
| きょう | いま強いデッキの上位3つと、新しい結果（シティリーグの優勝・準優勝、ジムバトルの優勝） |
| デッキ | 優勝した回数の順。押すと、勝ったデッキ・よく入っているカード・読み方・最初に引ける確率 |
| カード | 絵で探す。押すと、カードの文と、そのカードが入っている本物のデッキ |
| かくりつ | 引きたいカードが、最初の8枚に来る確率 |

- デッキもカードも絵で出す。勝ったデッキを押すと、60枚が大きく並ぶ
- 漢字を使い、むずかしい語だけルビを振る
- 1つ奥の画面では、上に「もどる」がいつも見えている

スマホの共有メニューから「ホーム画面に追加」すると、アプリのように使える。

## 大人向けページ

上の子ども向けページの一番上にも、小さくリンクを置いてある。

| ページ | できること |
|---|---|
| [シティリーグ週報](https://macsa2ki25-eng.github.io/pokeca-decks/report.html) | 1週間に入賞が多かったデッキ、負け越している相手、注目デッキ。カードの絵で見る |
| [Claudeに相談](https://claude.ai/artifact/Jy9GPhqmAyE1MaF269dC4S) | 書いて送ると、Claudeの答えが同じページに出る（持ち主だけが開ける） |
| [AI向けの資料](https://macsa2ki25-eng.github.io/pokeca-decks/ai/latest.md) | 細かい数字をすべて並べた文書。Claudeとmuseが読む |

週報には大きな数字だけを出し、細かい数字と注意書きはAI向けの資料に置いてある。
相談が届いたときに Claude がすることは **[docs/ASK.md](./docs/ASK.md)** に書いてある。

だれが何を受け持つか（自動・muse・Claude・人）は **[docs/MUSE.md](./docs/MUSE.md)** に書いてある。

注目デッキの分析の考え方と、確かめた数字は **[docs/STRENGTH.md](./docs/STRENGTH.md)** にある。

## 使い方

```bash
pip install -r requirements.txt

python -m src.pokeca.cli collect     # 収集して results.json を更新
python -m src.pokeca.cli build       # site/ のページを全部作る
python -m src.pokeca.cli scout-check # muse が集めた話の形を確かめる
python -m src.pokeca.cli rank        # 直近1週間の優勝ランキング
python -m src.pokeca.cli list --rank 1 --event city   # シティリーグの優勝だけ
```

デッキの中身まで貯まると、こう調べられる。

```bash
python -m src.pokeca.cli cards ドラパルト        # 確定枠と選択枠を分けて出す
python -m src.pokeca.cli variants ドラパルト     # 型に分ける
python -m src.pokeca.cli decks-with マシマシラ   # そのカードを使うデッキ
python -m src.pokeca.cli check <デッキコード>    # 自分のデッキと見比べる
python -m src.pokeca.cli deck-link --code <デッキコード> --out "カード 1" --in "カード 1"
                                                 # 入れかえを確かめて、絵で見せるリンクを出す
python -m src.pokeca.cli board-link 盤面.yaml    # 盤面を確かめて、プレイマットの形で見せるリンクを出す
```

毎朝8時 (JST) に GitHub Actions が自動で収集・公開する。
`Actions > Collect winning decks > Run workflow` で手動実行もできる。

## 仕組みと注意点

詳細は **[docs/POKECA_GUIDE.md](./docs/POKECA_GUIDE.md)** に書いてある。
収集元のHTML構造、パーサーの直し方、詰まったときの調べ方まで含む。

要点だけ:

- 収集元は [ポケカブック](https://pokecabook.com/) の2種類の記事
  - シティリーグのまとめ記事 → 日付・店舗・順位・デッキコード
  - デッキ別ページ → デッキ名・ジムバトルの優勝
- デッキコードを共通の識別子にして両者を突き合わせる
- **転載しない**。保存するのは事実データとリンクだけで、記事本文もレシピ画像も
  コピーしない。デッキの中身は公式または元サイトを開いて見る導線にしている
- **プレイヤー名は保存しない**
- robots.txt を確認し、アクセス間隔を1.5秒あける。デッキ別ページは1枚500KB前後
  あるので、日ごとに25デッキずつ巡回して3日で一周する

## このリポジトリを分けている理由

もともと別のリポジトリに同居させていたが、そこの GitHub Pages は
別の用途で公開していたサイトを配信していた。
ポケカのワークフローがそれを上書きしてしまったため、専用リポジトリに分離した。

**このリポジトリの Pages はポケカのページ専用にすること。**
