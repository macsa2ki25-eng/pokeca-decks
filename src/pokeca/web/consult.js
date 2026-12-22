/* デッキ相談室
 *
 * 前半は計算だけ。画面に触らないので、node で確かめられる (tests/test_consult.py)。
 * 後半は画面。
 */

/* ================================================================
 * 計算
 * ================================================================ */

const SECTIONS = ["ポケモン", "ポケモンのどうぐ", "グッズ", "サポート", "スタジアム", "エネルギー"];
const DECK_SIZE = 60;
const POKEMON = 0, SUPPORTER = 3, ENERGY = 5;
/* このサイトに文が無いカード。まだ入賞していない工夫を試すとき、名前だけで入れておく */
const STRANGER = 6;
const GROUPS = [...SECTIONS, "データの無いカード"];

/* 表記ゆれを吸収する。全角と半角、空白、中点のちがいを無くす */
function plain(text) {
  return String(text || "").normalize("NFKC").replace(/[\s・]/g, "").toLowerCase();
}

/* さがすときは、ひらがなでもカタカナのカードが見つかるようにする */
function kana(text) {
  return plain(text).replace(/[\u3041-\u3096]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 0x60));
}

/* size枚に hits枚あるカードが、draws枚めくって1枚でも来る確率 */
function atLeastOne(hits, draws, size = DECK_SIZE) {
  if (hits <= 0 || draws <= 0) return 0;
  if (hits + draws > size) return 1;
  let none = 1;
  for (let i = 0; i < draws; i++) none *= (size - hits - i) / (size - i);
  return 1 - none;
}

/* 最初の7枚の中の「たね」がそのポケモンだけになる確率。
   たねが1枚も無い手札は引き直しになるので、たねがある場合の中での割合 */
function onlyStarter(copies, basics, size = DECK_SIZE) {
  const miss = 1 - atLeastOne(basics, 7, size);
  const others = 1 - atLeastOne(basics - copies, 7, size);
  return miss >= 1 ? 0 : (others - miss) / (1 - miss);
}

/* copies枚が全部サイドに落ちる確率 */
function allPrized(copies, size = DECK_SIZE) {
  if (copies < 1 || copies > 6) return 0;
  let p = 1;
  for (let i = 0; i < copies; i++) p *= (6 - i) / (size - i);
  return p;
}

function matches(rule, card) {
  const section = SECTIONS[card.s], pokemon = card.s === POKEMON;
  if ((rule["区分"] || []).length && !rule["区分"].includes(section)) return false;
  if (rule["たね"] && !(pokemon && card.e === 0)) return false;
  if (rule["進化"] && !(pokemon && card.e > 0)) return false;
  if (rule["HP上限"] != null && (!card.h || card.h > rule["HP上限"])) return false;
  if (rule["非ルール"] && /(ex|V|VSTAR|VMAX|GX)$/.test(card.n)) return false;
  if (rule["ex"] && !card.n.endsWith("ex")) return false;
  if (rule["名前に"] && !card.n.includes(rule["名前に"])) return false;
  if ((rule["名前"] || []).length && !rule["名前"].includes(card.n)) return false;
  if (rule["基本"] && !card.n.startsWith("基本")) return false;
  if (rule["タイプ"] && card.t !== rule["タイプ"]) return false;
  return true;
}

/* target に、デッキのどのカードからたどりつけるか。odds.py の reach_to と同じ決まり。
   counts: Map(名前 → 枚数) / info: 名前 → カード
   返すのは Map(名前 → {copies, path})。path は「次に何を持ってくるか」の並び */
function reachTo(target, counts, info, rules, supporterOk = true) {
  const found = new Map();
  if (!counts.has(target)) return found;
  const spent = (info(target) || {}).s === SUPPORTER;
  const seen = new Set([target + "|0|" + spent]);
  const queue = [{ want: target, inHand: false, spent, path: [] }];
  while (queue.length) {
    const at = queue.shift(), card = info(at.want);
    if (!card) continue;
    for (const [name, copies] of counts) {
      if (name === at.want) continue;
      const rule = (rules[name] || []).find(
        (r) => matches(r, card) && !(at.inHand && r["出す先"] === "ベンチ"));
      if (!rule) continue;
      const support = rule["使い方"] === "サポート";
      if (support && at.spent) continue;
      if (support && !supporterOk && !rule["先攻でも"]) continue;
      const nowSpent = at.spent || support, key = name + "|1|" + nowSpent;
      if (seen.has(key)) continue;
      seen.add(key);
      const path = [at.want, ...at.path];
      if (!found.has(name)) found.set(name, { copies, path });
      queue.push({ want: name, inHand: true, spent: nowSpent, path });
    }
  }
  found.set(target, { copies: counts.get(target), path: [] });
  return found;
}

/* 60枚のうち何枚が同じか */
function overlap(a, b) {
  if (a.size > b.size) [a, b] = [b, a];
  let same = 0;
  for (const [name, n] of a) same += Math.min(n, b.get(name) || 0);
  return same;
}

/* 型。上から順に当てはめて、最初に合ったもの */
function typeOf(counts, rules) {
  for (const rule of rules || []) {
    if (Object.entries(rule.cards).every(([card, n]) => (counts.get(card) || 0) >= n)) return rule.name;
  }
  return rules && rules.length ? "そのほか" : "";
}

/* カード → {n: 入れている件数, spread: {枚数: 件数}, common: 一番多い枚数} */
function adoption(pool) {
  const table = new Map();
  for (const deck of pool) {
    for (const [name, copies] of deck.counts) {
      let row = table.get(name);
      if (!row) table.set(name, (row = { n: 0, spread: {}, common: 0 }));
      row.n += 1;
      row.spread[copies] = (row.spread[copies] || 0) + 1;
    }
  }
  for (const row of table.values()) {
    const sizes = Object.keys(row.spread).map(Number);
    row.common = sizes.reduce((best, k) =>
      row.spread[k] > row.spread[best] || (row.spread[k] === row.spread[best] && k > best) ? k : best);
  }
  return table;
}

/* いまの60枚と、入賞デッキたちとのちがい */
function compare(mine, pool) {
  const total = pool.length, table = adoption(pool);
  const lacks = [], rare = [], off = [];
  for (const [name, row] of table) {
    if (!mine.has(name) && row.n / total >= 0.6) lacks.push({ name, ...row });
  }
  for (const [name, have] of mine) {
    const row = table.get(name) || { n: 0, spread: {}, common: 0 };
    if (row.n / total <= 0.1) rare.push({ name, have, ...row });
    else if (row.common !== have && (row.spread[have] || 0) / total <= 0.2 &&
             row.spread[row.common] / total >= 0.35) off.push({ name, have, ...row });
  }
  lacks.sort((a, b) => b.n - a.n);
  rare.sort((a, b) => a.n - b.n || b.have - a.have);
  off.sort((a, b) => b.spread[b.common] - a.spread[a.common]);
  return { lacks, rare, off, table, total };
}

/* 2つの60枚の差。[{name, by}] by>0 は b のほうが多い */
function difference(a, b) {
  const out = [];
  for (const name of new Set([...a.keys(), ...b.keys()])) {
    const by = (b.get(name) || 0) - (a.get(name) || 0);
    if (by) out.push({ name, by });
  }
  return out.sort((x, y) => y.by - x.by);
}

/* 決まりに合っているか。cards: [{card, n}] */
function ruleCheck(cards) {
  const problems = [], byName = new Map();
  let total = 0, basics = 0;
  const ace = [];
  for (const { card, n } of cards) {
    if (n <= 0) continue;
    total += n;
    byName.set(card.n, (byName.get(card.n) || 0) + n);
    if (card.s === POKEMON && card.e === 0) basics += n;
    if (card.ace) for (let i = 0; i < n; i++) ace.push(card.n);
  }
  if (total !== DECK_SIZE) {
    problems.push(total < DECK_SIZE ? `あと${DECK_SIZE - total}枚足りない` : `${total - DECK_SIZE}枚多い`);
  }
  for (const [name, n] of byName) {
    if (n > 4 && !name.startsWith("基本")) problems.push(`${name}が${n}枚ある。同じ名前は4枚まで`);
  }
  if (ace.length > 1) problems.push(`ACE SPECが${ace.length}枚ある（${ace.join("、")}）。入れられるのは1枚だけ`);
  if (total && !basics) problems.push("たねポケモンが1枚も無い");
  return { total, basics, ace: ace.length, problems };
}

/* ---- 文字の一覧を読む ---- */

const HEADINGS = /^(ポケモン|トレーナーズ?|グッズ|ポケモンのどうぐ|どうぐ|サポート|サポーター|スタジアム|エネルギー|基本エネルギー|特殊エネルギー|合計|計|total|pok[eé]mon|trainers?|energy)$/i;
const ENERGY_TYPES = "草炎水雷超闘悪鋼";

