// Made by `make types` from src/nheww/web/wire.py. Do not edit.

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

export interface Item {
  id: number;
  changed: number;
  author: Person | null;
  key: string | null;
  text: string;
  sent_at: string;
}

export interface LogIn {
  login: string;
  password: string;
}

export interface NewMessage {
  key: string;
  text: string;
}

export interface NewPassword {
  current: string;
  new: string;
}

export interface News {
  at: number;
  items: Array<Item>;
}

export interface Opening {
  items: Array<Item>;
  before: number | null;
  people: Array<Person>;
  at: number;
}

export interface Page {
  items: Array<Item>;
  before: number | null;
}

export interface Person {
  id: number;
  name: string;
}

export interface Problem {
  error: string;
}
