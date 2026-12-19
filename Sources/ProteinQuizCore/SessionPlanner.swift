import Foundation

public enum Difficulty: Int, CaseIterable, Codable, Sendable, Identifiable {
    case beginner = 1, intermediate = 2, advanced = 3, expert = 4
    public var id: Int { rawValue }
    public var label: String {
        switch self {
        case .beginner: "Beginner"
        case .intermediate: "Intermediate"
        case .advanced: "Advanced"
        case .expert: "Expert"
        }
    }
}

public enum PracticeMode: String, CaseIterable, Codable, Sendable {
    case adaptive   // due reviews first, then weakest, then new
    case targeted   // only the chosen module and kinds, in random order
    case review     // only cards that are due
}

/// Chooses which question items a session contains. Every item carries its own distractor pool
/// of a single concept type, so Mixed Practice never combines types within one question.
public struct SessionPlanner: Sendable {
    public var modules: Set<String>          // empty = all modules (Mixed Practice)
    public var kinds: Set<String>            // empty = all kinds
    public var maxDifficulty: Difficulty
    public var length: Int?                  // nil = unlimited
    public var mode: PracticeMode

    public init(modules: Set<String>, kinds: Set<String> = [], maxDifficulty: Difficulty, length: Int?, mode: PracticeMode) {
        self.modules = modules
        self.kinds = kinds
        self.maxDifficulty = maxDifficulty
        self.length = length
        self.mode = mode
    }

    public func eligible(_ content: ContentStore) -> [QuestionItem] {
        content.items.filter {
            (modules.isEmpty || modules.contains($0.module)) && (kinds.isEmpty || kinds.contains($0.kind))
                && $0.difficulty <= maxDifficulty.rawValue
        }
    }

    public func plan<G: RandomNumberGenerator>(_ content: ContentStore, cards: [String: CardState], now: Date,
                                              using rng: inout G) -> [QuestionItem] {
        let pool = eligible(content)
        let n = length ?? 1000
        let due = pool.filter { cards[$0.id].map { $0.due <= now } ?? false }
            .sorted { cards[$0.id]!.due < cards[$1.id]!.due }
        switch mode {
        case .review:
            return Array(due.prefix(n))
        case .targeted:
            return Array(pool.shuffled(using: &rng).prefix(n))
        case .adaptive:
            let dueIDs = Set(due.map(\.id))
            let seen = pool.filter { cards[$0.id] != nil && !dueIDs.contains($0.id) }
            let weakest = seen.sorted { Scheduler.mastery(cards[$0.id]!, now: now) < Scheduler.mastery(cards[$1.id]!, now: now) }
            let fresh = pool.filter { cards[$0.id] == nil }.shuffled(using: &rng)
            var out: [QuestionItem] = []
            var ids = Set<String>()
            // due first; then alternate new and weak items so new material keeps arriving
            for it in due where out.count < n && ids.insert(it.id).inserted { out.append(it) }
            var wi = weakest.makeIterator(), fi = fresh.makeIterator()
            while out.count < n {
                var added = false
                if let f = fi.next(), ids.insert(f.id).inserted { out.append(f); added = true }
                if out.count < n, let w = wi.next(), ids.insert(w.id).inserted { out.append(w); added = true }
                if !added { break }
            }
            return out
        }
    }
}
