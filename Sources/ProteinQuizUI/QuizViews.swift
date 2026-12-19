import SwiftUI
import ProteinQuizCore

/// Setup screen for one practice area, then the running session.
struct PracticeView: View {
    @Environment(AppModel.self) private var model
    let title: String
    let modules: Set<String>
    let kindChoices: [(label: String, kinds: Set<String>)]
    var forcedMode: PracticeMode? = nil

    @State private var difficulty: Difficulty = .beginner
    @State private var length: Int? = 10
    @State private var mode: PracticeMode = .adaptive
    @State private var kindIndex = 0
    @State private var session: [QuestionItem]?

    var body: some View {
        if let session {
            QuizSessionView(items: session) { self.session = nil }
        } else {
            Form {
                Section {
                    Text(title).font(.largeTitle)
                    if let n = available { Text("\(n) question items available at this level.").foregroundStyle(.secondary) }
                }
                Section("Questions") {
                    if kindChoices.count > 1 {
                        Picker("Direction", selection: $kindIndex) {
                            ForEach(kindChoices.indices, id: \.self) { Text(kindChoices[$0].label).tag($0) }
                        }
                    }
                    Picker("Difficulty", selection: $difficulty) {
                        ForEach(Difficulty.allCases) { Text($0.label).tag($0) }
                    }
                    Picker("Length", selection: $length) {
                        ForEach([10, 20, 50, 100], id: \.self) { Text("\($0) questions").tag(Optional($0)) }
                        Text("Unlimited").tag(Optional<Int>.none)
                    }
                    if forcedMode == nil {
                        Picker("Mode", selection: $mode) {
                            Text("Adaptive (due, weakest, new)").tag(PracticeMode.adaptive)
                            Text("Targeted (random)").tag(PracticeMode.targeted)
                        }
                    }
                }
                Section {
                    Button("Start") { start() }
                        .keyboardShortcut(.defaultAction)
                        .disabled((available ?? 0) == 0)
                    if forcedMode == .review, (available ?? 0) == 0 {
                        Text("Nothing is due. Practise new material in any module.").foregroundStyle(.secondary)
                    }
                }
            }
            .formStyle(.grouped)
            .frame(maxWidth: 560)
        }
    }

    private var planner: SessionPlanner {
        SessionPlanner(modules: modules, kinds: kindChoices.isEmpty ? [] : kindChoices[kindIndex].kinds,
                       maxDifficulty: difficulty, length: length, mode: forcedMode ?? mode)
    }

    private var available: Int? {
        guard let c = model.content else { return nil }
        _ = model.revision
        if forcedMode == .review {
            var rng = SystemRandomNumberGenerator()
            return planner.plan(c, cards: model.progress?.allCards() ?? [:], now: Date(), using: &rng).count
        }
        return planner.eligible(c).count
    }

    private func start() {
        guard let c = model.content else { return }
        var rng = SystemRandomNumberGenerator()
        session = planner.plan(c, cards: model.progress?.allCards() ?? [:], now: Date(), using: &rng)
    }
}

/// One running quiz.
struct QuizSessionView: View {
    @Environment(AppModel.self) private var model
    let items: [QuestionItem]
    let onExit: () -> Void

    @State private var index = 0
    @State private var question: Question?
    @State private var chosen: Int?
    @State private var started = Date()
    @State private var showHint = false
    @State private var resetToken = 0
    @State private var correctCount = 0
    @State private var answered = 0
    @State private var error: String?
    @FocusState private var focused: Bool

