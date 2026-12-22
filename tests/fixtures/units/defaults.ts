// A default value is not a decision point, wherever it is bound.
interface Options {
  size?: number;
  label?: string;
}

export function box(width = 1, height = 2) {
  return width * height;
}

export const card = ({ size = 1, label = "none" }: Options = {}) => {
  const { a = 1, b: [c = 2] = [] } = load(size);
  return label;
};

export class Store {
  constructor(private limit = 10) {}

  find(key: string, { strict = false, retries = strict ? 3 : 1 }: Options = {}) {
    for (const { id = 0 } of this.rows) {
      if (id === key || strict) return id;
    }
    return this.limit;
  }
}

export function pick(rows: number[], keep = (row: number) => row > 1 && row < 9) {
  return rows.filter(keep) ?? [];
}
