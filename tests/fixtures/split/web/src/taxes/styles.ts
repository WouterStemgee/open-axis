import css from "./Taxes.module.css";

export function xc(...names: string[]): string {
  return names.map((name) => css[name]).join(" ");
}
