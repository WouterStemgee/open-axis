import { formatCount } from "../lib/format";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { Table } from "../ui/Table";

export function Screen4() {
  return (
    <section>
      <Icon name="screen-4" />
      <Table rows={[formatCount(4)]} />
      <Button label="Next" />
    </section>
  );
}
