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

export interface LogIn {
  login: string;
  password: string;
}

export interface NewPassword {
  current: string;
  new: string;
}

export interface Person {
  id: number;
  name: string;
}

export interface Problem {
  error: string;
}
