import AppKit
import SwiftUI
import Testing

@testable import ReachyConsole

@Suite("Stage customization")
struct StageCustomizationTests {
    @Test func cornerZonesAreSeparateAndMatchButtonPlacement() {
        let window = CGRect(x: 0, y: 0, width: 880, height: 640)
        #expect(StageCorner.lights.zone(in: window).contains(CGPoint(x: 28, y: 621)))
        #expect(StageCorner.settings.zone(in: window).contains(CGPoint(x: 846, y: 614)))
        #expect(!StageCorner.lights.zone(in: window).intersects(StageCorner.settings.zone(in: window)))
        #expect(!StageCorner.settings.zone(in: window).contains(CGPoint(x: 846, y: 34)))
    }

    @Test @MainActor func leavingDelaysHideAndReturningCancelsIt() async throws {
        #expect(WindowControlHover.ZoneView.hideDelay == .milliseconds(700))
        let hover = WindowControlHover.ZoneView()
        hover.delay = .milliseconds(30)
        hover.update(.lights, inside: true)
        hover.update(.settings, inside: true)
        let start = ContinuousClock.now
        let lights = try #require(hover.update(.lights, inside: false))
        let settings = try #require(hover.update(.settings, inside: false))
        #expect(hover.visible == [.lights, .settings])
        hover.update(.lights, inside: true)
        await lights.value
        await settings.value
        #expect(ContinuousClock.now - start >= hover.delay)
        #expect(hover.visible == [.lights])
        hover.stop()
        #expect(hover.visible.isEmpty)
    }

    @Test func mixedTypefacesPreserveGraphemesAndPunctuation() {
        let runs = DialogueTypeface.runs("你：Test café 12，𠮷👩🏽‍💻")
        #expect(runs.map(\.0) == ["你：", "Test café 12", "，𠮷", "👩🏽‍💻"])
        #expect(runs.map(\.1) == [.han, .latin, .han, .system])
    }

    @Test func legacyFontsStillLoadAndCanBeResetIndependently() throws {
        let old = ConsolePreferences(transcriptHanTypeface: .song, transcriptLatinTypeface: .menlo)
        var upgraded = try JSONDecoder().decode(ConsolePreferences.self, from: JSONEncoder().encode(old))
        #expect(upgraded.transcriptTypefaces == .init(han: "STSong", latin: "Menlo-Regular"))
        #expect(upgraded.replyTypefaces == .init())
        #expect(upgraded.transcriptSize == 10.5 && upgraded.replySize == 20.3)
        upgraded.replyTypefaces.latin = "Georgia"
        upgraded.transcriptSize = 15.5
        upgraded.replySize = 29
        upgraded.transcriptTypefaces.han = nil
        let reloaded = try JSONDecoder().decode(ConsolePreferences.self, from: JSONEncoder().encode(upgraded))
        #expect(reloaded.transcriptTypefaces == .init(latin: "Menlo-Regular", size: 15.5))
        #expect(reloaded.replyTypefaces == .init(latin: "Georgia", size: 29))
    }

    @Test @MainActor func installedFontsAreSearchableByDisplayAndPostScriptName() throws {
        let faces = InstalledFontPicker.Face.installed()
        let menlo = try #require(faces.first { $0.id == "Menlo-Regular" })
        #expect(menlo.matches(menlo.name))
        #expect(menlo.matches("menlo-regular"))
        #expect(!menlo.matches("reachy-no-such-font"))
        #expect(Set(faces.map(\.id)) == Set(NSFontManager.shared.availableFonts))
    }

    @Test @MainActor func eachSpeakerUsesItsOwnFontAndFallsBackWhenMissing() throws {
        func render(_ speaker: DialogueTypeface.Speaker, _ preferences: ConsolePreferences) throws -> Data {
            let view = DialogueTypeface(text: "Hello, Reachy!", speaker: speaker)
                .frame(width: 240, height: 60).environment(\.stageAppearance, preferences)
            let image = try #require(ImageRenderer(content: view).cgImage)
            return try #require(NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]))
        }
        var preferences = ConsolePreferences()
        let userDefault = try render(.user, preferences)
        let robotDefault = try render(.robot, preferences)
        preferences.transcriptTypefaces.latin = "Menlo-Regular"
        #expect(try render(.user, preferences) != userDefault)
        #expect(try render(.robot, preferences) == robotDefault)
        preferences.replyTypefaces.latin = "Georgia"
        #expect(try render(.robot, preferences) != robotDefault)
        preferences.replyTypefaces.latin = "Reachy-No-Such-Font"
        #expect(try render(.robot, preferences) == robotDefault)
        let userCustom = try render(.user, preferences)
        preferences.transcriptSize = 18
        #expect(try render(.user, preferences) != userCustom)
        #expect(try render(.robot, preferences) == robotDefault)
        let userLarger = try render(.user, preferences)
        preferences.replySize = 29
        #expect(try render(.robot, preferences) != robotDefault)
        #expect(try render(.user, preferences) == userLarger)
    }

    @Test(arguments: ConsolePreferences.Mark.allCases) @MainActor
    func allGlyphsRenderWithAConfigurableAccent(mark: ConsolePreferences.Mark) throws {
        func image(_ accent: UInt32?) throws -> Data {
            var preferences = ConsolePreferences()
            preferences.glyphAccent = accent
            let glyph = StageGlyph(preset: mark, radius: 38, level: 0.63, time: 0.5, pitch: 0.32, accent: 0.44)
                .frame(width: 92, height: 92)
                .environment(\.stageAppearance, preferences)
            let result = try #require(ImageRenderer(content: glyph).cgImage)
            return try #require(NSBitmapImageRep(cgImage: result).representation(using: .png, properties: [:]))
        }
        #expect(try image(nil) != image(0xF9895A))
    }

    @Test @MainActor func saveDesignContactSheetWhenRequested() throws {
        guard let directory = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] else { return }
        let marks = Array(ConsolePreferences.Mark.allCases.suffix(11))
        let sheet = LazyVGrid(columns: Array(repeating: GridItem(.fixed(140), spacing: 12), count: 4), spacing: 18) {
            ForEach(marks) { mark in
                VStack(spacing: 6) {
                    StageGlyph(preset: mark, radius: 39, level: 0.47, time: 0.6, pitch: 0.6, accent: 0.4)
                        .frame(width: 112, height: 96)
                    Text(mark.title).font(.system(size: 14)).foregroundStyle(ConsolePalette.ink)
                }
            }
        }
        .padding(18)
        .background(ConsolePalette.smoke)
        let image = try #require(ImageRenderer(content: sheet).cgImage)
        let data = try #require(NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]))
        try data.write(to: URL(fileURLWithPath: directory).appendingPathComponent("glyph-contact-sheet.png"))
    }
}
