import { useTaxData } from "./model";
import { Card, LeadFigure } from "./ReportParts";
import { Tip } from "./Tip";
import { Exemptions } from "./Exemptions";

export function CapitalGainsReport() {
  const rows = useTaxData(2026);
  return <Card heading="CapitalGains"><LeadFigure value={rows[0]} /><Tip text="CapitalGains" /><Exemptions amount={rows[0]} /></Card>;
}
