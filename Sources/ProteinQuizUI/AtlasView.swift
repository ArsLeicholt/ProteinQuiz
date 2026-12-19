import SwiftUI
import UniformTypeIdentifiers
import ProteinQuizCore

/// Searchable reference: structure, domain and amino acid entries, with side-by-side comparison.
struct AtlasView: View {
    @Environment(AppModel.self) private var model
    var favoritesOnly = false
    @State private var search = ""
    @State private var typeFilter = "all"
    @State private var maxDifficulty = 4
    @State private var selected: String?
    @State private var compare: String?
    @State private var comparing = false

    var body: some View {
        HSplitView {
            VStack(spacing: 6) {
                TextField("Search names and synonyms", text: $search).textFieldStyle(.roundedBorder)
                Picker("Type", selection: $typeFilter) {
                    Text("All").tag("all")
                    Text("Classes").tag("class"); Text("Architectures").tag("architecture"); Text("Folds").tag("fold")
                    Text("Domains").tag("domain"); Text("Structural motifs").tag("structural_motif")
                    Text("Sequence motifs").tag("seq"); Text("Amino acids").tag("aa")
                }
                Stepper("Difficulty up to \(Difficulty(rawValue: maxDifficulty)!.label)", value: $maxDifficulty, in: 1...4)
                Text(pendingMotifNote).font(.caption2).foregroundStyle(.secondary)
                List(entries, id: \.id, selection: $selected) { e in
                    HStack {
                        Text(e.name)
                        Spacer()
                        if model.favorites.contains(e.id) { Image(systemName: "star.fill").foregroundStyle(.yellow) }
                    }.tag(e.id)
                }
            }
            .padding(8).frame(minWidth: 240, idealWidth: 280, maxWidth: 340)
            Group {
                if let id = selected {
                    VStack(spacing: 0) {
                        HStack {
                            Toggle("Compare side by side", isOn: $comparing)
                            if comparing {
                                Picker("with", selection: $compare) {
                                    Text("choose").tag(Optional<String>.none)
                                    ForEach(entries.filter { $0.id != id }, id: \.id) { Text($0.name).tag(Optional($0.id)) }
                                }.frame(maxWidth: 320)
                            }
                            Spacer()
                        }.padding(8)
                        HStack(alignment: .top, spacing: 0) {
                            AtlasEntryView(id: id)
                            if comparing, let other = compare { Divider(); AtlasEntryView(id: other) }
                        }
                    }
                } else {
                    ContentUnavailableView(favoritesOnly ? "No favorite selected" : "Choose an entry",
                                           systemImage: favoritesOnly ? "star" : "books.vertical",
                                           description: Text(favoritesOnly ? "Mark entries with F during quizzes or with the star button here." : ""))
                }
            }.frame(minWidth: 500, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle(favoritesOnly ? "Favorites" : "Scientific Atlas")
    }

    struct Entry { let id: String; let name: String; let type: String; let difficulty: Int; let synonyms: [String] }

    private var entries: [Entry] {
        guard let c = model.content else { return [] }
        var all = c.concepts.values.map {
            Entry(id: $0.id, name: $0.name, type: $0.type == "repeat_domain" ? "domain" : $0.type, difficulty: $0.difficulty, synonyms: $0.synonyms)
        }
        all += c.sequenceMotifs.map { Entry(id: $0.id, name: $0.name, type: "seq", difficulty: 3, synonyms: [$0.pattern]) }
        all += c.aminoAcids.map { Entry(id: "aa_" + $0.id, name: $0.name, type: "aa", difficulty: $0.standard == 1 ? 1 : 4,
                                        synonyms: [$0.oneLetter, $0.threeLetter]) }
        let q = search.lowercased()
        return all.filter {
            (typeFilter == "all" || $0.type == typeFilter) && $0.difficulty <= maxDifficulty
                && (!favoritesOnly || model.favorites.contains($0.id))
                && (q.isEmpty || $0.name.lowercased().contains(q) || $0.synonyms.contains { $0.lowercased().contains(q) })
        }.sorted { ($0.type, $0.name) < ($1.type, $1.name) }
    }
}

struct AtlasEntryView: View {
    @Environment(AppModel.self) private var model
    let id: String
    @State private var repIndex = 0

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text(model.conceptName(id)).font(.title)
                    Spacer()
                    Button { model.toggleFavorite(id) } label: {
                        Image(systemName: model.favorites.contains(id) ? "star.fill" : "star")
                    }.help("Favorite")
                }
                if let c = model.content?.concepts[id] {
                    if !c.synonyms.isEmpty { Text("Also: " + c.synonyms.joined(separator: ", ")).foregroundStyle(.secondary) }
                    Text("\(c.type.replacingOccurrences(of: "_", with: " ").capitalized) · \(Difficulty(rawValue: c.difficulty)?.label ?? "")")
                        .font(.caption)
                    let reps = model.content?.representatives[id] ?? []
                    if !reps.isEmpty, let content = model.content {
                        Picker("Example", selection: $repIndex) {
                            ForEach(reps.indices, id: \.self) { Text("\(reps[$0].pdb.uppercased()) \(reps[$0].chain == "*" ? "" : reps[$0].chain)").tag($0) }
                        }.pickerStyle(.segmented)
                        MolViewer(fileURL: content.structureURL(reps[min(repIndex, reps.count - 1)].file), format: "mmcif",
                                  contextURL: content.contextURL(for: reps[min(repIndex, reps.count - 1)].file),
                                  seed: nil, style: model.viewerStyle)
                            .frame(height: 340).clipShape(RoundedRectangle(cornerRadius: 8))
                        Text(reps[min(repIndex, reps.count - 1)].title.capitalized).font(.caption).foregroundStyle(.secondary)
                    }
                    ConceptSummary(concept: c, shownFile: reps.isEmpty ? nil : reps[min(repIndex, reps.count - 1)].file)
                } else if let m = model.content?.sequenceMotifs.first(where: { $0.id == id }) {
                    SequenceMotifFacts(motif: m)
                } else if let aa = model.content?.aminoAcids.first(where: { "aa_" + $0.id == id }), let content = model.content {
                    HStack {
                        SVGView(url: content.aminoAcidURL(aa.svgZwitterion)).frame(height: 220)
                        VStack(spacing: 2) {
                            MolViewer(fileURL: content.aminoAcidURL(aa.sdf3d), format: "sdf", seed: nil,
                                      style: ViewerStyle(representation: "ball-and-stick", color: "element"))
                                .frame(height: 220).clipShape(RoundedRectangle(cornerRadius: 8))
                            Text(aa.conformerSource + " (neutral form)").font(.caption2).foregroundStyle(.secondary)
                        }
                    }
                    Text("2D: zwitterion as drawn at pH 7 (derived from the PubChem record by assigning protonation states).")
                        .font(.caption).foregroundStyle(.secondary)
                    AminoAcidFacts(aa: aa)
                    if let kd = aa.kyteDoolittle { Text("Kyte-Doolittle hydropathy: \(String(format: "%+.1f", kd))").font(.callout) }
                }
            }.padding(16)
        }
    }
}

