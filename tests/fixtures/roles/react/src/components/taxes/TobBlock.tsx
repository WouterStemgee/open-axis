import type { TaxRow } from "./types";
import { moneyOr } from "./model";

export function TobBlock({ rows }: { rows: TaxRow[] }) {
  return <table>{rows.map((row) => <tr key={row.month}><td>{moneyOr(row.amount)}</td></tr>)}</table>;
}
