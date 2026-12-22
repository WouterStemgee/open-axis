import { useTaxData } from "./model";
import { Block, Figure } from "./OverviewParts";
import { Tip } from "./Tip";
import { Exemptions } from "./Exemptions";

export function DividendBlock() {
  const figures = useTaxData(2026);
  return <Block title="Dividend"><Figure value={figures[0]} /><Tip text="Dividend" /><Exemptions amount={figures[0]} /></Block>;
}
