import AppKit
import Metal
import SwiftUI
import Testing

@testable import ReachyConsole

@Suite("Retro displays")
@MainActor
struct StageDisplayTests {
    @Test func compiledDisplayShaderIsBundled() throws {
        let device = try #require(MTLCreateSystemDefaultDevice())
        let library = try device.makeDefaultLibrary(bundle: ConsoleAssets.bundle)
        #expect(library.functionNames.contains("stageDisplay"))
    }

    @Test func displayModesRenderDifferently() throws {
        var frames = Set<Data>()
        let clock = StageFrameClock()
        clock.date = Date(timeIntervalSinceReferenceDate: 1.25)
        for mode in StageDisplayMode.allCases {
            let picture = ZStack {
                Color(hex: 0x1D2229)
                ZStack {
                    HaloArtwork(style: .comet, radius: 53, tint: Color(hex: 0x66B5FF), signal: HaloSignal(time: 1.15))
                    StageGlyph(preset: .fractured, radius: 50, level: 0.58)
                }
                .frame(width: 320, height: 320)
                .modifier(StageDisplayOptics(mode: mode))
                StageDisplaySurface(mode: mode)
            }
            .environment(\.stageClock, clock)
            .frame(width: 480, height: 320)
            let image = try #require(ImageRenderer(content: picture).cgImage)
            let bitmap = NSBitmapImageRep(cgImage: image)
            let glyphVisible = stride(from: 180, to: 300, by: 3).contains { x in
                stride(from: 100, to: 220, by: 3).contains { y in
                    let pixel = bitmap.colorAt(x: x, y: y)?.usingColorSpace(.sRGB)
                    return (pixel?.greenComponent ?? 0) > 0.40 || (pixel?.blueComponent ?? 0) > 0.40
                }
            }
            #expect(glyphVisible, Comment(rawValue: mode.rawValue))
            let png = try #require(bitmap.representation(using: .png, properties: [:]))
            #expect(frames.insert(png).inserted, Comment(rawValue: mode.rawValue))
            if let folder = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
                try png.write(to: URL(fileURLWithPath: folder).appendingPathComponent("display-\(mode.rawValue).png"))
            }
        }
    }
}
