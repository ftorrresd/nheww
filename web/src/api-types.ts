// Made by `make types` from src/nheww/web/wire.py. Do not edit.

export interface Around {
  items: Array<Item>;
  quoted: Array<Item>;
  after: number | null;
  before: number | null;
}

export interface Behind {
  ledger: number;
  today: string;
  period: PeriodShown;
  of: string;
  name: string | null;
  amount: string;
  count: number;
  entries: Array<Entry>;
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
  done: "registrado" | "alterado" | "restaurado";
}

export interface Fresh {
  ledger: number;
  today: string;
}

export interface Item {
  id: number;
  changed: number;
  author: Person | null;
  key: string | null;
  text: string;
  entry: Entry | null;
  quote: number | null;
  sent_at: string;
}

export interface LogIn {
  login: string;
  password: string;
}

export interface MonthShown {
  month: string;
  spending: string;
  size: number;
  state: "over" | "running" | "coming";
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
  ledger: number;
  today: string;
}

export interface Opening {
  items: Array<Item>;
  quoted: Array<Item>;
  before: number | null;
  people: Array<Person>;
  at: number;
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
  months: Array<MonthShown>;
  period: PeriodShown;
  income: string;
  spending: string;
  left: string;
  entries: number;
  categories: Array<Share>;
  people: Array<Share>;
  methods: Array<Share>;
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

export interface Piece {
  items: Array<Item>;
  quoted: Array<Item>;
}

export interface Problem {
  error: string;
}

export interface Share {
  of: string;
  name: string;
  amount: string;
  size: number;
  entries: number;
}
