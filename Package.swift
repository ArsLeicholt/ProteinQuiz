// swift-tools-version: 6.2
import PackageDescription

// ProteinQuiz: native macOS app for learning protein structure.
//
// ProteinQuizCore - content database access, question sampling, scheduling, progress (no UI)
// ProteinQuizUI   - SwiftUI views, Mol* web view bridge, application model
// ProteinQuiz     - the application executable (bundled into ProteinQuiz.app by tools/build_app.sh)
let package = Package(
    name: "ProteinQuiz",
    platforms: [.macOS(.v15)],
    products: [
        .library(name: "ProteinQuizCore", targets: ["ProteinQuizCore"]),
        .executable(name: "ProteinQuiz", targets: ["ProteinQuiz"]),
    ],
    targets: [
        .target(name: "ProteinQuizCore", linkerSettings: [.linkedLibrary("sqlite3")]),
        .target(
            name: "ProteinQuizUI",
            dependencies: ["ProteinQuizCore"],
            swiftSettings: [.defaultIsolation(MainActor.self)]
        ),
        .executableTarget(name: "ProteinQuiz", dependencies: ["ProteinQuizUI"]),
        .testTarget(name: "ProteinQuizCoreTests", dependencies: ["ProteinQuizCore"]),
    ]
)
