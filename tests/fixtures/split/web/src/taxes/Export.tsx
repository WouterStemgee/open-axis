import { taxCsv } from "./export-lines";
import { xc } from "./styles";

export function Export() {
  return <button className={xc("export")}>{taxCsv([1, 2])}</button>;
}
