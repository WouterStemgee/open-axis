import type { Money } from "./types";
export type Amount = { value: Money };
export function D(value: Money = "0"): Amount {
  return { value };
}
