// Made by `make types` from src/nheww/web/wire.py. Do not edit.

export interface AbsentAnswered {
  answer: "keep" | "exclude" | "move";
  entries: Array<number>;
  revision?: number | null;
  to?: number | null;
}

export interface AbsentShown {
  entry: Entry;
  fatura: boolean;
  contas: Array<string>;
  to: Array<Choice>;
  said: "kept" | "excluded" | null;
  by: string | null;
}

export interface Added {
  detail: EntryDetail;
  new: boolean;
  expected: string | null;
}

export interface Alike {
  error: string;
  alike: Array<Entry>;
  previstos: Array<Previsto>;
}

export interface Amount {
  amount: string;
  estimate: boolean;
}

export interface AnswerDone {
  said: string;
  conferencia: ConferenciaShown;
}

export interface AnswerOffered {
  code: string;
  label: string;
}

export interface AnswerTapped {
  code: string;
  alone?: boolean;
}

export interface AnswerWritten {
  text: string;
  alone?: boolean;
}

export interface Around {
  items: Array<Item>;
  quoted: Array<Item>;
  after: number | null;
  before: number | null;
}

export interface AtalhoInfo {
  made_at: string;
  last_used_at: string | null;
}

export interface AtalhoShown {
  atalho: AtalhoInfo | null;
}

export interface Audio {
  seconds: number;
  state: "waiting" | "later" | "heard" | "nothing" | "failed";
}

export interface BankFatura {
  conferencia: number;
  open: boolean;
  checked: boolean;
  says_total: boolean;
  waits: number;
  waits_amount: string | null;
}

export interface BankSays {
  amount: string;
  date: string;
  adds_up: number;
}

export interface Behind {
  ledger: number;
  today: string;
  period: PeriodShown | null;
  of: string;
  name: string | null;
  amount: string | null;
  totals: Totals | null;
  pending: Array<number>;
  count: number;
  entries: Array<Entry>;
  previstos: Array<Previsto>;
  savings: Array<SavingShown>;
}

export interface Came {
  entries: number;
  pending: number;
  savings: number;
}

export interface CardDigits {
  digits: string;
  use: "holder" | "additional" | "virtual";
  person: number | null;
  name: string | null;
}

export interface CartaoChange {
  revision: number;
  name?: string | null;
  conta?: number | null;
  digits?: Array<NewDigits> | null;
  closes?: number | null;
  due?: number | null;
}

export interface CartaoOutdated {
  error: string;
  cartao: CartaoShown;
}

export interface CartaoSeen {
  revision: number;
}

export interface CartaoShown {
  id: number;
  revision: number;
  name: string;
  conta: number;
  digits: Array<CardDigits>;
  closes: number;
  due: number;
  changed_by: string | null;
  checked_until: string | null;
  faturas: Array<FaturaShown>;
}

export interface Cartoes {
  ledger: number;
  today: string;
  cartoes: Array<CartaoShown>;
  loose: number;
  contas: Array<ContaChoice>;
  people: Array<Person>;
}

export interface Categories {
  ledger: number;
  today: string;
  categories: Array<Category>;
}

export interface Category {
  id: number;
  name: string;
  description: string;
  entries: number;
  others: number;
  cota: CotaOf | null;
  fixos: number;
  leaving: Leaving;
}

export interface CategoryGiven {
  name: string;
  description: string;
}

export interface Changed {
  what: string;
  before: string | null;
  after: string | null;
}

export interface Choice {
  id: number;
  name: string;
}

export interface Choices {
  categories: Array<string>;
  counterparties: Array<string>;
  methods: Array<MethodName>;
  people: Array<Person>;
  cartoes: Array<WhichCartao>;
  contas: Array<WhichConta>;
  today: string;
  now: string;
}

export interface ConferenciaAsks {
  id: number;
  said: string;
  bank: string;
  count: number;
  fatura: boolean;
  answers: Array<AnswerOffered>;
  more: Array<AnswerOffered>;
  more_called: string;
  by_tap: boolean;
  can_leave: boolean;
}

