import Foundation
import Testing
@testable import ProteinQuizCore

/// The exported content database; built by tools/pipeline/export_content.py.
/// Override with PROTEINQUIZ_CONTENT=/path/to/content.
func contentRoot() -> URL {
    if let p = ProcessInfo.processInfo.environment["PROTEINQUIZ_CONTENT"] { return URL(fileURLWithPath: p) }
    return URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("output/content")
}

let content: ContentStore = try! ContentStore(root: contentRoot())

@Test func contentLoads() {
    #expect(content.items.count > 400)
    #expect(content.aminoAcids.filter { $0.standard == 1 }.count == 20)
    #expect(content.concepts.count >= 70)
    #expect(content.representatives.values.allSatisfy { !$0.isEmpty })
}

@Test func everyItemYieldsFourDistinctOptionsWithOneCorrect() throws {
    var rng = SeededGenerator(seed: 18122068)
    for item in content.items {
        for _ in 0..<5 {
            let q = try QuestionFactory.make(item, content: content, using: &rng)
            #expect(q.options.count == 4, "\(item.id)")
            #expect(Set(q.options.map(\.text)).count == 4, "\(item.id) duplicate option text")
            #expect(q.options[q.correctIndex].text == item.correct.text
                    || item.correctAny?.contains { $0.text == q.options[q.correctIndex].text } == true
                    || item.kind == "aa_most_hydrophobic", "\(item.id)")
        }
    }
}

@Test func nameToStructureNeverRepeatsAnEntryOrConcept() throws {
    var rng = SeededGenerator(seed: 7)
    for item in content.items where item.kind == "name_to_structure" {
        for _ in 0..<10 {
            let q = try QuestionFactory.make(item, content: content, using: &rng)
            let pdbs = q.options.compactMap { content.representative(file: $0.structureFile ?? "")?.pdb }
            #expect(pdbs.count == 4 && Set(pdbs).count == 4, "\(item.id): \(pdbs)")
            #expect(Set(q.options.compactMap(\.conceptID)).count == 4, "\(item.id)")
            // a distractor structure must not satisfy the asked concept: its concept differs and is not confusable
            for o in q.options where o.conceptID != item.conceptID {
                #expect(!content.confusable.contains(Set([o.conceptID!, item.conceptID])))
            }
        }
    }
}

@Test func hydrophobicityQuestionHasAUniqueMaximum() throws {
    var rng = SeededGenerator(seed: 3)
    let item = content.items.first { $0.kind == "aa_most_hydrophobic" }!
    for _ in 0..<50 {
        let q = try QuestionFactory.make(item, content: content, using: &rng)
        let v = q.options.map { item.values![$0.text]! }
        let best = v[q.correctIndex]
        #expect(v.enumerated().allSatisfy { $0.offset == q.correctIndex || best - $0.element >= 1.0 })
    }
}

@Test func answerPositionIsRoughlyUniform() throws {
    var rng = SeededGenerator(seed: 11)
    var counts = [0, 0, 0, 0]
    let item = content.items.first { $0.kind == "structure_to_name" }!
    for _ in 0..<4000 { counts[try QuestionFactory.make(item, content: content, using: &rng).correctIndex] += 1 }
    #expect(counts.allSatisfy { $0 > 850 && $0 < 1150 }, "\(counts)")
}

@Test func schedulerGrowsOnSuccessAndShrinksOnFailure() {
    let s = Scheduler()
    let t0 = Date(timeIntervalSince1970: 0)
    var c = s.review(.new(now: t0), grade: .good, now: t0)
    #expect(c.stability == 2.0)
    let t1 = c.due
    let c2 = s.review(c, grade: .good, now: t1)
    #expect(c2.stability > c.stability)
    #expect(c2.due > t1)
    c = s.review(c2, grade: .again, now: c2.due)
    #expect(c.stability < c2.stability && c.lapses == 1)
    #expect(abs(Scheduler.retrievability(elapsedDays: 5, stability: 5) - 0.9) < 1e-9)
}

@Test func progressPersistsExportsImportsAndResets() throws {
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("proteinquiz-test-\(UUID())")
    defer { try? FileManager.default.removeItem(at: dir) }
    let url = dir.appendingPathComponent("progress.sqlite")
    var rng = SeededGenerator(seed: 1)
    let q = try QuestionFactory.make(content.items[0], content: content, using: &rng)
    do {
        let store = try ProgressStore(url: url)
        try store.record(question: q, chosenIndex: q.correctIndex, responseSeconds: 4)
        try store.setFavorite("fold_tim_barrel", true)
        try store.setSetting("dailyGoal", "20")
    }
    let reopened = try ProgressStore(url: url)            // persistence across "launches"
    #expect(reopened.card(q.cardKey)?.reviews == 1)
    #expect(reopened.favorites() == ["fold_tim_barrel"])
    let exported = reopened.export()
    let data = try JSONEncoder().encode(exported)
    try reopened.resetAll()
    #expect(reopened.allCards().isEmpty && reopened.reviews().isEmpty)
    try reopened.importProgress(try JSONDecoder().decode(ProgressExport.self, from: data))
    #expect(reopened.card(q.cardKey)?.reviews == 1)
    #expect(reopened.setting("dailyGoal") == "20")
}

@Test func plannerPutsDueCardsFirstAndRespectsFilters() {
    var rng = SeededGenerator(seed: 5)
    let now = Date()
    let target = content.items.first { $0.module == "domains" && $0.difficulty == 1 }!
    var due = CardState.new(now: now)
    due.reviews = 2
    due.stability = 1
    due.lastReview = now.addingTimeInterval(-86_400 * 3)
    due.due = now.addingTimeInterval(-3600)
    let p = SessionPlanner(modules: ["domains"], maxDifficulty: .beginner, length: 10, mode: .adaptive)
    let plan = p.plan(content, cards: [target.id: due], now: now, using: &rng)
    #expect(plan.first?.id == target.id)
    #expect(plan.allSatisfy { $0.module == "domains" && $0.difficulty <= 1 })
    #expect(Set(plan.map(\.id)).count == plan.count)
}
