import { useMemo } from "react";
import { nextMonth } from "./schedule";

export function useSchedule(month: string) {
  return useMemo(() => nextMonth(month), [month]);
}
