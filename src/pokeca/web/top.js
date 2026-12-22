// きょうのポケカ (site/index.html)。中身は site.py の build_data が入れる
const D = __DATA__;

const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

// 画面を行き来しても、選んだものは覚えておく
const state = {
  kind: "c1", // きょう: どの結果を見るか
  event: "c", // デッキ: シティリーグか、ジムバトルか
  span: 0, // デッキ: 1週間・1か月・ぜんぶ
  tab: "wins", // デッキのページ: どこを見ているか
  q: "", // カード: 打った言葉
  sec: "", // カード: 種類
  copies: 4, // かくりつ: 入れている枚数
  draws: 8,
  size: 60,
  more: {}, // 「もっと見る」で、どこまで開いたか
};

/* ---------- ルビ ----------
   漢字のまま書いて、読みにくい語にだけ振る。長い語から当てる (「事故率」が「事故」に食われないように)。
   同じ語に何度も付くと読みにくいので、ひとかたまり (seen) の中では最初の1回だけ */
const WORDS = Object.keys(D.ruby).sort((a, b) => b.length - a.length);
const RUBY = WORDS.length ? new RegExp(WORDS.join("|"), "g") : null;
const rt = (text, seen = new Set()) => {
  const safe = esc(text);
  if (!RUBY) return safe;
  return safe.replace(RUBY, (word) => {
    if (seen.has(word)) return word;
    seen.add(word);
    return `<ruby>${word}<rt>${D.ruby[word]}</rt></ruby>`;
  });
};

/* ---------- 部品 ---------- */
const DECK = new Map(D.decks.map((d, i) => [d.name, i]));
const CARD = new Map(D.cards.map((c, i) => [c.name, i]));
const KIND = {
  c1: ["シティリーグ", "優勝", "r1"],
  c2: ["シティリーグ", "準優勝", "r2"],
  g1: ["ジムバトル", "優勝", "r1"],
  g2: ["ジムバトル", "準優勝", "r2"],
};
const EVENT = { c: "シティリーグ", g: "ジムバトル" };
const SPAN = ["1週間", "1か月", "ぜんぶ"];
const SECTIONS = ["ポケモン", "グッズ", "サポート", "ポケモンのどうぐ", "スタジアム", "エネルギー"];
const SHORT = { ポケモンのどうぐ: "どうぐ" };

const to = (page, name) => `#${page}=${encodeURIComponent(name)}`;
const deckName = (i) => (D.decks[i] ? D.decks[i].name : "名前がまだ分からないデッキ");
/* 長い名前を折り返すところ。「ドラパルトe / x」「スペシャルレ / ッドカード」とは切らない。
   文字の種類が変わるところ・「シロナの」・「メガ」・「＋」のあとで切り、
   それでも長いカタカナは、ブラウザに言葉の切れ目を聞く (聞けないブラウザでは、入るところまで入れる) */
const CUT = /＋|の(?=.{3})|^メガ(?=.{5})|[ぁ-ん](?=[ァ-ヶ])|[ァ-ヶー](?![の団])(?=[ぁ-ん一-龠])/g;
const TAIL = /(タワー|オーブ|バングル|バレット)$/;
const STAY = /^[ぁぃぅぇぉっゃゅょァィゥェォッャュョンーの団]/; // この文字の前では切らない
const WORD = window.Intl && Intl.Segmenter ? new Intl.Segmenter("ja", { granularity: "word" }) : null;
const pieces = (text) => {
  if (!WORD || text.length < 8 || /ex＋?$/.test(text)) return [text];
  const out = [];
  for (const { segment } of WORD.segment(text)) {
    const last = out.length - 1;
    if (last >= 0 && (out[last].length < 3 || STAY.test(segment))) out[last] += segment;
    else out.push(segment);
  }
  return out;
};
const broken = (name) =>
  name
    .replace(CUT, "$&\n")
    .replace(TAIL, "\n$1")
    .split("\n")
    .filter(Boolean)
    .flatMap(pieces)
    .map((piece) => esc(piece).replace("＋", "\u2060＋")) // 「＋」は、行の終わりに置く
    .join("<wbr>");
const official = (code) => `https://www.pokemon-card.com/deck/confirm.html/deckID/${encodeURIComponent(code)}/`;

