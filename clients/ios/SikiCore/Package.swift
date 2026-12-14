// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "SikiCore",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        .library(name: "SikiCore", targets: ["SikiCore"]),
    ],
    targets: [
        .target(
            name: "SikiCore",
            path: "Sources/SikiCore"
        ),
        .executableTarget(
            name: "SikiCoreSelfTest",
            dependencies: ["SikiCore"],
            path: "Tests/SikiCoreTests"
        ),
    ]
)
