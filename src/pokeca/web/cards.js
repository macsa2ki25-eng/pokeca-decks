// deck.html と board.html が使う、カードの材料と部品
const $ = (id) => document.getElementById(id);

const el = (tag, words, cls) => {
  const node = document.createElement(tag);
  if (words) node.textContent = words;
  if (cls) node.className = cls;
  return node;
};

const CARD = { base: "", byId: new Map() };
const loadCards = async () => {
  const data = await (await fetch(CARDS)).json();
  CARD.base = data.base;
  for (const card of data.cards) for (const id of [card.id, ...(card.ids || [])]) CARD.byId.set(id, card);
};

// カードの絵。読めないときは、名前を書いた札にする
const picture = (id) => {
  const card = CARD.byId.get(id), name = el("span", card ? card.n : id, "face");
  if (!card?.i) return name;
  const img = el("img", "", "face");
  img.alt = card.n;
  img.loading = "lazy";
  img.src = CARD.base + card.i;
  img.addEventListener("error", () => img.replaceWith(name));
  return img;
};
