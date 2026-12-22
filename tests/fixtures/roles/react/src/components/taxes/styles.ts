import styles from "./Taxes.module.css";

export const xc = (names: string) =>
  names
    .split(" ")
    .map((name) => styles[name] ?? name)
    .join(" ");