struct StatisticsView: View {
    @Environment(AppModel.self) private var model
    var body: some View {
        let _ = model.revision
        let rs = model.progress?.reviews() ?? []
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Text("Statistics").font(.largeTitle)
                HStack(spacing: 16) {
                    Tile(title: "Answers", value: "\(rs.count)")
                    Tile(title: "Accuracy", value: rs.isEmpty ? "–" : percent(Double(rs.filter(\.correct).count) / Double(rs.count)))
                    Tile(title: "Median response", value: rs.isEmpty ? "–" : String(format: "%.1f s", median(rs.map(\.responseSeconds))))
                }
                Text("By module").font(.title2)
                ForEach(["structures", "domains", "amino_acids"], id: \.self) { m in
                    let sub = rs.filter { $0.module == m }
                    HStack {
                        Text(m.replacingOccurrences(of: "_", with: " ").capitalized).frame(width: 140, alignment: .leading)
                        Text("\(sub.count) answers").frame(width: 110, alignment: .leading)
                        Text(sub.isEmpty ? "–" : percent(Double(sub.filter(\.correct).count) / Double(sub.count)))
                    }.monospacedDigit()
                }
                Text("Incorrect answers (most recent)").font(.title2)
                ForEach(Array(rs.filter { !$0.correct }.prefix(30).enumerated()), id: \.offset) { _, r in
                    VStack(alignment: .leading) {
                        Text(model.conceptName(r.conceptID)).font(.headline)
                        Text("You chose “\(r.chosen)”; correct: “\(r.answer)”").font(.callout)
                    }
                }
            }.padding(24)
        }
    }
    private func median(_ x: [Double]) -> Double { let s = x.sorted(); return s.isEmpty ? 0 : s[s.count / 2] }
}

