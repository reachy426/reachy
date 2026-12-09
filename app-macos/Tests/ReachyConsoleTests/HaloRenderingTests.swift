import AppKit
import Foundation
import SwiftUI
import Testing
@testable import ReachyConsole

struct HaloRenderingTests {
    @Test func haloStylesStaySeparateAndRandomDoesNotRepeat() throws {
        let styles = HaloStyle.fixed
        #expect(styles.count == 41)
        for category in [HaloStyle.Category.fluid, .particles, .optics, .retro, .mechanical] {
            #expect(styles.filter { $0.category == category }.count == 6)
        }
        #expect(Set(styles.flatMap(\.textures)).count == styles.flatMap(\.textures).count)
        var choice: HaloChoice?
        for _ in 0..<50 {
            let next = HaloChoice.next(for: .random, after: choice)
            #expect(styles.contains(next.style))
            #expect(next.style != choice?.style)
            choice = next
        }
        let legacy = try JSONDecoder().decode(HaloStyle.self, from: Data("\"game\"".utf8))
        #expect(legacy == .gameVortex)
        for (style, texture) in [(HaloStyle.gameVortex, "game-vortex"), (.gameCut, "game-cut"), (.gameMagic, "game-magic")] {
            let choice = HaloChoice.preview(style)
            #expect(choice.texture == texture)
            #expect(HaloChoice.next(for: style, after: choice) == choice)
        }
        #expect(ConsolePreferences().haloStyle == .fog)
        let preferences = ConsolePreferences(stageHaloStyle: .classic)
        let decoded = try JSONDecoder().decode(ConsolePreferences.self, from: JSONEncoder().encode(preferences))
        #expect(decoded.haloStyle == .classic)
    }

    @Test @MainActor func allPresetsRenderVisiblyAndDifferently() throws {
        var captures = Set<Data>()
        for style in HaloStyle.fixed {
            for name in style.textures.isEmpty ? [""] : style.textures {
                let label = name.isEmpty ? style.rawValue : name
                if !name.isEmpty {
                    let url = try #require(ConsoleAssets.bundle.url(forResource: name, withExtension: "png", subdirectory: "Halo"))
                    let texture = try #require(NSBitmapImageRep(data: Data(contentsOf: url)))
                    let center = texture.pixelsWide / 2
                    for point in [(0, center), (texture.pixelsWide - 1, center), (center, 0), (center, texture.pixelsHigh - 1)] {
                        #expect(texture.colorAt(x: point.0, y: point.1)?.alphaComponent == 0, Comment(rawValue: label))
                    }
                }
                let choice = HaloChoice(style: style, texture: name)
                let bitmap = try render(choice, .still)
                let lit = stride(from: 24, to: 312, by: 4).contains { x in
                    stride(from: 24, to: 312, by: 4).contains { y in
                        (bitmap.colorAt(x: x, y: y)?.usingColorSpace(.sRGB)?.redComponent ?? 0) > 0.19
                    }
                }
                #expect(lit, Comment(rawValue: label))
                let png = try #require(bitmap.representation(using: .png, properties: [:]))
                #expect(captures.insert(png).inserted, Comment(rawValue: label))
                if let folder = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
                    try png.write(to: URL(fileURLWithPath: folder).appendingPathComponent("halo-\(label).png"))
                }
            }
        }
    }

    @Test @MainActor func newPresetsRespondToTimeAndAudioIndependently() throws {
        for style in HaloStyle.fixed where style.textures.isEmpty {
            let choice = HaloChoice.preview(style)
            let still = try render(choice, .still).tiffRepresentation
            let moving = try render(choice, HaloSignal(time: 1.43)).tiffRepresentation
            let stressed = try render(choice, HaloSignal(time: 1.43, level: 0.75, accent: 0.80, pulse: 0.68, steps: 3)).tiffRepresentation
            #expect(still != moving, Comment(rawValue: "Time: \(style)"))
            #expect(moving != stressed, Comment(rawValue: "Audio: \(style)"))
        }
    }

    @MainActor private func render(_ choice: HaloChoice, _ signal: HaloSignal) throws -> NSBitmapImageRep {
        let frame = HaloMotion.preview.frame(at: signal.time, classic: choice.style == .classic)
        let view = HaloLight(frame: frame, radius: 57, warm: true, choice: choice, signal: signal)
            .frame(width: 336, height: 336).background(ConsolePalette.smoke)
        return NSBitmapImageRep(cgImage: try #require(ImageRenderer(content: view).cgImage))
    }

    @Test @MainActor func fogMaskIsAsymmetricWithTransparentEdges() throws {
        let url = try #require(ConsoleAssets.bundle.url(forResource: "fog", withExtension: "png", subdirectory: "Halo"))
        let bitmap = try #require(NSBitmapImageRep(data: Data(contentsOf: url)))
        let mid = bitmap.pixelsWide / 2
        let last = bitmap.pixelsWide - 1
        for point in [(0, mid), (last, mid), (mid, 0), (mid, last)] {
            #expect(bitmap.colorAt(x: point.0, y: point.1)?.alphaComponent == 0)
        }
        let left = try #require(bitmap.colorAt(x: mid - 120, y: mid)).alphaComponent
        let right = try #require(bitmap.colorAt(x: mid + 120, y: mid)).alphaComponent
        #expect(abs(left - right) > 0.08)
    }

    @Test(.enabled(if: ProcessInfo.processInfo.environment["REACHY_BENCH_HALO"] == "1"),
          arguments: [HaloStyle.fog, .dither, .moire])
    @MainActor func fullScreenHaloRasterCost(style: HaloStyle) throws {
        let pixels = 1508
        let context = try #require(CGContext(data: nil, width: pixels, height: pixels, bitsPerComponent: 8,
            bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
        let region = CGRect(x: 0, y: 0, width: pixels, height: pixels)
        let times = try (0..<90).map { index in
            let time = Double(index) / 60
            let view = HaloLight(frame: HaloMotion.preview.frame(at: time), radius: 130, warm: true,
                                 choice: .preview(style), signal: HaloSignal(time: time, level: 0.5))
                .frame(width: 754, height: 754)
            let renderer = ImageRenderer(content: view)
            renderer.scale = 2
            let start = ContinuousClock.now
            let image = try #require(renderer.cgImage)
            context.clear(region)
            context.draw(image, in: region)
            let duration = start.duration(to: .now).components
            if index == 0 {
                let bytes = try #require(context.data).assumingMemoryBound(to: UInt8.self)
                #expect(stride(from: 0, to: pixels, by: 8).contains { y in
                    stride(from: 0, to: pixels, by: 8).contains { x in bytes[y * context.bytesPerRow + x * 4 + 3] > 8 }
                })
            }
            return (Double(duration.seconds) * 1000) + (Double(duration.attoseconds) / 1e15)
        }.dropFirst(10).sorted()
        let median = times[times.count / 2].formatted(.number.precision(.fractionLength(2)))
        let p95 = times[95 * times.count / 100].formatted(.number.precision(.fractionLength(2)))
        print("Halo \(style.rawValue) @2x: median \(median) ms, p95 \(p95) ms (offscreen, not display FPS)")
    }
}