export interface ConferenciaBehind {
  ledger: number;
  today: string;
  place: number;
  conferencia: ConferenciaShown;
  movimentos: Array<MovimentoShown>;
  yields: Array<YieldsOf>;
  questions: Array<ConferenciaQuestion>;
  absent: Array<AbsentShown>;
  undoing: Undoing | null;
  undone_on: string | null;
  stayed: Array<Stayed>;
}

export interface ConferenciaQuestion {
  id: number;
  said: string;
  bank: string;
  count: number;
  fatura: boolean;
  answers: Array<AnswerOffered>;
  more: Array<AnswerOffered>;
  more_called: string;
  by_tap: boolean;
  can_leave: boolean;
  movimentos: Array<number>;
}

export interface ConferenciaShown {
  id: number;
  step: "collecting" | "comparing" | "asking" | "finished";
  ended_by: string | null;
  undone_by: string | null;
  extratos: Array<ExtratoShown>;
  readings: Array<ExtratoRead>;
  can_begin: boolean;
  count: number;
  right: number;
  corrected: number;
  added: number;
  waits: number;
  out: number;
  not_come: number;
  absent: number;
  waits_out: string | null;
  waits_in: string | null;
  asks: ConferenciaAsks | null;
  asks_number: number;
  asks_of: number;
  missing: Array<MissingFatura>;
}

export interface Confirmed {
  fixo: number;
  month: string;
  seen: string;
  amount?: string | null;
}

export interface ContaChange {
  revision: number;
  name?: string | null;
  bank?: string | null;
  kind?: "checking" | "savings" | "investment" | null;
  owners?: Array<number> | null;
  agency?: string | null;
  number?: string | null;
  holders?: Array<string> | null;
  principal_of?: Array<PrincipalChoice>;
}

export interface ContaChoice {
  id: number;
  name: string;
  owners: Array<number>;
}

export interface ContaOutdated {
  error: string;
  contas: Contas;
}

export interface ContaSeen {
  revision: number;
}

export interface ContaShown {
  id: number;
  name: string;
  bank: string;
  kind: "checking" | "savings" | "investment";
  owners: Array<string>;
  principal_of: Array<string>;
  holders: Array<string>;
  ends: string | null;
  cartoes: Array<number>;
  checked_until: string | null;
}

export interface ContaTerms {
  id: number;
  revision: number;
  name: string;
  bank: string;
  agency: string;
  number: string;
  kind: "checking" | "savings" | "investment";
  owners: Array<number>;
  principal_of: Array<number>;
  holders: Array<string>;
  stays: string | null;
  changed_by: string | null;
}

export interface Contas {
  ledger: number;
  today: string;
  contas: Array<ContaTerms>;
  people: Array<Person>;
  banks: Array<string>;
  moved?: string | null;
}

export interface CotaCategory {
  id: number;
  name: string;
}

export interface CotaChange {
  revision: number;
  limit?: string | null;
  categories?: Array<number> | null;
  name?: string | null;
  cotas?: Array<number> | null;
}

export interface CotaGiven {
  limit: string;
  categories: Array<number>;
}

export interface CotaOf {
  id: number;
  name: string;
  alone: boolean;
  joined_by: Array<JointOf>;
}

export interface CotaOutdated {
  error: string;
  cota: CotaTerms;
}

export interface CotaSeen {
  revision: number;
}

export interface CotaShown {
  spent: string;
  limit: string;
  left: string;
  size: number;
  state: "under" | "near" | "over";
  id: number;
  of: string;
  name: string;
  joins: Array<string>;
}

export interface CotaTerms {
  id: number;
  revision: number;
  name: string;
  limit: string;
  categories: Array<number>;
  cotas: Array<number>;
  changed_by: string | null;
}

export interface CotaUse {
  spent: string;
  limit: string;
  left: string;
  size: number;
  state: "under" | "near" | "over";
}

export interface Cotas {
  ledger: number;
  today: string;
  cotas: Array<CotaTerms>;
  categories: Array<CotaCategory>;
}

export interface CotasShown {
  each: Array<CotaShown>;
  in_two: boolean;
  outside: Share | null;
}

export interface Delete {
  place: number;
}

export interface DevMode {
  logins: Array<string>;
  password: string;
  assistant: boolean;
}

export interface DeviceInfo {
  id: number;
  name: string;
  this: boolean;
  last_used_at: string;
}

