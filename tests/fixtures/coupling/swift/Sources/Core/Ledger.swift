/* A ledger. /* Block comments nest: Money here is not a use. */ Neither is Money here. */
public final class Ledger<Entry> {
    private var entries: [Entry] = []
    public var total = Money(cents: 0)  // Money: a use on line 4

    public func summary() -> String {
        let label = "Total: \(format(total))"  // the interpolation is code, the text is not
        let note = "Money is text"
        return label + note + #"raw \(Money.self) is text too"#
    }

    func rows() -> [Row] { [] }  // Row is declared in two files: no edge
    func rounding() -> Rounding { .up }  // Rounding is also a member of Money: no edge
}

extension Money: CustomStringConvertible {
    public var description: String { format(self) }
}