/* 名前 → 正式な名前。見つからなければ空 */
function findName(text, lookup) {
  const key = plain(text);
  if (!key) return "";
  if (lookup.has(key)) return lookup.get(key);
  const energy = key.match(new RegExp(`^(?:基本)?([${ENERGY_TYPES}])(?:エネルギー|エネ)$`));
  if (energy) return lookup.get(plain(`基本${energy[1]}エネルギー`)) || "";
  // 「ドラパルトex(SV6 081/101)」のように、うしろに番号が付いている場合
  const bare = plain(String(text).normalize("NFKC").replace(/[([【].*$/, ""));
  if (bare && lookup.has(bare)) return lookup.get(bare);
  return "";
}

/* 1行を {name, count} に読む。カードの行でなければ null (そこで一覧が切れたとみなす) */
function readLine(raw, lookup) {
  // 「## 直したあとの60枚」のような見出し。「### グッズ（18）」は一覧の途中なので切らない
  const title = String(raw).normalize("NFKC").match(/^\s*#+\s*(.*)$/);
  if (title) return HEADINGS.test(plain(title[1]).replace(/[(:\d].*$/, "")) ? { heading: true } : null;
  const line = String(raw).normalize("NFKC").replace(/[|`*_]+/g, " ").replace(/^[\s\-–—•●○■□>・+]+/, "").trim();
  if (!line) return { blank: true };
  if (lookup.has(plain(line))) return { name: lookup.get(plain(line)), count: 0 };
  const only = line.match(/^[×x]?\s*(\d{1,2})\s*枚?$/i);
  if (only) return { count: +only[1] };
  // 「SV6 081/101」のような収録番号だけの行
  if (!/[ぁ-んァ-ヶ一-龠]/.test(line) && /\d/.test(line) && !/^\d{1,2}\s*[×x枚]?\s*[a-z]/i.test(line)) return { blank: true };
  const tries = [];
  const back = line.match(/^(.+?)\s*[::=]?\s*\(?(\d{1,2})\s*枚?\)?\s*(?:[(←→].*)?$/);
  if (back) tries.push([back[1], +back[2]]);
  // 「×3」「x3」。先に上の形を試す。「ドラパルトex 3」の x を掛け算と読まないように
  const times = line.match(/^(.+?)\s*[×x✕]\s*(\d{1,2})\s*枚?\s*(?:[(←→].*)?$/i);
  if (times) tries.push([times[1], +times[2]]);
  const front = line.match(/^(\d{1,2})\s*(?:枚|[×x✕])?\s*(\D.*)$/i);
  if (front) tries.push([front[2], +front[1]]);
  // かっこの中の番号を枚数と読まない
  const usable = tries.filter(([text]) => !/\([^)]*$/.test(text));
  for (const [text, count] of usable) {
    const name = findName(text, lookup);
    if (name) return { name, count };
  }
  if (usable.length) {
    const [text, count] = usable[0], word = text.replace(/[\s:::]+$/, "").trim();
    if (HEADINGS.test(plain(word)) || HEADINGS.test(plain(word).replace(/[（(].*$/, ""))) return { heading: true };
    // 「入れる: ふうせん 2」や文章の途中の数字を、知らないカードと間違えない
    if (count >= 1 && count <= 20 && word.length <= 24 && !/[。、,!?:「」→]/.test(word) && /[ぁ-んァ-ヶ一-龠a-z]/i.test(word)) {
      return { unknown: word, count };
    }
  }
  if (HEADINGS.test(plain(line))) return { heading: true };
  const name = findName(line, lookup);
  return name ? { name, count: 0 } : null;
}

/* 貼られた文字から60枚を取り出す。
   AIの答えには途中に「抜く: ハイパーボール 1」のような行もあるので、
   続いて並んでいる行をひとかたまりにして、60枚に一番近いものを選ぶ */
function parseList(text, lookup) {
  const blocks = [];
  let block = null, waiting = "";
  const add = (name, count, known) => {
    if (!block) blocks.push((block = { cards: new Map(), unknown: new Map(), total: 0 }));
    const into = known ? block.cards : block.unknown;
    into.set(name, (into.get(name) || 0) + count);
    block.total += count;
  };
  for (const raw of String(text || "").split(/\r?\n/)) {
    const got = readLine(raw, lookup);
    if (got && got.name && got.count) { add(got.name, got.count, true); waiting = ""; }
    else if (got && got.name) waiting = got.name;
    else if (got && got.count && !got.unknown) { if (waiting) add(waiting, got.count, true); waiting = ""; }
    else if (got && got.unknown) { add(got.unknown, got.count, false); waiting = ""; }
    else if (!got) { block = null; waiting = ""; }
  }
  const empty = { cards: new Map(), unknown: new Map(), total: 0 };
  if (!blocks.length) return empty;
  const far = (b) => Math.abs(b.total - DECK_SIZE);
  let best = blocks.reduce((a, b) => (b.cards.size && far(b) <= far(a) ? b : a), blocks[0]);
  if (best.total < 40) {
    // 公式のページを写したときのように、間に別の文字がはさまる場合は全部を合わせる
    const all = { cards: new Map(), unknown: new Map(), total: 0 };
    for (const b of blocks) {
      for (const [k, n] of b.cards) all.cards.set(k, (all.cards.get(k) || 0) + n);
      all.total += [...b.cards.values()].reduce((x, y) => x + y, 0);
    }
    if (far(all) < far(best)) best = all;
  }
  return best;
}

const pct = (k, n) => (n ? Math.round((k / n) * 100) : 0);
const pctOf = (p) => (p > 0 && p < 0.01 ? "1%未満" : p > 0.99 && p < 1 ? "99%以上" : `${Math.round(p * 100)}%`);

if (typeof module !== "undefined") {
  module.exports = {
    plain, kana, atLeastOne, onlyStarter, allPrized, matches, reachTo, overlap, typeOf,
    adoption, compare, difference, ruleCheck, findName, readLine, parseList, pct, pctOf,
  };
}

/* ================================================================
 * 画面
 * ================================================================ */

if (typeof document !== "undefined") (function () {
  const $ = (id) => document.getElementById(id);
  const esc = (t) => String(t == null ? "" : t).replace(/[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const WEEKDAY = "日月火水木金土";
  const md = (iso) => `${+iso.slice(5, 7)}/${+iso.slice(8, 10)}`;
  const mdw = (iso) => `${md(iso)}（${WEEKDAY[new Date(iso + "T00:00:00").getDay()]}）`;
  const signed = (n) => (n > 0 ? `＋${n}` : `−${-n}`);

  let cards = [], decks = [], env = null, base = "";
  const byName = new Map();   // 名前 → 版の番号の並び (よく使われる順)
  const byId = new Map();     // 公式のカードID → 版の番号
  const lookup = new Map();   // 表記ゆれを直した名前 → 正式な名前

  /* いま開いている60枚。order は並べる順 */
  const now = { deck: new Map(), order: [], start: new Map(), from: "", code: "", family: "", scope: "type" };
  const ask = { theme: "look", foe: "" };
  const draw = { want: "", when: 1 };

  /* ---- 端末への保存。使えない場合もページは動かす ---- */
  const store = {
    get(key, fallback) {
      try { return JSON.parse(localStorage.getItem(key)) || fallback; } catch (e) { return fallback; }
    },
    set(key, value) {
      try { localStorage.setItem(key, JSON.stringify(value)); return true; } catch (e) { return false; }
    },
  };
  const LAST = "pokeca.consult.last", SAVED = "pokeca.consult.decks";

  /* ---- 材料を読む ---- */
  async function load() {
    const get = async (name) => {
      const got = await fetch(`data/${name}.json?v=${DATA_VERSION}`);
      if (!got.ok) throw new Error(`${name}: ${got.status}`);
      return got.json();
    };
    const [c, d, e] = await Promise.all([get("cards"), get("decks"), get("env")]);
    cards = c.cards; base = c.base; env = e;
    cards.forEach((card, i) => {
      if (!byName.has(card.n)) byName.set(card.n, []);
      byName.get(card.n).push(i);
      byId.set(card.id, i);
      (card.ids || []).forEach((id) => byId.set(id, i));
      lookup.set(plain(card.n), card.n);
    });
    decks = d.decks.map(([fam, date, rank, store_, pref, code, flat]) => {
      const list = [], counts = new Map();
      for (let i = 0; i < flat.length; i += 2) {
        list.push([flat[i], flat[i + 1]]);
        const name = cards[flat[i]].n;
        counts.set(name, (counts.get(name) || 0) + flat[i + 1]);
      }
      return { family: d.fam[fam], date, rank, store: store_, pref, code, list, counts };
    });
  }

  /* ---- 計算の下ごしらえ ---- */
  const info = (name) => cards[(byName.get(name) || [])[0]];
  const inEnv = (d) => d.date >= env.env.since;
  const picture = (card) => (card && card.i ? base + card.i : "");
  const place = (d) => `${mdw(d.date)} ${d.rank === 1 ? "優勝" : "準優勝"}${d.pref || d.store ? " " + [d.pref, d.store].filter(Boolean).join(" ") : ""}`;
  const officialUrl = (code) => `https://www.pokemon-card.com/deck/confirm.html/deckID/${encodeURIComponent(code)}/`;
  const shot = (code, name) =>
    `<img class="shot" loading="lazy" decoding="async" alt="${esc(name)}の60枚" onerror="this.remove()" ` +
    `src="https://www.pokemon-card.com/deck/deckView.php/deckID/${encodeURIComponent(code)}.png">`;

  function counts(deck = now.deck) {
    const out = new Map();
    for (const [v, n] of deck) if (n > 0) out.set(cards[v].n, (out.get(cards[v].n) || 0) + n);
    return out;
  }
  /* いまの60枚で実際に使っている版を優先して返す */
  function infoHere(name) {
    for (const [v, n] of now.deck) if (n > 0 && cards[v].n === name) return cards[v];
    return info(name);
  }
  /* その名前を足すときに選ぶ版。同じデッキで一番使われているもの */
  function versionFor(name) {
    const all = byName.get(name) || [];
    if (all.length < 2) return all[0];
    const uses = new Map();
    for (const d of decks) {
      if (now.family && d.family !== now.family) continue;
      for (const [v] of d.list) if (all.includes(v)) uses.set(v, (uses.get(v) || 0) + 1);
    }
    return all.slice().sort((a, b) => (uses.get(b) || 0) - (uses.get(a) || 0))[0];
  }
  /* 一番近い入賞デッキの多数決で、どのデッキかを決める */
  function guessFamily(mine) {
    const pool = decks.filter((d) => d.family && d.family !== "名前を決められなかったデッキ");
    const near = pool.map((d) => [overlap(mine, d.counts), d]).sort((a, b) => b[0] - a[0] || (a[1].date < b[1].date ? 1 : -1)).slice(0, 7);
    const votes = new Map();
    near.forEach(([same, d]) => votes.set(d.family, (votes.get(d.family) || 0) + same));
    const best = [...votes].sort((a, b) => b[1] - a[1])[0];
    return best && near[0][0] >= 20 ? best[0] : "";
  }

  /* くらべる相手。型の件数が足りないときはデッキ全体、それも足りなければ今シーズン全部 */
  function scopes() {
    const mine = counts(), rules = env.types[now.family], type = typeOf(mine, rules);
    const season = decks.filter((d) => d.family === now.family);
    const all = season.filter(inEnv);
    const out = [];
    if (type && type !== "そのほか") {
      const same = all.filter((d) => typeOf(d.counts, rules) === type);
      if (same.length >= 12) out.push({ key: "type", label: type, pool: same });
    }
    if (all.length >= 5) out.push({ key: "all", label: `${now.family}全体`, pool: all });
    if (!out.length && season.length) out.push({ key: "season", label: `今シーズンの${now.family}`, pool: season });
    return { type, list: out, current: out.find((s) => s.key === now.scope) || out[0] || null };
  }

  /* 入賞デッキに一度も出ていないカード。名前だけの札を作る */
  function stranger(raw) {
    const name = String(raw).normalize("NFKC").trim().slice(0, 40), known = lookup.get(plain(name));
    if (known) return versionFor(known);
    const v = cards.push({ id: "x:" + name, n: name, s: STRANGER }) - 1;
    byName.set(name, [v]);
    byId.set("x:" + name, v);
    lookup.set(plain(name), name);
    return v;
  }
  const versionOf = (id) => (String(id).startsWith("x:") ? stranger(String(id).slice(2)) : byId.get(String(id)));
  /* 名前と枚数の一覧 → 版と枚数。知らない名前は名前だけの札にする */
  const listOf = (got) => [
    ...[...got.cards].map(([name, n]) => [versionFor(name), n]),
    ...[...got.unknown].map(([name, n]) => [stranger(name), n]),
  ];

  /* ================= デッキを用意する ================= */

  function open(list, { from = "", code = "", family = "", start = null, order = null } = {}) {
    now.deck = new Map(list);
    now.order = order || list.map(([v]) => v);
    now.start = start ? new Map(start) : new Map(list);
    now.from = from; now.code = code;
    now.family = family || guessFamily(counts());
    now.scope = "type";
    draw.want = "";
    ["pick", "lead"].forEach((id) => ($(id).hidden = true));
    ["deck", "check", "ask", "bar"].forEach((id) => ($(id).hidden = false));
    $("find").value = "";
    renderAll();
    remember();
  }
  function openRecord(d) {
    open(d.list, { from: `${place(d)}の60枚`, code: d.code, family: d.family });
  }
  function openFamily(family) {
    const top = (env.fam[family] || {}).top;
    const mine = decks.filter((d) => d.family === family);
    openRecord((top && mine.find((d) => d.code === top[0])) || mine.filter(inEnv).find((d) => d.rank === 1) || mine[0]);
  }
  function toPick() {
    ["deck", "check", "ask", "bar"].forEach((id) => ($(id).hidden = true));
    ["pick", "lead"].forEach((id) => ($(id).hidden = false));
    clearTimeout(waitingUrl);
    if (location.hash) history.replaceState(null, "", location.pathname + location.search);
    renderMine();
    scrollTo(0, 0);
  }

  const pack = (deck) => [...deck].filter(([, n]) => n > 0).map(([v, n]) => [cards[v].id, n]);
  const unpack = (rows) => (rows || []).map(([id, n]) => [versionOf(id), n]).filter(([v, n]) => v != null && n > 0);

  function remember() {
    store.set(LAST, { deck: pack(now.deck), start: pack(now.start), from: now.from, code: now.code, family: now.family });
    // すぐ書く。続けて押したときだけ間をあける (Safariは短い間に書きすぎると止める)
    const rest = 350 - (Date.now() - wroteUrl);
    clearTimeout(waitingUrl);
    if (rest <= 0) writeUrl();
    else waitingUrl = setTimeout(writeUrl, rest);
  }

  /* いまの60枚を、いつもアドレスに持たせておく。
     スマホは別のアプリから戻ると読み直すことがあり、そのとき元に戻ってしまわないように */
  let waitingUrl = 0, wroteUrl = 0;
  function writeUrl() {
    clearTimeout(waitingUrl);
    wroteUrl = Date.now();
    if ($("deck").hidden) return;
    // 名前だけの札は、区切りの記号とぶつからない形にして載せる
    const safe = (id) => (id.startsWith("x:")
      ? encodeURIComponent(encodeURIComponent(id).replace(/[-.]/g, (c) => "%" + c.charCodeAt(0).toString(16))) : id);
    const same = now.code && !difference(counts(now.start), counts()).length;
    const parts = [
      now.code ? `code=${now.code}` : "",
      same ? "" : `d=${pack(now.deck).map(([id, n]) => `${safe(id)}.${n}`).join("-")}`,
    ];
    try { history.replaceState(null, "", "#" + parts.filter(Boolean).join("&")); } catch (e) { /* 続けて押しすぎたとき */ }
  }
  function recall(saved) {
    const list = unpack(saved.deck);
    if (!list.length) return false;
    open(list, { from: saved.from, code: saved.code, family: saved.family, start: unpack(saved.start) });
    return true;
  }

  function renderMine() {
    const last = store.get(LAST, null), saved = store.get(SAVED, []);
    const rows = [];
    if (last && last.deck && last.deck.length) {
      rows.push(`<button class="btn main" type="button" data-last>前回の続きを開く${last.family ? `（${esc(last.family)}）` : ""}</button>`);
    }
    saved.forEach((s, i) => rows.push(
      `<span class="pair"><button class="btn" type="button" data-saved="${i}">${esc(s.name)}</button>` +
      `<button class="btn quiet" type="button" data-drop="${i}" aria-label="${esc(s.name)}を消す">消す</button></span>`));
    $("mine").innerHTML = rows.length ? `<h2>自分のデッキ</h2><div class="actions">${rows.join("")}</div>` : "";
  }

  function renderFaces(all) {
    const names = Object.keys(env.fam);
    const shown = all ? names : names.slice(0, 12);
    $("pickNote").textContent =
      `${env.env.name}の発売（${md(env.env.since)}）から後の入賞が多い順。選ぶと、一番多く入賞している60枚が開く。そこから自分の形に直していく。`;
    $("faces").innerHTML = shown.map((name) => {
      const f = env.fam[name], card = cards[(f.face || [])[0]];
      return `<button class="face" type="button" data-family="${esc(name)}">` +
        `<span class="art">${card ? `<img src="${esc(picture(card))}" alt="" loading="lazy" decoding="async" onerror="this.remove()">` : ""}</span>` +
        `<b>${esc(name)}</b><small>${f.env}件</small></button>`;
    }).join("") + (all || names.length <= 12 ? "" :
      `<button class="face more" type="button" data-all><b>ほかの${names.length - 12}種類も見る</b></button>`);
  }

  function openPasted(text, box) {
    const got = parseList(text, lookup);
    if (!got.cards.size) {
      box.innerHTML = `<p class="notice">カードの名前を読み取れなかった。「ドラパルトex 3」の形で、1行に1種類ずつ書く。</p>`;
      return false;
    }
    now.family = "";
    now.family = guessFamily(got.cards);
    const list = listOf(got), names = list.map(([v]) => cards[v]).filter((c) => c.s === STRANGER).map((c) => c.n);
    open(list, { from: "貼り付けた一覧", family: now.family });
    $("rules").insertAdjacentHTML("beforeend", names.length
      ? `<p class="notice">${esc(names.join("、"))}は、集めた入賞デッキに一度も出ていない。名前だけで入れてある。名前がちがうだけなら、減らして入れ直す。</p>` : "");
    return true;
  }

  function openCode(raw) {
    const code = String(raw || "").trim().replace(/^.*deckID\/([\w-]+).*$/, "$1");
    const d = decks.find((x) => x.code === code);
    if (d) { openRecord(d); return true; }
    $("codeResult").innerHTML = `<p class="notice">このサイトが集めた入賞デッキの中には無いコードだった。` +
      `<a href="${officialUrl(code)}" target="_blank" rel="noopener">公式のページ</a>を開き、カードの名前と枚数を写して、上の「カード名の一覧を貼り付ける」に貼る。</p>`;
    return false;
  }

  /* ================= 60枚 ================= */

  function setCount(v, n) {
    n = Math.max(0, Math.min(n, DECK_SIZE));
    if (!now.order.includes(v)) now.order.push(v);
    now.deck.set(v, n);
    remember();
    renderAll(true);
  }

  function stepper(v, n) {
    const name = esc(cards[v].n);
    return `<span class="step"><button type="button" data-step="-1" data-v="${v}" aria-label="${name}を1枚減らす"${n ? "" : " disabled"}>−</button>` +
      `<b aria-label="${n}枚">${n}</b><button type="button" data-step="1" data-v="${v}" aria-label="${name}を1枚増やす">＋</button></span>`;
  }
  function tile(v, n, extra = "") {
    const card = cards[v], was = now.start.get(v) || 0;
    const delta = n !== was ? `<i class="delta">${signed(n - was)}</i>` : "";
    return `<div class="tile${n ? "" : " none"}"><button class="pic" type="button" data-card="${v}" aria-label="${esc(card.n)}の中身を見る">` +
      `<span class="name">${esc(card.n)}</span><img src="${esc(picture(card))}" alt="" loading="lazy" decoding="async" onerror="this.remove()">${delta}</button>` +
      `${extra}${stepper(v, n)}</div>`;
  }

  function renderDeck() {
    const { type, list } = scopes();
    $("deckTitle").textContent = now.family ? now.family + (type && type !== "そのほか" ? `（${type}）` : "") : "この60枚";
    const others = decks.filter((d) => d.family === now.family && inEnv(d)).slice(0, 60);
    const rules = env.types[now.family];
    $("deckFrom").innerHTML =
      (now.from ? `${esc(now.from)}から始めた。` : "") +
      (now.code ? `<a href="${officialUrl(now.code)}" target="_blank" rel="noopener">公式で見る</a>` : "") +
      (others.length > 1 ? `<label class="swap">ほかの入賞デッキに替える<select id="swap"><option value="">選ぶ（新しい順に${others.length}件）</option>` +
        others.map((d) => { const t = typeOf(d.counts, rules); return `<option value="${esc(d.code)}">${esc(`${md(d.date)} ${d.rank === 1 ? "優勝" : "準優勝"}${t ? " " + t : ""}${d.pref ? " " + d.pref : ""}`)}</option>`; }).join("") +
        `</select></label>` : "");

    const entries = now.order.map((v) => [v, now.deck.get(v) || 0]);
    const html = [];
    GROUPS.forEach((label, s) => {
      const mine = entries.filter(([v]) => cards[v].s === s);
      if (!mine.length) return;
      html.push(`<h3 class="head">${label} <small>${mine.reduce((a, [, n]) => a + n, 0)}枚</small></h3>`);
      mine.forEach(([v, n]) => html.push(tile(v, n)));
    });
    $("grid").innerHTML = html.join("");

    const check = ruleCheck(entries.map(([v, n]) => ({ card: cards[v], n })));
    $("rules").innerHTML = check.problems.length
      ? `<p class="notice bad">${check.problems.map(esc).join("。")}。</p>` : "";
    $("total").textContent = check.total;
    $("totalNote").textContent = check.total === DECK_SIZE ? "" :
      check.total < DECK_SIZE ? `あと${DECK_SIZE - check.total}枚` : `${check.total - DECK_SIZE}枚多い`;
    $("bar").classList.toggle("bad", check.problems.length > 0);

    const moved = difference(counts(now.start), counts());
    $("log").innerHTML = moved.length
      ? `<p class="small changes">変えたところ: ${moved.map((m) => `${esc(m.name)} ${signed(m.by)}`).join("、")}` +
        ` <button class="link" type="button" id="undo">元に戻す</button></p>` : "";
    return list;
  }

  function renderHits() {
    const word = kana($("find").value), scope = scopes().current, mine = counts();
    let names;
    if (word) {
      const table = scope ? adoption(scope.pool) : new Map();
      names = [...byName.keys()].filter((n) => kana(n).includes(word))
        .sort((a, b) => ((table.get(b) || { n: 0 }).n - (table.get(a) || { n: 0 }).n) || a.length - b.length || (a < b ? -1 : 1)).slice(0, 12);
      $("findNote").innerHTML = names.length ? "" : `集めた入賞デッキに出てきたカードの中には無い。` +
        `<button class="link" type="button" id="addName">「${esc($("find").value.trim())}」を名前だけで足す</button>`;
    } else if (scope) {
      const { table, total } = compare(mine, scope.pool);
      names = [...table].filter(([n, r]) => !mine.has(n) && r.n / total >= 0.12).sort((a, b) => b[1].n - a[1].n).slice(0, 8).map(([n]) => n);
      $("findNote").textContent = names.length ? `${scope.label}の入賞デッキによく入っていて、いまの60枚に無いもの。` : "";
    } else names = [];
    const table = scope ? adoption(scope.pool) : new Map();
    $("hits").innerHTML = names.map((name) => {
      const v = [...now.deck.keys()].find((x) => cards[x].n === name);
      const at = v != null ? v : versionFor(name), row = table.get(name);
      const note = scope ? `<small class="rate">${row ? pct(row.n, scope.pool.length) : 0}%</small>` : "";
      return tile(at, now.deck.get(at) || 0, note);
    }).join("");
  }

  /* ================= カードの中身 ================= */

  const NO_TEXT = "このサイトに文が無いカード。効果と、いま使えるカードかを公式のカード検索で確かめる。";
  function textOf(card) {
    if (card.s === STRANGER) return [NO_TEXT];
    const lines = [];
    if (card.s === POKEMON) {
      lines.push(`HP${card.h}・${card.t}・${["たね", "1進化", "2進化"][card.e] || ""}・弱点 ${card.w || "なし"}・にげる ${card.r}`);
      (card.ab || []).forEach(([name, effect]) => lines.push(`【特性】${name}: ${effect}`));
      (card.at || []).forEach(([cost, name, damage, effect]) =>
        lines.push(`【ワザ】${cost ? `(${cost})` : "(エネルギーなし)"} ${name}${damage ? " " + damage : ""}${effect ? ": " + effect : ""}`));
    }
    if (card.x) lines.push(card.x);
    if (card.ace) lines.push("ACE SPEC（デッキに1枚だけ）");
    return lines;
  }

  function showCard(v) {
    const card = cards[v], scope = scopes().current, n = now.deck.get(v) || 0;
    let spread = "";
    if (scope) {
      const total = scope.pool.length, row = adoption(scope.pool).get(card.n) || { n: 0, spread: {} };
      const mine = counts().get(card.n) || 0;
      const lines = [[0, total - row.n], ...Object.entries(row.spread).map(([k, c]) => [+k, c])].filter(([k, c]) => c || k === mine).sort((a, b) => a[0] - b[0]);
      if (!lines.some(([k]) => k === mine)) lines.push([mine, 0]);
      spread = `<h4>入賞デッキでの枚数（${esc(scope.label)} ${total}件）</h4><ul class="spread">` +
        lines.sort((a, b) => a[0] - b[0]).map(([k, c]) =>
          `<li${k === mine ? ' class="mine"' : ""}><span>${k}枚</span><span class="track"><i style="width:${(c / total) * 100}%"></i></span><span>${c}件</span></li>`).join("") +
        `</ul><p class="small">濃い行が、いまの枚数。</p>`;
    }
    $("sheetBody").innerHTML =
      `<div class="sheethead"><img src="${esc(picture(card))}" alt="" onerror="this.remove()"><div><h3>${esc(card.n)}</h3>${stepper(v, n)}</div></div>` +
      textOf(card).map((t) => `<p>${esc(t)}</p>`).join("") + spread +
      `<div class="actions"><button class="btn" type="button" id="sheetClose">閉じる</button></div>`;
    $("sheet").dataset.v = v;
    if (!$("sheet").open) $("sheet").showModal();
  }

  /* ================= 診断 ================= */

  const thumb = (name) => {
    const card = infoHere(name);
    return `<button class="mini" type="button" data-card="${[...now.deck.keys()].find((x) => cards[x].n === name && now.deck.get(x) > 0) ?? versionFor(name)}" aria-label="${esc(name)}の中身を見る">` +
      `<img src="${esc(picture(card))}" alt="" loading="lazy" decoding="async" onerror="this.remove()"></button>`;
  };
  const quick = (name, step) => {
    const v = [...now.deck.keys()].find((x) => cards[x].n === name && now.deck.get(x) > 0) ?? versionFor(name);
    return `<button class="btn tiny" type="button" data-step="${step}" data-v="${v}" aria-label="${esc(name)}を1枚${step > 0 ? "足す" : "抜く"}">${step > 0 ? "＋1" : "−1"}</button>`;
  };

  function renderGroups(found) {
    if (found.list.length < 2) {
      $("groups").innerHTML = found.current ? `<p class="sub">${esc(found.current.label)}の入賞デッキ${found.current.pool.length}件と比べている。</p>`
        : `<p class="notice">近い入賞デッキが見つからない。まったく新しい形なら、比べられる相手がまだいない。</p>`;
      return;
    }
    $("groups").innerHTML = `<p class="sub">比べる相手</p><div class="seg" role="group" aria-label="比べる相手">` +
      found.list.map((s) => `<button type="button" data-scope="${s.key}" aria-pressed="${s === found.current}">${esc(s.label)}<small>${s.pool.length}件</small></button>`).join("") + `</div>`;
  }

  /* 近い順に k種類。1枚もちがわない60枚どうしは1つにまとめて、回数を付ける */
  function nearest(mine, pool, k = 3) {
    const kinds = new Map();
    for (const d of pool) {
      const key = [...d.counts].map(([n, c]) => n + c).sort().join();
      const kind = kinds.get(key);
      if (kind) { kind.times += 1; kind.wins += d.rank === 1; }
      else kinds.set(key, { d, same: overlap(mine, d.counts), times: 1, wins: +(d.rank === 1) });
    }
    return [...kinds.values()].sort((a, b) => b.same - a.same || b.times - a.times || (a.d.date < b.d.date ? 1 : -1)).slice(0, k);
  }
  const often = ({ times, wins }) => (times > 1 ? `同じ60枚が${times}回入賞（優勝${wins}回）` : "");

  function renderNear(mine, found) {
    if (!found.current) { $("near").innerHTML = ""; return; }
    const pool = decks.filter((d) => d.family === now.family && inEnv(d));
    const near = nearest(mine, pool.length ? pool : found.current.pool, 3);
    const rows = near.map((kind, i) => {
      const { d, same } = kind;
      const diff = difference(mine, d.counts);
      const plus = diff.filter((x) => x.by > 0).map((x) => `${esc(x.name)} ＋${x.by}`), minus = diff.filter((x) => x.by < 0).map((x) => `${esc(x.name)} −${-x.by}`);
      return `<details class="deck"${i ? "" : " open"}><summary><b>${same}枚が同じ</b><small>${esc(place(d))}${kind.times > 1 ? `<br>${often(kind)}` : ""}</small></summary><div class="inside">` +
        (diff.length ? `<p>入賞デッキのほうが多い: ${plus.join("、") || "なし"}<br>入賞デッキのほうが少ない: ${minus.join("、") || "なし"}</p>` : `<p>60枚とも同じ。</p>`) +
        shot(d.code, d.family) +
        `<div class="actions"><button class="btn" type="button" data-code="${esc(d.code)}">この60枚に替える</button>` +
        `<a class="btn" href="${officialUrl(d.code)}" target="_blank" rel="noopener">公式で見る</a></div></div></details>`;
    });
    $("near").innerHTML = `<h3>近い入賞デッキ</h3>${rows.join("")}`;
  }

  function renderDiff(mine, found) {
    if (!found.current) { $("diff").innerHTML = ""; return; }
    const { lacks, rare, off, total } = compare(mine, found.current.pool);
    const line = (name, text, step) => `<li>${thumb(name)}<span><b>${esc(name)}</b><small>${text}</small></span>${quick(name, step)}</li>`;
    const part = (title, note, items) => items.length ? `<h3>${title}</h3><p class="sub">${note}</p><ul class="rows">${items.join("")}</ul>` : "";
    const sizes = (r) => [[0, total - r.n], ...Object.entries(r.spread).map(([k, c]) => [+k, c])].filter(([, c]) => c / total >= 0.05)
      .sort((a, b) => b[1] - a[1]).slice(0, 4).map(([k, c]) => `${k}枚 ${pct(c, total)}%`).join("・");
    const html =
      part("多くが入れているのに、無いカード", "6割以上のデッキに入っている。外しているのが狙いどおりなら、そのままでよい。",
        lacks.slice(0, 8).map((r) => line(r.name, `${total}件中${r.n}件（${pct(r.n, total)}%）、多いのは${r.common}枚`, 1))) +
      part("入れている人が少ないカード", "1割以下。自分だけの工夫か、見直す候補かのどちらか。",
        rare.slice(0, 8).map((r) => line(r.name, `いま${r.have}枚。${total}件中${r.n}件（${pct(r.n, total)}%）`, -1))) +
      part("枚数がちがうカード", "入れてはいるが、枚数が多数派とちがう。",
        off.slice(0, 8).map((r) => line(r.name, `いま${r.have}枚。${sizes(r)}`, r.common > r.have ? 1 : -1)));
    $("diff").innerHTML = html || `<p>採用しているカードも枚数も、${esc(found.current.label)}の多数派とほぼ同じ。</p>`;
  }

  const WHEN = [
    { label: "先攻1ターン目", draws: 8, supporter: false },
    { label: "後攻1ターン目", draws: 8, supporter: true },
    { label: "2ターン目まで", draws: 9, supporter: true },
  ];

  function renderOdds(mine) {
    const basics = [...mine].filter(([name]) => { const c = infoHere(name); return c && c.s === POKEMON && c.e === 0; });
    const total = basics.reduce((a, [, n]) => a + n, 0);
    const starts = basics.map(([name, n]) => [name, onlyStarter(n, total)]).sort((a, b) => b[1] - a[1]).slice(0, 4);
    $("open").innerHTML = total ? `<p>たねポケモンは${total}枚。最初の7枚に1枚も無くて引き直しになるのは<b>${pctOf(1 - atLeastOne(total, 7))}</b>。</p>` +
      `<p>そのポケモンだけで始まる確率: ${starts.map(([name, p]) => `${esc(name)} ${pctOf(p)}`).join("、")}。</p>` +
      ([...mine.keys()].some((n) => (infoHere(n) || {}).s === STRANGER) ? `<p class="small">データの無いカードは、たねポケモンに数えていない。</p>` : "") : "";

    const select = $("want"), names = [...mine.keys()];
    if (!mine.has(draw.want)) {
      const main = ((env.fam[now.family] || {}).face || []).map((v) => cards[v].n);
      const line = basics.slice().sort((a, b) => b[1] - a[1]);
      draw.want = (line[0] || names.map((n) => [n]).find(([n]) => main.includes(n)) || [names[0]])[0] || "";
    }
    select.innerHTML = GROUPS.map((label, s) => {
      const items = names.filter((n) => (infoHere(n) || {}).s === s);
      return items.length ? `<optgroup label="${label}">${items.map((n) => `<option${n === draw.want ? " selected" : ""}>${esc(n)}</option>`).join("")}</optgroup>` : "";
    }).join("");
    $("when").innerHTML = WHEN.map((w, i) => `<button type="button" data-when="${i}" aria-pressed="${i === draw.when}">${w.label}<small>${w.draws}枚</small></button>`).join("");
    if (!draw.want) { $("draw").innerHTML = ""; return; }

    const when = WHEN[draw.when], own = mine.get(draw.want);
    const found = reachTo(draw.want, mine, infoHere, env.reach, when.supporter);
    const all = [...found.values()].reduce((a, r) => a + r.copies, 0);
    const steps = [...found].filter(([name]) => name !== draw.want).sort((a, b) => b[1].copies - a[1].copies)
      .map(([name, r]) => `<li><b>${esc(name)} ${r.copies}枚</b><small>→ ${r.path.map(esc).join(" → ")}</small></li>`);
    const own1 = atLeastOne(own, when.draws), prized = 1 - atLeastOne(own, 6), lost = allPrized(own);
    $("draw").innerHTML =
      `<p class="big"><b>${pctOf(atLeastOne(all, when.draws))}</b><span>${when.draws}枚の中に、${esc(draw.want)}か、それを持ってこられるカードがある確率。実質${all}枚。</span></p>` +
      (steps.length ? `<p class="small">そのもの${own}枚だけなら${pctOf(own1)}。持ってこられるのは次の${steps.length}種類。</p><ul class="paths">${steps.join("")}</ul>`
        : `<p class="small">このデッキには、山札から持ってこられるカードが無い。${when.supporter ? "" : "先攻の1ターン目はサポートを使えない。"}</p>`) +
      `<p class="small">1枚以上がサイドに落ちる確率は${pctOf(1 - prized)}${own > 1 ? `、${own}枚とも落ちる確率は${pctOf(lost)}` : ""}。` +
      `山札の上を何枚か見るカード（ポケギア3.0やドロンチなど）と、手札をトラッシュする条件は数に入れていない。</p>`;
  }

  /* 相手の主役と、弱点の関係 */
  const hits = (card) => (card.at || []).some(([, , damage, effect]) => parseInt(damage, 10) >= 60 || (!damage && /ダメカン|ダメージ/.test(effect)));
  function weakness(mine, family) {
    const theirs = ((env.fam[family] || {}).face || []).map((v) => cards[v]).filter(Boolean);
    const own = [...mine.keys()].map(infoHere).filter((c) => c && c.s === POKEMON);
    const main = theirs[0];
    const good = main ? own.filter((c) => main.w && main.w[0] === c.t && hits(c)).map((c) => c.n) : [];
    const face = ((env.fam[now.family] || {}).face || []).map((v) => cards[v].n);
    const bad = own.filter((c) => face.includes(c.n) && c.w && theirs.some((t) => t.t === c.w[0] && hits(t))).map((c) => c.n);
    return { good, bad, main, theirs };
  }
  function foes() {
    return Object.entries(env.fam).filter(([, f]) => f.env >= 3)
      .sort((a, b) => (env.week.same ? (b[1].now || 0) - (a[1].now || 0) : 0) || b[1].env - a[1].env).slice(0, 10);
  }

  function renderField(mine) {
    const own = env.fam[now.family] || {};
    $("fieldNote").textContent = `割合は${md(env.week.start)}〜${md(env.week.end)}の入賞${env.week.total}件の中。勝ち負けは、この環境の決勝で${now.family || "このデッキ"}から見たもの。件数が少ないので目安にする。`;
    $("field").innerHTML = `<ul class="foes">` + foes().map(([name, f]) => {
      const vs = (own.vs || {})[name], w = weakness(mine, name);
      const notes = [];
      if (w.good.length) notes.push(`<span class="up">弱点を突ける: ${w.good.map(esc).join("・")}</span>`);
      if (w.bad.length) notes.push(`<span class="down">弱点を突かれる: ${w.bad.map(esc).join("・")}</span>`);
      const art = w.main ? `<span class="art"><img src="${esc(picture(w.main))}" alt="" loading="lazy" decoding="async" onerror="this.remove()"></span>` : `<span class="art"></span>`;
      return `<li><button type="button" data-foe="${esc(name)}">${art}<span class="who"><b>${esc(name)}</b>` +
        `<small>${env.week.same ? `${pct(f.now || 0, env.week.total)}%` : `${f.env}件`}${name === now.family ? "・同じデッキ" : vs ? `・決勝 ${vs[0]}勝${vs[1]}敗` : "・決勝の記録なし"}</small>` +
        (notes.length ? `<small>${notes.join("<br>")}</small>` : "") + `</span><span class="go">この相手を相談</span></button></li>`;
    }).join("") + `</ul>`;
  }

  function renderCheck() {
    const mine = counts(), found = scopes();
    renderGroups(found);
    renderNear(mine, found);
    renderDiff(mine, found);
    renderOdds(mine);
    renderField(mine);
  }

  /* ================= 相談する ================= */

  const THEMES = {
    look: { label: "いまの60枚を見てほしい", hint: "例: 後攻の1ターン目にやることが無いことが多い",
      text: () => "いまの60枚を見てほしい。良いところと弱いところ、直すならどこからかを、優先順位を付けて教えてほしい。" },
    foe: { label: "この相手に勝ちたい", foe: true, hint: "例: 先にサイドを3枚取られて、間に合わなくなる",
      text: () => `${ask.foe}に勝ちたい。攻撃の回数とサイドの取り方をどう組み立てるかと、そのための入れ替えを考えてほしい。ほかの相手に弱くなる分も書いてほしい。` },
    board: { label: "この場面の次の一手", foe: true, hint: "いまの場面を書く",
      text: () => `${ask.foe}と対戦中の、下の場面での次の一手を考えてほしい。先に、いま使えるカード・特性・手貼り・サポート・にげるを全部書き出す。` +
        "次に、進め方を2つ以上くらべる。相手が次の番にできることまで読んで、どれを選ぶかと、その理由を書く。書いてないことは決めつけず、最初に聞き返す。" },
    room: { label: "枠を空けたい", hint: "例: ボスの指令をもう1枚入れたい",
      text: () => "枠を空けたい。抜いても困りにくいカードを、抜くと何が弱くなるかと一緒に、順番を付けて挙げてほしい。" },
    idea: { label: "まだ流行っていない工夫を試したい", hint: "例: サイドを取られる枚数を減らす方向で考えたい",
      text: () => "まだ流行っていない工夫を試したい。先に環境の数字から「いま何をするのが強いか」を考えて、それに合うカードや動きを探してほしい。重いところは、どう補うかまで含めて考えてほしい。" },
    free: { label: "自由に聞く", hint: "聞きたいことを書く", text: () => "" },
  };

  const BOARD = ["いまの番: 自分の◯ターン目（先攻・後攻）", "この番に使ったもの: 手貼り 未・サポート 未", "",
    "【自分】", "バトル場: ポケモン名、エネルギー、ダメカン", "ベンチ: ", "手札: ", "トラッシュ: ", "サイドの残り: ", "",
    "【相手】", "バトル場: ポケモン名、エネルギー、ダメカン", "ベンチ: ", "手札の枚数: ", "サイドの残り: ", "スタジアム: "].join("\n");

  function renderAsk() {
    $("theme").innerHTML = Object.entries(THEMES).map(([key, t]) =>
      `<button type="button" data-theme="${key}" aria-pressed="${key === ask.theme}">${t.label}</button>`).join("");
    if (THEMES[ask.theme].foe) {
      const names = foes().map(([n]) => n);
      if (!ask.foe) ask.foe = names.find((n) => n !== now.family) || names[0] || "";
      const rest = Object.keys(env.fam).filter((n) => !names.includes(n));
      $("themeMore").innerHTML = `<label for="foe">相手のデッキ</label><select id="foe">` +
        [...names, ...rest].map((n) => `<option${n === ask.foe ? " selected" : ""}>${esc(n)}</option>`).join("") + `</select>`;
    } else $("themeMore").innerHTML = "";
    // 場面の相談は、書き落としがあると答えが狂う。書く欄を先に並べておく
    const free = $("free");
    if (ask.theme === "board" && !free.value.trim()) free.value = BOARD;
    else if (ask.theme !== "board" && free.value === BOARD) free.value = "";
    free.rows = ask.theme === "board" ? 14 : 4;
    free.placeholder = THEMES[ask.theme].hint;
    $("freeLabel").textContent = ask.theme === "board" ? "いまの場面" : "困っていること・やってみたいこと";
    renderPacket();
  }

  const listText = (rows) => {
    const out = [];
    GROUPS.forEach((label, s) => {
      const mine = rows.filter(([v, n]) => n > 0 && cards[v].s === s);
      if (mine.length) out.push(`【${label} ${mine.reduce((a, [, n]) => a + n, 0)}】`, ...mine.map(([v, n]) => `${cards[v].n} ${n}`));
    });
    return out;
  };

  function packet() {
    const mine = counts(), found = scopes(), own = env.fam[now.family] || {};
    const rows = now.order.map((v) => [v, now.deck.get(v) || 0]).filter(([, n]) => n > 0);
    const check = ruleCheck(rows.map(([v, n]) => ({ card: cards[v], n })));
    const L = [];
    const free = $("free").value.trim(), theme = THEMES[ask.theme].text();
    L.push("ポケモンカード（スタンダード）のデッキの相談です。下の資料をもとに、日本語で答えてください。", "");
    const wish = [theme, free].filter(Boolean);
    L.push("# 相談したいこと", ...(wish.length ? wish : ["（聞きたいことは、この資料のあとに書きます）"]), "");
    const board = ask.theme === "board";
    const rules = [
      "カードの効果は、下の「カードの文」のとおりに扱う。ここに無いカードをすすめるときは、効果と、いま使えるカードかを確かめる。確かめられなければ、そう書く。",
      ...(board ? [] : [
        "弱点を並べて終わりにしない。どう補うか、そのために何を何枚入れるか、合わせて何枠かかるかまで考える。",
        "入れ替えは「抜くカード」と「入れるカード」を同じ枚数で示す。抜いて弱くなる場面も書く。",
      ]),
      "サイドの話は、勝つまでに攻撃を何回するかを先に数える。攻撃1回ごとに「取る枚数・取られる枚数・お互いの残り・必要なポケモンの数」を表にし、サイドを何枚取られるまでに誰を何体用意するかを逆算してから結論を書く。",
      "盤面の話は、先に両方のバトル場・ベンチ・エネルギー・ダメカン・手札を書き出し、1手ごとに書き直す。その番に使った手貼り・サポート・特性も書く。",
      "件数の少ない数字や1つの例から「流行っている」「強い」と言わない。",
      board ? "最後に、選んだ進め方を1手ずつ、番号を付けて書く。"
        : "最後に、直したあとの60枚を「カード名 枚数」で1行に1種類ずつ書く。合計が60枚か数え直す。",
    ];
    L.push("# 答え方の決まり", ...rules.map((r, i) => `${i + 1}. ${r}`), "");
    L.push("# まちがえやすいルール",
      "- きぜつで取られるサイドは、メガシンカex（名前が「メガ」で始まるex）が3枚、そのほかのポケモンexが2枚、それ以外が1枚。",
      "- 先攻の最初の番は、ワザもサポートも使えない。",
      "- サポートと、手札からエネルギーをつけること（手貼り）は、それぞれ1つの番に1回。",
      "- 弱点の計算をするのはバトルポケモンへのダメージだけ。ダメカンをのせる効果は、弱点を計算しない。", "");
    L.push(`# いまの60枚${now.family ? `（${now.family}${found.type && found.type !== "そのほか" ? "・" + found.type : ""}）` : ""}`, ...listText(rows), `合計 ${check.total}`);
    if (check.problems.length) L.push(`注意: ${check.problems.join("。")}`);
    const moved = difference(counts(now.start), mine);
    if (now.from) L.push(`元にしたもの: ${now.from}${moved.length ? `。そこからの変更: ${moved.map((m) => `${m.name} ${signed(m.by)}`).join("、")}` : ""}`);
    L.push("");

    L.push("# この60枚について、ページが計算したこと");
    if (found.current) {
      const pool = decks.filter((d) => d.family === now.family && inEnv(d));
      const { lacks, rare, off, total } = compare(mine, found.current.pool);
      L.push(`比べた相手: この環境で入賞した${found.current.label} ${total}件`);
      nearest(mine, pool.length ? pool : found.current.pool, 2).forEach((kind) => {
        const { d, same } = kind, diff = difference(mine, d.counts);
        L.push(`- 近い入賞デッキ: ${place(d)}${kind.times > 1 ? `、${often(kind)}` : ""}。${same}枚が同じ${diff.length ? `。入賞デッキのほうが多い分を＋で書くと: ${diff.map((x) => `${x.name} ${signed(x.by)}`).join("、")}` : ""}`);
      });
      if (lacks.length) L.push(`- 6割以上が入れているのに無いカード: ${lacks.map((r) => `${r.name}（${r.n}/${total}、多いのは${r.common}枚）`).join("、")}`);
      if (rare.length) L.push(`- 1割以下しか入れていないカード: ${rare.map((r) => `${r.name} ${r.have}枚（${r.n}/${total}）`).join("、")}`);
      if (off.length) L.push(`- 枚数が多数派とちがうカード: ${off.map((r) => `${r.name} いま${r.have}枚・多数派${r.common}枚（${r.spread[r.common]}/${total}）`).join("、")}`);
      const table = adoption(found.current.pool);
      const split = [...table].filter(([, r]) => r.n / total > 0.15 && r.n / total < 0.6).sort((a, b) => b[1].n - a[1].n).slice(0, 14);
      if (split.length) L.push(`- 入れるかどうかが分かれているカード: ${split.map(([n, r]) => `${n}（${r.n}/${total}${mine.has(n) ? "・いま入れている" : ""}）`).join("、")}`);
    } else L.push("- 近い入賞デッキが見つからない、新しい形");
    L.push(`- たねポケモン ${check.basics}枚。引き直しになる確率 ${pctOf(1 - atLeastOne(check.basics, 7))}`);
    const energy = [...mine].filter(([n]) => (infoHere(n) || {}).s === ENERGY).map(([n, k]) => `${n} ${k}`);
    if (energy.length) L.push(`- エネルギー: ${energy.join("、")}`);
    if (draw.want && mine.has(draw.want)) {
      const w = WHEN[draw.when], reach = reachTo(draw.want, mine, infoHere, env.reach, w.supporter);
      const all = [...reach.values()].reduce((a, r) => a + r.copies, 0);
      L.push(`- ${w.label}（${w.draws}枚）に${draw.want}へ届く確率: ${pctOf(atLeastOne(all, w.draws))}（持ってこられるカードを含めて実質${all}枚）`);
    }
    L.push("");

    L.push(`# 環境の数字（${env.env.name}環境。${env.env.since}から後のシティリーグの優勝と準優勝、${env.total}件）`,
      "使った人の数は分からないので、割合は強さや勝率ではない。勝ち負けは決勝の記録で、件数が少ない。");
    foes().forEach(([name, f]) => {
      const vs = (own.vs || {})[name];
      L.push(`- ${name}: ${env.week.same ? `直近の週 ${f.now || 0}/${env.week.total}件、` : ""}この環境で${f.env}件${name === now.family ? "（自分と同じ）" : vs ? `、${now.family}との決勝は${vs[0]}勝${vs[1]}敗` : ""}`);
    });
    if (own.rec) L.push(`- ${now.family}の決勝全体: ${own.rec[0]}勝${own.rec[1]}敗（同じデッキどうし${own.rec[2]}回を除く）`);
    const moves = (env.moves || []).filter((m) => m.f === now.family);
    if (moves.length) L.push(`- ${now.family}で直近の週に採用が動いたカード: ${moves.map((m) => `${m.c} ${m.h.map(([k, n]) => `${k}/${n}`).join("→")}`).join("、")}${env.moved ? "" : "（偶然でも出る範囲）"}`);
    L.push("");

    const texts = new Map();
    rows.forEach(([v]) => { if (!cards[v].n.startsWith("基本")) texts.set(v, cards[v]); });
    if (THEMES[ask.theme].foe && ask.foe) {
      const f = env.fam[ask.foe] || {}, theirs = decks.filter((d) => d.family === ask.foe && inEnv(d));
      const sample = (f.top && theirs.find((d) => d.code === f.top[0])) || theirs.find((d) => d.rank === 1) || theirs[0];
      if (sample) {
        const beat = ((own.beat || {})[ask.foe] || []).map((code) => decks.find((d) => d.code === code)).filter(Boolean);
        if (beat.length) {
          L.push(`# ${ask.foe}に決勝で勝った${now.family}（数が少ないので参考まで）`);
          beat.forEach((d) => {
            const diff = difference(mine, d.counts);
            L.push(`- ${place(d)}${diff.length ? `。いまの60枚より多い分を＋で書くと: ${diff.map((x) => `${x.name} ${signed(x.by)}`).join("、")}` : "。いまの60枚と同じ"}`);
          });
          L.push("");
        }
        L.push(`# 相手のデッキの見本: ${ask.foe}（${place(sample)}${f.top ? `。同じ60枚が${f.top[1]}回入賞` : ""}）`, ...listText(sample.list), "");
        sample.list.forEach(([v]) => { if (cards[v].s === POKEMON) texts.set(v, cards[v]); });
      }
    }
    L.push("# カードの文（公式のとおり）");
    texts.forEach((card) => L.push(`■ ${card.n}`, ...textOf(card)));
    L.push("", "# もっと調べるとき", `${env.site}ai/latest.md にこの環境の週報と、主なデッキの採用枚数がある。`);
    return L.join("\n");
  }

  function renderPacket() {
    const text = packet();
    $("packet").textContent = text;
    $("packetHead").textContent = `送る内容を見る（${text.length.toLocaleString()}字）`;
    $("copied").innerHTML = "";
  }

  async function copyPacket() {
    renderPacket();
    const text = $("packet").textContent;
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch (e) {
      // 許可が無い場合は、選んだ状態にして手で写してもらう
      const box = $("packet"), range = document.createRange();
      box.closest("details").open = true;
      range.selectNodeContents(box);
      const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
      try { ok = document.execCommand("copy"); } catch (e2) { ok = false; }
    }
    $("copied").innerHTML = ok
      ? `<p class="notice">コピーした。チャットを開いて貼り付ける。</p><div class="actions"><a class="btn main" href="https://claude.ai/new" target="_blank" rel="noopener">Claudeを開く</a></div>`
      : `<p class="notice">自動ではコピーできなかった。上の文を選んだ状態にしたので、手でコピーする。</p>`;
  }

  /* ---- AIが返した60枚を確かめる ---- */
  function checkAnswer() {
    const got = parseList($("answer").value, lookup), box = $("answerResult");
    if (!got.cards.size) {
      box.innerHTML = `<p class="notice">60枚の一覧を見つけられなかった。「ドラパルトex 3」のように、名前と枚数が1行ずつ並んだ部分を貼る。</p>`;
      return;
    }
    const list = listOf(got).map(([v, n]) => {
      const here = [...now.deck.keys()].find((x) => cards[x].n === cards[v].n);
      return [here != null ? here : v, n];
    });
    // 自分で入れておいた名前だけの札は、もう承知のうえなので知らせない
    const lost = list.filter(([v]) => cards[v].s === STRANGER && !now.deck.get(v)).map(([v, n]) => [cards[v].n, n]);
    const { problems } = ruleCheck(list.map(([v, n]) => ({ card: cards[v], n })));
    const diff = difference(counts(), counts(new Map(list)));
    const plus = diff.filter((x) => x.by > 0), minus = diff.filter((x) => x.by < 0);
    box.innerHTML = `<div class="card">` +
      `<p><b>${problems.length || lost.length ? "直すところがある" : "60枚そろっていて、決まりにも合っている"}</b></p>` +
      (problems.length ? `<p class="down">${problems.map(esc).join("。")}。</p>` : "") +
      (lost.length ? `<p class="down">集めた入賞デッキに一度も出ていない名前: ${lost.map(([n, k]) => `${esc(n)} ${k}枚`).join("、")}。実際にあるカードか、いま使えるかを<a href="https://www.pokemon-card.com/card-search/" target="_blank" rel="noopener">公式のカード検索</a>で確かめる。</p>` : "") +
      (diff.length ? `<p>入れる: ${plus.map((x) => `${esc(x.name)} ${signed(x.by)}`).join("、") || "なし"}<br>抜く: ${minus.map((x) => `${esc(x.name)} ${signed(x.by)}`).join("、") || "なし"}</p>` : `<p>いまの60枚と同じ。</p>`) +
      `<div class="actions"><button class="btn" type="button" id="adopt">この60枚に替えて診断する</button></div></div>`;
    box.querySelector("#adopt").onclick = () => {
      const start = now.start, from = now.from, code = now.code;
      const order = [...now.order.filter((v) => list.some(([x]) => x === v)), ...list.map(([v]) => v).filter((v) => !now.order.includes(v))];
      open(list, { from, code, family: now.family, start: [...start], order: [...new Set([...order, ...start.keys()])] });
      $("deck").scrollIntoView();
    };
  }

  /* ================= まとめて描く・押したとき ================= */

  function renderAll(keepSheet) {
    renderDeck(); renderHits(); renderCheck(); renderAsk();
    if (keepSheet && $("sheet").open) showCard(+$("sheet").dataset.v);
  }

  async function saveDeck() {
    const name = prompt("このデッキの名前", now.family || "自分のデッキ");
    if (!name) return;
    const saved = store.get(SAVED, []).filter((s) => s.name !== name);
    saved.unshift({ name, deck: pack(now.deck), start: pack(now.start), from: now.from, code: now.code, family: now.family });
    $("deckNote").textContent = store.set(SAVED, saved.slice(0, 20))
      ? `「${name}」として、この端末に保存した。「デッキを替える」から開ける。` : "この端末には保存できなかった。「リンクを作る」なら残せる。";
  }

  document.addEventListener("click", (event) => {
    const jump = event.target.closest(".bar a");
    if (jump) { // 番地を書きかえずに動く。読み直しても同じ60枚が開くように
      event.preventDefault();
      document.querySelector(jump.getAttribute("href")).scrollIntoView();
      return;
    }
    const t = event.target.closest("button, [data-code]");
    if (!t) return;
    const d = t.dataset;
    if (d.step) setCount(+d.v, (now.deck.get(+d.v) || 0) + +d.step);
    else if (d.card) showCard(+d.card);
    else if (d.family) { openFamily(d.family); scrollTo(0, 0); }
    else if ("all" in d) renderFaces(true);
    else if (d.code) { openRecord(decks.find((x) => x.code === d.code)); $("deck").scrollIntoView(); }
    else if (d.scope) { now.scope = d.scope; renderAll(); }
    else if (d.when) { draw.when = +d.when; renderOdds(counts()); renderPacket(); }
    else if (d.theme) { ask.theme = d.theme; renderAsk(); }
    else if (d.foe) { if (!THEMES[ask.theme].foe) ask.theme = "foe"; ask.foe = d.foe; renderAsk(); $("ask").scrollIntoView(); }
    else if ("last" in d) recall(store.get(LAST, {}));
    else if (d.saved) recall(store.get(SAVED, [])[+d.saved]);
    else if (d.drop) {
      const saved = store.get(SAVED, []);
      if (confirm(`「${saved[+d.drop].name}」を消しますか？`)) { saved.splice(+d.drop, 1); store.set(SAVED, saved); renderMine(); }
    } else if (t.id === "undo") {
      now.deck = new Map(now.start); now.order = [...now.start.keys()]; remember(); renderAll();
    } else if (t.id === "addName") {
      const v = stranger($("find").value);
      $("find").value = "";
      setCount(v, (now.deck.get(v) || 0) + 1);
    } else if (t.id === "other") toPick();
    else if (t.id === "save") saveDeck();
    else if (t.id === "share") {
      writeUrl();
      const say = (text) => () => ($("deckNote").textContent = text);
      const failed = say("自動ではコピーできなかった。ページのアドレスが、この60枚を開くリンクになっている。");
      if (navigator.clipboard) navigator.clipboard.writeText(location.href).then(say("この60枚が開くリンクをコピーした。"), failed);
      else failed();
    } else if (t.id === "pasteGo") { if (openPasted($("paste").value, $("pasteResult"))) scrollTo(0, 0); }
    else if (t.id === "codeGo") { if (openCode($("code").value)) scrollTo(0, 0); }
    else if (t.id === "copy") copyPacket();
    else if (t.id === "send") navigator.share({ text: packet() }).catch(() => {});
    else if (t.id === "answerGo") checkAnswer();
    else if (t.id === "sheetClose") $("sheet").close();
  });
  document.addEventListener("change", (event) => {
    const t = event.target;
    if (t.id === "swap" && t.value) openRecord(decks.find((x) => x.code === t.value));
    else if (t.id === "want") { draw.want = t.value; renderOdds(counts()); renderPacket(); }
    else if (t.id === "foe") { ask.foe = t.value; renderPacket(); }
  });
  let waiting = 0;
  document.addEventListener("input", (event) => {
    if (event.target.id === "find") { clearTimeout(waiting); waiting = setTimeout(renderHits, 120); }
    if (event.target.id === "free") { clearTimeout(waiting); waiting = setTimeout(renderPacket, 200); }
  });
  $("sheet").addEventListener("click", (event) => { if (event.target === $("sheet")) $("sheet").close(); });

  /* 番地で決まった60枚を開く。#code=入賞デッキ / #d=60枚 / 両方なら、code から d に直したもの */
  function openHash() {
    const at = new URLSearchParams(location.hash.slice(1));
    const base = at.get("code") && decks.find((x) => x.code === at.get("code"));
    let list = [];
    try {
      list = unpack((at.get("d") || "").split("-").filter(Boolean).map((x) => { const [id, n] = x.split("."); return [decodeURIComponent(id), +n]; }));
    } catch (e) { /* 途中で切れたリンク */ }
    if (!list.length) {
      if (base) openRecord(base);
      return !!base;
    }
    if (base) {
      const order = [...new Set([...base.list.map(([v]) => v), ...list.map(([v]) => v)])];
      open(list, { from: `${place(base)}の60枚`, code: base.code, family: base.family, start: base.list, order });
    } else open(list, { from: "リンク" });
    return true;
  }

  load().then(() => {
    $("status").hidden = true;
    $("send").hidden = !navigator.share;
    renderFaces(false);
    if (!openHash()) toPick();
    addEventListener("hashchange", () => { if (/^#(code|d)=/.test(location.hash)) { openHash(); scrollTo(0, 0); } });
    document.addEventListener("visibilitychange", () => { if (document.hidden) writeUrl(); });
  }).catch((error) => {
    $("status").textContent = "材料を読み込めなかった。電波の届くところで開き直す。";
    console.warn(error);
  });
})();
