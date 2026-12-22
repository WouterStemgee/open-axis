export * from "./schema";
export { eq, sql } from "drizzle-orm";
export function createDb(url: string) {
  return { url };
}
