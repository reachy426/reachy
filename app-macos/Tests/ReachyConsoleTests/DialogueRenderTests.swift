import AppKit
import AVFoundation
import Foundation
import SwiftUI
import Testing

@testable import ReachyConsole

@Suite("舞台资源与渲染")
struct DialogueRenderTests {
    @Test @MainActor func audioFixturesLoadWithoutModel() throws {
        for (file, _) in DialogueDemo.lines {
            let url = try #require(ConsoleAssets.bundle.url(forResource: file, withExtension: "wav", subdirectory: "Demo"))
            let player = try AVAudioPlayer(contentsOf: url)
            #expect((1...8).contains(player.duration))
            #expect(player.numberOfChannels == 1)
        }
    }

    @Test @MainActor func windowClearsItsNativeBackgroundAndKeepsControls() {
        let frame = CGRect(x: 0, y: 0, width: 880, height: 640)
        let window = NSWindow(contentRect: frame, styleMask: [.titled, .closable, .fullSizeContentView],
                              backing: .buffered, defer: false)
        let backdrop = BackdropSurface(frame: frame)
        window.contentView = backdrop
        let observer = FullScreenObserver.ObserverView()
        backdrop.addSubview(observer)
        #expect(!window.isOpaque)
        #expect(window.backgroundColor?.alphaComponent == 0)
        #expect(window.standardWindowButton(.closeButton) != nil)
        #expect(backdrop.hitTest(.zero) == nil)
    }

    @Test func haloDriftsInTwoAxesWithoutJumpingAtTheSeam() {
        let motion = HaloMotion.preview
        let frames = (0...6000).map { motion.frame(at: Double($0) / 50) }
        #expect(frames.allSatisfy { $0.width > 4.8 && $0.height > 4.4 })
        let steps = zip(frames, frames.dropFirst()).map { a, b in (b.x - a.x, b.y - a.y) }
        #expect(steps.allSatisfy { hypot($0.0, $0.1) < 0.045 })
        #expect(steps.contains { $0.0 > 0.006 } && steps.contains { $0.0 < -0.006 })
        #expect(steps.contains { $0.1 > 0.004 } && steps.contains { $0.1 < -0.004 })
    }

