// Made by `make types` from src/nheww/web/wire.py. Do not edit.

export interface Around {
  items: Array<Item>;
  quoted: Array<Item>;
  after: number | null;
  before: number | null;
}

export interface Changed {
  what: string;
  before: string | null;
  after: string | null;
}

export interface Choices {
  categories: Array<string>;
  counterparties: Array<string>;
  methods: Array<MethodName>;
  people: Array<Person>;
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

export interface Doing {
  what: "writing";
}

export interface Entry {
  number: number;
  kind: "expense" | "income" | "transfer";
  amount: string;
  counterparty: string;
  category: string | null;
  method: string | null;
  date: string;
  person: string | null;
  excluded: boolean;
  edited: boolean;
  revision: number;
  done: "registrado" | "atualizado" | "restaurado" | "a excluir" | "excluído" | null;
}

export interface EntryCorrection {
  revision: number;
  amount?: string;
  date?: string;
  description?: string;
  counterparty?: string;
  category?: string;
  method?: "pix" | "ted" | "bank_transfer" | "credit_card" | "debit_card" | "cash" | "boleto" | "direct_debit" | "voucher" | "other" | "unknown";
  installments?: number | null;
  person?: number;
}

export interface EntryDetail {
  entry: Entry;
  description: string;
  notes: string | null;
  method_code: string;
  installments: number | null;
  person_id: number | null;
  restorable_until: string | null;
  history: Array<Happened>;
}

export interface Happened {
  revision: number;
  done: "registrado" | "atualizado" | "excluído" | "restaurado";
  person: string | null;
  by_nheww: boolean;
  at: string;
  changes: Array<Changed>;
}

export interface Item {
  id: number;
  changed: number;
  author: Person | null;
  key: string | null;
  text: string;
  entry: Entry | null;
  pending: Pending | null;
  question: Question | null;
  quote: number | null;
  sent_at: string;
}

export interface LogIn {
  login: string;
  password: string;
}

export interface MethodName {
  code: "pix" | "ted" | "bank_transfer" | "credit_card" | "debit_card" | "cash" | "boleto" | "direct_debit" | "voucher" | "other" | "unknown";
  name: string;
}

export interface NewMessage {
  key: string;
  text: string;
  reply_to?: number | null;
}

export interface NewPassword {
  current: string;
  new: string;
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
  working: boolean;
  doing: Array<PersonDoing>;
  reached: Array<PersonReach>;
}

export interface Opening {
  items: Array<Item>;
  quoted: Array<Item>;
  before: number | null;
  people: Array<Person>;
  reached: Array<PersonReach>;
  at: number;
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

export interface Pending {
  kind: "expense" | "income" | "transfer" | null;
  amount: string | null;
  counterparty: string | null;
  description: string | null;
  category: string | null;
  method: string | null;
  date: string;
  person: string | null;
  discarded_by: string | null;
}

export interface Person {
  id: number;
  name: string;
}

export interface PersonDoing {
  what: "writing";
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

export interface Problem {
  error: string;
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

export interface Seen {
  revision: number;
}

export interface Tap {
  question: number;
  option: number;
}

export interface Unfit {
  error: string;
  field: "amount" | "description" | "counterparty" | "category";
}
