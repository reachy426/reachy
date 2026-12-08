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

    @Test @MainActor func windowUsesFullSizeNativeGlassAndDesktopBlur() throws {
        let frame = CGRect(x: 0, y: 0, width: 880, height: 640)
        let window = NSWindow(contentRect: frame, styleMask: [.titled, .closable, .fullSizeContentView],
                              backing: .buffered, defer: false)
        let backdrop = WindowBackdrop.makeBackdrop()
        window.contentView = backdrop
        let observer = FullScreenObserver.ObserverView()
        backdrop.addSubview(observer)
        #expect(!window.isOpaque)
        #expect(window.backgroundColor?.alphaComponent == 0)
        #expect(window.standardWindowButton(.closeButton) != nil)
        #expect(backdrop.blendingMode == .behindWindow)
        #expect(backdrop.material == .hudWindow)
        #expect(backdrop.state == .active)
        if #available(macOS 26, *) {
            let glass = try #require(backdrop.subviews.first as? NSGlassEffectView)
            #expect(glass.style == .clear)
            #expect(glass.frame == backdrop.bounds)
            backdrop.setFrameSize(CGSize(width: 1280, height: 900))
            #expect(glass.frame == backdrop.bounds)
        }
    }

    @Test func haloMorphsAndBreathesWithoutLoopingAtTheOrbitPeriod() throws {
        let frames = (0...2400).map { HaloFlowFrame(seconds: Double($0) / 100, seed: 0.8) }
        #expect(abs(frames[800].orbit - frames[0].orbit - 2 * .pi) < 0.001)
        #expect(abs(frames[800].span - frames[0].span) > 0.12)
        let widths = frames.map { $0.section(0.65, radius: 60).halfWidth }
        #expect(try #require(widths.max()) - #require(widths.min()) > 8)
        let first = frames[0]
        #expect(first.section(0.65, radius: 60).halfWidth > 2 * first.section(0.10, radius: 60).halfWidth)
        #expect(first.section(0, radius: 60).halfWidth == 0)

        let brightness = frames.map(\.brightness)
        #expect(try #require(brightness.min()) > 0.17)
        #expect(try #require(brightness.max()) > 0.79)
        #expect(zip(brightness, brightness.dropFirst()).allSatisfy { abs($0 - $1) < 0.025 })
        let peaks = brightness.indices.dropFirst().dropLast().filter {
            brightness[$0] > brightness[$0 - 1] && brightness[$0] > brightness[$0 + 1] && brightness[$0] > 0.55
        }
        let periods = zip(peaks, peaks.dropFirst()).map { $1 - $0 }
        #expect(try #require(periods.max()) - #require(periods.min()) > 35)
    }

    @Test @MainActor func haloFramesRenderThroughTheBreathingTrough() throws {
        for (index, seconds) in [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0].enumerated() {
            let frame = HaloFlowFrame(seconds: seconds, seed: 0.8)
            let view = ZStack {
                ConsolePalette.smoke
                HaloLight(frame: frame, radius: 62, tint: ConsolePalette.accent).opacity(frame.brightness * 0.8)
                Circle().stroke(ConsolePalette.ink, lineWidth: 2).frame(width: 124, height: 124)
            }
            .frame(width: 290, height: 290)
            let image = try #require(ImageRenderer(content: view).cgImage)
            let bitmap = NSBitmapImageRep(cgImage: image)
            let shoulder = frame.section(0.65, radius: 80).point(center: CGPoint(x: 145, y: 145))
            let sample = try #require(bitmap.colorAt(x: Int(shoulder.x), y: Int(shoulder.y))?.usingColorSpace(.sRGB))
            #expect(sample.redComponent > sample.blueComponent)
            if let directory = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
                let url = URL(fileURLWithPath: directory).appendingPathComponent("halo-flow-\(index).png")
                try #require(bitmap.representation(using: .png, properties: [:])).write(to: url)
            }
        }
    }

    enum Screen: String, CaseIterable, Sendable { case startup, window, fullScreen, listening, speaking, settings, voiceSettings }

    @Test(arguments: Screen.allCases) @MainActor
    func consoleRendersWithReachyPalette(screen: Screen) throws {
        let speaking = screen == .speaking
        let listening = screen == .listening
        let settings = screen == .settings || screen == .voiceSettings
        let fullScreen = screen == .fullScreen || speaking || listening
        let model = AppModel()
        model.stage = "connected"
        model.connected = true
        if screen == .voiceSettings {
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
                               selection: .constant(screen == .voiceSettings ? .voice : .overview),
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
        #expect(corner.alphaComponent == 1 && corner.redComponent < 0.20 && corner.blueComponent < 0.20)
        if fullScreen {
            let sample = try #require(rendered.colorAt(x: Int(width * 0.55), y: Int(height * 0.556))?.usingColorSpace(.sRGB))
            if listening { #expect(sample.blueComponent - sample.redComponent > 0.02) }
            else if speaking { #expect(sample.redComponent - sample.blueComponent > 0.02) }
            else { #expect(max(sample.redComponent, sample.blueComponent) < 0.18) }
        }
        if let directory = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
            let url = URL(fileURLWithPath: directory).appendingPathComponent("console-\(screen.rawValue).png")
            // ImageRenderer substitutes placeholders for AppKit-backed lists and scroll views.
            let bitmap = settings ? hostedBitmap(for: view, width: width, height: height) ?? rendered : rendered
            let png = try #require(bitmap.representation(using: .png, properties: [:]))
            try png.write(to: url)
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
