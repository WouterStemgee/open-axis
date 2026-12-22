import { loadTotals } from "./api";
import { useTotals } from "./useTotals";

export function Totals() {
  const totals = useTotals();
  return <button onClick={() => loadTotals()}>{totals.length}</button>;
}
