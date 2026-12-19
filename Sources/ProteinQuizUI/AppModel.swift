import SwiftUI
import ProteinQuizCore

enum SidebarItem: String, CaseIterable, Identifiable, Hashable {
    case dashboard = "Dashboard", challenge = "Daily Challenge", structures = "Protein Structures", domains = "Protein Domains",
         aminoAcids = "Amino Acids", mixed = "Mixed Practice",
         review = "Daily Review", atlas = "Scientific Atlas", favorites = "Favorites",
         statistics = "Statistics", settings = "Settings"
    var id: String { rawValue }
    var icon: String {
        switch self {
        case .dashboard: "house"
        case .challenge: "sun.max"
        case .structures: "cube"
        case .domains: "square.stack.3d.up"
        case .aminoAcids: "atom"
        case .mixed: "shuffle"
        case .review: "calendar"
        case .atlas: "books.vertical"
        case .favorites: "star"
        case .statistics: "chart.bar"
        case .settings: "gearshape"
        }
    }
}

/// Application state shared by all views.
@Observable
final class AppModel {
    let content: ContentStore?
    let progress: ProgressStore?
    let loadError: String?
    var selection: SidebarItem? = .dashboard
    var viewerStyle = ViewerStyle()
    var favorites: Set<String> = []
    var revision = 0                       // bumped after every answer so summaries refresh

    init() {
        var problem: String?
        var c: ContentStore?
        if let dir = Resources.contentDirectory {
            do { c = try ContentStore(root: dir) } catch { problem = "Content database could not be opened: \(error)" }
        } else {
            problem = "The bundled content database was not found."
        }
        content = c
        var p: ProgressStore?
        do {
            let support = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                                      appropriateFor: nil, create: true)
            // PROTEINQUIZ_PROGRESS lets test launches use their own file instead of the user's progress
            let override = ProcessInfo.processInfo.environment["PROTEINQUIZ_PROGRESS"].map { URL(fileURLWithPath: $0) }
            let current = support.appendingPathComponent("ProteinQuiz/progress.sqlite")
            // The app was called FoldLab during development: copy (never move) earlier progress once.
            let earlier = support.appendingPathComponent("FoldLab/progress.sqlite")
            let fm = FileManager.default
            if override == nil, !fm.fileExists(atPath: current.path), fm.fileExists(atPath: earlier.path) {
                try? fm.createDirectory(at: current.deletingLastPathComponent(), withIntermediateDirectories: true)
                try? fm.copyItem(at: earlier, to: current)
            }
            p = try ProgressStore(url: override ?? current)
        } catch {
            problem = (problem.map { $0 + "\n" } ?? "") + "Progress could not be stored: \(error)"
        }
        progress = p
        loadError = problem
        favorites = p?.favorites() ?? []
        if let r = p?.setting("viewer.representation") { viewerStyle.representation = r }
        if let c = p?.setting("viewer.color") { viewerStyle.color = c }
    }

    func toggleFavorite(_ id: String) {
        let on = !favorites.contains(id)
        try? progress?.setFavorite(id, on)
        favorites = progress?.favorites() ?? favorites
    }

    func saveViewerStyle() {
        try? progress?.setSetting("viewer.representation", viewerStyle.representation)
        try? progress?.setSetting("viewer.color", viewerStyle.color)
    }

    var dailyGoal: Int {
        get { Int(progress?.setting("dailyGoal") ?? "") ?? 20 }
        set { try? progress?.setSetting("dailyGoal", String(newValue)); revision += 1 }
    }

    /// Display name for a concept id or amino acid item concept ("aa_his").
    func conceptName(_ id: String) -> String {
        if let c = content?.concepts[id] { return c.name }
        if id.hasPrefix("aa_"), let a = content?.aminoAcids.first(where: { "aa_" + $0.id == id }) { return a.name }
        return id
    }
}
