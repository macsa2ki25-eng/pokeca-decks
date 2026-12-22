// 実際の盤面 (プレイマット) を、カードの画像で再現する。
// 中身はアドレスの # のうしろに入っている (board.py の packed)。
//   {t: 見出し, s: [場面, …]}
//   場面 {t: 見出し, v: [動き, …], m: 自分, f: 相手, s: スタジアムのID}
//   自分・相手 {a: バトル場, b: [ベンチ, …], h: [手札のID, …] か枚数, p: サイドの残り, k: 山札, x: [トラッシュのID, …]}
//   ポケモン [ID, しるし, エネルギー, ダメージ, [ついているカードのID, …], 状態]
//
// 置き場所は公式のプレイマットと同じ。自分から見て、左にサイド、右の手前に山札、その奥にトラッシュ、
// スタジアムはバトル場の横。相手の側は、同じものを180度回して置く (数字だけは読める向きに戻す)。

// エネルギーのしるし: [明るい色, 暗い色, しるしの色, 形]
const ENERGY = {
  草: ["#8FD15A", "#2F8A3A", "#10240F", "M5 19C4 10 10 5 20 4c0 10-5 16-13 15l7-9-9 9z"],
  炎: ["#FF9A5A", "#D8331F", "#2A0B06", "M12 2c1 4 6.5 6 6.5 11.5a6.5 6.5 0 0 1-13 0C5.5 10 8 9 8 6c2 1 3 2.5 3 4.5C12.5 8 12.5 5 12 2z"],
  水: ["#7CC8F5", "#1F74C4", "#071C33", "M12 2.5c4 5 6.5 8 6.5 11.7a6.5 6.5 0 0 1-13 0C5.5 10.5 8 7.5 12 2.5z"],
  雷: ["#FFEE7A", "#E8B400", "#2B2000", "M14 2 5 13.5h5.5L9 22l10-12.5h-6z"],
  超: ["#D7A3E8", "#8A45AE", "#22092E", "M2.5 12c3-4.5 6-6.5 9.5-6.5s6.5 2 9.5 6.5c-3 4.5-6 6.5-9.5 6.5S5.5 16.5 2.5 12zM12 8.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6z"],
  闘: ["#EBA468", "#A9541C", "#2A1204", "M5 11V7.5h3V11h.8V5.5h3V11h.8V5.5h3V11h.8V7.5H19V15a5 5 0 0 1-5 5h-4a5 5 0 0 1-5-5z"],
  悪: ["#7D9BA3", "#1F3A44", "#040A0C", "M14.5 3.5a9 9 0 1 0 6 13.5A9.5 9.5 0 0 1 14.5 3.5z"],
  鋼: ["#E3EAEE", "#8496A0", "#1B2429", "M12 2.5l8.3 4.8v9.4L12 21.5l-8.3-4.8V7.3zM12 8.3a3.7 3.7 0 1 0 0 7.4 3.7 3.7 0 0 0 0-7.4z"],
  無: ["#FFFFFF", "#CFC9BF", "#2B2723", "M12 2.5l2.3 5.5 5.9-1.2L16.7 12l3.5 5.2-5.9-1.2L12 21.5 9.7 16l-5.9 1.2L7.3 12 3.8 6.8 9.7 8z"],
};
const NS = "http://www.w3.org/2000/svg";
const symbol = (type, label) => {
  const [light, dark, ink, path] = ENERGY[type] || ENERGY.無;
  const svg = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
  svg.setAttribute("viewBox", "-4 -4 32 32");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", label);
  svg.style.background = `radial-gradient(circle at 35% 28%, ${light}, ${dark} 78%)`;
  p.setAttribute("d", path);
  p.setAttribute("fill", ink);
  p.setAttribute("fill-rule", "evenodd");
  svg.append(p);
  return svg;
};
const nameOf = (id) => CARD.byId.get(id)?.n || id;
const isEnergy = (id) => CARD.byId.get(id)?.s === SECTIONS.length - 1;
// 特殊エネルギーは、名前にあるタイプのしるしで出す
const typeOf = (id) => [...nameOf(id)].find((c) => ENERGY[c]) || "無";

// 裏向きのカード
const back = () => {
  const box = el("span", "", "back"), img = el("img");
  img.alt = "";
  img.src = BACK;
  img.addEventListener("error", () => img.remove());
  box.append(img);
  return box;
};

// 押すと大きく見える
const zoom = (id, words) => {
  const box = $("zoom"), big = el("div", "", "big");
  big.append(picture(id), el("p", words));
  box.replaceChildren(big);
  box.showModal();
};
const tap = (id, words, cls) => {
  const button = el("button", "", cls);
  button.type = "button";
  button.setAttribute("aria-label", words);
  button.append(picture(id));
  button.addEventListener("click", () => zoom(id, words));
  return button;
};

