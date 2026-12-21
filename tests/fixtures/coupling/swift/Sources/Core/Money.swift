import Foundation

/// An amount in one currency.
public struct Money: Equatable {
    public let cents: Int

    /// A member: code in an extension of `Money` could mean it, so a top-level `Rounding` in
    /// another file of the module is ambiguous.
    public enum Rounding { case up, down }
}

public func format(_ money: Money) -> String {
    "\(money.cents / 100)"
}
