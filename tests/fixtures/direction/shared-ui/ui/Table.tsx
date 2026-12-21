// The shared table reaches up into a screen-level component: the edge to find.
import { TableScroll } from "../components/TableScroll";

export function Table({ rows }: { rows: string[] }) {
  return <TableScroll>{rows.map((row) => <div key={row}>{row}</div>)}</TableScroll>;
}
