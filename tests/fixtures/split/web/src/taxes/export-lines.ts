import { share } from "./model";

export function taxCsv(rows: number[]): string {
  return rows.map((row) => share(row, 2)).join("\n");
}
