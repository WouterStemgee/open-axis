// Pure logic and hooks of the tax screens.
export function share(amount: number, owners: number): number {
  return amount / owners;
}

export function useTaxData(year: number): number[] {
  return [year];
}
