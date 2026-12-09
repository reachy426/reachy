import Foundation

nonisolated struct DialogueStageState: Equatable, Sendable {
    enum Phase: String, Sendable {
        case ready, listening, recognizing, thinking, speaking

        var label: String {
            switch self {
            case .ready: "等你开口"
            case .listening: "正在听你说"
            case .recognizing: "正在转录"
            case .thinking: "小瑞在想"
            case .speaking: "小瑞在说"
            }
        }
    }

    private(set) var phase: Phase = .ready
    private(set) var level: Double = 0
    private(set) var pitch: Double = 0
    private(set) var accent: Double = 0
    private(set) var cadence: Double = 0
    private var lastOnset: Date?
    private var cadenceEstimate = 0.0
    private(set) var caption: String?
    // A hard reset discards outgoing subtitle views, including an in-flight fade.
    private(set) var presentationID = UUID()
    private(set) var heard: String?
    private(set) var heardID = UUID()
    private(set) var heardEnergy = 0.0
    private(set) var heardEmotion = ""
    private(set) var heardAt: Date?
    private(set) var heardUntil: Date?
    private(set) var transcriptDimmed = false

    mutating func apply(_ event: String, text: String? = nil, level: Double = 0,
                        pitch: Double = 0, accent: Double? = nil, emotion: String? = nil, at time: Date = .now) {
        switch event {
        case "listening":
            self = .init()
            phase = .listening
        case "recognizing": phase = .recognizing
        case "thinking": phase = .thinking
        case "speaking", "caption":
            let reply = text.flatMap { $0.isEmpty ? nil : $0 }
            guard event == "speaking" || reply != nil else { return }
            let alreadySpeaking = phase == .speaking
            phase = .speaking
            caption = reply
            if transcript(at: time) != nil { transcriptDimmed = true }
            if alreadySpeaking && event == "caption" && level == 0 { return }
        case "transcript":
            guard let text = text?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return }
            heard = text
            heardID = UUID()
            transcriptDimmed = false
            heardEnergy = level.isFinite ? min(1, max(0, level)) : 0
            heardEmotion = emotion ?? ""
            heardAt = time
            let count = text.lazy.filter { !$0.isWhitespace }.prefix(47).count
            let duration = min(6, 2.5 + Double(max(0, count - 12)) * 0.1)
            heardUntil = time.addingTimeInterval(duration)
            return
        case "ready": phase = .ready
        case "interrupted": self = .init()
        case "input": guard phase == .listening else { return }
        case "output": guard phase == .speaking else { return }
        default: return
        }
        if phase != .speaking { caption = nil }
        let energy = min(max(level.isFinite ? level * 5 : 0, 0), 1)
        self.pitch = min(1, max(-1, pitch.isFinite ? pitch : 0))
        let attack = accent ?? max(0, energy - self.level) * 1.7
        let boundedAttack = min(1, max(0, attack.isFinite ? attack : 0))
        if event == "input" || event == "output" {
            updateCadence(energy: energy, attack: boundedAttack, at: time)
        } else {
            lastOnset = nil
            cadenceEstimate = 0
            cadence = 0
        }
        self.accent = boundedAttack
        self.level = energy
    }

    private mutating func updateCadence(energy: Double, attack: Double, at time: Date) {
        // A short refractory period separates accents; intervals estimate rhythm, not words per minute.
        let gap = lastOnset.map { time.timeIntervalSince($0) } ?? .infinity
        let timeout = 0.65
        let threshold = 0.18
        if gap >= timeout { cadenceEstimate = 0 }
        if energy >= 0.10, attack >= threshold, accent < threshold, gap >= 0.14 {
            if gap < timeout {
                let pace = min(1, max(0, (1 / gap - 2) / 4))
                cadenceEstimate += (pace - cadenceEstimate) * 0.55
            }
            lastOnset = time
            cadence = cadenceEstimate
        } else {
            cadence = cadenceEstimate * min(1, max(0, (timeout - gap) / 0.33))
        }
    }

    mutating func clearTranscript() {
        heard = nil
        heardAt = nil
        heardUntil = nil
        transcriptDimmed = false
    }

    func transcript(at time: Date) -> String? {
        guard let heardUntil, time < heardUntil else { return nil }
        return heard
    }
}
