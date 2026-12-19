import Foundation

/// One answered question.
public struct ReviewRecord: Codable, Sendable, Equatable {
    public let cardKey: String
    public let module: String
    public let conceptID: String
    public let date: Date
    public let correct: Bool
    public let responseSeconds: Double
    public let chosen: String
    public let answer: String
}

/// Everything the user can export and import.
public struct ProgressExport: Codable, Sendable {
    public var formatVersion = 1
    public var cards: [String: CardState]
    public var reviews: [ReviewRecord]
    public var favorites: [String]
    public var settings: [String: String]
}

/// Local learning progress in SQLite (Application Support). Nothing leaves the machine.
/// Schema version is kept in PRAGMA user_version; migrate() upgrades older files in place.
public final class ProgressStore: @unchecked Sendable {
    public static let schemaVersion = 1
    private let db: SQLiteDatabase
    private let scheduler: Scheduler
    public let url: URL

    public init(url: URL, scheduler: Scheduler = Scheduler()) throws {
        self.url = url
        self.scheduler = scheduler
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        db = try SQLiteDatabase(path: url.path, readOnly: false)
        try migrate()
    }

    private func migrate() throws {
        let v = (try db.query("PRAGMA user_version").first?["user_version"] as? Int64) ?? 0
        if v < 1 {
            try db.execute("""
                CREATE TABLE IF NOT EXISTS cards(key TEXT PRIMARY KEY, json TEXT NOT NULL)
                """)
            try db.execute("""
                CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY AUTOINCREMENT, card_key TEXT, module TEXT,
                  concept_id TEXT, date REAL, correct INTEGER, seconds REAL, chosen TEXT, answer TEXT)
                """)
            try db.execute("CREATE TABLE IF NOT EXISTS favorites(concept_id TEXT PRIMARY KEY)")
            try db.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)")
            try db.execute("PRAGMA user_version = 1")
        }
    }

    // MARK: cards
    public func card(_ key: String) -> CardState? {
        guard let s = (try? db.query("SELECT json FROM cards WHERE key = ?", [key]))?.first?["json"] as? String else { return nil }
        return try? JSONDecoder().decode(CardState.self, from: Data(s.utf8))
    }

    public func allCards() -> [String: CardState] {
        var out: [String: CardState] = [:]
        for r in (try? db.query("SELECT key, json FROM cards")) ?? [] {
            if let k = r["key"] as? String, let s = r["json"] as? String,
               let c = try? JSONDecoder().decode(CardState.self, from: Data(s.utf8)) { out[k] = c }
        }
        return out
    }

    @discardableResult
    public func record(question: Question, chosenIndex: Int, responseSeconds: Double, now: Date = Date()) throws -> CardState {
        let correct = chosenIndex == question.correctIndex
        let grade = Scheduler.grade(correct: correct, responseSeconds: responseSeconds)
        let new = scheduler.review(card(question.cardKey) ?? .new(now: now), grade: grade, now: now)
        let json = String(data: try JSONEncoder().encode(new), encoding: .utf8)!
        try db.execute("BEGIN IMMEDIATE")   // card and review row are written together or not at all
        do {
            try db.execute("INSERT OR REPLACE INTO cards(key, json) VALUES (?, ?)", [question.cardKey, json])
            try db.execute("INSERT INTO reviews(card_key, module, concept_id, date, correct, seconds, chosen, answer) VALUES (?,?,?,?,?,?,?,?)",
                           [question.cardKey, question.item.module, question.item.conceptID, now.timeIntervalSince1970,
                            correct, responseSeconds, question.options[chosenIndex].text,
                            question.options[question.correctIndex].text])
            try db.execute("COMMIT")
        } catch {
            try? db.execute("ROLLBACK")
            throw error
        }
        return new
    }

    public func reviews(limit: Int = 100_000) -> [ReviewRecord] {
        ((try? db.query("SELECT * FROM reviews ORDER BY date DESC LIMIT ?", [limit])) ?? []).map {
            ReviewRecord(cardKey: $0["card_key"] as? String ?? "", module: $0["module"] as? String ?? "",
                         conceptID: $0["concept_id"] as? String ?? "",
                         date: Date(timeIntervalSince1970: $0["date"] as? Double ?? 0),
                         correct: ($0["correct"] as? Int64 ?? 0) == 1, responseSeconds: $0["seconds"] as? Double ?? 0,
                         chosen: $0["chosen"] as? String ?? "", answer: $0["answer"] as? String ?? "")
        }
    }

    // MARK: favorites and settings
    public func favorites() -> Set<String> {
        Set(((try? db.query("SELECT concept_id FROM favorites")) ?? []).compactMap { $0["concept_id"] as? String })
    }
    public func setFavorite(_ id: String, _ on: Bool) throws {
        try db.execute(on ? "INSERT OR IGNORE INTO favorites VALUES (?)" : "DELETE FROM favorites WHERE concept_id = ?", [id])
    }
    public func setting(_ key: String) -> String? {
        (try? db.query("SELECT value FROM settings WHERE key = ?", [key]))?.first?["value"] as? String
    }
    public func setSetting(_ key: String, _ value: String) throws {
        try db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", [key, value])
    }

    // MARK: export / import / reset
    public func export() -> ProgressExport {
        var settings: [String: String] = [:]
        for r in (try? db.query("SELECT key, value FROM settings")) ?? [] {
            if let k = r["key"] as? String { settings[k] = r["value"] as? String }
        }
        return ProgressExport(cards: allCards(), reviews: reviews(), favorites: favorites().sorted(), settings: settings)
    }

    /// Replaces all progress with the imported data (in one transaction).
    public enum ImportError: Error { case unsupportedFormat(Int), invalidCard(String) }

    public func importProgress(_ p: ProgressExport) throws {
        guard p.formatVersion == 1 else { throw ImportError.unsupportedFormat(p.formatVersion) }
        for (k, c) in p.cards where !(c.stability >= 0 && (1...10).contains(c.difficulty) && c.reviews >= 0) {
            throw ImportError.invalidCard(k)
        }
        try db.execute("BEGIN IMMEDIATE")
        do {
            try resetTables()
            let enc = JSONEncoder()
            for (k, c) in p.cards {
                try db.execute("INSERT INTO cards VALUES (?, ?)", [k, String(data: try enc.encode(c), encoding: .utf8)!])
            }
            for r in p.reviews {
                try db.execute("INSERT INTO reviews(card_key, module, concept_id, date, correct, seconds, chosen, answer) VALUES (?,?,?,?,?,?,?,?)",
                               [r.cardKey, r.module, r.conceptID, r.date.timeIntervalSince1970, r.correct, r.responseSeconds, r.chosen, r.answer])
            }
            for f in p.favorites { try db.execute("INSERT INTO favorites VALUES (?)", [f]) }
            for (k, v) in p.settings { try db.execute("INSERT INTO settings VALUES (?, ?)", [k, v]) }
            try db.execute("COMMIT")
        } catch {
            try? db.execute("ROLLBACK")
            throw error
        }
    }

    public func resetAll() throws {
        try db.execute("BEGIN IMMEDIATE")
        try resetTables()
        try db.execute("COMMIT")
    }

    private func resetTables() throws {
        for t in ["cards", "reviews", "favorites", "settings"] { try db.execute("DELETE FROM \(t)") }
    }
}