export interface Devices {
  devices: Array<DeviceInfo>;
}

export interface Discard {
  place: number;
}

export interface Dismissed {
  fixo: number;
  month: string;
}

export interface Doing {
  what: "writing" | "recording";
}

export interface Doubt {
  id: number;
  why: "fatura" | "cash" | "yield" | "ours" | "expected" | "which" | "twice" | "what_for" | "unclear" | "ahead";
  kind: "expense" | "income" | "transfer" | "refund";
  counterparty: string | null;
  method: "pix" | "ted" | "bank_transfer" | "credit_card" | "debit_card" | "cash" | "boleto" | "direct_debit" | "voucher" | "other" | "unknown";
  conta: number | null;
  cartao: number | null;
}

export interface Download {
  period?: string;
  words?: string;
  kind?: "expense" | "income" | "transfer" | "refund" | null;
  categories?: Array<string>;
  category?: string | null;
  person?: string | null;
  method?: "pix" | "ted" | "bank_transfer" | "credit_card" | "debit_card" | "cash" | "boleto" | "direct_debit" | "voucher" | "other" | "unknown" | null;
  size?: number;
  format?: "xlsx" | "csv" | "json";
}

export interface Ending {
  month: string;
}

export interface Entry {
  number: number;
  kind: "expense" | "income" | "transfer" | "refund";
  amount: string;
  counterparty: string;
  categories: Array<string>;
  category: string | null;
  method: string | null;
  date: string;
  person: string | null;
  excluded: boolean;
  edited: boolean;
  revision: number;
  done: "registrado" | "atualizado" | "restaurado" | "a excluir" | "excluído" | null;
  receipt: File | null;
  parcelas: number;
  whole: boolean;
  coming: boolean;
}

export interface EntryCorrection {
  revision: number;
  kind?: "expense" | "income" | "transfer" | "refund";
  amount?: string;
  date?: string;
  time?: string;
  description?: string;
  counterparty?: string;
  categories?: Array<string>;
  category?: string;
  new_categories?: Array<string> | null;
  method?: "pix" | "ted" | "bank_transfer" | "credit_card" | "debit_card" | "cash" | "boleto" | "direct_debit" | "voucher" | "other" | "unknown";
  cartao?: number | null;
  conta?: number | null;
  to_conta?: number | null;
  installments?: number | null;
  person?: number;
  whole?: boolean;
}

export interface EntryDetail {
  entry: Entry;
  description: string;
  notes: string | null;
  method_code: string;
  cartao: string | null;
  cartao_id: number | null;
  conta: string | null;
  conta_id: number | null;
  conta_filled: boolean;
  to_conta: string | null;
  to_conta_id: number | null;
  to_conta_filled: boolean;
  fatura: OnFatura | null;
  installments: number | null;
  person_id: number | null;
  time: string | null;
  recorded_at: string;
  restorable_until: string | null;
  history: Array<Happened>;
  purchase: Array<Parcela>;
  unknown_parcelas: Array<number>;
  divisible: boolean;
  kind_stays: boolean;
  today: string;
  together: number;
  bank: BankSays | null;
  refund_of: Entry | null;
  refunds: Array<Entry>;
}

export interface ExtratoRead {
  id: number;
  file: string;
  called: string;
  asks: "is_one" | "conta" | "cartao" | "new_conta" | "new_cartao" | null;
  fatura: boolean;
  contas: Array<Choice>;
  conta: string | null;
  again: boolean;
  lines: number;
  done: number;
  read: boolean;
  working: boolean;
}

export interface ExtratoShown {
  id: number;
  conta: string;
  fatura: SentFatura | null;
  first: string;
  last: string;
  count: number;
  new: number;
  held: boolean;
  off: string | null;
  closing: string | null;
  comes_to: string | null;
  unread: number;
  missed: Array<Missed>;
}

export interface FaturaBehind {
  ledger: number;
  today: string;
  cartao: string;
  fatura: FaturaShown;
  not_there: Array<number>;
  earlier: string;
  later: string;
  entries: Array<Entry>;
}

export interface FaturaShown {
  month: string;
  state: "closed" | "open" | "coming";
  first: string;
  last: string;
  closes: string;
  due: string;
  total: string;
  paid: string | null;
  left: string;
  entries: number;
  sent: BankFatura | null;
}

