// Quotes in element text are text: an apostrophe does not open a string.
import { useState } from "react";

export function Notice({ count }: { count: number }) {
  return (
    <ul>
      <li>
        Each row's shape, never its value.
      </li>
      <li title="it's an attribute">
        Your accounts' settings, without "amounts
      </li>
    </ul>
  );
}

export function Counter({ start }: { start: number }) {
  const [value, setValue] = useState(start);
  if (value > 10) {
    return <p>That's enough // for now</p>;
  }
  return <button onClick={() => setValue(value + 1)}>Don't stop</button>;
}

export const label = (done: boolean): string => (done ? "it's done" : 'not yet');
