import { useTaxData } from "./model";
import { Card, LeadFigure } from "./ReportParts";
import { Tip } from "./Tip";
import { Exemptions } from "./Exemptions";

export function DividendTaxReport() {
  const rows = useTaxData(2026);
  return <Card heading="DividendTax"><LeadFigure value={rows[0]} /><Tip text="DividendTax" /><Exemptions amount={rows[0]} /></Card>;
}
