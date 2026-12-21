import { useState } from "react";

export default function YearControl({ years }: { years: number[] }) {
  const [year, setYear] = useState(years[0]);
  return (
    <select value={year} onChange={(event) => setYear(Number(event.target.value))}>
      {years.map((item) => <option key={item}>{item}</option>)}
    </select>
  );
}
