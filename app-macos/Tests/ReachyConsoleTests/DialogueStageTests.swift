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

    @Test(arguments: [false, true]) @MainActor
    func consoleFontsShapeChineseLatinAndEmoji(medium: Bool) throws {
        #expect(ConsoleType.bundled)
        let font = try #require(ConsoleType.face(16, medium: medium))
        let key = NSAttributedString.Key(kCTFontAttributeName as String)
        let text = NSAttributedString(string: "小瑞 Reachy 27，。🎶", attributes: [key: font])
        let runs = try #require(CTLineGetGlyphRuns(CTLineCreateWithAttributedString(text)) as? [CTRun])
        let faces = runs.map { run in
            let used = (CTRunGetAttributes(run) as NSDictionary)[key.rawValue] as! CTFont
            let glyphs = CTRunGetGlyphCount(run)
            var buffer = [CGGlyph](repeating: 0, count: glyphs)
            CTRunGetGlyphs(run, CFRange(location: 0, length: glyphs), &buffer)
            #expect(buffer.allSatisfy { $0 != 0 })
            return CTFontCopyPostScriptName(used) as String
        }
        #expect(faces.contains(medium ? "LibreCaslonText-Bold" : "LibreCaslonText-Regular"))
        #expect(faces.contains(medium ? "Sarasa-UI-SC-SemiBold" : "Sarasa-UI-SC-Regular"))
        #expect(faces.contains("AppleColorEmoji"))
    }
}
