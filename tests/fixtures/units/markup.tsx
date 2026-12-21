// Unit size in TSX and JSX leaves out lines that hold only JSX markup (ADR 0029): tags,
// attributes with string values or bare names, element text, and {containers} that hold a bare
// name, a member access, a spread of one or a literal. Line count, complexity and parameters
// are Lizard's.
import type { Holding } from "./types";

export function HoldingCard({ holding, onSelect }: { holding: Holding; onSelect: () => void }) {
  return (
    <article className="card" aria-label="Holding">
      <header className="card-header">
        <h2 className="card-title">
          {holding.name}
        </h2>
        <span
          className="card-ticker"
          title={holding.ticker}
        >
          {holding.ticker}
        </span>
      </header>
      <dl className="card-body">
        <dt>Quantity</dt>
        <dd>{holding.quantity}</dd>
        <dt>Currency</dt>
        <dd>{holding?.currency}</dd>
        <dt>Sector</dt>
        <dd>{holding.sector}</dd>
        <dt>Region</dt>
        <dd>{holding.region}</dd>
        <dt>Exchange</dt>
        <dd>
          {holding.exchange}{" "}
          {holding.country}
        </dd>
      </dl>
      <footer className="card-footer">
        <Badge {...holding} tone="neutral" />
        <button type="button" onClick={onSelect} disabled>
          Select
        </button>
        {/* Actions are added by the parent. */}
      </footer>
    </article>
  );
}

function Badge({ tone }: { tone: string }) {
  return <span className={tone}>Badge</span>;
}
