import Foundation
import Testing

@testable import ReachyConsole

@Suite("对话舞台")
struct DialogueStageTests {
    @Test func captionRequiresPlaybackAndEndsImmediately() {
        var stage = DialogueStageState()
        stage.apply("thinking")
        stage.apply("output", level: 1)
        #expect(stage.phase == .thinking && stage.caption == nil)
        stage.apply("caption", text: "你好，Reachy。", level: 0.13)
        #expect(stage.phase == .speaking && stage.caption == "你好，Reachy。")
        stage.apply("ready")
        #expect(stage.caption == nil && stage.level == 0)
    }

    @Test func transcriptExpiresAndIsClearedByNextSpeech() {
        var stage = DialogueStageState()
        let start = Date(timeIntervalSince1970: 10)
        stage.apply("transcript", text: "你好", at: start)
        #expect(stage.heardAt == start)
        #expect(stage.transcript(at: start.addingTimeInterval(2.49)) == "你好")
        #expect(stage.transcript(at: start.addingTimeInterval(2.5)) == nil)

        stage.apply("transcript", text: String(repeating: "请继续说。", count: 12), at: start)
        #expect(stage.transcript(at: start.addingTimeInterval(5.99)) != nil)
        #expect(stage.transcript(at: start.addingTimeInterval(6)) == nil)
        stage.apply("listening")
        #expect(stage.transcript(at: start) == nil && stage.heardAt == nil)
    }

    @Test func onlyAnAudibleReplyDimsTheLiveTranscript() {
        var state = DialogueStageState()
        let at = Date(timeIntervalSince1970: 10)
        state.apply("transcript", text: "小瑞", at: at)
        let until = state.heardUntil
        state.apply("thinking", at: at)
        state.apply("output", level: 1, at: at)
        #expect(!state.transcriptDimmed)
        state.apply("caption", text: "我在。", at: at.addingTimeInterval(1))
        #expect(state.transcriptDimmed && state.heardUntil == until)
        state.apply("ready", at: at.addingTimeInterval(2))
        #expect(state.transcriptDimmed && state.transcript(at: at.addingTimeInterval(2)) == "小瑞")
        state.apply("listening", at: at.addingTimeInterval(3))
        #expect(!state.transcriptDimmed && state.heard == nil)
        state.apply("transcript", text: "小瑞", at: at.addingTimeInterval(3))
        state.apply("caption", text: "迟到的回答", at: at.addingTimeInterval(6))
        #expect(!state.transcriptDimmed && state.transcript(at: at.addingTimeInterval(6)) == nil)
    }

    @Test @MainActor func microphoneAccentsDriveCadenceIndependentlyOfLoudness() {
        let model = AppModel()
        var sequence = 0
        func send(_ phase: String, at seconds: Double, level: Double = 0, accent: Double = 0) {
            sequence += 1
            model.apply(.init(seq: sequence, t: 100 + seconds, type: "dialogue", data: [
                "phase": .string(phase), "level": .number(level), "accent": .number(accent),
            ]))
        }
        send("listening", at: 0)
        send("input", at: 0.1, level: 0.12, accent: 0.8)
        send("input", at: 0.25, level: 0.12, accent: 0.8)
        #expect(model.dialogue.cadence == 0) // A held accent is not a second beat.
        send("input", at: 0.35, level: 0.12)
        send("input", at: 0.55, level: 0.12, accent: 0.8)
        let slow = model.dialogue.cadence
        let level = model.dialogue.level
        send("input", at: 0.63, level: 0.12)
        send("input", at: 0.73, level: 0.12, accent: 0.8)
        let fast = model.dialogue.cadence
        #expect(fast > slow + 0.3 && model.dialogue.level == level)
        send("input", at: 1.20)
        #expect(model.dialogue.cadence > 0 && model.dialogue.cadence < fast)
        send("input", at: 1.41)
        #expect(model.dialogue.cadence == 0)
        send("input", at: 1.51, level: 0.12, accent: 0.8)
        send("input", at: 1.59, level: 0.12)
        send("input", at: 1.69, level: 0.12, accent: 0.8)
        #expect(model.dialogue.cadence > 0.3)
        send("recognizing", at: 1.75)
        send("input", at: 1.89, level: 0.12, accent: 0.8)
        #expect(model.dialogue.cadence == 0 && model.dialogue.level == 0)
    }

    @Test @MainActor func oldAndReplayedCaptionsCannotReopenStage() {
        let model = AppModel()
        let cue: [String: JSONValue] = ["phase": .string("caption"), "text": .string("你好")]
        model.apply(.init(seq: 1, t: 0, type: "dialogue", data: cue, replay: true))
        #expect(model.dialogue.caption == nil)
        model.apply(.init(seq: 2, t: 0, type: "dialogue", data: cue))
        #expect(model.dialogue.caption == "你好")
        model.apply(.init(seq: 3, t: 0, type: "dialogue", data: ["phase": .string("interrupted")]))
        model.apply(.init(seq: 2, t: 0, type: "dialogue", data: cue))
        #expect(model.dialogue.caption == nil)
        model.apply(.init(seq: 4, t: 0, type: "dialogue", data: cue))
        model.clearLiveEvents()
        #expect(model.dialogue.caption == nil)
    }

    @Test func captionFadesAtSentenceEndButInterruptionDestroysPresentation() {
        var stage = DialogueStageState()
        let before = stage.presentationID
        stage.apply("caption", text: "你好")
        stage.apply("ready")
        #expect(stage.presentationID == before && stage.caption == nil)
        stage.apply("interrupted")
        #expect(stage.presentationID != before && stage.caption == nil)
    }

    @Test func transcriptLampBreathesWithoutBlinking() {
        #expect(TranscriptLamp.intensity(at: 0) > 0.25)
        #expect(TranscriptLamp.intensity(at: 1.6) > 0.9)
        #expect(abs(TranscriptLamp.intensity(at: 3.2) - TranscriptLamp.intensity(at: 0)) < 0.001)
    }
}
