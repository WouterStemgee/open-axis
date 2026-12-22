import { declarationHref } from "./declaration";

export function DeclarationLink(props: { month: number }) {
  return <a href={declarationHref(props.month)}>declare</a>;
}
