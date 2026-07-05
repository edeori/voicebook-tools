// swift-tools-version: 6.2
// The swift-tools-version declares the minimum version of Swift required to build this package.

import PackageDescription

let package = Package(
    name: "voicebook-tools",
    platforms: [
        .macOS(.v14)
    ],
    targets: [
        .executableTarget(
            name: "voicebook-tools"
        ),
        .testTarget(
            name: "voicebook-toolsTests",
            dependencies: ["voicebook-tools"]
        ),
    ],
    swiftLanguageModes: [.v6]
)
