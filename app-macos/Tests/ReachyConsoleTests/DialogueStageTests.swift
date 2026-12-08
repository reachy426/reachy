import CoreText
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
        #expect(stage.transcript(at: start.addingTimeInterval(3.99)) == "你好")
        #expect(stage.transcript(at: start.addingTimeInterval(4)) == nil)
        stage.apply("listening")
        #expect(stage.transcript(at: start) == nil)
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
        model.apply(.init(seq: -1, t: 0, type: "socket", data: ["state": .string("disconnected")]))
        #expect(model.dialogue.caption == nil)
    }

    @Test @MainActor func customFontCoversChineseAndLatin() {
        #expect(ConsoleType.bundled)
        let font = CTFontCreateWithName("SourceHanSansCN-Regular" as CFString, 16, nil)
        let text = Array("小瑞 Reachy 27，。".utf16)
        var glyphs = [CGGlyph](repeating: 0, count: text.count)
        #expect(CTFontGetGlyphsForCharacters(font, text, &glyphs, text.count))
        #expect(glyphs.allSatisfy { $0 != 0 })
    }
}
