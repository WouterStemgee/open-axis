import { useEffect, useState } from "react";

export function useTotals(): number[] {
  const [totals, setTotals] = useState<number[]>([]);
  useEffect(() => setTotals([1, 2]), []);
  return totals;
}