const pokemon = ([id, mark, energy, damage, items, state]) => {
  const full = CARD.byId.get(id)?.h, left = full && full - (damage || 0);
  const energies = [...(energy || "")].map((t) => [t, `${t}エネルギー`]);
  const tools = [];
  for (const item of items || []) isEnergy(item) ? energies.push([typeOf(item), nameOf(item)]) : tools.push(item);
  const words = [
    nameOf(id) + (mark || ""), full && `HP${left}/${full}`, damage && `ダメージ${damage}`,
    energies.length && energies.map((x) => x[1]).join("、"), tools.map(nameOf).join("、"), state,
  ].filter(Boolean).join("　");
  const box = tap(id, words, "poke");
  if (mark) box.append(el("b", mark, "mark up"));
  if (full) box.append(el("b", String(left), "hp up" + (left <= full / 3 ? " low" : damage ? " cut" : "")));
  if (damage) box.append(el("b", String(damage), "hurt up"));
  if (energies.length) {
    const row = el("span", "", "energy");
    row.append(...energies.map(([type, label]) => symbol(type, label)));
    box.append(row);
  }
  for (const tool of tools) { const t = el("span", "", "tool"); t.append(picture(tool)); box.append(t); }
  if (state) box.append(el("b", state, "state up"));
  return box;
};

const zone = (cls, label, ...inside) => {
  const box = el("div", "", "zone " + cls);
  if (label) box.append(el("small", label, "up"));
  box.append(...inside.filter(Boolean));
  return box;
};
const count = (n) => (n == null ? null : el("b", String(n), "count up"));

const half = (side, foe) => {
  const box = el("div", "", "half " + (foe ? "foe" : "me"));
  const prizes = el("div", "", "prizes");
  for (let i = 0; i < 6; i++) prizes.append(i < (side.p ?? 6) ? back() : el("span", "", "none"));
  const active = side.a ? pokemon(side.a) : null;
  const trash = side.x || [];
  const stock = el("div", "", "stock");
  stock.append(
    zone("deck", "山札", side.k === 0 ? null : back(), count(side.k)),
    zone("trash", "トラッシュ", trash.length ? tap(trash.at(-1), `トラッシュ: ${trash.map(nameOf).join("、")}`, "top") : null,
      trash.length ? count(trash.length) : null),
  );
  const front = el("div", "", "front");
  front.append(zone("prize", "サイド", prizes, count(side.p)), zone("active", "バトル場", active), stock);
  // 相手の側は丸ごと回すので、書かれた順が左から並ぶように、先に逆にしておく
  const list = foe ? [...(side.b || [])].reverse() : side.b || [];
  const bench = el("div", "", "bench"), seats = Math.max(5, list.length);
  bench.style.setProperty("--n", seats);
  const cards = list.map((p) => zone("seat", "", pokemon(p)));
  while (cards.length < seats) foe ? cards.unshift(zone("seat", "")) : cards.push(zone("seat", ""));
  bench.append(...cards);
  box.append(front, bench);
  if (foe && typeof side.h === "number") {
    const hand = el("div", "", "backs");
    for (let i = 0; i < Math.min(side.h, 12); i++) hand.append(back());
    hand.append(el("b", `手札 ${side.h}`, "count up"));
    box.append(hand);
  }
  return box;
};

const fan = (words, ids) => {
  const list = el("div", "", "hand");
  list.append(...ids.map((id) => tap(id, nameOf(id), "one")));
  return [el("h3", words), list];
};

const scene = (s) => {
  const box = el("section"), mat = el("div", "", "mat"), middle = el("div", "", "middle");
  box.append(el("h2", s.t));
  if (s.v?.length) {
    const moves = el("ol", "", "moves");
    moves.append(...s.v.map((move) => el("li", move)));
    box.append(moves);
  }
  middle.append(zone("stadium", s.s ? "" : "スタジアム", s.s ? tap(s.s, nameOf(s.s), "top") : null));
  mat.append(half(s.f, true), middle, half(s.m, false));
  box.append(mat);
  if (Array.isArray(s.m.h) && s.m.h.length) box.append(...fan(`手札 ${s.m.h.length}枚`, s.m.h));
  else if (typeof s.m.h === "number") box.append(el("h3", `手札 ${s.m.h}枚`));
  if (s.m.x?.length) box.append(...fan(`自分のトラッシュ ${s.m.x.length}枚`, s.m.x));
  if (s.f.x?.length) box.append(...fan(`相手のトラッシュ ${s.f.x.length}枚`, s.f.x));
  return box;
};

const unpack = (code) => {
  const bytes = Uint8Array.from(atob(code.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
  return JSON.parse(new TextDecoder().decode(bytes));
};

async function show() {
  const code = /(?:^#|&)b=([\w-]+)/.exec(location.hash)?.[1];
  const data = code ? unpack(code) : SAMPLE;
  if (!data) { $("scenes").textContent = "盤面の中身がありません。"; return; }
  await loadCards();
  $("title").textContent = document.title = data.t || "盤面";
  $("scenes").replaceChildren(...data.s.map(scene));
  if (!code) $("scenes").prepend(el("p", "Claudeに「次の一手は？」と聞くと、こういう盤面で答えます。"));
}

const start = () => show().catch(() => { $("scenes").textContent = "読み込めませんでした。開き直してください。"; });
$("zoom").addEventListener("click", () => $("zoom").close());
addEventListener("hashchange", start);
start();
