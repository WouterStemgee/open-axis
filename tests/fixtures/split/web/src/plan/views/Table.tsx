import { nextRun } from "../models/schedule";

export function Table() {
  return <table>{nextRun(1)}</table>;
}
