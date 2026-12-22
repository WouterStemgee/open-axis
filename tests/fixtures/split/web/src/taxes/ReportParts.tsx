import { xc } from "./styles";
import { Tip } from "./Tip";

export function Card(props: { heading: string }) {
  return <article className={xc("card")}><Tip text={props.heading} /></article>;
}

export function LeadFigure(props: { value: number }) {
  return <em className={xc("lead")}>{props.value}</em>;
}
