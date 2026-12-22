export function exportLines(rows: string[][]): string[] {
  return rows.map((row) => row.join(";"));
}
