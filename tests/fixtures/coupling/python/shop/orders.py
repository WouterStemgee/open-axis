from __future__ import annotations

from typing import TYPE_CHECKING

from shop.money import Money

if TYPE_CHECKING:
    from shop.users import User

VERSION = 1


def total(user: User, start: Money) -> Money:
    subtotal: Money = start
    return subtotal or Money()


def empty(start: Money = Money()) -> list[Money]:
    return [start]
