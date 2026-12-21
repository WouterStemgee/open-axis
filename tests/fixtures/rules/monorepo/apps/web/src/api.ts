export async function loadTotals(): Promise<number[]> {
  const response = await fetch("/api/totals");
  return response.json();
}
