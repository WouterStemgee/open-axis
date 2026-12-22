import { formatCount } from "../lib/format";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { Table } from "../ui/Table";

export function Screen2() {
  return (
    <section>
      <Icon name="screen-2" />
      <Table rows={[formatCount(2)]} />
      <Button label="Next" />
    </section>
  );
}
