import { share } from "./model";

export function GainsBlock({ gains }: { gains: number[] }) {
  return <p>{share(gains[0], gains.length)}</p>;
}
