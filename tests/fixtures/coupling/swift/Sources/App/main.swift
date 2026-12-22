import Core
import Networking

let client = Client()
let ledger = Ledger<Int>()
print(format(client.balance(of: ledger)))
