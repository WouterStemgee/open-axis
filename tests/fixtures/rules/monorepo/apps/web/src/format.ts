import type { ReactNode } from "react";

export function label(value: number): string {
  return `${value} items`;
}

export type Labelled = { label: string; node: ReactNode };
