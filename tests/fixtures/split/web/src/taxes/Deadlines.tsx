import { declarationHref } from "./declaration";
import { Block } from "./OverviewParts";
import { DeclarationLink } from "./tob-declaration";

export function Deadlines() {
  return <Block title={declarationHref(1)}><DeclarationLink month={1} /></Block>;
}
