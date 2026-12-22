// The domain: pure arithmetic, which should not know React.
import { version } from "react";

export function add(a: number, b: number): number {
  return a + b;
}

export const built = `react ${version}`;
