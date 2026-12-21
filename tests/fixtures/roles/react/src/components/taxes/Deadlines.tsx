import { monthName } from "./model";
import { DeclarationLink } from "./tob-declaration";

export function Deadlines({ months }: { months: string[] }) {
  return (
    <ul>
      {months.map((month) => (
        <li key={month}>
          {monthName(month)} <DeclarationLink month={month} />
        </li>
      ))}
    </ul>
  );
}
