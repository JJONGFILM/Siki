// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "SikiDesktop",
    platforms: [
        .macOS(.v14),
    ],
    products: [
        .library(name: "SikiDesktopCore", targets: ["SikiDesktopCore"]),
        .executable(name: "SikiDesktop", targets: ["SikiDesktop"]),
    ],
    targets: [
        .target(
            name: "SikiDesktopCore",
            path: "Sources/SikiDesktopCore"
        ),
        .executableTarget(
            name: "SikiDesktop",
            dependencies: ["SikiDesktopCore"],
            path: "Sources/SikiDesktop"
        ),
        .executableTarget(
            name: "SikiDesktopSelfTest",
            dependencies: ["SikiDesktopCore"],
            path: "Tests/SikiDesktopTests"
        ),
    ]
)
