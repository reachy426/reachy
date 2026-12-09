import AppKit
import SwiftUI
import Testing
@testable import ReachyConsole

struct ReachyOffAppearanceTests {
    @Test func preferencesKeepSeparateProfilesAndMigrateExistingMark() throws {
        let encoder = JSONEncoder()
        let decoder = JSONDecoder()
        let data = try encoder.encode(ConsolePreferences(stageHaloStyle: .aurora, mark: .dots))
        var preferences = try decoder.decode(ConsolePreferences.self, from: data)
        #expect(preferences.glyph(reachyOff: false) == GlyphProfile(mark: .dots, halo: .aurora))
        #expect(preferences.glyph(reachyOff: true) == GlyphProfile(halo: .reachyOff))
        #expect(preferences.offRGB == 0x9B9CA1)
        preferences.offGlyph = GlyphProfile(mark: .catEye, motion: .drift, speed: 1.4,
                                             glitch: true, stripe: true, halo: .vector)
        preferences.offRGB = 0x818993
        preferences.onGlyph.mark = .twinEyes
        preferences.offLabel = .custom
        preferences.offLabelText = "  Mac only  "
        let restored = try decoder.decode(ConsolePreferences.self, from: encoder.encode(preferences))
        #expect(restored.glyph(reachyOff: false) == GlyphProfile(mark: .twinEyes, halo: .aurora))
        #expect(restored.glyph(reachyOff: true) == preferences.offGlyph)
        #expect(restored.offRGB == 0x818993)
        #expect(restored.offLabel.text(custom: restored.offLabelText) == "Mac only")
    }

    @Test func stageLabelSupportsPresetsCustomAndHidden() {
        #expect(OffStageLabel.notConnected.text(custom: "") == "Reachy Not Connected")
        #expect(OffStageLabel.absent.text(custom: "") == "Reachy Absent")
        #expect(OffStageLabel.custom.text(custom: "   ") == nil)
        #expect(OffStageLabel.custom.text(custom: String(repeating: "字", count: 120))?.count == 80)
        #expect(OffStageLabel.hidden.text(custom: "Mac only") == nil)
    }

    @Test @MainActor func idleStageShowsBrokenHaloUntilHardwareConnects() throws {
        let model = AppModel(preferences: .init(language: .en, mark: .circle,
                                                savedOffGlyph: GlyphProfile(mark: .almondEye, halo: .reachyOff)))
        model.session.active = true
        model.session.mode = "voice"
        func stage(_ seq: Int, _ value: String, replay: Bool = false) {
            model.apply(ServerEvent(seq: seq, t: 1, type: "stage", data: ["stage": .string(value)], replay: replay))
        }
        func render(_ name: String) throws -> NSBitmapImageRep {
            let view = ConsoleSurface(showSettings: .constant(false), selection: .constant(.overview),
                                      fullScreen: false, reduceTransparency: true)
                .environment(model)
                .frame(width: 880, height: 640)
            let image = try #require(ImageRenderer(content: view).cgImage)
            let bitmap = NSBitmapImageRep(cgImage: image)
            if let folder = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
                let png = try #require(bitmap.representation(using: .png, properties: [:]))
                try png.write(to: URL(fileURLWithPath: folder).appendingPathComponent("reachy-\(name).png"))
            }
            return bitmap
        }
        func pixel(_ image: NSBitmapImageRep, _ x: Int, _ y: Int) throws -> NSColor {
            try #require(image.colorAt(x: x, y: y)?.usingColorSpace(.sRGB))
        }

        stage(1, "connected", replay: true)
        stage(2, "session_ready")
        #expect(model.reachyOff && model.session.active)
        let off = try render("off")
        stage(3, "connected")
        #expect(!model.reachyOff && model.session.active)
        let on = try render("connected")
        let glow = try pixel(off, 440, 178).blueComponent
        let normal = try pixel(on, 440, 178).blueComponent
        let gap = try pixel(off, 537, 275).blueComponent
        #expect(glow > normal + 0.18 && glow > gap + 0.18)
        let offPupil = try pixel(off, 440, 275)
        let onCenter = try pixel(on, 440, 275)
        #expect(offPupil.redComponent > onCenter.redComponent + 0.25)
        #expect(abs(offPupil.blueComponent - offPupil.redComponent) < 0.06)
        stage(4, "hardware_error")
        #expect(model.reachyOff && model.session.active)
    }
}
