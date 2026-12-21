import { formatCount } from "../lib/format";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { Table } from "../ui/Table";

export function Screen3() {
  return (
    <section>
      <Icon name="screen-3" />
      <Table rows={[formatCount(3)]} />
      <Button label="Next" />
    </section>
  );
}
