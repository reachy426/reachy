import AppKit
import SwiftUI
import Testing

@testable import ReachyConsole

struct CaptionEffectsRenderingTests {
    @Test func lookProfilesRoundTripAndResetWithoutChangingFonts() throws {
        var prefs = ConsolePreferences()
        prefs.transcriptMotion = "random"
        prefs.transcriptTypefaces.han = "STSong"
        prefs.musicLyric.size = 18
        let prior = prefs
        prefs.captionLooks.transcript = .init(ink: .fine, border: .leading, drawBorder: true)
        prefs.captionLooks.reply = .init(ink: .neon, border: .corners)
        prefs.captionLooks.lyric = .init(ink: .hollow, border: .doubleLine)
        prefs.replyCueMotion = .init(enter: .typewriter, exit: .dissolve)
        let data = try JSONEncoder().encode(prefs)
        var loaded = try JSONDecoder().decode(ConsolePreferences.self, from: data)
        #expect(loaded == prefs)
        loaded.restoreCaptionDefaults()
        #expect(loaded == prior)
    }

    @Test @MainActor func reducedMotionKeepsCutAndSubstitutesForEveryAnimatedPreset() {
        let choices = CaptionEffect.Family.allCases.flatMap(\.effects)
        #expect(Set(choices).count == choices.count)
        let locale = Locale(identifier: "en")
        for effect in choices {
            #expect(effect.resolved(reduceMotion: true) == (effect == .none ? .none : .fade))
            #expect(locale.caption(effect.title) != effect.title)
        }
        for ink in CaptionInk.allCases { #expect(locale.caption(ink.title) != ink.title) }
        for border in CaptionBorder.allCases { #expect(locale.caption(border.title) != border.title) }
    }

    @Test func drawnFrameLeadsTheTextWithoutDelayingCuts() {
        let early = CaptionProgress(effect: .wipe, amount: 0.12, traceFrame: true)
        #expect(early.frame > 0 && early.text == 0)
        let middle = CaptionProgress(effect: .wipe, amount: 0.35, traceFrame: true)
        #expect(middle.frame == 1 && middle.text < 0.3)
        let cut = CaptionProgress(effect: .none, amount: 0, traceFrame: true)
        #expect(cut.frame == 0 && cut.text == 1)
    }

    @Test @MainActor func outlinedMixedScriptUsesRealContours() throws {
        let layout = CaptionGlyphLayout.resolve(.init(text: "你好 Reachy", han: nil, latin: "Menlo-Regular",
            pointSize: 21, size: CGSize(width: 290, height: 32), lines: 2, minimumScale: 0.74, medium: true))
        #expect(layout.glyphs.filter { $0.path?.isEmpty == false }.count >= 8)
        #expect(layout.count >= 8)
        let figures = try CaptionInk.allCases.map { try image(look: .init(ink: $0)) }
        #expect(Set(figures).count == figures.count)
    }

    @Test @MainActor func framePresetsAndTraceProduceDistinctInk() throws {
        let figures = try CaptionBorder.allCases.map { try image(look: .init(border: $0)) }
        #expect(Set(figures).count == figures.count)
        let look = CaptionLook(border: .corners, drawBorder: true)
        let traced = try image(look: look, motion: .init(amount: 0.20, traceFrame: true))
        #expect(try traced != image(look: look))
    }

    @Test(arguments: CaptionEffect.Family.allCases.flatMap(\.effects).filter { $0 != .original && $0 != .none })
    @MainActor func effectChangesPixelsAndReturnsToItsSettledFace(effect: CaptionEffect) throws {
        let look = CaptionLook(ink: .fine)
        let partial = try image(look: look, motion: .init(effect: effect, amount: 0.46))
        let done = try image(look: look, motion: .init(effect: effect, amount: 1))
        #expect(partial != done)
        #expect(try done == image(look: look))
    }

    @MainActor private func image(look: CaptionLook, motion: CaptionProgress = .init()) throws -> Data {
        let view = CaptionArtwork(text: "你好 Reachy · 晚风吹过", speaker: .robot, look: look)
            .lineLimit(2)
            .environment(\.captionProgress, motion)
            .frame(width: 320, height: 82)
        let result = try #require(ImageRenderer(content: view).cgImage)
        return try #require(NSBitmapImageRep(cgImage: result).representation(using: .png, properties: [:]))
    }
}
