// The line icons, all on a grid of 24 and in one weight, in the colour of the words around them. Those of the design
// guide are as it has them (docs/look/); the others were drawn to go with them.
const LINES = {
  // the places
  conversa: "M10 4c1 7 2 8 9 9-7 1-8 2-9 9-1-7-2-8-9-9 7-1 8-2 9-9Zm9-3v6M16 4h6",
  painel: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  entries: "M3 7h17l-4-4M21 17H4l4 4",
  cotas: "M21 13a9 9 0 1 1-10-10v10zM14 2v8h8a9 9 0 0 0-8-8Z",
  joint: "M12 3 2 8l10 5 10-5zM2 12l10 5 10-5M2 16l10 5 10-5",
  metas: "M22 12a10 10 0 1 1-10-10M17 12a5 5 0 1 1-5-5M12 12l6-6m-1 1V4l4-3v3h3l-4 3Z",
  fixos: "M5 22V2l3 2 4-2 4 2 3-2v20l-3-2-4 2-4-2zM9 9h6M9 14h4",
  relatorios: "M5 2h9l5 5v15H5zM14 2v5h5M9 18v-4m3 4v-7m3 7v-2",
  cartoes: "M2 5h20v14H2zM2 10h20M6 15h4",
  more: "M4 12h.2M12 12h.2M20 12h.2",
  // what is pressed
  close: "M6 6l12 12M18 6 6 18",
  plus: "M12 4v16M4 12h16",
  down: "m6 9 6 6 6-6",
  up: "m6 15 6-6 6 6",
  right: "m9 6 6 6-6 6",
  left: "m15 6-6 6 6 6",
  send: "M12 20V4m-7 7 7-7 7 7",
  search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
  moon: "M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z",
  mic: "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0ZM5 11a7 7 0 0 0 14 0M12 19v3",
  smile: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 10h.01M15 10h.01M8 14q4 5 8 0",
  clip: "M21 11 11 21A6 6 0 0 1 3 13L14 2a4 4 0 0 1 6 6L9 19a2 2 0 0 1-3-3L16 6",
  camera: "M3 8h4l2-3h6l2 3h4v12H3zM16 14a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  reply: "M9 5 3 11l6 6M3 11h11a7 7 0 0 1 7 7v1",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 5v2",
  paper: "M5 2h9l5 5v15H5zM14 2v5h5",
  // the states of a lançamento
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  calendar: "M3 5h18v16H3zM8 3v4m8-4v4M3 10h18",
  // the categorias
  home: "m2 11 10-9 10 9M5 9v12h5v-7h4v7h5V9",
  tool: "M13 9 3.5 18.5a1.7 1.7 0 0 0 2.5 2.5L15.5 11.5M9 5l4-3q3 0 5 2l4 4-4 4-7-7Z",
  cart: "M2 3h3l3 13h11l3-10H6M10 20a1 1 0 1 1-2 0 1 1 0 1 1 2 0M20 20a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
  food: "M3 3v6a3 3 0 0 0 6 0V3M6 3v18M19 21V3q-6 3-5 11h5",
  takeaway: "M4 9h16l-2 12H6zM7 9l2-6h6l2 6M10 14h4",
  cup: "M4 9h13v6a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5zM17 11h1.5a2.5 2.5 0 0 1 0 5H17M8 2v3m5-3v3",
  car: "M3 10l3-6h12l3 6M3 10h18l1 8H2zM6 14h2m8 0h2M5 18v2m14-2v2",
  plane: "m2 14 8-5V4a2 2 0 0 1 4 0v5l8 5v2l-8-2v5l3 2v1l-5-1-5 1v-1l3-2v-5l-8 2Z",
  bolt: "M14 2 4 14h7l-1 8 10-12h-7z",
  wifi: "M2 9q10-9 20 0M5.5 13q6.5-6 13 0M9 16.7q3-2.5 6 0M12 20.5h.1",
  play: "M3 4h18v13H3zM8 21h8M10 8l5 2.5-5 2.5z",
  bag: "M5 7h14l2 14H3zM9 10V6a3 3 0 1 1 6 0v4",
  heart: "M12 21Q2 14 2 8.5a5 5 0 0 1 10-2 5 5 0 0 1 10 2Q22 14 12 21ZM12 10v5M9.5 12.5h5",
  book: "M12 6q-4-3-9-2v14q5-1 9 2 4-3 9-2V4q-5-1-9 2v14",
  ticket: "M3 6h18v4a2 2 0 0 0 0 4v4H3v-4a2 2 0 0 0 0-4zM14 6v2m0 3v2m0 3v2",
  paw: "M12 12c-3 0-5.5 3-5.5 5.5 0 3 3 2.5 5.5 2.5s5.5.5 5.5-2.5C17.5 15 15 12 12 12ZM5 9v1m4.5-5v1m5-1v1M19 9v1",
  gift: "M3 8h18v4H3zM5 12v9h14v-9M12 8v13M12 8Q6 8 6 5t3-2q3 1 3 5 0-4 3-5 3-1 3 2t-6 3",
  scissors: "M8.5 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M8.5 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0M8 8l13 10M8 16 21 6",
  weight: "M7 12h10M7 6v12M17 6v12M3 9v6m18-6v6",
  bank: "M3 9l9-6 9 6zM5 9v9m5-9v9m4-9v9m5-9v9M3 21h18",
  shield: "m12 2 8 3v7q0 6-8 10-8-4-8-10V5Zm-4 10 3 3 5-6",
  chart: "M3 3v18h18M7 15l4-5 4 3 6-7",
  wallet: "M20 8H5a2 2 0 0 1 0-4h13v4M3 6v12a2 2 0 0 0 2 2h15V8M20 12h-5v4h5",
  case: "M3 8h18v12H3zM8 8V4h8v4M3 13h18",
  tag: "M3 3h9l9 9-9 9-9-9zM7.5 7.5h.1",
};
export type IconName = keyof typeof LINES;