const day = (iso) => {
  const [y, m, d] = iso.split("-").map(Number);
  return `${m}月${d}日（${"日月火水木金土"[new Date(y, m - 1, d).getDay()]}）`;
};

// デッキの顔。カードの絵のところだけを切り抜く。「○○＋△△」は2枚を左右に
const art = (i) => {
  const pics = D.decks[i] ? D.decks[i].art : [];
  const img = (p) => `<i><img src="${esc(D.base + p)}" alt="" loading="lazy" decoding="async" onerror="this.remove()"></i>`;
  return `<span class="art${pics.length > 1 ? " two" : ""}">${pics.map(img).join("")}</span>`;
};

// カード1枚。絵が読めないときは、名前を書いた札にする
function noFace(img) {
  const tag = document.createElement("span");
  tag.className = "face";
  tag.textContent = img.alt;
  img.replaceWith(tag);
}
const face = (i) => {
  const c = D.cards[i];
  return c.img
    ? `<img class="face" src="${esc(D.base + c.img)}" alt="${esc(c.name)}" loading="lazy" decoding="async" onerror="noFace(this)">`
    : `<span class="face">${esc(c.name)}</span>`;
};
// 押すとカードのページが開く。count は右下の数字、note は絵の下
const tile = (i, count, note = "") =>
  `<a href="${to("card", D.cards[i].name)}"><span class="pic">${face(i)}${count ? `<b>${count}</b>` : ""}</span>${note ? `<small>${note}</small>` : ""}</a>`;

// 勝ったデッキ1つ。who = デッキの名前を出すか、when = 日付を出すか
const winCard = ([date, kind, i, place, code, url], { who = true, when = true, tag = "" } = {}) => {
  const [event, rank, cls] = KIND[kind];
  const [href, open] = D.lists[code]
    ? [to("win", code), "60枚を大きく見る"]
    : code
      ? [official(code), "公式サイトで見る"]
      : [url, "元のページで見る"];
  const go = `href="${esc(href)}"${href.startsWith("#") ? "" : ' target="_blank" rel="noopener"'}`;
  const line =
    `<span class="line"><span class="badge ${cls}">${rank}</span>${tag ? `<em>${tag}</em>` : ""}` +
    `<span>${when ? `${day(date)} ` : ""}${esc(place) || event}</span></span>`;
  const sheet = code
    ? `<img class="sheet" src="https://www.pokemon-card.com/deck/deckView.php/deckID/${esc(code)}.png" alt="60枚のカード" loading="lazy" decoding="async" onerror="this.remove()">`
    : "";
  return (
    `<a class="win" ${go}>` +
    (who ? `<span class="who">${art(i)}<span>${line}<b class="name">${broken(deckName(i))}</b></span></span>` : line) +
    `${sheet}<span class="open">${open}</span></a>`
  );
};

// 選ぶボタン。items は [値, 書くこと]
const pick = (key, items, cls = "") =>
  `<div class="pick ${cls}" role="group">${items
    .map(([v, label]) => `<button type="button" data-set="${key}" data-value="${esc(v)}" aria-pressed="${String(state[key]) === String(v)}">${label}</button>`)
    .join("")}</div>`;

// 長いものは、はじめは少しだけ出す。押すたびに step 個ずつ足す
const LISTS = {};
const moreButton = (key, n, total) =>
  n < total ? `<button type="button" class="more" data-more="${key}" data-from="${n}">もっと見る<small>あと${total - n}</small></button>` : "";
const list = (key, cls, rows, draw, first, step) => {
  LISTS[key] = { rows, draw, step };
  const n = Math.min(state.more[key] || first, rows.length);
  return `<div class="${cls}" id="list-${key}">${rows.slice(0, n).map(draw).join("")}</div>${moreButton(key, n, rows.length)}`;
};

const nothing = (text) => `<p class="none">${text}</p>`;

/* ---------- きょう ---------- */
// いま強いデッキ。大会が休みの週は、期間を広げて数える
const best = () => {
  for (const [e, p] of [["c", 0], ["c", 1], ["g", 0], ["g", 1], ["c", 2]])
    if (D.rank[e][p].length >= 3) return { rows: D.rank[e][p].slice(0, 3), event: e, span: p };
  return null;
};
Object.assign(state, best() && { event: best().event, span: best().span }); // デッキの画面も、同じ期間から始める

