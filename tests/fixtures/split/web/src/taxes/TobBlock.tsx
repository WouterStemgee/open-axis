import { useTaxData } from "./model";
import { Block, Figure } from "./OverviewParts";
import { Tip } from "./Tip";

export function TobBlock() {
  const figures = useTaxData(2026);
  return <Block title="Tob"><Figure value={figures[0]} /><Tip text="Tob" /></Block>;
}
