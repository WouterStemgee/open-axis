import { xc } from "./styles";
import { Tip } from "./Tip";

export function Block(props: { title: string }) {
  return <section className={xc("block")}><Tip text={props.title} /></section>;
}

export function Figure(props: { value: number }) {
  return <strong className={xc("figure")}>{props.value}</strong>;
}
