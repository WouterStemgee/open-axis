import type { ReactNode } from "react";

export function TableScroll({ children }: { children: ReactNode }) {
  return <div style={{ overflow: "auto" }}>{children}</div>;
}
