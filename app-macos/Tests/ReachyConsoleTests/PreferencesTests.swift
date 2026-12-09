import AppKit
import SwiftUI
import Testing
@testable import ReachyConsole

@Suite("Preferences and monitor")
struct PreferencesTests {
    @Test @MainActor func translationsIncludeCatalogAndInterpolation() throws {
        let en = ConsolePreferences.Language.en.locale
        let zh = ConsolePreferences.Language.zh.locale
        #expect(en.ui("设备概览") == "Overview")
        #expect(en.ui("小瑞字幕") == "Reachy captions")
        #expect(en.message("字体不可用：\("Example")") == "Font unavailable: Example")
        #expect(zh.ui("设备概览") == "设备概览")
        #expect(en.message("关键依赖 · \(4) 项") == "Key dependencies · 4")
        let catalog = try JSONDecoder().decode(SettingsCatalog.self, from: fixture("settings"))
        for item in catalog.items where item.label.unicodeScalars.contains(where: { (0x3400...0x9FFF).contains($0.value) }) {
            #expect(en.ui(item.label) != item.label, Comment(rawValue: item.env))
        }
    }

    @Test func conversationLatencyPairsOnlyTheFirstPCMAndDiscardsInterruptedTurns() {
        var latency = ConversationLatency()
        latency.apply("caption", at: 3)
        #expect(latency.milliseconds == nil)
        latency.apply("recognizing", at: 5)
        latency.apply("ready", at: 6)
        latency.apply("caption", at: 6.25)
        #expect(latency.milliseconds == 1250)
        latency.apply("caption", at: 9)
        #expect(latency.milliseconds == 1250)
        latency.apply("recognizing", at: 10)
        latency.apply("interrupted", at: 11)
        latency.apply("caption", at: 12)
        #expect(latency.milliseconds == 1250)
        let first = BridgeCounters(cpuSeconds: 1, uptimeSeconds: 4, peakResidentBytes: 120)
        let second = BridgeCounters(cpuSeconds: 4, uptimeSeconds: 6, peakResidentBytes: 140)
        #expect(second.cpuPercent(since: first) == 150)
        #expect(first.cpuPercent(since: second) == nil)
    }

    @Test func macCountersReadHostWithoutConnectingToRobot() throws {
        let snapshot = MacCounters.sample()
        #expect(try #require(snapshot.memoryBytes) > 0)
        #expect(snapshot.ticks?.count == 4)
    }

    @Test @MainActor func appearancePersistsAndEveryGlyphRenders() throws {
        let suite = "reachy.tests.\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        var preferences = ConsolePreferences()
        preferences.language = .en
        preferences.windowBlur = 0.84
        preferences.capture = true
        preferences.speed = 1.4
        preferences.motion = .drift
        preferences.glitch = true
        preferences.stripe = true
        preferences.displayMode = .vhs
        preferences.oledBlack = true
        preferences.mark = .dots
        preferences.listenTint = 0xFF8833
        preferences.accentRGB = 0xF05654
        preferences.transcriptTypefaces = .init(han: "STSong", latin: "Menlo-Regular")
        preferences.replyTypefaces = .init(han: "HiraginoSansGB-W3", latin: "Georgia")
        preferences.save(defaults)
        #expect(ConsolePreferences.load(defaults) == preferences)
        var captures = Set<Data>()
        for preset in ConsolePreferences.Mark.allCases {
            let image = try #require(ImageRenderer(content: StageGlyph(preset: preset, radius: 42, level: 0.5)
                .frame(width: 110, height: 110)).cgImage)
            let data = try #require(NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]))
            captures.insert(data)
        }
        #expect(ConsolePreferences.Mark.allCases.count == 80)
        #expect(captures.count == ConsolePreferences.Mark.allCases.count)
    }

    @Test @MainActor func continuousSliderBindingSnapsAndKeepsEndpoints() {
        #expect(abs(Binding<Double>.snap(0.0064, in: 0...0.1, step: 0.001) - 0.006) < 1e-9)
        #expect(abs(Binding<Double>.snap(0.874, in: 0.25...2.5, step: 0.05) - 0.85) < 1e-9)
        #expect(Binding<Double>.snap(1, in: 0...1, step: 0.01) == 1)
    }

    @Test func portRangesDoNotCreateThousandsOfAppKitTickMarks() throws {
        let catalog = try JSONDecoder().decode(SettingsCatalog.self, from: fixture("settings"))
        let musicPort = try #require(catalog.items.first { $0.env == "DRUM_DEBUG_PORT" })
        let daemonPort = try #require(catalog.items.first { $0.env == "REACHY_PORT" })
        let delay = try #require(catalog.items.first { $0.env == "MUSIC_AUDIO_DELAY_MS" })
        #expect(musicPort.sliderRange == nil && daemonPort.sliderRange == nil)
        #expect(delay.sliderRange == 0...5000 && delay.sliderStep == 50)
    }

    @Test(arguments: [Panel.appearance, Panel.monitor, Panel.settings, Panel.music, Panel.shortcuts]) @MainActor
    func englishPanelsRender(panel: Panel) throws {
        let model = AppModel(preferences: ConsolePreferences(language: .en))
        model.settings = try JSONDecoder().decode(SettingsCatalog.self, from: fixture("settings"))
        model.library = try JSONDecoder().decode(Library.self, from: fixture("library"))
        let frame = CGRect(x: 0, y: 0, width: 880, height: 640)
        let window = NSWindow(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
        let view = NSHostingView(rootView: ConsoleSurface(showSettings: .constant(true),
            selection: .constant(panel), fullScreen: false, reduceTransparency: true)
            .environment(model).frame(width: frame.width, height: frame.height))
        window.contentView = view
        view.layoutSubtreeIfNeeded()
        let bitmap = try #require(view.bitmapImageRepForCachingDisplay(in: view.bounds))
        view.cacheDisplay(in: view.bounds, to: bitmap)
        if let folder = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
            let key = model.preferences.language.locale.ui(panel.rawValue).lowercased()
            let path = URL(fileURLWithPath: folder).appendingPathComponent("console-en-\(key).png")
            try #require(bitmap.representation(using: .png, properties: [:])).write(to: path)
        }
    }
}

@testable import ReachyConsole
import CoreGraphics
import Testing

struct StageFrameRateTests {
    @Test(arguments: [(120.0, 60.0), (60.0, 60.0), (50.0, 50.0), (30.0, 30.0)])
    func refreshNeverExceedsSixty(maximum: Double, expected: Double) {
        let range = StageFrameDriver.Driver.frameRate(maximum: Float(maximum))
        #expect((range.preferred ?? range.maximum) == Float(expected))
        #expect(range.maximum == Float(expected))
    }

    @Test func slowPanelFallsBackToDefault() {
        let range = StageFrameDriver.Driver.frameRate(maximum: 24)
        #expect((range.preferred ?? range.maximum) == CAFrameRateRange.default.maximum)
    }
}
