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

    enum Screen: String, CaseIterable, Sendable { case window, fullScreen, speaking, settings }

    @Test(arguments: Screen.allCases) @MainActor
    func consoleRendersWithReachyPalette(screen: Screen) throws {
        let speaking = screen == .speaking
        let fullScreen = screen == .fullScreen || speaking
        let model = AppModel()
        model.stage = "connected"
        model.connected = true
        model.session.active = speaking
        model.session.mode = speaking ? "voice" : nil
        if speaking {
            model.dialogue.apply("caption", text: "你好，我是小瑞。We can talk in English too.", level: 0.08)
        }
        let width: CGFloat = fullScreen ? 1280 : 880
        let height: CGFloat = fullScreen ? 956 : 640
        let view = ConsoleSurface(showSettings: .constant(screen == .settings),
                                  selection: .constant(.overview), fullScreen: fullScreen)
            .environment(model)
            .environment(\.colorScheme, .dark)
            .frame(width: width, height: height)
        let renderer = ImageRenderer(content: view)
        renderer.scale = 1
        let image = try #require(renderer.cgImage)
        #expect(image.width == Int(width) && image.height == Int(height))
        let rendered = NSBitmapImageRep(cgImage: image)
        let corner = try #require(rendered.colorAt(x: Int(width) - 24, y: Int(height) - 24)?.usingColorSpace(.sRGB))
        #expect(corner.redComponent > corner.greenComponent && corner.greenComponent > corner.blueComponent)
        if let directory = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
            let url = URL(fileURLWithPath: directory).appendingPathComponent("console-\(screen.rawValue).png")
            // ImageRenderer substitutes placeholders for AppKit-backed lists and scroll views.
            let bitmap = screen == .settings ? hostedBitmap(for: view, width: width, height: height) ?? rendered : rendered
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