struct SettingsView: View {
    @Environment(AppModel.self) private var model
    @State private var confirmReset = false
    @State private var message = ""

    var body: some View {
        @Bindable var model = model
        Form {
            Section("Molecular viewer") {
                Picker("Representation", selection: $model.viewerStyle.representation) {
                    Text("Cartoon").tag("cartoon"); Text("Ball and stick").tag("ball-and-stick"); Text("Surface").tag("surface")
                }
                Picker("Colouring", selection: $model.viewerStyle.color) {
                    Text("Secondary structure (helix purple, strand yellow)").tag("secondary-structure")
                    Text("Rainbow N to C").tag("rainbow"); Text("By chain").tag("chain"); Text("By element").tag("element")
                }
                Toggle("Dark viewer background", isOn: $model.viewerStyle.dark)
            }
            .onChange(of: model.viewerStyle) { model.saveViewerStyle() }
            ReminderSettings()
            Section("Study") {
                Stepper("Daily goal: \(model.dailyGoal) answers", value: Binding(get: { model.dailyGoal }, set: { model.dailyGoal = $0 }), in: 5...200, step: 5)
            }
            Section("Your data (stored only on this Mac)") {
                Button("Export progress…") { exportProgress() }
                Button("Import progress…") { importProgress() }
                Button("Delete all progress…", role: .destructive) { confirmReset = true }
                if !message.isEmpty { Text(message).foregroundStyle(.secondary) }
            }
            Section("Content") {
                if let meta = model.content?.meta {
                    Text("Dataset version \(meta["dataset_version"] ?? "?"), built \(meta["built"] ?? "?")")
                    Text(meta["sources"] ?? "").font(.caption).textSelection(.enabled)
                }
                Text("ProteinQuiz makes no network requests. Structures: wwPDB (CC0). Classifications: SCOPe, CATH, Pfam/InterPro via SIFTS. Viewer: Mol* (MIT).")
                    .font(.caption)
            }
        }
        .formStyle(.grouped)
        .confirmationDialog("Delete all learning progress? This cannot be undone.", isPresented: $confirmReset) {
            Button("Delete", role: .destructive) {
                do { try model.progress?.resetAll(); model.favorites = []; model.revision += 1; message = "All progress deleted." }
                catch { message = "Failed: \(error)" }
            }
        }
    }

    private func exportProgress() {
        guard let p = model.progress else { return }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.json]
        panel.nameFieldStringValue = "ProteinQuiz-progress.json"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let enc = JSONEncoder()
            enc.outputFormatting = [.prettyPrinted, .sortedKeys]
            enc.dateEncodingStrategy = .iso8601
            try enc.encode(p.export()).write(to: url)
            message = "Exported to \(url.lastPathComponent)."
        } catch { message = "Export failed: \(error)" }
    }

    private func importProgress() {
        guard let p = model.progress else { return }
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let dec = JSONDecoder()
            dec.dateDecodingStrategy = .iso8601
            try p.importProgress(try dec.decode(ProgressExport.self, from: Data(contentsOf: url)))
            model.favorites = p.favorites()
            model.revision += 1
            message = "Imported \(url.lastPathComponent); previous progress was replaced."
        } catch { message = "Import failed (nothing changed): \(error)" }
    }
}
