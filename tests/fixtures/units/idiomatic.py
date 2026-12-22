import asyncio
from typing import overload


class Tree:
    def key(self, a, b):
        if a:
            return 1
        def inner(): return 1
        return inner

    def size(self): return 1

    def pick(self, a, /, b, *, c=None): return a if b else c

    @overload
    def get(self, key: int) -> int: ...
    @overload
    def get(
        self,
        key: str,
    ) -> dict[str, int]: ...

    @asyncio.coroutine
    def get(self, key, *rest: list[int], **options):
        class Local:
            def run(self):
                return [k for k in rest if k and options]

        try:
            with open(key) as file: return file
        except OSError:
            return Local()


async def main(first=lambda a, b: a or b): await first


class Broken(Exception): pass


def last(value) -> dict[str, list[int]]:
    match value:
        case 1:
            return {}
        case _:
            return {"a": [1]}
