import { sum } from "lodash";

import { add } from "./x";

export function total(values: number[]): number {
  return add(sum(values), 0);
}
