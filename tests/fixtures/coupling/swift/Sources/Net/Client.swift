import Alamofire
import Core
@testable import Foundation

public struct Client {
    public func balance(of ledger: Core.Ledger<Int>) -> Money {
        ledger.total
    }

    public func each(_ amounts: [Money], body: (Money) -> Void) {
        amounts.forEach { format in body(format) }  // a closure parameter shadows `format`
    }
}
