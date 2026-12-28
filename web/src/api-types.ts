// Made by `make types` from src/nheww/web/wire.py. Do not edit.

export interface Around {
  items: Array<Item>;
  quoted: Array<Item>;
  after: number | null;
  before: number | null;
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
  done: "registrado" | "atualizado" | "restaurado";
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

export interface Tap {
  question: number;
  option: number;
}