export interface File {
  id: number;
  kind: "image" | "document";
  what: string | null;
  name: string | null;
  size: number | null;
  width: number | null;
  height: number | null;
  kept: boolean;
  erased: boolean;
  expired: boolean;
  until: string | null;
}

export interface Find {
  words: string;
  before?: number | null;
}

export interface Finds {
  results: Array<Result>;
  count: number;
  before: number | null;
  words: Array<string>;
}

export interface Fixo {
  id: number;
  kind: "expense" | "income";
  name: string;
  counterparty: string;
  categories: Array<string>;
  category: string | null;
  day: number;
  amount: string;
  varies: boolean;
  first: string;
  last: string | null;
  changes: string | null;
}

export interface FixoGiven {
  month: string;
  name: string;
  counterparty: string;
  categories?: Array<string>;
  category?: string;
  day: number;
  amount: string;
  varies: boolean;
}

export interface Fixos {
  ledger: number;
  today: string;
  fixos: Array<Fixo>;
}

export interface Fresh {
  ledger: number;
  today: string;
}

export interface Happened {
  revision: number;
  done: "registrado" | "atualizado" | "excluído" | "restaurado" | "conferido" | "desfeito" | "mantido";
  person: string | null;
  by_nheww: boolean;
  conferencia: number | null;
  at: string;
  changes: Array<Changed>;
  parcela: number | null;
}

export interface Held {
  entries: number;
  others: number;
  fixos: number;
}

export interface IsExtrato {
  answer: boolean;
}

export interface IsOf {
  answer: number | null;
}

export interface Item {
  id: number;
  changed: number;
  author: Person | null;
  by: Person | null;
  key: string | null;
  text: string;
  blocks: Array<Lines>;
  titled: boolean;
  entry: Entry | null;
  pending: Pending | null;
  question: Question | null;
  saving: SavingShown | null;
  conferencia: ConferenciaShown | null;
  merge: MergeOffer | null;
  previsto: Previsto | null;
  fixo: "create" | "change" | "end" | null;
  opens: Opens | null;
  download: ToDownload | null;
  files: Array<File>;
  audio: Audio | null;
  quote: number | null;
  deleted: boolean;
  reactions: Array<Reaction>;
  sent_at: string;
  message_at: string;
}

export interface JointGiven {
  name: string;
  limit: string;
  cotas: Array<number>;
}

export interface JointOf {
  name: string;
  alone: boolean;
}

export interface Leaving {
  lose: Held;
  need: Held;
}

export interface Lines {
  first: number;
  last: number;
}

export interface LogIn {
  login: string;
  password: string;
}

export interface LoggedIn {
  id: number;
  name: string;
  timezone: string;
}

export interface MergeOffer {
  source: number;
  into: number;
}

export interface Merging {
  into: number;
  seen: number;
}

export interface MetaBehind {
  ledger: number;
  today: string;
  meta: MetaShown;
  savings: Array<SavingShown>;
}

export interface MetaChange {
  revision: number;
  name?: string | null;
  amount?: string | null;
  until?: string | null;
}

export interface MetaOutdated {
  error: string;
  meta: MetaShown;
}

export interface MetaSeen {
  revision: number;
  saved: string;
}

export interface MetaShown {
  id: number;
  revision: number;
  name: string;
  amount: string;
  until: string | null;
  saved: string;
  missing: string;
  size: number;
  state: "going" | "reached" | "late";
  per_month: string | null;
  this_month: string | null;
  from_next: boolean;
  changed_by: string | null;
}

export interface Metas {
  ledger: number;
  today: string;
  metas: Array<MetaShown>;
}

export interface MethodName {
  code: "pix" | "ted" | "bank_transfer" | "credit_card" | "debit_card" | "cash" | "boleto" | "direct_debit" | "voucher" | "other" | "unknown";
  name: string;
}

export interface Mine {
  texts: Array<Written>;
  before: number | null;
}

export interface Missed {
  says: string;
  lines: Array<string>;
}

export interface MissingFatura {
  cartao: number;
  name: string;
  month: string;
  due: string;
}

