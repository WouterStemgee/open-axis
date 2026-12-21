import { markDeclared } from "./model";

export function DeclarationLink({ month }: { month: string }) {
  return <button onClick={() => markDeclared(month)}>Declare {month}</button>;
}
