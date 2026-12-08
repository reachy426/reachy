import AppKit
import SwiftUI
import Testing

@testable import ReachyConsole

@Suite("Stage customization")
struct StageCustomizationTests {
    @Test func cornerZonesAreSeparateAndMatchButtonPlacement() {
        let window = CGRect(x: 0, y: 0, width: 880, height: 640)
        #expect(StageCorner.lights.zone(in: window).contains(CGPoint(x: 28, y: 621)))
        #expect(StageCorner.quick.zone(in: window).contains(CGPoint(x: 846, y: 606)))
        #expect(StageCorner.settings.zone(in: window).contains(CGPoint(x: 846, y: 34)))
        #expect(!StageCorner.quick.zone(in: window).intersects(StageCorner.settings.zone(in: window)))
        #expect(!StageCorner.settings.zone(in: window).contains(CGPoint(x: 440, y: 34)))
    }

    @Test @MainActor func leavingDelaysHideAndReturningCancelsIt() async throws {
        #expect(WindowControlHover.ZoneView.hideDelay == .milliseconds(700))
        let hover = WindowControlHover.ZoneView()
        hover.delay = .milliseconds(30)
        hover.update(.lights, inside: true)
        hover.update(.quick, inside: true)
        let start = ContinuousClock.now
        let lights = try #require(hover.update(.lights, inside: false))
        let quick = try #require(hover.update(.quick, inside: false))
        #expect(hover.visible == [.lights, .quick])
        hover.update(.lights, inside: true)
        await lights.value
        await quick.value
        #expect(ContinuousClock.now - start >= hover.delay)
        #expect(hover.visible == [.lights])
        hover.stop()
        #expect(hover.visible.isEmpty)
    }

    @Test func mixedTypefacesPreserveGraphemesAndPunctuation() {
        let runs = TranscriptTypeface.runs("你：Test café 12，𠮷👩🏽‍💻")
        #expect(runs.map(\.0) == ["你：", "Test café 12", "，𠮷", "👩🏽‍💻"])
        #expect(runs.map(\.1) == [.han, .latin, .han, .system])
        #expect(ConsolePreferences().hanTypeface == .system && ConsolePreferences().latinTypeface == .system)
        #expect(ConsolePreferences().quickControl == .crt)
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