const home = () => {
  const top = best();
  const kinds = ["c1", "c2", "g1"].filter((k) => D.wins.some((w) => w[1] === k));
  if (kinds.length && !kinds.includes(state.kind)) state.kind = kinds[0];
  part = () => {
    const rows = D.wins.filter((w) => w[1] === state.kind).slice(0, D.perKind);
    const draw = (w, i) =>
      (i && rows[i - 1][0] === w[0] ? "" : `<h3 class="day">${day(w[0])}</h3>`) + winCard(w, { when: false });
    return rows.length ? list(`new-${state.kind}`, "", rows, draw, 5, 10) : nothing("まだ結果がありません。");
  };
  return `
<header class="hello"><h1>${top ? "いま強いデッキ" : "きょうのポケカ"}</h1><p>${D.updated} 更新</p></header>
${D.sample ? '<p class="sample">いまは練習用のデータです。</p>' : ""}
${
  top
    ? `<section>
<p class="hint">${rt(`${top.span > 1 ? "いままで" : `この${SPAN[top.span]}`}に、${EVENT[top.event]}で優勝した回数`)}</p>
<div class="best">${top.rows
        .map(([i, n], r) => `<a href="${to("deck", deckName(i))}">${art(i)}<em class="no">${r + 1}</em><span class="won"><b>${n}</b>回</span><b class="name">${broken(deckName(i))}</b></a>`)
        .join("")}</div>
<a class="all" href="#decks">デッキをぜんぶ見る</a></section>`
    : ""
}
<section><h2>${rt("新しい結果")}</h2>
${pick("kind", kinds.map((k) => [k, `<small>${KIND[k][0]}</small>${rt(KIND[k][1])}`]))}
<div id="part">${part()}</div></section>
<footer>${rt("結果は")}<a href="https://pokecabook.com/" target="_blank" rel="noopener">ポケカブック</a>から集めています。シティリーグのデッキの名前は、中身を見て決めています。カードとデッキの絵は<a href="https://www.pokemon-card.com/" target="_blank" rel="noopener">${rt("公式サイト")}</a>のものです。家族用の個人的なまとめで、公式とは関係ありません。</footer>`;
};

/* ---------- デッキ ---------- */
const deckRow = ([i, first, second], r) =>
  `<a href="${to("deck", deckName(i))}">${art(i)}<em class="no">${r + 1}</em><b class="name">${broken(deckName(i))}</b>` +
  `<span class="won"><b>${first}</b>回${second ? `<small>準優勝${second}回</small>` : ""}</span></a>`;

const decks = () => {
  part = () => {
    const rows = D.rank[state.event][state.span];
    return rows.length
      ? list(`rank-${state.event}${state.span}`, "rows", rows, deckRow, 15, 20)
      : nothing(rt(`この${SPAN[state.span]}の${EVENT[state.event]}の結果は、まだありません。`));
  };
  return `
<h1>デッキ</h1>
<p class="hint">${rt("優勝した回数が多い順")}</p>
${pick("event", Object.entries(EVENT))}
${pick("span", SPAN.map((s, i) => [i, s]), "thin")}
<div id="part">${part()}</div>`;
};

