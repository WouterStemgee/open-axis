import { xc } from "./styles";
import { Deadlines } from "./Deadlines";
import { DividendBlock } from "./DividendBlock";
import { GainsBlock } from "./GainsBlock";
import { TobBlock } from "./TobBlock";

export function Overview() {
  return (
    <main className={xc("overview")}>
      <TobBlock /><DividendBlock /><GainsBlock /><Deadlines />
    </main>
  );
}
