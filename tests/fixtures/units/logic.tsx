// Lines with logic count towards unit size in TSX and JSX (ADR 0029): code outside JSX, and
// lines with a {container} that holds a call, an operator, a ternary, `&&`, an arrow function or
// `.map(`. Arrow functions are units of their own.
import { useMemo, useState } from "react";
import type { Holding } from "./types";

export function HoldingList({ holdings, limit }: { holdings: Holding[]; limit: number }) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const shown = useMemo(
    () => holdings.filter((holding) => holding.name.includes(query)).slice(0, limit),
    [holdings, query, limit],
  );
  if (shown.length === 0) {
    return <p className="empty">No holdings match {query}</p>;
  }
  const total = shown.reduce((sum, holding) => sum + holding.quantity, 0);
  return (
    <section>
      <input value={query} onChange={(event) => setQuery(event.target.value)} />
      <p>{total > 0 ? total.toFixed(2) : "none"}</p>
      {open && <Details holdings={shown} />}
      <ul>
        {shown.map((holding) => (
          <li key={holding.ticker}>
            {holding.name}
          </li>
        ))}
      </ul>
      <button onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"}</button>
    </section>
  );
}

function Details({ holdings }: { holdings: Holding[] }) {
  return <p>{holdings.length} holdings</p>;
}
