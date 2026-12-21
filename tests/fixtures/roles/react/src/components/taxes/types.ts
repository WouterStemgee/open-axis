export type TaxRow = { month: string; amount: number | null };

export interface TaxData {
  tob: TaxRow[];
  gains: number[];
}
