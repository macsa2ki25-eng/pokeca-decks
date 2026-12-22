// 60枚をカードの絵で見せる。中身はアドレスの # のうしろに入っている。
//   d=カードID.枚数-…   60枚
//   o=…  i=…            抜くカードと入れるカード (あれば上に出す)
//   t=…                 見出し
//   x=[[ID,区分,名前,絵],…]  まだ入賞していないカード (data/cards.json に無い)
const read = (params, key) =>
  (params.get(key) || "").split("-")
    .map((part) => /^(\d{1,7})\.(\d{1,2})$/.exec(part)).filter(Boolean)
    .map((m) => [m[1], Number(m[2])]);

// カードの絵を並べる。押すと、公式のカードの説明が開く
const row = (pairs, fresh = new Set()) => {
  const list = el("ul", "", "cards");
  for (const [id, count] of pairs) {
    const item = el("li", "", fresh.has(id) ? "in" : ""), a = el("a");
    a.href = `https://www.pokemon-card.com/card-search/details.php/card/${id}/regu/all`;
    a.target = "_blank";
    a.rel = "noopener";
    a.append(picture(id), el("b", String(count)));
    item.append(a);
    list.append(item);
  }
  return list;
};

async function show() {
  const params = new URLSearchParams(location.hash.slice(1));
  const [deck, out, into] = ["d", "o", "i"].map((key) => read(params, key));
  $("title").textContent = document.title = params.get("t") || "デッキ";
  if (!deck.length) { $("total").textContent = "デッキの中身がありません。"; return; }
  for (const [id, s, n, i] of JSON.parse(params.get("x") || "[]")) CARD.byId.set(id, { id, s, n, i });
  await loadCards();

  $("total").textContent = `${deck.reduce((sum, [, n]) => sum + n, 0)}枚`;
  $("swap").replaceChildren();
  for (const [pairs, words, cls] of [[out, "抜くカード", "down"], [into, "入れるカード", "up"]])
    if (pairs.length) $("swap").append(el("h2", words, cls), row(pairs));

  $("list").replaceChildren();
  const fresh = new Set(into.map(([id]) => id));
  SECTIONS.forEach((name, s) => {
    const mine = deck.filter(([id]) => (CARD.byId.get(id)?.s ?? SECTIONS.length - 1) === s);
    if (!mine.length) return;
    $("list").append(el("h2", `${name} ${mine.reduce((sum, [, n]) => sum + n, 0)}枚`), row(mine, fresh));
  });
}

const start = () => show().catch(() => { $("total").textContent = "読み込めませんでした。開き直してください。"; });
addEventListener("hashchange", start);
start();
