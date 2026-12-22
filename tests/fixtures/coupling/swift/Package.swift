// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "Ledger",
    dependencies: [
        .package(url: "https://github.com/Alamofire/Alamofire.git", from: "5.9.0"),
    ],
    targets: [
        .target(name: "Core"),
        .target(
            name: "Networking",
            dependencies: [.target(name: "Core"), .product(name: "Alamofire", package: "Alamofire")],
            path: "Sources/Net"
        ),
        .executableTarget(name: "App", dependencies: ["Core", "Networking"]),
    ]
)
