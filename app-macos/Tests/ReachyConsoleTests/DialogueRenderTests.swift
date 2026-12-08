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

    @Test(arguments: [false, true]) @MainActor
    func stageRendersAtDifferentSizes(speaking: Bool) throws {
        let model = AppModel()
        model.stage = "connected"
        model.connected = true
        model.session.active = speaking
        model.session.mode = speaking ? "voice" : nil
        if speaking {
            model.dialogue.apply("caption", text: "你好，我是小瑞。We can talk in English too.", level: 0.08)
        }
        let width: CGFloat = speaking ? 720 : 930
        let height: CGFloat = speaking ? 600 : 705
        let view = DialogueStageView().environment(model)
            .environment(\.colorScheme, speaking ? .light : .dark)
            .frame(width: width, height: height)
        let renderer = ImageRenderer(content: view)
        renderer.scale = 1
        let image = try #require(renderer.cgImage)
        #expect(image.width == Int(width) && image.height == Int(height))
        if let directory = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
            let url = URL(fileURLWithPath: directory)
                .appendingPathComponent(speaking ? "dialogue-speaking.png" : "dialogue-idle.png")
            let png = try #require(NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]))
            try png.write(to: url)
        }
    }
}