// 1つのデッキ
const deck = (name) => {
  const i = DECK.get(name);
  if (i === undefined) return lost();
  const inside = D.inside[i];
  const wins = D.wins.filter((w) => w[2] === i);
  const note = inside ? inside.note : {};
  const tabs = [["wins", "勝ったデッキ"]];
  if (inside) tabs.push(["cards", "カード"]);
  if (note["節"]) tabs.push(["read", rt("読み方")]);
  if (inside && inside.odds.length) tabs.push(["draw", "引ける？"]);
  if (!tabs.some(([t]) => t === state.tab)) state.tab = "wins";
  const won = (e, p) => (D.rank[e][p].find((r) => r[0] === i) || [i, 0, 0])[1];
  const gym = won("g", 2);
  const show = {
    wins: () => `
<p class="hint">${rt(`シティリーグで優勝した回数${gym ? `（ジムバトルは${gym}回）` : ""}`)}</p>
<dl class="counts">${SPAN.map((s, p) => `<div><dt>${p < 2 ? "この" : ""}${s}</dt><dd><b>${won("c", p)}</b>回</dd></div>`).join("")}</dl>
${list(`wins-${i}`, "", wins, (w) => winCard(w, { who: false }), 3, 5)}`,
    cards: () => deckCards(i, inside),
    read: () => reading(note),
    draw: () => firstCards(inside.odds),
  };
  part = () => show[state.tab]();
  return `
<div class="hero">${art(i)}<h1>${broken(name)}</h1></div>
${note["結論"] ? `<p class="lead">${rt(note["結論"])}</p>` : ""}
${tabs.length > 1 ? pick("tab", tabs, "tight") : ""}
<div id="part">${part()}</div>`;
};

const percent = (n, total) => `${Math.round((n / total) * 100)}%`;

const deckCards = (i, inside) => {
  const total = inside.decks;
  const types = inside.types.length
    ? `<h3>${rt("形のちがい")}</h3><ul class="types">${inside.types
        .map(([name, card, n]) => `<li>${card < 0 ? '<span class="pic"></span>' : `<span class="pic">${face(card)}</span>`}<span>${esc(name)}</span><i><i style="width:${percent(n, total)}"></i></i><b>${percent(n, total)}</b></li>`)
        .join("")}</ul>`
    : "";
  return `
<p class="hint">${rt(`優勝と準優勝のデッキ${total}個をくらべました。数字は、入れている枚数です。`)}</p>
${inside.groups
  .map((g, k) => `<h3>${esc(g.label)}</h3>${list(`in-${i}-${k}`, "grid", g.cards, ([c, n, used]) => tile(c, n, k ? percent(used, total) : ""), k === 2 ? 8 : 60, 60)}`)
  .join("")}
${types}`;
};

const reading = (note) => {
  const lines = (items, seen) => `<ul>${items.map((t) => `<li>${rt(t, seen)}</li>`).join("")}</ul>`;
  const fold = (title, body, cls = "") => {
    const seen = new Set();
    return `<details class="box ${cls}"><summary><span>${rt(title, seen)}</span></summary><div>${body(seen)}</div></details>`;
  };
  const seen = new Set();
  // 全部開くと長い (ドラパルトexはスマホ20画面ぶん)。まとめだけ見せて、くわしい話は見出しを並べる
  return (
    (note["まとめ"] ? `<section class="box sum"><h3>まとめ</h3>${lines(note["まとめ"], seen)}${note["しめ"] ? `<p>${rt(note["しめ"], seen)}</p>` : ""}</section>` : "") +
    `<h3>${rt("くわしく読む")}</h3>` +
    note["節"]
      .map((s) => fold(s["見出し"], (seen) => (s["引用"] ? `<p class="words">${esc(s["引用"])}</p>` : "") + (s["本文"] || []).map((t) => `<p>${rt(t, seen)}</p>`).join("")))
      .join("") +
    (note["弱点"] ? fold("弱点", (seen) => lines(note["弱点"], seen), "warn") : "") +
    (note["対面"] ? fold("相手にするとき", (seen) => lines(note["対面"], seen), "versus") : "")
  );
};

const firstCards = (rows) =>
  `<p class="hint">${rt("最初の手札7枚と、はじめに引く1枚。その8枚の中に来る確率です。")}</p>` +
  rows
    .map((r) => {
      const name = D.cards[r.card].name;
      const seen = new Set();
      const grows = r.reach[0] > r.plain[0];
      return `<section class="box draw"><div class="want">${tile(r.card)}<div><h3>${esc(name)}</h3><p>${rt(r.why, seen)}</p></div></div>
${bar(`${r.plain[0]}枚だけなら`, r.plain[1], false, seen)}
${grows ? bar(`持ってこられるカードも足すと${r.reach[0]}枚`, r.reach[1], true, seen) + `<div class="grid tiny">${r.by.map(([c, n]) => tile(c, n)).join("")}</div>` : ""}</section>`;
    })
    .join("") +
  '<a class="all" href="#odds">自分のデッキで計算する</a>';