export interface MonthShown {
  month: string;
  spending: string;
  size: number;
  state: "over" | "running" | "coming";
  still: string | null;
  still_size: number;
  total: string;
  estimate: boolean;
}

export interface MovimentoShown {
  number: number;
  date: string;
  amount: string;
  way: "in" | "out";
  text: string;
  conta: string;
  fatura: boolean;
  digits: string | null;
  parcela: string | null;
  follow: number;
  entry: Entry | null;
  adds_up: boolean;
  saving: SavingShown | null;
  came: "right" | "corrected" | "added" | "waits" | "out" | "undone";
  was: Was | null;
  invested: boolean;
  doubt: Doubt | null;
  left_out: boolean;
  held: boolean;
}

export interface NewAtalho {
  code: string;
}

export interface NewCartao {
  name: string;
  conta: number;
  digits?: Array<NewDigits>;
  closes: number;
  due: number;
  take?: boolean;
  extrato?: number | null;
}

export interface NewConta {
  name: string;
  bank: string;
  kind: "checking" | "savings" | "investment";
  owners: Array<number>;
  agency?: string;
  number?: string;
  holders?: Array<string>;
  principal_of?: Array<PrincipalChoice>;
  extrato?: number | null;
}

export interface NewDigits {
  digits: string;
  use: "holder" | "additional" | "virtual";
  person: number | null;
}

export interface NewEntry {
  key: string;
  kind: "expense" | "income" | "transfer" | "refund";
  amount: string;
  date: string;
  time?: string;
  description: string;
  counterparty: string;
  categories?: Array<string>;
  category?: string;
  new_categories?: Array<string> | null;
  method: "pix" | "ted" | "bank_transfer" | "credit_card" | "debit_card" | "cash" | "boleto" | "direct_debit" | "voucher" | "other" | "unknown";
  cartao?: number | null;
  conta?: number | null;
  to_conta?: number | null;
  person: number;
  installments?: number | null;
  left?: number | null;
  each?: boolean;
  seen?: Array<number>;
  previsto?: WhichPrevisto | null;
  doubt?: number | null;
  alike?: boolean;
  not_previstos?: Array<WhichPrevisto>;
}

export interface NewFixo {
  month: string;
  name: string;
  counterparty: string;
  categories?: Array<string>;
  category?: string;
  day: number;
  amount: string;
  varies: boolean;
  kind: "expense" | "income";
}

export interface NewMessage {
  key: string;
  text: string;
  reply_to?: number | null;
  asked?: number | null;
  files?: Array<SentFile>;
}

export interface NewMeta {
  name: string;
  amount: string;
  until?: string | null;
}

export interface NewPassword {
  current: string;
  new: string;
}

export interface NewRelatorio {
  name: string;
  text: string;
  every: "day" | "week" | "month";
  day: number | null;
  time: string;
}

export interface NewSaving {
  key: string;
  what: "in" | "out";
  amount: string;
  date: string;
  time?: string;
  seen?: Array<number>;
}

export interface Newer {
  items: Array<Item>;
  quoted: Array<Item>;
  after: number | null;
}

export interface News {
  items: Array<Item>;
  quoted: Array<Item>;
  at: number;
  restored: string;
  working: boolean;
  doing: Array<PersonDoing>;
  people: Array<Person>;
  reached: Array<PersonReach>;
  ledger: number;
  now: string;
  today: string;
  timezone: string;
}

export interface Note {
  id: number;
  text: string;
  by: string | null;
  at: string;
}

export interface Notes {
  notes: Array<Note>;
}

export interface OfferTaken {
  place: number;
  accepted: boolean;
}

export interface OnFatura {
  cartao: number;
  month: string;
  due: string;
}

export interface OnScreen {
  page: string;
  showing: boolean;
}

export interface Opening {
  items: Array<Item>;
  quoted: Array<Item>;
  before: number | null;
  people: Array<Person>;
  reached: Array<PersonReach>;
  at: number;
  restored: string;
}

export interface Opens {
  of: "category" | "cota" | "meta" | "fixo" | "conta" | "cartao" | "relatorio";
  id: number;
  removing: boolean;
}

export interface Outdated {
  error: string;
  now: EntryDetail;
}

