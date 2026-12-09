import AppKit
import SwiftUI
import Testing

@testable import ReachyConsole

struct CaptionMotionTests {
    @Test func defaultsKeepEachSpeakersOriginalTreatment() {
        let motion = CaptionMotion()
        #expect(motion.resolved(against: .originalLyric, reduceMotion: false) == .init(enter: .none, exit: .none))
        #expect(motion.resolved(against: .originalReply, reduceMotion: false) == .init(enter: .lift, exit: .fade))
        #expect(motion.resolved(against: .transcript(legacy: nil), reduceMotion: false) == .init(enter: .voice, exit: .fade))
        #expect(motion.resolved(against: .transcript(legacy: "off"), reduceMotion: false) == .init(enter: .none, exit: .fade))
        #expect(motion.resolved(against: .transcript(legacy: "random"), reduceMotion: false) == .init(enter: .random, exit: .fade))
    }

    @Test func effectsPersistAndResetIndependentlyOfTypefaceAndGlyph() throws {
        var prefs = ConsolePreferences()
        prefs.transcriptMotion = "random"
        prefs.transcriptSize = 16
        prefs.musicLyric.fonts.latin = "AvenirNext-Regular"
        prefs.offGlyph.mark = .sleepCross
        let prior = prefs
        prefs.transcriptCueMotion.enter = .wipe
        prefs.replyCueMotion.exit = .none
        prefs.lyricCueMotion = .init(enter: .lift, exit: .wipe)
        let saved = try JSONDecoder().decode(ConsolePreferences.self, from: JSONEncoder().encode(prefs))
        #expect(saved.transcriptCueMotion == .init(enter: .wipe))
        #expect(saved.replyCueMotion == .init(exit: .none))
        #expect(saved.lyricCueMotion == .init(enter: .lift, exit: .wipe))
        prefs = saved
        prefs.restoreCaptionDefaults()
        #expect(prefs == prior)
    }

    @Test func reducedMotionPreservesCutsAndReplacesMovementWithFade() {
        let motion = CaptionMotion(enter: .wipe, exit: .lift)
        #expect(motion.resolved(against: .originalReply, reduceMotion: true) == .init(enter: .fade, exit: .fade))
        #expect(CaptionMotion().resolved(against: .originalLyric, reduceMotion: true) == .originalLyric)
    }

    @Test @MainActor func wipeCropsWithoutResizingTheLine() throws {
        let view = Color.white.frame(width: 120, height: 16).modifier(CaptionReveal(progress: 0.25))
        let image = try #require(ImageRenderer(content: view).cgImage)
        let bitmap = NSBitmapImageRep(cgImage: image)
        #expect(image.width == 120 && image.height == 16)
        #expect((bitmap.colorAt(x: 10, y: 8)?.alphaComponent ?? 0) > 0.9)
        #expect((bitmap.colorAt(x: 55, y: 8)?.alphaComponent ?? 0) < 0.1)
    }
}