const bar = (label, p, key, seen) =>
  `<div class="bar${key ? " key" : ""}"><span>${rt(label, seen)}</span><b>${p}%</b><i><i style="width:${p}%"></i></i></div>`;

/* ---------- 勝った60枚 ---------- */
const win = (code) => {
  const w = D.wins.find((x) => x[4] === code);
  const cards = D.lists[code];
  if (!w || !cards) return lost(/^[\w-]{10,40}$/.test(code) ? official(code) : "");
  const [date, kind, i, place] = w;
  const [event, rank, cls] = KIND[kind];
  const groups = new Map(SECTIONS.map((s) => [s, []]));
  for (let k = 0; k < cards.length; k += 2) {
    const sec = D.cards[cards[k]].sec;
    if (!groups.has(sec)) groups.set(sec, []);
    groups.get(sec).push([cards[k], cards[k + 1]]);
  }
  const who = `${art(i)}<span><span class="line"><span class="badge ${cls}">${rank}</span><span>${day(date)} ${esc(place) || event}</span></span><b class="name">${broken(deckName(i))}</b></span>`;
  return `
${i < 0 ? `<div class="who top-who">${who}</div>` : `<a class="who top-who" href="${to("deck", deckName(i))}">${who}</a>`}
${[...groups]
  .filter(([, g]) => g.length)
  .map(([sec, g]) => `<h2>${esc(sec || "そのほか")} <small>${g.reduce((n, c) => n + c[1], 0)}枚</small></h2><div class="grid">${g.map(([c, n]) => tile(c, n, broken(D.cards[c].name))).join("")}</div>`)
  .join("")}
<a class="all" href="${official(code)}" target="_blank" rel="noopener">${rt("公式サイトで見る")}</a>`;
};

/* ---------- カード ---------- */
// ひらがなで打っても見つかるように、カタカナにそろえてくらべる
const kana = (s) =>
  s.normalize("NFKC").toLowerCase().replace(/[ぁ-ゖ]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 0x60));
let haystack = null;
const find = () => {
  haystack = haystack || D.cards.map((c) => [kana(c.name), kana(c.txt)]);
  const q = kana(state.q.trim());
  const byName = [], byText = [];
  D.cards.forEach((c, i) => {
    if (state.sec && c.sec !== state.sec) return;
    if (!q || haystack[i][0].includes(q)) byName.push([i, false]);
    else if (haystack[i][1].includes(q)) byText.push([i, true]);
  });
  return [...byName, ...byText];
};

const cards = () => {
  part = () => {
    const rows = find();
    const q = state.q.trim();
    if (!rows.length) return nothing(q ? `「${esc(q)}」は見つかりませんでした。` : "まだカードがありません。");
    return (
      `<p class="hint">${q ? `${rows.length}枚見つかりました` : rt("よく使われている順")}</p>` +
      list(`find-${state.sec ? SECTIONS.indexOf(state.sec) : "all"}`, "grid wide", rows, ([i, viaText]) => tile(i, 0, `${broken(D.cards[i].name)}${viaText ? "<i>カードの文にあり</i>" : ""}`), 18, 30)
    );
  };
  const secs = SECTIONS.filter((s) => D.cards.some((c) => c.sec === s));
  return `
<h1>カード</h1>
<input id="q" type="search" autocomplete="off" enterkeyhint="search" aria-label="カードの名前" placeholder="カードの名前でさがす" value="${esc(state.q)}">
${pick("sec", secs.map((s) => [s, SHORT[s] || s]), "six")}
<div id="part">${part()}</div>`;
};

const copiesIn = (cards, i) => {
  for (let k = 0; k < cards.length; k += 2) if (cards[k] === i) return cards[k + 1];
  return 0;
};