export interface Page {
  items: Array<Item>;
  quoted: Array<Item>;
  before: number | null;
}

export interface Painel {
  ledger: number;
  today: string;
  this_month: MonthShown;
  cotas_now: CotaUse | null;
  cotas: CotasShown | null;
  month_gone: number;
  months: Array<MonthShown>;
  period: PeriodShown;
  income: string;
  spending: string;
  left: string;
  saved: string | null;
  coming: string | null;
  estimates: Array<"income" | "spending" | "left" | "coming">;
  still: Still | null;
  entries: number;
  categories: Array<Share>;
  several: boolean;
  people: Array<Share>;
  methods: Array<Share>;
  previstos: Array<Previsto> | null;
  cartoes: Array<CartaoShown> | null;
  contas: Array<ContaShown> | null;
  metas: Array<MetaShown> | null;
  loose: number;
}

export interface Parcela {
  number: number;
  which: number;
  amount: string;
  date: string;
  excluded: boolean;
  state: "over" | "running" | "coming";
}

export interface Pending {
  kind: "expense" | "income" | "transfer" | "refund" | null;
  amount: string | null;
  counterparty: string | null;
  description: string | null;
  categories: Array<string>;
  category: string | null;
  method: string | null;
  date: string | null;
  person: string | null;
  discarded_by: string | null;
}

export interface PeriodShown {
  text: string;
  kind: "month" | "week" | "year" | "dates";
  first: string;
  last: string;
  state: "over" | "running" | "coming";
  earlier: string;
  later: string;
  month: string;
  week: string;
  year: string;
}

export interface Person {
  id: number;
  name: string;
}

export interface PersonDoing {
  what: "writing" | "recording";
  person: number;
}

export interface PersonReach {
  delivered: number;
  read: number;
  person: number;
}

export interface Piece {
  items: Array<Item>;
  quoted: Array<Item>;
}

export interface Previsto {
  fixo: number;
  month: string;
  kind: "expense" | "income";
  name: string;
  counterparty: string;
  categories: Array<string>;
  category: string | null;
  date: string;
  amount: string;
  estimate: boolean;
  state: "waiting" | "confirmed" | "dismissed";
  by: string | null;
  soon: boolean;
}

export interface PrincipalChoice {
  person: number;
  instead_of: number | null;
}

export interface Problem {
  error: string;
}

export interface Proposed {
  file: string;
  conta: ProposedConta | null;
  cartao: ProposedCartao | null;
}

export interface ProposedCartao {
  name: string;
  conta: number | null;
  digits: string;
  person: number | null;
  closes: number | null;
  due: number | null;
}

export interface ProposedConta {
  name: string;
  bank: string;
  agency: string;
  number: string;
  kind: "checking" | "savings" | "investment";
  owners: Array<number>;
  holders: Array<string>;
}

export interface PushAddress {
  address: string;
  p256dh: string;
  auth: string;
}

export interface PushKey {
  key: string;
}

export interface Question {
  id: number;
  options: Array<string>;
  waits: boolean;
  answer: string | null;
  by: string | null;
}

export interface Reach {
  delivered: number;
  read: number;
}

export interface React {
  place: number;
  emoji: string | null;
}

export interface Reaction {
  person: Person;
  emoji: string;
}

export interface RelatorioChange {
  revision: number;
  name?: string | null;
  text?: string | null;
  every?: "day" | "week" | "month" | null;
  day?: number | null;
  time?: string | null;
  paused?: boolean | null;
}

export interface RelatorioOutdated {
  error: string;
  relatorio: RelatorioShown;
}

export interface RelatorioSaid {
  text: string;
  blocks: Array<Lines>;
}

export interface RelatorioSeen {
  revision: number;
}

export interface RelatorioShown {
  id: number;
  revision: number;
  name: string;
  text: string;
  every: "day" | "week" | "month";
  day: number | null;
  time: string;
  paused: boolean;
  next: string | null;
  created_by: string;
  changed_by: string;
}

export interface RelatorioSuggested {
  every: "day" | "week" | "month";
  day: number | null;
  time: string;
}

export interface RelatorioTried {
  text: string;
  every: "day" | "week" | "month";
}

