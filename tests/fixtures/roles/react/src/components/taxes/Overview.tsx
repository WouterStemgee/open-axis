import { useTaxData } from "./model";
import { xc } from "./styles";
import { TobBlock } from "./TobBlock";
import { GainsBlock } from "./GainsBlock";

export function Overview({ year }: { year: number }) {
  const data = useTaxData(year);
  return (
    <section className={xc("overview")}>
      <TobBlock rows={data.tob} />
      <GainsBlock gains={data.gains} />
    </section>
  );
}