    @Test @MainActor func haloFramesKeepWideSoftCoverage() throws {
        for (index, seconds) in stride(from: 0.0, through: 4.0, by: 0.5).enumerated() {
            let frame = HaloMotion.preview.frame(at: seconds)
            let view = ZStack {
                ConsolePalette.smoke
                HaloLight(frame: frame, radius: 62, warm: true).opacity(0.8)
                StageGlyph(preset: .fractured, radius: 62, time: seconds).frame(width: 146, height: 146)
            }
            .frame(width: 360, height: 360)
            let image = try #require(ImageRenderer(content: view).cgImage)
            let bitmap = NSBitmapImageRep(cgImage: image)
            for point in [(108, 180), (252, 180), (180, 108), (180, 252)] {
                let sample = try #require(bitmap.colorAt(x: point.0, y: point.1)?.usingColorSpace(.sRGB))
                #expect(sample.redComponent - sample.blueComponent > 0.018)
            }
            if let directory = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
                let url = URL(fileURLWithPath: directory).appendingPathComponent("halo-flow-\(index).png")
                try #require(bitmap.representation(using: .png, properties: [:])).write(to: url)
            }
        }
    }

    @Test(arguments: ConsolePreferences.Mark.allCases.filter { $0.usesSharedPose || $0.category == .instrument }) @MainActor
    func originalGlyphsKeepTheirPitchAndLoudnessResponse(preset: ConsolePreferences.Mark) throws {
        func render(_ level: Double, _ pitch: Double) throws -> Data {
            let view = StageGlyph(preset: preset, radius: 53, level: level, time: 0.4,
                                  pitch: pitch, accent: level * 0.7)
                .frame(width: 145, height: 145)
            let image = try #require(ImageRenderer(content: view).cgImage)
            return try #require(NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]))
        }
        let idle = try render(0, 0)
        let low = try render(0.9, -0.8)
        let high = try render(0.9, 0.8)
        #expect(idle != low && low != high)
        if let directory = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
            try high.write(to: URL(fileURLWithPath: directory).appendingPathComponent("glyph-\(preset.rawValue).png"))
        }
    }

    @Test @MainActor func effectsAreSeparateAndReducedMotionSuppressesTears() throws {
        func render(_ glitch: Bool, _ stripe: Bool) throws -> Data {
            let view = StageGlyph(preset: .prism, radius: 52, level: 0.75)
                .modifier(StageEffects(radius: 52, time: 1.27, signal: 0.8, glitch: glitch, stripe: stripe, reduced: false))
                .frame(width: 142, height: 142)
            let image = try #require(ImageRenderer(content: view).cgImage)
            return try #require(NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]))
        }
        let normal = try render(false, false)
        #expect(try render(true, false) != normal)
        #expect(try render(false, true) != normal)
        #expect(StageEffects.strength(at: 1.27, signal: 0.8, reduced: true) == 0)
    }

    enum Screen: String, CaseIterable, Sendable {
        case startup, window, fullScreen, listening, speaking, settings, voiceSettings, musicSettings, appearance
    }

    @Test(arguments: Screen.allCases) @MainActor
    func consoleRendersWithReachyPalette(screen: Screen) throws {
        let speaking = screen == .speaking
        let listening = screen == .listening
        let panel: Panel? = switch screen {
        case .settings: .overview
        case .voiceSettings: .voice
        case .musicSettings: .music
        case .appearance: .appearance
        default: nil
        }
        let settings = panel != nil
        let fullScreen = screen == .fullScreen || speaking || listening
        let model = AppModel(preferences: .init())
        model.stage = "connected"
        model.connected = true
        if settings {
            model.settings = try JSONDecoder().decode(SettingsCatalog.self, from: fixture("settings"))
        }
        model.session.active = speaking || listening
        model.session.mode = model.session.active ? "voice" : nil
        if speaking {
            model.dialogue.apply("caption", text: "你好，我是小瑞。We can talk in English too.", level: 0.08)
        } else if listening {
            model.dialogue.apply("listening", level: 0.08)
        }
        let width: CGFloat = fullScreen ? 1280 : 880
        let height: CGFloat = fullScreen ? 956 : 640
        let view = Group {
            if screen == .startup {
                ZStack {
                    ConsoleGlass(reduceTransparency: true)
                    StartupRibbon(progress: 0.42).frame(width: width * 0.70, height: height * 0.38)
                        .position(x: width / 2, y: height * 0.43)
                }
            } else {
                ConsoleSurface(showSettings: .constant(settings),
                               selection: .constant(panel ?? .overview),
                               fullScreen: fullScreen, reduceTransparency: true)
            }
        }
        .environment(model)
        .frame(width: width, height: height)
        let renderer = ImageRenderer(content: view)
        renderer.scale = 1
        let image = try #require(renderer.cgImage)
        #expect(image.width == Int(width) && image.height == Int(height))
        let rendered = NSBitmapImageRep(cgImage: image)
        let corner = try #require(rendered.colorAt(x: Int(width) - 24, y: Int(height) - 24)?.usingColorSpace(.sRGB))
        #expect(corner.alphaComponent == 1 && corner.redComponent < 0.25 && corner.blueComponent < 0.27)
        if fullScreen {
            let sample = try #require(rendered.colorAt(x: Int(width * 0.50), y: Int(height * 0.52))?.usingColorSpace(.sRGB))
            if listening { #expect(sample.blueComponent - sample.redComponent > 0.02) }
            else if speaking { #expect(sample.redComponent - sample.blueComponent > 0.02) }
            else { #expect(abs(sample.blueComponent - sample.redComponent) < 0.08) }
        }
        if let directory = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
            let url = URL(fileURLWithPath: directory).appendingPathComponent("console-\(screen.rawValue).png")
            // ImageRenderer substitutes placeholders for AppKit-backed lists and scroll views.
            let bitmap = settings ? hostedBitmap(for: view, width: width, height: height) ?? rendered : rendered
            let png = try #require(bitmap.representation(using: .png, properties: [:]))
            try png.write(to: url)
        }
    }

    @Test @MainActor func transcriptLightReachesAcrossTheBottomAndFeathersUpward() throws {
        let view = ZStack {
            ConsolePalette.smoke
            TranscriptLamp(reduceMotion: true, start: nil)
                .frame(height: 220)
                .frame(maxHeight: .infinity, alignment: .bottom)
        }
        .frame(width: 880, height: 640)
        let image = try #require(ImageRenderer(content: view).cgImage)
        let bitmap = NSBitmapImageRep(cgImage: image)
        let top = try #require(bitmap.colorAt(x: 440, y: 400)?.usingColorSpace(.sRGB))
        let center = try #require(bitmap.colorAt(x: 440, y: 630)?.usingColorSpace(.sRGB))
        #expect(center.greenComponent > top.greenComponent + 0.10)
        for x in [12, 120, 760, 868] {
            let edge = try #require(bitmap.colorAt(x: x, y: 630)?.usingColorSpace(.sRGB))
            #expect(edge.greenComponent > top.greenComponent + 0.045)
        }
        if let directory = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
            let url = URL(fileURLWithPath: directory).appendingPathComponent("console-transcript-light.png")
            try #require(bitmap.representation(using: .png, properties: [:])).write(to: url)
        }
    }

    @MainActor private func hostedBitmap(for content: some View, width: CGFloat, height: CGFloat) -> NSBitmapImageRep? {
        let frame = CGRect(x: 0, y: 0, width: width, height: height)
        let window = NSWindow(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
        let view = NSHostingView(rootView: content)
        window.contentView = view
        view.layoutSubtreeIfNeeded()
        guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
        view.cacheDisplay(in: view.bounds, to: bitmap)
        return bitmap
    }
}
