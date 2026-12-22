# Swift dependency fixture

A Swift package (`Package.swift`: targets `Core`, `Networking` at `Sources/Net` and `App`) and an
Xcode project (`apps/ios/Shop.xcodeproj`, with the folders `Shop/` and `Widgets/` as modules).
`expected.json` lists every edge with its source and target line pairs. Comments on the lines
explain each case; the ones that must create no edge:

- `Money` in comments, in string text and in a raw string's `\(...)` (raw strings interpolate
  only with `\#(...)`);
- `Row`, declared in two files of `Core`;
- `Rounding`, declared at the top level and as a member of `Money`;
- `format` in `Client.swift`, where a closure parameter of that name shadows it;
- `CartView` in `Widgets/`, another module of the project that cannot see `Shop/`;
- `Package.swift`, which belongs to no target.
