import { formatCount } from "../lib/format";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { Table } from "../ui/Table";

export function Screen1() {
  return (
    <section>
      <Icon name="screen-1" />
      <Table rows={[formatCount(1)]} />
      <Button label="Next" />
    </section>
  );
}
