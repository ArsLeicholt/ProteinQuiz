import SwiftUI
import UniformTypeIdentifiers
import ProteinQuizCore

public enum ProteinQuizMain {
    public static func run() { ProteinQuizApp.main() }
}

struct ProteinQuizApp: App {
    @State private var model = AppModel()
    var body: some Scene {
        WindowGroup("ProteinQuiz") {
            // Minimum size at which every question type fits without scrolling (2x2 grid of
            // structures, prompt viewer + four answers, feedback panel at the side).
            RootView().environment(model).frame(minWidth: 1180, minHeight: 760)
        }
        .defaultSize(width: 1320, height: 880)
        .windowResizability(.contentMinSize)
        .windowToolbarStyle(.unified)
    }
}

struct RootView: View {
    @Environment(AppModel.self) private var model
    var body: some View {
        @Bindable var model = model
        NavigationSplitView {
            List(SidebarItem.allCases, selection: $model.selection) { item in
                Label(item.rawValue, systemImage: item.icon).tag(item)
            }
            .navigationSplitViewColumnWidth(min: 190, ideal: 210)
        } detail: {
            if let err = model.loadError {
                ContentUnavailableView("ProteinQuiz cannot start", systemImage: "exclamationmark.triangle", description: Text(err))
            } else {
                detail(model.selection ?? .dashboard).id(model.selection)
            }
        }
    }

    @ViewBuilder private func detail(_ item: SidebarItem) -> some View {
        switch item {
        case .dashboard: DashboardView()
        case .challenge: DailyChallengeView()
        case .structures:
            PracticeView(title: "Protein Structures", modules: ["structures"],
                         kindChoices: [("Folds and architectures (both directions)", ["structure_to_name", "name_to_structure"]),
                                       ("Structure → name", ["structure_to_name"]),
                                       ("Name → structure", ["name_to_structure"]),
                                       ("Fundamentals: levels of structure", ["fundamentals_level"])])
        case .domains:
            PracticeView(title: "Protein Domains", modules: ["domains"],
                         kindChoices: [("Both directions", []), ("Domain structure → name", ["structure_to_name"]),
                                       ("Domain name → structure", ["name_to_structure"])])
        case .aminoAcids:
            PracticeView(title: "Amino Acids", modules: ["amino_acids"],
                         kindChoices: [("All question types", []),
                                       ("Codes and names", ["aa_one_letter_to_name", "aa_three_letter_to_name", "aa_name_to_one_letter", "aa_name_to_three_letter"]),
                                       ("Structures", ["aa_structure_to_name", "aa_name_to_structure", "aa_structure_to_one_letter"]),
                                       ("Properties and classes", ["aa_to_side_chain_class", "property_to_aa", "aa_most_hydrophobic"]),
                                       ("pKa and charge", ["aa_to_pka", "aa_charge_at_ph"]),
                                       ("Genetic code", ["codon_to_aa", "aa_to_codon"])])
        case .mixed: PracticeView(title: "Mixed Practice", modules: [], kindChoices: [])
        case .review: PracticeView(title: "Daily Review", modules: [], kindChoices: [], forcedMode: .review)
        case .atlas: AtlasView()
        case .favorites: AtlasView(favoritesOnly: true)
        case .statistics: StatisticsView()
        case .settings: SettingsView()
        }
    }
}

