import { eq, orders, users, createDb } from "./db";
import type { Account } from "./types";
import { D, type Amount } from "./money";

const db = createDb("postgres://");
export function forAccount(account: Account): Amount {
  const query = eq(orders.userId, account.id);
  return D(String(query && users.id && db.url));
}
export const total: typeof users.id = D().value;