const card = (name) => {
  const i = CARD.get(name);
  if (i === undefined) return lost();
  const c = D.cards[i];
  const wins = D.wins.map((w) => [w, copiesIn(D.lists[w[4]] || [], i)]).filter(([, n]) => n);
  return `
<div class="one">${face(i)}<div><h1>${broken(name)}</h1><p class="hint">${esc(c.sec)}</p></div></div>
${c.txt ? `<p class="words">${esc(c.txt)}</p>` : ""}
${c.top.length ? `<h2>${broken(name)} が<wbr>よく入っているデッキ</h2>${list(`top-${i}`, "rows", c.top, ([d, n, total]) => `<a href="${to("deck", deckName(d))}">${art(d)}<b class="name">${broken(deckName(d))}<small>${total}個の中の${n}個</small></b><span class="won"><b>${Math.round((n / total) * 100)}</b>%</span></a>`, 4, 10)}` : ""}
${wins.length ? `<h2>このカードが入っているデッキ</h2>${list(`with-${i}`, "", wins, ([w, n]) => winCard(w, { tag: `${n}枚` }), 3, 5)}` : ""}`;
};

/* ---------- かくりつ ---------- */
// 山札 size 枚に hits 枚あるカードが、draws 枚の中に1枚以上ある確率
const chance = (hits, size, draws) => {
  if (hits <= 0 || draws <= 0) return 0;
  if (hits + draws > size) return 1;
  let miss = 1;
  for (let i = 0; i < draws; i++) miss *= (size - hits - i) / (size - i);
  return 1 - miss;
};
const stepper = (key, label, unit) =>
  `<div class="step"><span>${rt(label)}</span><button type="button" data-step="${key}" data-by="-1" aria-label="へらす">−</button><output id="n-${key}">${state[key]}<small>${unit}</small></output><button type="button" data-step="${key}" data-by="1" aria-label="ふやす">＋</button></div>`;

const oddsNow = () => {
  const p = Math.round(chance(state.copies, state.size, state.draws) * 100);
  const times = Math.round(p / 10);
  const seen = new Set();
  return `<p>${rt(state.draws === 8 ? "最初の8枚に来る確率" : `${state.draws}枚の中に来る確率`, seen)}</p><strong>${p}<small>%</small></strong>
<div class="ten" role="img" aria-label="10回のうち${times}回">${Array.from({ length: 10 }, (_, k) => `<i${k < times ? ' class="hit"' : ""}></i>`).join("")}</div>
<p>${times === 10 ? "10回やったら、ほとんど毎回来ます" : times === 0 ? "10回やっても、ほとんど来ません" : `10回やったら、だいたい${times}回来ます`}</p>`;
};

const oddsPage = () => {
  part = oddsNow;
  return `
<h1>${rt("カードが来る確率")}</h1>
<div class="result" id="part" aria-live="polite">${part()}</div>
${stepper("copies", "引きたいカードの枚数", "枚")}
<p class="hint">${rt("そのカードを持ってこられるカードがあれば、その枚数も足します。ポケモンを引きたいなら、ハイパーボールなどです。")}</p>
<details${state.draws !== 8 || state.size !== 60 ? " open" : ""}><summary>${rt("くわしく決める")}</summary>
${stepper("draws", "見る枚数", "枚")}
<p class="hint">${rt("最初の手札が7枚。自分の番のはじめに1枚引いて、8枚です。")}</p>
${stepper("size", "山札の枚数", "枚")}
</details>`;
};

/* ---------- 画面の切りかえ ----------
   アドレスの # のうしろで決める。もどるボタンも、スマホのもどる操作も、同じように動く */
let part = () => "";
const lost = (url = "") =>
  `<h1>見つかりません</h1>${nothing("古いリンクかもしれません。")}${url ? `<a class="all" href="${url}" target="_blank" rel="noopener">${rt("公式サイトで見る")}</a>` : ""}<a class="all" href="#home">きょうのポケカへ</a>`;

const PAGES = { home, decks, cards, odds: oddsPage, deck, card, win };
const UNDER = { deck: "decks", card: "cards", win: "home" }; // 1つ奥のページと、その入口
const ICON = {
  home: '<path d="M4 11.5 12 5l8 6.5"/><path d="M6.5 10v9h11v-9"/>',
  decks: '<rect x="8.5" y="4" width="11" height="15" rx="2"/><path d="M5 7.5v11A2.5 2.5 0 0 0 7.500 21H15"/>',
  cards: '<circle cx="10.500" cy="10.500" r="6"/><path d="m15 15 5 5"/>',
  odds: '<rect x="4.500" y="4.500" width="15" height="15" rx="3.500"/><path d="M9 9h.01M15 15h.01M12 12h.01M15 9h.01M9 15h.01" stroke-width="3"/>',
};
const TABS = { home: "きょう", decks: "デッキ", cards: "カード", odds: "かくりつ" };

