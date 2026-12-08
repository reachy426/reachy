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

    @Test func haloOrbitsAndBreathesIndependently() {
        let bottom = VoiceHaloPose(seconds: 0, radius: 60)
        let right = VoiceHaloPose(seconds: 2, radius: 60)
        let top = VoiceHaloPose(seconds: 4, radius: 60)
        let left = VoiceHaloPose(seconds: 6, radius: 60)
        let fullOrbit = VoiceHaloPose(seconds: 8, radius: 60)
        #expect(bottom.offset.height > 40 && top.offset.height < -40)
        #expect(right.offset.width > 50 && left.offset.width < -50)
        #expect(abs(fullOrbit.offset.height - bottom.offset.height) < 0.001)
        #expect(abs(fullOrbit.offset.width - bottom.offset.width) < 0.001)

        let dim = VoiceHaloPose(seconds: 2.3, radius: 60)
        #expect(dim.opacity > 0.25 && dim.opacity < 0.35)
        #expect(dim.scale < bottom.scale && top.opacity > dim.opacity)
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
