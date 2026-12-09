// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "ReachyConsole",
    platforms: [.macOS(.v15)],
    targets: [
        .executableTarget(
            name: "ReachyConsole",
            path: "Sources/ReachyConsole",
            resources: [.copy("Resources/Demo"), .copy("Resources/Halo"), .copy("Resources/English.strings"),
                        .copy("Resources/CaptionEffects.strings"), .copy("Resources/StageEffects.strings")],
            swiftSettings: [
                .swiftLanguageMode(.v6),
                .defaultIsolation(MainActor.self),
                .enableUpcomingFeature("NonisolatedNonsendingByDefault"),
            ],
            plugins: ["CompileStageShaders"]
        ),
        .testTarget(
            name: "ReachyConsoleTests",
            dependencies: ["ReachyConsole"],
            path: "Tests/ReachyConsoleTests",
            resources: [.copy("Fixtures")]
        ),
        .plugin(name: "CompileStageShaders", capability: .buildTool()),
    ]
)
