from shop import orders
from shop.money import Money


class User:
    balance: Money

    def spent(self):
        return orders.total(self, self.balance)
