import Foundation

/// Memory state of one card (one question item = one concept in one direction).
public struct CardState: Codable, Sendable, Equatable {
    public var stability: Double      // days until recall probability falls to 90 %
    public var difficulty: Double     // 1 (easy) ... 10 (hard)
    public var due: Date
    public var reviews: Int
    public var lapses: Int
    public var lastReview: Date?

    public static func new(now: Date) -> CardState {
        CardState(stability: 0, difficulty: 5, due: now, reviews: 0, lapses: 0, lastReview: nil)
    }
}

/// Grade derived from correctness and response time.
public enum Grade: Int, Codable, Sendable { case again = 1, hard = 2, good = 3, easy = 4 }

/// Spaced-repetition scheduler INSPIRED BY FSRS (Free Spaced Repetition Scheduler); it is not an
/// implementation of FSRS and uses no fitted FSRS weights.
/// - Forgetting curve: R(t, S) = (1 + t / (9 S))^-1, so R = 0.9 when t = S (the FSRS-4 power curve).
/// - Success: S grows more when D is low, S is small and R was low (desirable difficulty).
/// - Failure: S shrinks to a fraction, lapses are counted, D rises.
/// - Next interval: the time at which R falls to the target retention (default 0.9), i.e. t = S.
public struct Scheduler: Sendable {
    public var targetRetention: Double = 0.9
    public var maximumInterval: Double = 365
    public init() {}

    public static func grade(correct: Bool, responseSeconds: Double) -> Grade {
        guard correct else { return .again }
        if responseSeconds < 6 { return .easy }
        if responseSeconds < 20 { return .good }
        return .hard
    }

    public static func retrievability(elapsedDays t: Double, stability s: Double) -> Double {
        guard s > 0 else { return 0 }
        return pow(1 + t / (9 * s), -1)
    }

    public func review(_ c: CardState, grade: Grade, now: Date) -> CardState {
        var n = c
        let elapsed = c.lastReview.map { max(0, now.timeIntervalSince($0) / 86_400) } ?? 0
        if c.reviews == 0 || c.stability == 0 {
            n.stability = [Grade.again: 0.2, .hard: 0.8, .good: 2.0, .easy: 5.0][grade]!
            n.difficulty = [Grade.again: 7.0, .hard: 6.0, .good: 5.0, .easy: 3.5][grade]!
            if grade == .again { n.lapses += 1 }
        } else {
            let r = Self.retrievability(elapsedDays: elapsed, stability: c.stability)
            let dDelta = [Grade.again: 1.0, .hard: 0.4, .good: -0.1, .easy: -0.6][grade]!
            n.difficulty = min(10, max(1, c.difficulty + dDelta))
            if grade == .again {
                n.stability = max(0.1, c.stability * 0.3)
                n.lapses += 1
            } else {
                let bonus = [Grade.hard: 0.6, .good: 1.0, .easy: 1.4][grade]!
                let growth = exp(1.2) * (11 - n.difficulty) / 10 * pow(c.stability, -0.15) * (exp((1 - r) * 1.5) - 1) * bonus
                n.stability = min(maximumInterval, c.stability * (1 + max(0.1, growth)))
            }
        }
        n.reviews += 1
        n.lastReview = now
        // interval at which R falls to the target retention: t = 9 S (1/R - 1)
        let interval = grade == .again ? 10.0 / 1440 : min(maximumInterval, 9 * n.stability * (1 / targetRetention - 1))
        n.due = now.addingTimeInterval(interval * 86_400)
        return n
    }

    /// Mastery in [0, 1]: current retrievability, damped for cards with few reviews.
    public static func mastery(_ c: CardState, now: Date) -> Double {
        guard c.reviews > 0, let last = c.lastReview else { return 0 }
        let r = retrievability(elapsedDays: now.timeIntervalSince(last) / 86_400, stability: c.stability)
        return r * min(1, Double(c.reviews) / 3)
    }
}
