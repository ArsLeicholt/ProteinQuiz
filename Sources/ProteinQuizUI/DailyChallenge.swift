import SwiftUI
import UserNotifications
import ProteinQuizCore

/// Ten mixed questions that are the same for everyone on a given day: the item selection is
/// seeded with the date (YYYYMMDD). Distractors and structures are still drawn at random.
enum DailyChallenge {
    static let length = 10

    static func seed(for date: Date) -> UInt64 {
        let c = Calendar.current.dateComponents([.year, .month, .day], from: date)
        return UInt64(c.year! * 10_000 + c.month! * 100 + c.day!)
    }

    static func items(_ content: ContentStore, date: Date) -> [QuestionItem] {
        var rng = SeededGenerator(seed: seed(for: date))
        let planner = SessionPlanner(modules: [], maxDifficulty: .advanced, length: length, mode: .targeted)
        return planner.plan(content, cards: [:], now: date, using: &rng)
    }

    static func dayKey(_ date: Date) -> String { String(seed(for: date)) }
}

struct DailyChallengeView: View {
    @Environment(AppModel.self) private var model
    @State private var session: [QuestionItem]?

    var body: some View {
        if let session {
            QuizSessionView(items: session) {
                try? model.progress?.setSetting("challenge.lastDone", DailyChallenge.dayKey(Date()))
                model.revision += 1
                self.session = nil
            }
        } else {
            let _ = model.revision
            let done = model.progress?.setting("challenge.lastDone") == DailyChallenge.dayKey(Date())
            VStack(spacing: 14) {
                Image(systemName: "sun.max").font(.system(size: 44)).foregroundStyle(.orange)
                Text("Daily Challenge").font(.largeTitle)
                Text("\(DailyChallenge.length) mixed questions from structures, domains and amino acids. "
                     + "The selection changes every day.").foregroundStyle(.secondary)
                if done { Label("Completed today", systemImage: "checkmark.seal.fill").foregroundStyle(.green) }
                Button(done ? "Play again" : "Start today's challenge") {
                    if let c = model.content { session = DailyChallenge.items(c, date: Date()) }
                }
                .keyboardShortcut(.defaultAction)
                Text("A daily reminder can be switched on in Settings.").font(.caption).foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }
}

/// Optional daily reminder (local notification only; nothing leaves the Mac). Off by default;
/// permission is requested only when the user switches the reminder on in Settings.
enum ReminderScheduler {
    static let identifier = "proteinquiz.daily-challenge"

    /// Returns false if the user does not allow notifications or scheduling fails.
    static func enable(hour: Int, minute: Int) async -> Bool {
        let center = UNUserNotificationCenter.current()
        guard (try? await center.requestAuthorization(options: [.alert, .sound])) == true else { return false }
        let content = UNMutableNotificationContent()
        content.title = "ProteinQuiz"
        content.body = "Today's Daily Challenge is ready: \(DailyChallenge.length) questions."
        content.sound = .default
        var when = DateComponents()
        when.hour = hour
        when.minute = minute
        let request = UNNotificationRequest(identifier: identifier, content: content,
                                            trigger: UNCalendarNotificationTrigger(dateMatching: when, repeats: true))
        center.removePendingNotificationRequests(withIdentifiers: [identifier])
        do { try await center.add(request); return true } catch { return false }
    }

    static func disable() {
        UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: [identifier])
    }
}

struct ReminderSettings: View {
    @Environment(AppModel.self) private var model
    @State private var enabled = false
    @State private var time = Calendar.current.date(from: DateComponents(hour: 18, minute: 0)) ?? Date()
    @State private var note = ""
    @State private var loaded = false

    var body: some View {
        Section("Daily challenge reminder") {
            Toggle("Remind me every day", isOn: $enabled)
            DatePicker("Time", selection: $time, displayedComponents: .hourAndMinute).disabled(!enabled)
            if !note.isEmpty { Text(note).font(.caption).foregroundStyle(.secondary) }
            Text("Off by default. macOS asks for permission to show notifications only when you switch this on.")
                .font(.caption).foregroundStyle(.secondary)
        }
        .onAppear(perform: load)
        .onChange(of: enabled) { if loaded { apply() } }
        .onChange(of: time) { if loaded && enabled { apply() } }
    }

    private func load() {
        enabled = model.progress?.setting("reminder.enabled") == "1"
        if let h = Int(model.progress?.setting("reminder.hour") ?? ""), let m = Int(model.progress?.setting("reminder.minute") ?? "") {
            time = Calendar.current.date(from: DateComponents(hour: h, minute: m)) ?? time
        }
        DispatchQueue.main.async { loaded = true }
    }

    private func apply() {
        let c = Calendar.current.dateComponents([.hour, .minute], from: time)
        try? model.progress?.setSetting("reminder.hour", String(c.hour ?? 18))
        try? model.progress?.setSetting("reminder.minute", String(c.minute ?? 0))
        if enabled {
            Task {
                let ok = await ReminderScheduler.enable(hour: c.hour ?? 18, minute: c.minute ?? 0)
                if ok {
                    try? model.progress?.setSetting("reminder.enabled", "1")
                    note = String(format: "Reminder set for %02d:%02d every day.", c.hour ?? 18, c.minute ?? 0)
                } else {
                    try? model.progress?.setSetting("reminder.enabled", "0")
                    enabled = false
                    note = "Notifications are not allowed for ProteinQuiz. You can allow them in System Settings > Notifications."
                }
            }
        } else {
            ReminderScheduler.disable()
            try? model.progress?.setSetting("reminder.enabled", "0")
            note = "Reminder off."
        }
    }
}