const read = () => {
  const hash = location.hash.slice(1);
  const cut = hash.indexOf("=");
  const page = cut < 0 ? hash : hash.slice(0, cut);
  let name = "";
  try {
    name = cut < 0 ? "" : decodeURIComponent(hash.slice(cut + 1));
  } catch {
    // 途中で切れたリンク。見つからないページになる
  }
  return PAGES[page] ? [page, name] : ["home", ""];
};

let tab = "";
const show = () => {
  const [page, name] = read();
  tab = TABS[page] ? page : tab || UNDER[page];
  document.body.classList.toggle("under", !TABS[page]);
  $("view").innerHTML =
    (TABS[page] ? "" : '<div class="bar-top"><button type="button" data-back>もどる</button></div>') + PAGES[page](name);
  $("tabs").innerHTML = Object.entries(TABS)
    .map(([key, label]) => `<a href="#${key}"${key === tab ? ' aria-current="page"' : ""}><svg viewBox="0 0 24 24" aria-hidden="true">${ICON[key]}</svg>${label}</a>`)
    .join("");
  document.title = name && page !== "win" ? `${name}｜きょうのポケカ` : "きょうのポケカ";
};

history.scrollRestoration = "manual";
const spots = {}; // 画面ごとの、読んでいた場所
let here = location.hash;
let fresh = false; // リンクを押して来たか (もどる操作なら false)
let steps = (history.state && history.state.steps) || 0; // このページの中で、何回進んだか

addEventListener("hashchange", () => {
  spots[here] = scrollY;
  here = location.hash;
  if (fresh) history.replaceState({ steps: ++steps }, "");
  else steps = (history.state && history.state.steps) || 0;
  show();
  scrollTo(0, fresh ? 0 : spots[here] || 0);
  fresh = false;
});

document.addEventListener("click", (event) => {
  const link = event.target.closest("a");
  if (link) {
    const href = link.getAttribute("href");
    if (!href.startsWith("#") || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (href === location.hash || (href === "#home" && !location.hash)) {
      event.preventDefault();
      scrollTo({ top: 0, behavior: "smooth" });
    } else fresh = true;
    return;
  }
  const button = event.target.closest("button");
  if (!button) return;
  const { set, value, more, from, step, by } = button.dataset;
  if ("back" in button.dataset) {
    if (steps > 0) history.back();
    else location.hash = UNDER[read()[0]] || "home";
  } else if (set) {
    const off = set === "sec" && state.sec === value; // カードの種類は、もう一度押すと外れる
    state[set] = off ? "" : typeof state[set] === "number" ? Number(value) : value;
    for (const b of button.parentNode.children) b.setAttribute("aria-pressed", String(b === button && !off));
    $("part").innerHTML = part();
  } else if (more) {
    const { rows, draw, step: size } = LISTS[more];
    const start = Number(from), end = Math.min(start + size, rows.length);
    $(`list-${more}`).insertAdjacentHTML("beforeend", rows.slice(start, end).map((r, k) => draw(r, start + k)).join(""));
    state.more[more] = end;
    button.outerHTML = moreButton(more, end, rows.length);
  } else if (step) {
    const most = step === "size" ? 60 : state.size;
    state[step] = Math.max(step === "copies" ? 0 : 1, Math.min(most, state[step] + Number(by)));
    if (step === "size") for (const k of ["copies", "draws"]) state[k] = Math.min(state[k], state.size);
    for (const k of ["copies", "draws", "size"]) if ($(`n-${k}`)) $(`n-${k}`).firstChild.data = state[k];
    $("part").innerHTML = part();
  }
});

document.addEventListener("input", (event) => {
  if (event.target.id !== "q") return;
  state.q = event.target.value;
  for (const key of Object.keys(state.more)) if (key.startsWith("find-")) delete state.more[key];
  $("part").innerHTML = part(); // 入力欄は作り直さない。打っている途中で消えてしまうため
});

show();
