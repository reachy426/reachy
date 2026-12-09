import Foundation

nonisolated struct MusicStageText: Equatable {
    var title: String?
    var line: String?
    var artwork: AlbumCover.Source? = nil
}

nonisolated struct MusicStageBeat {
    enum CrossWink: CaseIterable { case left, right, both }

    struct Pulse: Equatable {
        let strength: Double
        let at: Date
        let duration: TimeInterval
        var crossWink: CrossWink? = nil

        var end: Date { at.addingTimeInterval(duration) }

        func energy(at date: Date) -> Double {
            let age = date.timeIntervalSince(at)
            guard age >= 0, age < duration else { return 0 }
            let attack = 0.04
            let fade = age < attack ? age / attack : (duration - age) / (duration - attack)
            return strength * (age < attack ? fade : fade * fade)
        }
    }

    private(set) var kick: Pulse?
    private(set) var kickIndex: Int?
    private(set) var accent: Pulse?

    var end: Date? { [kick?.end, accent?.end].compactMap { $0 }.max() }

    mutating func apply(_ event: ServerEvent, chooseWink: () -> CrossWink = { CrossWink.allCases.randomElement() ?? .both }) {
        guard event.replay != true, event.t.isFinite else { return }
        if event.data["reset"]?.bool == true {
            self = .init()
            return
        }
        let at = Date(timeIntervalSince1970: event.t)
        guard abs(at.timeIntervalSinceNow) <= 1 else { return }
        func pulse(_ key: String, duration: TimeInterval) -> Pulse? {
            guard let value = event.data[key]?.double, value.isFinite, value > 0 else { return nil }
            return Pulse(strength: min(1, sqrt(value)), at: at, duration: duration)
        }
        if var next = pulse("kick", duration: 0.21) {
            next.crossWink = chooseWink()
            kick = next
            kickIndex = (kickIndex ?? -1) + 1
        }
        if let next = pulse("accent", duration: 0.36) { accent = next }
    }
}
