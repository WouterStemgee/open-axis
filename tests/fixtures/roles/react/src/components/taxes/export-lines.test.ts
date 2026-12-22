import { exportLines } from "./export-lines";

test("lines", () => {
  expect(exportLines([["a", "b"]])).toEqual(["a;b"]);
});
