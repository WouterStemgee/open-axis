import { Button } from "./Button";
import type { Account } from "./types";
import * as money from "./money";

export function Page(props: { account: Account; total: money.Amount }) {
  return (
    <div>
      <Button label={props.account.id} />
      <Button label={money.D().value}>
      </Button>
    </div>
  );
}