struct DashboardView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let _ = model.revision
        let now = Date()
        let cards = model.progress?.allCards() ?? [:]
        let reviews = model.progress?.reviews() ?? []
        let due = cards.values.filter { $0.due <= now }.count
        let today = reviews.filter { Calendar.current.isDateInToday($0.date) }.count
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                Text("Dashboard").font(.largeTitle)
                HStack(spacing: 16) {
                    Tile(title: "Due for review", value: "\(due)")
                    Tile(title: "Answered today", value: "\(today) / \(model.dailyGoal)")
                    Tile(title: "Overall mastery", value: percent(meanMastery(cards.values.map { $0 }, now)))
                    Tile(title: "Study streak", value: "\(streak(reviews)) days")
                }
                HStack {
                    Button("Daily challenge") { model.selection = .challenge }
                    Button("Daily review") { model.selection = .review }.disabled(due == 0)
                    Button("Continue learning") { model.selection = .mixed }
                    Button("Quick quiz: domains") { model.selection = .domains }
                    Button("Quick quiz: amino acids") { model.selection = .aminoAcids }
                }
                Text("Progress by category").font(.title2)
                ForEach(["structures", "domains", "amino_acids"], id: \.self) { m in
                    let items = model.content?.items.filter { $0.module == m } ?? []
                    let ms = items.map { cards[$0.id].map { Scheduler.mastery($0, now: now) } ?? 0 }
                    HStack {
                        Text(label(m)).frame(width: 140, alignment: .leading)
                        ProgressView(value: ms.isEmpty ? 0 : ms.reduce(0, +) / Double(ms.count))
                        Text("\(cards.keys.filter { k in items.contains { $0.id == k } }.count)/\(items.count) seen")
                            .monospacedDigit().foregroundStyle(.secondary).frame(width: 110, alignment: .trailing)
                    }
                }
                Text("Weakest concepts").font(.title2)
                let weak = cards.filter { $0.value.reviews > 0 }.sorted { Scheduler.mastery($0.value, now: now) < Scheduler.mastery($1.value, now: now) }.prefix(8)
                if weak.isEmpty { Text("No answers yet.").foregroundStyle(.secondary) }
                ForEach(Array(weak), id: \.key) { k, c in
                    HStack {
                        Text(itemLabel(k))
                        Spacer()
                        Text("lapses \(c.lapses)").foregroundStyle(.secondary)
                        Text(percent(Scheduler.mastery(c, now: now))).monospacedDigit()
                    }
                }
                Text("Recent activity").font(.title2)
                ForEach(Array(reviews.prefix(8).enumerated()), id: \.offset) { _, r in
                    HStack {
                        Image(systemName: r.correct ? "checkmark" : "xmark").foregroundStyle(r.correct ? .green : .red)
                        Text(model.conceptName(r.conceptID))
                        Spacer()
                        Text(r.date, style: .relative).foregroundStyle(.secondary)
                    }
                }
            }.padding(24)
        }
    }

    private func itemLabel(_ key: String) -> String {
        guard let it = model.content?.items.first(where: { $0.id == key }) else { return key }
        return "\(model.conceptName(it.conceptID)) — \(it.kind.replacingOccurrences(of: "_", with: " "))"
    }
    private func label(_ m: String) -> String { ["structures": "Structures", "domains": "Domains", "amino_acids": "Amino acids"][m] ?? m }
    private func meanMastery(_ cs: [CardState], _ now: Date) -> Double {
        guard let c = model.content, !c.items.isEmpty else { return 0 }
        return cs.map { Scheduler.mastery($0, now: now) }.reduce(0, +) / Double(c.items.count)
    }
    private func streak(_ rs: [ReviewRecord]) -> Int {
        let days = Set(rs.map { Calendar.current.startOfDay(for: $0.date) })
        var d = Calendar.current.startOfDay(for: Date())
        if !days.contains(d) { d = Calendar.current.date(byAdding: .day, value: -1, to: d)! }
        var n = 0
        while days.contains(d) { n += 1; d = Calendar.current.date(byAdding: .day, value: -1, to: d)! }
        return n
    }
}

func percent(_ x: Double) -> String { String(format: "%.0f %%", x * 100) }

struct Tile: View {
    let title: String
    let value: String
    var body: some View {
        VStack(alignment: .leading) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.title.monospacedDigit())
        }
        .padding().frame(minWidth: 150, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color(nsColor: .controlBackgroundColor)))
    }
}

/// Motif concepts that are not available yet, with the reason (shown in the Atlas footer).
let pendingMotifNote = """
Motif entries are reference only (no motif quizzes). Not yet available: helix-turn-helix, leucine zipper, \
beta turn, beta bulge, omega loop, Greek key, beta-alpha-beta crossover, Walker B.
"""