export interface Relatorios {
  ledger: number;
  today: string;
  relatorios: Array<RelatorioShown>;
  most: number;
  suggested: Array<RelatorioSuggested>;
}

export interface Removing {
  seen: Leaving;
  into: number | null;
}

export interface Result {
  place: number;
  file: number | null;
  kind: "message" | "entry" | "file";
  file_kind: "image" | "document" | null;
  author: Person | null;
  at: string;
  title: Array<Span>;
  amount: Array<Span>;
  text: Array<Span>;
  state: "excluded" | "pending" | "discarded" | null;
  gone: "expired" | "lost" | null;
}

export interface SavingCorrection {
  revision: number;
  meta?: number;
  amount?: string;
  date?: string;
  time?: string;
}

export interface SavingDetail {
  number: number;
  meta: number;
  name: string;
  what: "in" | "out";
  amount: string;
  date: string;
  time: string | null;
  person: string;
  excluded: boolean;
  edited: boolean;
  closing: boolean;
  fixed: boolean;
  revision: number;
  recorded_at: string;
  restorable_until: string | null;
  today: string;
  history: Array<Happened>;
}

export interface SavingOutdated {
  error: string;
  now: SavingDetail;
}

export interface SavingSeen {
  revision: number;
}

export interface SavingShown {
  number: number;
  meta: number;
  name: string;
  what: "in" | "out";
  amount: string;
  date: string;
  time: string | null;
  person: string;
  excluded: boolean;
  edited: boolean;
  closing: boolean;
  fixed: boolean;
  revision: number;
}

export interface SavingsAlike {
  error: string;
  alike: Array<SavingShown>;
}

export interface Search {
  period?: string;
  words?: string;
  kind?: "expense" | "income" | "transfer" | "refund" | null;
  categories?: Array<string>;
  category?: string | null;
  person?: string | null;
  method?: "pix" | "ted" | "bank_transfer" | "credit_card" | "debit_card" | "cash" | "boleto" | "direct_debit" | "voucher" | "other" | "unknown" | null;
  size?: number;
}

export interface Seen {
  revision: number;
  whole?: boolean;
}

export interface SentFatura {
  cartao: number;
  month: string;
  open: boolean;
  due: string;
  total: string | null;
  unknown: Array<string>;
}

export interface SentFile {
  file: string;
  name?: string | null;
  original?: string | null;
}

export interface Share {
  of: string;
  name: string;
  amount: string;
  size: number;
  entries: number;
  previstos: number;
  estimate: boolean;
}

export interface Span {
  text: string;
  match: boolean;
}

export interface Stayed {
  entry: Entry;
  why: "changed" | "elsewhere";
}

export interface Still {
  income: Amount;
  spending: Amount;
  left: Amount;
}

export interface Tap {
  question: number;
  option: number;
}

export interface ToDownload {
  period: string;
  words: string;
  kind: "expense" | "income" | "transfer" | "refund" | null;
  categories: Array<string>;
  person: string | null;
  method: string | null;
  format: "xlsx" | "csv" | "json";
}

export interface Totals {
  spent: string | null;
  received: string | null;
  moved: string | null;
  to_pay: string | null;
  to_receive: string | null;
  to_move: string | null;
}

export interface Undoing {
  back: number;
  out: number;
  changed: number;
  elsewhere: number;
  less: number;
  until: string | null;
}

export interface Unfit {
  error: string;
  field: "amount" | "description" | "counterparty" | "category" | "name" | "limit" | "categories" | "cotas" | "date" | "time" | "day" | "due" | "cartao" | "conta" | "to_conta" | "digits" | "bank" | "agency" | "number" | "owners" | "text";
}

export interface Uploaded {
  file: string;
}

export interface Was {
  amount: string | null;
  date: string | null;
  kind: "expense" | "income" | "transfer" | "refund" | null;
}

export interface WhichCartao {
  id: number;
  name: string;
  conta: number;
}

export interface WhichConta {
  id: number;
  name: string;
  principal_of: Array<number>;
}

export interface WhichPrevisto {
  fixo: number;
  month: string;
}

export interface Written {
  place: number;
  text: string;
}

export interface YieldsOf {
  entry: number;
  amount: string;
  count: number;
  first: string;
  last: string;
}
