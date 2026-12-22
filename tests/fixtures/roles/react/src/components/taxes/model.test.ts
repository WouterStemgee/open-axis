import { share } from "./model";

test("share of nothing", () => {
  expect(share(1, 0)).toBe(0);
});
