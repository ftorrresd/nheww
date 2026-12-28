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
  receipt: File | null;
}

export interface File {
  id: number;
  kind: "image" | "pdf";
  name: string | null;
  size: number | null;
  width: number | null;
  height: number | null;
  kept: boolean;
}

export interface Item {
  id: number;
  changed: number;
  author: Person | null;
  key: string | null;
  text: string;
  entry: Entry | null;
  files: Array<File>;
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
  files?: Array<SentFile>;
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

export interface SentFile {
  file: string;
  name?: string | null;
  original?: string | null;
}

export interface Uploaded {
  file: string;
}