    // Layout without scrolling: the question fills the window; viewers take whatever height is
    // left after the fixed rows; feedback opens as a side panel so answering never adds height.
    var body: some View {
        VStack(spacing: 10) {
            header
            if let q = question {
                HStack(alignment: .top, spacing: 14) {
                    VStack(spacing: 10) {
                        Text(q.item.prompt).font(.title2).multilineTextAlignment(.center)
                            .lineLimit(3).minimumScaleFactor(0.7)
                        if showHint {
                            Text(hint(q)).font(.callout).foregroundStyle(.secondary).lineLimit(3)
                        }
                        GeometryReader { geo in
                            questionArea(q, size: geo.size)
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    if let c = chosen {
                        FeedbackView(question: q, chosen: c, resetToken: resetToken)
                            .frame(width: 360)
                            .frame(maxHeight: .infinity, alignment: .top)
                            .transition(.move(edge: .trailing))
                    }
                }
                footer(q)
            } else if let error {
                Text(error).foregroundStyle(.red)
            } else {
                summary
            }
        }
        .padding()
        .focusable()
        .focused($focused)
        .focusEffectDisabled()
        .onAppear { focused = true; load() }
        .onKeyPress(characters: .init(charactersIn: "1234hrf "), phases: .down) { press in
            handleKey(press.characters)
        }
        .onKeyPress(.return) { advanceOrConfirm(); return .handled }
        .onKeyPress(.escape) { onExit(); return .handled }
    }

    private var header: some View {
        HStack {
            Button("End session", action: onExit)
            Spacer()
            if !items.isEmpty {
                ProgressView(value: Double(min(index, items.count)), total: Double(items.count)).frame(width: 220)
                Text("\(min(index + 1, items.count)) / \(items.count)").monospacedDigit()
            }
            Spacer()
            Text("Correct: \(correctCount)/\(answered)").monospacedDigit().foregroundStyle(.secondary)
        }
    }

    /// Splits the available size between the prompt and the four options.
    @ViewBuilder private func questionArea(_ q: Question, size: CGSize) -> some View {
        let gap: CGFloat = 10
        if q.item.optionsAreStructures {
            // name -> structure: a 2x2 grid of viewers fills everything
            let cellH = (size.height - gap) / 2
            optionGrid(q, columns: 2, cellHeight: cellH)
        } else {
            // text options in a 2x2 grid below the prompt; the prompt viewer gets the rest
            let textRowH: CGFloat = 56
            let optionsH = 2 * textRowH + gap
            let hasPrompt = q.promptStructureFile != nil || q.promptSVGFile != nil || q.promptSDFFile != nil
            VStack(spacing: gap) {
                if hasPrompt { prompt(q).frame(height: max(160, size.height - optionsH - gap)) } else { Spacer(minLength: 0) }
                optionGrid(q, columns: 2, cellHeight: textRowH)
                if !hasPrompt { Spacer(minLength: 0) }
            }
        }
    }

    @ViewBuilder private func prompt(_ q: Question) -> some View {
        if let file = q.promptStructureFile, let c = model.content {
            ZStack(alignment: .topTrailing) {
                MolViewer(fileURL: c.structureURL(file), format: "mmcif", contextURL: c.contextURL(for: file),
                          seed: q.orientationSeeds[0], style: model.viewerStyle, resetToken: resetToken)
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                    .accessibilityLabel("Interactive 3D structure. Drag to rotate, scroll to zoom.")
                Button { resetToken += 1 } label: { Image(systemName: "arrow.counterclockwise") }
                    .help("Reset orientation (R)").padding(8)
            }
        } else if q.promptSVGFile != nil || q.promptSDFFile != nil, let c = model.content {
            HStack(spacing: 12) {
                if let svg = q.promptSVGFile { SVGView(url: c.aminoAcidURL(svg)) }
                if let sdf = q.promptSDFFile {
                    VStack(spacing: 2) {
                        MolViewer(fileURL: c.aminoAcidURL(sdf), format: "sdf", seed: q.orientationSeeds[0],
                                  style: ViewerStyle(representation: "ball-and-stick", color: "element", dark: model.viewerStyle.dark),
                                  resetToken: resetToken)
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                        Text("3D: computed conformer of the neutral form").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }

    private func optionGrid(_ q: Question, columns: Int, cellHeight: CGFloat) -> some View {
        Grid(horizontalSpacing: 10, verticalSpacing: 10) {
            ForEach(0..<2, id: \.self) { row in
                GridRow {
                    ForEach(0..<columns, id: \.self) { col in
                        let i = row * columns + col
                        let opt = q.options[i]
                        Button { choose(i) } label: {
                            OptionCard(question: q, index: i, option: opt, chosen: chosen, seed: q.orientationSeeds[i + 1])
                                .frame(height: cellHeight)
                        }
                        .buttonStyle(.plain)
                        .disabled(chosen != nil)
                        .accessibilityLabel(q.item.optionsAreStructures ? "Option \(i + 1)" : "Option \(i + 1): \(opt.text)")
                    }
                }
            }
        }
    }

    private func footer(_ q: Question) -> some View {
        HStack {
            Button(showHint ? "Hide hint" : "Hint (H)") { showHint.toggle() }.disabled(chosen != nil)
            if let cid = q.item.correct.conceptID ?? Optional(q.item.conceptID) {
                Button(model.favorites.contains(cid) ? "Unfavorite (F)" : "Favorite (F)") { model.toggleFavorite(cid) }
                    .disabled(chosen == nil)
            }
            Spacer()
            Text("1-4 choose · Return confirm/next · Space next · R reset view · Esc end").font(.caption).foregroundStyle(.secondary)
            Spacer()
            Button(chosen == nil ? "Choose an answer" : (index + 1 < items.count ? "Next" : "Finish")) { advance() }
                .disabled(chosen == nil)
        }
    }

    private var summary: some View {
        VStack(spacing: 12) {
            Text("Session complete").font(.largeTitle)
            Text("\(correctCount) of \(answered) correct").font(.title2)
            Button("Back", action: onExit).keyboardShortcut(.defaultAction)
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func hint(_ q: Question) -> String {
        switch q.item.kind {
        case "structure_to_name", "name_to_structure":
            let t = model.content?.concepts[q.item.conceptID]?.type ?? ""
            return "This question is about a \(t.replacingOccurrences(of: "_", with: " ")). Compare helix and strand content, how sheets are arranged, and the overall shape."
        case "aa_to_pka": return "Carboxylates are near 4, imidazole near 6-7, thiol and phenol 8-10, amines about 10, guanidinium highest."
        case "codon_to_aa", "aa_to_codon": return "Standard genetic code (NCBI table 1), codons written 5' to 3' as RNA."
        case "seqmotif_pattern_to_name", "seqmotif_name_to_pattern":
            return "Notation: x = any residue, [ST] = S or T, {P} = not P, -COOH = C terminus."
        case "fundamentals_level": return "One chain's sequence, local backbone, whole-chain fold, or several chains?"
        default: return "Think about the side chain: size, charge, polarity, aromatic rings, sulfur."
        }
    }

    private func load() {
        guard index < items.count, let c = model.content else { question = nil; return }
        var rng = SystemRandomNumberGenerator()
        do {
            question = try QuestionFactory.make(items[index], content: c, using: &rng)
            chosen = nil
            showHint = false
            started = Date()
        } catch {
            // a pool can be exhausted by the no-repeated-entry rule; skip, do not stop
            NSLog("ProteinQuiz: skipped item %@: %@", items[index].id, String(describing: error))
            index += 1
            load()
        }
    }

    private func choose(_ i: Int) {
        guard let q = question, chosen == nil else { return }
        chosen = i
        answered += 1
        if i == q.correctIndex { correctCount += 1 }
        try? model.progress?.record(question: q, chosenIndex: i, responseSeconds: Date().timeIntervalSince(started))
        model.revision += 1
    }

    private func advance() {
        guard chosen != nil else { return }
        index += 1
        if index >= items.count { question = nil } else { load() }
    }

    private func advanceOrConfirm() { if chosen != nil { advance() } }

    private func handleKey(_ s: String) -> KeyPress.Result {
        switch s {
        case "1", "2", "3", "4": choose(Int(s)! - 1)
        case "h": if chosen == nil { showHint.toggle() }
        case "r": resetToken += 1
        case "f": if chosen != nil, let q = question { model.toggleFavorite(q.item.correct.conceptID ?? q.item.conceptID) }
        case " ": advance()
        default: return .ignored
        }
        return .handled
    }
}

/// One answer card: text, an amino acid drawing, or a 3D structure (identical styling for all).
struct OptionCard: View {
    @Environment(AppModel.self) private var model
    let question: Question
    let index: Int
    let option: AnswerOption
    let chosen: Int?
    let seed: Int

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .top) {
                Text("\(index + 1)").font(.headline.monospacedDigit())
                    .frame(width: 24, height: 24).background(Circle().fill(.quaternary))
                if !question.item.optionsAreStructures || chosen != nil {
                    Text(option.text).font(.body).lineLimit(2).minimumScaleFactor(0.75)
                        .frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    Spacer()
                }
                if let chosen {
                    if index == question.correctIndex { Image(systemName: "checkmark.circle.fill").foregroundStyle(.green) }
                    else if index == chosen { Image(systemName: "xmark.circle.fill").foregroundStyle(.red) }
                }
            }
            if let file = option.structureFile, let c = model.content {
                MolViewer(fileURL: c.structureURL(file), format: "mmcif", contextURL: c.contextURL(for: file),
                          seed: seed, style: model.viewerStyle)
                    .frame(maxHeight: .infinity).clipShape(RoundedRectangle(cornerRadius: 6))
            } else if let svg = option.svgFile, let c = model.content {
                SVGView(url: c.aminoAcidURL(svg)).frame(maxHeight: .infinity)
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 10).fill(Color(nsColor: .controlBackgroundColor)))
        .overlay(RoundedRectangle(cornerRadius: 10).stroke(border, lineWidth: 2))
        .contentShape(Rectangle())
    }

    private var border: Color {
        guard let chosen else { return Color.secondary.opacity(0.25) }
        if index == question.correctIndex { return .green }
        if index == chosen { return .red }
        return Color.secondary.opacity(0.25)
    }
}

/// Displays a bundled SVG drawing (macOS renders SVG through NSImage).
struct SVGView: View {
    let url: URL
    var body: some View {
        if let img = NSImage(contentsOf: url) {
            Image(nsImage: img).resizable().scaledToFit().background(Color.white).clipShape(RoundedRectangle(cornerRadius: 6))
        } else {
            Text("Drawing unavailable").foregroundStyle(.secondary)
        }
    }
}
