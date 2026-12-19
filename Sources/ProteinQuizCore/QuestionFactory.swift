import Foundation

/// SplitMix64: small, fast, seedable generator so that tests (and "replay this question")
/// are reproducible.
public struct SeededGenerator: RandomNumberGenerator, Sendable {
    private var state: UInt64
    public init(seed: UInt64) { state = seed }
    public mutating func next() -> UInt64 {
        state &+= 0x9E3779B97F4A7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9
        z = (z ^ (z >> 27)) &* 0x94D049BB133111EB
        return z ^ (z >> 31)
    }
}

/// One answer option as shown to the student.
public struct AnswerOption: Sendable, Hashable, Identifiable {
    public var id: String { text + (structureFile ?? "") + (svgFile ?? "") }
    public let text: String
    public let conceptID: String?
    public let structureFile: String?   // mmCIF in content/structures (name -> structure items)
    public let svgFile: String?         // amino acid drawing (aa name -> structure items)
}

/// A concrete four-option question instantiated from a QuestionItem.
public struct Question: Sendable, Identifiable {
    public let id: UUID
    public let item: QuestionItem
    public let options: [AnswerOption]          // exactly four
    public let correctIndex: Int
    public let promptStructureFile: String?     // mmCIF shown in the prompt
    public let promptSDFFile: String?           // amino acid 3D (SDF) shown in the prompt
    public let promptSVGFile: String?           // amino acid 2D drawing shown in the prompt
    public let orientationSeeds: [Int]          // one per viewer: prompt first, then options

    /// The scheduling key: concept AND direction (recognition and recall are tracked apart).
    public var cardKey: String { item.id }
}

public enum QuestionFactoryError: Error { case notEnoughDistractors(String) }

public enum QuestionFactory {
    /// Build a question. Throws only if the item cannot supply three distinct distractors,
    /// which the exporter's validation rules out; the check is repeated here on purpose.
    public static func make<G: RandomNumberGenerator>(_ item: QuestionItem, content: ContentStore,
                                                     using rng: inout G) throws -> Question {
        var options: [AnswerOption] = []
        var promptStructure: String?
        var promptSDF: String?
        var promptSVG: String?
        let correct: AnswerOption

        switch item.kind {
        case "structure_to_name":
            promptStructure = item.correct.repFiles?.randomElement(using: &rng)
            correct = AnswerOption(text: item.correct.text, conceptID: item.correct.conceptID, structureFile: nil, svgFile: nil)
            options = try pickDistinctTexts(item.distractors, count: 3, using: &rng, id: item.id).map {
                AnswerOption(text: $0.text, conceptID: $0.conceptID, structureFile: nil, svgFile: nil)
            }
        case "name_to_structure":
            correct = AnswerOption(text: item.correct.text, conceptID: item.correct.conceptID,
                                   structureFile: item.correct.repFiles?.randomElement(using: &rng), svgFile: nil)
            // three distinct distractor CONCEPTS, one random representative each
            var byConcept: [String: [QuestionItem.Option]] = [:]
            for d in item.distractors { byConcept[d.conceptID ?? d.text, default: []].append(d) }
            // no PDB entry may appear twice among the four structures
            func pdb(_ file: String?) -> String { content.representative(file: file ?? "")?.pdb ?? (file ?? "") }
            var usedPDB: Set<String> = [pdb(correct.structureFile)]
            for cid in byConcept.keys.sorted().shuffled(using: &rng) where options.count < 3 {
                if let d = byConcept[cid]!.shuffled(using: &rng).first(where: { !usedPDB.contains(pdb($0.repFile)) }) {
                    usedPDB.insert(pdb(d.repFile))
                    options.append(AnswerOption(text: d.text, conceptID: d.conceptID, structureFile: d.repFile, svgFile: nil))
                }
            }
            guard options.count == 3 else { throw QuestionFactoryError.notEnoughDistractors(item.id) }
        case "aa_name_to_structure":
            correct = AnswerOption(text: item.correct.text, conceptID: nil, structureFile: nil, svgFile: item.correct.svg)
            options = try pickDistinctTexts(item.distractors, count: 3, using: &rng, id: item.id).map {
                AnswerOption(text: $0.text, conceptID: nil, structureFile: nil, svgFile: $0.svg)
            }
        case "aa_to_codon":
            let ok = item.correctAny ?? [item.correct]
            correct = AnswerOption(text: ok.randomElement(using: &rng)!.text, conceptID: nil, structureFile: nil, svgFile: nil)
            options = try pickDistinctTexts(item.distractors, count: 3, using: &rng, id: item.id).map {
                AnswerOption(text: $0.text, conceptID: nil, structureFile: nil, svgFile: nil)
            }
        case "aa_most_hydrophobic":
            let values = item.values ?? [:]
            let gap = item.minGap ?? 1.0
            var chosen: (String, [String])?
            for name in values.keys.sorted().shuffled(using: &rng) {
                let lower = values.filter { $0.value <= values[name]! - gap }.keys.sorted()
                if lower.count >= 3 { chosen = (name, Array(lower.shuffled(using: &rng).prefix(3))); break }
            }
            guard let (best, others) = chosen else { throw QuestionFactoryError.notEnoughDistractors(item.id) }
            correct = AnswerOption(text: best, conceptID: nil, structureFile: nil, svgFile: nil)
            options = others.map { AnswerOption(text: $0, conceptID: nil, structureFile: nil, svgFile: nil) }
        default:
            correct = AnswerOption(text: item.correct.text, conceptID: item.correct.conceptID, structureFile: nil, svgFile: nil)
            options = try pickDistinctTexts(item.distractors, count: 3, using: &rng, id: item.id).map {
                AnswerOption(text: $0.text, conceptID: $0.conceptID, structureFile: nil, svgFile: nil)
            }
        }
        if let show = item.show {
            promptSVG = show.svg
            promptSDF = show.sdf
        }
        options.append(correct)
        options.shuffle(using: &rng)
        let correctIndex = options.firstIndex(of: correct)!
        let seeds = (0..<5).map { _ in Int(rng.next() % 1_000_000) }
        return Question(id: UUID(), item: item, options: options, correctIndex: correctIndex,
                        promptStructureFile: promptStructure, promptSDFFile: promptSDF, promptSVGFile: promptSVG,
                        orientationSeeds: seeds)
    }

    private static func pickDistinctTexts<G: RandomNumberGenerator>(_ pool: [QuestionItem.Option], count: Int,
                                                                   using rng: inout G, id: String) throws -> [QuestionItem.Option] {
        var seen = Set<String>()
        var out: [QuestionItem.Option] = []
        for o in pool.shuffled(using: &rng) where !seen.contains(o.text) {
            seen.insert(o.text)
            out.append(o)
            if out.count == count { return out }
        }
        throw QuestionFactoryError.notEnoughDistractors(id)
    }
}