/** Most have no name: what one stands for is in the words beside it, or in the name of the button. */
export const Icon = ({ of, size = 20, label }: { of: IconName; size?: number; label?: string }) => (
  <svg {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })} viewBox="0 0 24 24" width={size} height={size}>
    <path d={LINES[of]} />
  </svg>
);

export type Tint = "umber" | "leaf" | "blue" | "clay" | "ochre" | "plum" | "teal" | "slate";
export type Drawing = readonly [IconName, Tint];

// By the beginnings of the words in the name of a categoria, without accents. The first that fits is it, so what is
// particular comes before what is general: "Seguro do carro" is about the car, "Reforma da casa" about the work.
const CATEGORIES: readonly [words: string, IconName, Tint][] = [
  ["crianc|filh|bebe|brinqued|infantil|frald", "smile", "ochre"],
  ["deliver|ifood|entrega|marmita", "takeaway", "clay"],
  ["mercad|supermerc|feira|hortifruti|acougue|atacad|compras? da casa", "cart", "leaf"],
  ["cafe|padaria|sorvet|doces|confeitar", "cup", "clay"],
  ["restaurante|comida|aliment|lanch|bar\\b|bares|refeic|almoc|jantar|pizza", "food", "clay"],
  ["saude|farmac|medic|remedi|dentista|odonto|terapi|psico|exame|hospital|consulta|fisio|otorrin", "heart", "teal"],
  ["academia|esport|ginast|futebol|natacao|corrida|pilates|danca", "weight", "teal"],
  ["educac|escol|curso|livr|faculdade|creche|estud", "book", "blue"],
  ["viage|feria|hote|hosped|passage", "plane", "blue"],
  ["transport|carro|combust|gasolina|uber|taxi|onibus|metro\\b|estaciona|pedagio|moto|oficina|veicul", "car", "blue"],
  ["internet|telefon|celular", "wifi", "ochre"],
  ["assinatura|streaming|aplicativ|software|jogo", "play", "plum"],
  ["manuten|reforma|consert|obra|ferrament|reparo|jardi", "tool", "umber"],
  ["contas?\\b|luz|energia|agua|gas\\b", "bolt", "ochre"],
  ["impost|taxa|tarifa|juro|banc|iptu|ipva|multa|divida|emprestimo|financiamento", "bank", "slate"],
  ["segur", "shield", "teal"],
  ["casa|moradia|alugue|condomini|imove|apartamento|move[il]|eletrodom|domestic|faxina", "home", "umber"],
  ["present|doac|aniversari|festa|caridade", "gift", "clay"],
  ["beleza|cabel|salao|barbe|estetic|cuidado|higiene|cosmetic|perfum", "scissors", "plum"],
  ["roupa|vestuario|calcado|sapato|compra|loja", "bag", "plum"],
  ["lazer|divers|cinema|show|teatro|passei|evento|hobb|music", "ticket", "plum"],
  ["pets?\\b|cachorr|gat[oa]|anima[il]|veterin", "paw", "umber"],
  ["invest|poupanca|reserva|aplicac|previdenc", "chart", "leaf"],
  ["salari|renda|receita|rendimento|aposentad|bonus|freela|comiss", "wallet", "leaf"],
  ["trabalh|escritorio|empresa|servico|profission", "case", "slate"],
  ["cart(ao|oes)|credito|fatura", "cartoes", "slate"],
];
const NEUTRAL: Drawing = ["tag", "slate"];
const found = new Map<string, Drawing>();

/** The icon and the tint of a categoria. People make their own, and nobody has to choose one for them: it goes by the
 * name, and one that says nothing gets the neutral icon. */
export function drawingOf(category: string | null | undefined): Drawing {
  if (!category) return NEUTRAL;
  let drawing = found.get(category);
  if (!drawing) {
    const name = category.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
    const one = CATEGORIES.find(([words]) => new RegExp(`\\b(${words})`).test(name));
    drawing = one ? [one[1], one[2]] : NEUTRAL;
    found.set(category, drawing);
  }
  return drawing;
}

/** The same beside the name of the categoria, which says it all. */
export function CategoryIcon({ of }: { of: string | null | undefined }) {
  const [icon, tint] = drawingOf(of);
  return (
    <span class="kind" data-tint={tint} aria-hidden="true">
      <Icon of={icon} />
    </span>
  );
}
