import { useEffect, useState } from "react";
import { api } from "../../lib/api";
import type { TaxData } from "./types";

export function usePerson() {
  const [person, setPerson] = useState("you");
  return { person, setPerson };
}

export function useTaxData(year: number): TaxData {
  const [data, setData] = useState<TaxData>({ tob: [], gains: [] });
  useEffect(() => {
    api.get(`/tax?year=${year}`).then(setData);
  }, [year]);
  return data;
}

export async function markDeclared(month: string) {
  await api.post("/tax/declared", { month });
}

export const monthName = (month: string) => new Date(`${month}-01`).toLocaleString("en", { month: "long" });

export const moneyOr = (amount: number | null) => (amount === null ? "—" : amount.toFixed(2));

export function share(part: number, whole: number) {
  return whole === 0 ? 0 : part / whole;
}
