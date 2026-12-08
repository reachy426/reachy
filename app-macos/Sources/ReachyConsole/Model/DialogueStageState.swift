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
    private(set) var caption: String?
    private(set) var heard: String?
    private(set) var heardUntil: Date?

    mutating func apply(_ event: String, text: String? = nil, level: Double = 0,
                        at time: Date = .now) {
        switch event {
        case "listening":
            self = .init()
            phase = .listening
        case "recognizing": phase = .recognizing
        case "thinking": phase = .thinking
        case "caption":
            guard let text, !text.isEmpty else { return }
            phase = .speaking
            caption = text
        case "transcript":
            heard = text
            heardUntil = time.addingTimeInterval(4)
            return
        case "ready": phase = .ready
        case "interrupted": self = .init()
        case "input": guard phase == .listening else { return }
        case "output": guard phase == .speaking else { return }
        default: return
        }
        if phase != .speaking { caption = nil }
        self.level = min(max(level.isFinite ? level * 5 : 0, 0), 1)
    }

    mutating func clearTranscript() {
        heard = nil
        heardUntil = nil
    }

    func transcript(at time: Date) -> String? {
        guard let heardUntil, time < heardUntil else { return nil }
        return heard
    }
}
