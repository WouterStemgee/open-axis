import { share } from "./model";
import { xc } from "./styles";

export function Exemptions(props: { amount: number }) {
  return <p className={xc("exemptions")}>{share(props.amount, 2)}</p>;
}
