// 60枚をカードの絵で見せる。中身はアドレスの # のうしろに入っている。
//   d=カードID.枚数-…   60枚
//   o=…  i=…            抜くカードと入れるカード (あれば上に出す)
//   t=…                 見出し
//   x=[[ID,区分,名前,絵],…]  まだ入賞していないカード (data/cards.json に無い)
const $ = (id) => document.getElementById(id);

const read = (params, key) =>
  (params.get(key) || "").split("-")
    .map((part) => /^(\d{1,7})\.(\d{1,2})$/.exec(part)).filter(Boolean)
    .map((m) => [m[1], Number(m[2])]);

async function show() {
  const params = new URLSearchParams(location.hash.slice(1));
  const [deck, out, into] = ["d", "o", "i"].map((key) => read(params, key));
  const title = params.get("t") || "デッキ";
  $("title").textContent = document.title = title;
  if (!deck.length) { $("total").textContent = "デッキの中身がありません。"; return; }

  const data = await (await fetch(CARDS)).json();
  const byId = new Map();
  for (const [id, s, n, i] of JSON.parse(params.get("x") || "[]")) byId.set(id, { id, s, n, i });
  for (const card of data.cards) for (const id of [card.id, ...(card.ids || [])]) byId.set(id, card);

  const el = (tag, words, cls) => {
    const node = document.createElement(tag);
    if (words) node.textContent = words;
    if (cls) node.className = cls;
    return node;
  };
  // カードの絵を並べる。押すと、公式のカードの説明が開く
  const cards = (pairs, fresh = new Set()) => {
    const list = el("ul", "", "cards");
    for (const [id, count] of pairs) {
      const card = byId.get(id);
      const item = el("li", "", fresh.has(id) ? "in" : "");
      const a = el("a");
      a.href = `https://www.pokemon-card.com/card-search/details.php/card/${id}/regu/all`;
      a.target = "_blank";
      a.rel = "noopener";
      const name = el("span", card ? card.n : id);
      if (card?.i) {
        const img = el("img");
        img.alt = card.n;
        img.loading = "lazy";
        img.src = data.base + card.i;
        img.addEventListener("error", () => img.replaceWith(name));
        a.append(img);
      } else a.append(name);
      a.append(el("b", String(count)));
      item.append(a);
      list.append(item);
    }
    return list;
  };

  $("total").textContent = `${deck.reduce((sum, [, n]) => sum + n, 0)}枚`;
  $("swap").replaceChildren();
  for (const [pairs, words, cls] of [[out, "抜くカード", "down"], [into, "入れるカード", "up"]])
    if (pairs.length) $("swap").append(el("h2", words, cls), cards(pairs));

  $("list").replaceChildren();
  const fresh = new Set(into.map(([id]) => id));
  SECTIONS.forEach((name, s) => {
    const mine = deck.filter(([id]) => (byId.get(id)?.s ?? SECTIONS.length - 1) === s);
    if (!mine.length) return;
    $("list").append(el("h2", `${name} ${mine.reduce((sum, [, n]) => sum + n, 0)}枚`), cards(mine, fresh));
  });
}

const start = () => show().catch(() => { $("total").textContent = "読み込めませんでした。開き直してください。"; });
addEventListener("hashchange", start);
start();
