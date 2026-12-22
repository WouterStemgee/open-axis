import { useTaxData } from "./model";
import { Card, LeadFigure } from "./ReportParts";
import { Tip } from "./Tip";

export function TobReport() {
  const rows = useTaxData(2026);
  return <Card heading="Tob"><LeadFigure value={rows[0]} /><Tip text="Tob" /></Card>;
}
