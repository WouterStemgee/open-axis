import { exportLines } from "./export-lines";

export function Export({ rows }: { rows: string[][] }) {
  return <pre>{exportLines(rows).join("\n")}</pre>;
}
