import { xc } from "./styles";

export function YearControl(props: { year: number }) {
  return <select className={xc("year")} value={props.year} />;
}
