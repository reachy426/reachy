import AppKit
import Foundation
import SwiftUI
import Testing
@testable import ReachyConsole

struct HaloRenderingTests {
    @Test func haloStylesStaySeparateAndRandomDoesNotRepeat() throws {
        let styles = HaloStyle.fixed
        #expect(styles.count == 9)
        #expect(Set(styles.flatMap(\.textures)).count == styles.flatMap(\.textures).count)
        var choice: HaloChoice?
        for _ in 0..<50 {
            let next = HaloChoice.next(for: .random, after: choice)
            #expect(styles.contains(next.style))
            #expect(next.style != choice?.style)
            choice = next
        }
        let game = HaloChoice.preview(.game)
        let next = HaloChoice.next(for: .game, after: game)
        #expect(next.style == .game && next.texture != game.texture)
        #expect(ConsolePreferences().haloStyle == .fog)
        let preferences = ConsolePreferences(stageHaloStyle: .classic)
        let decoded = try JSONDecoder().decode(ConsolePreferences.self, from: JSONEncoder().encode(preferences))
        #expect(decoded.haloStyle == .classic)
    }

    @Test @MainActor func allPresetsRenderVisiblyAndDifferently() throws {
        var captures = Set<Data>()
        for style in HaloStyle.fixed {
            for name in style.textures {
                let url = try #require(ConsoleAssets.bundle.url(forResource: name, withExtension: "png", subdirectory: "Halo"))
                let texture = try #require(NSBitmapImageRep(data: Data(contentsOf: url)))
                let center = texture.pixelsWide / 2
                for point in [(0, center), (texture.pixelsWide - 1, center), (center, 0), (center, texture.pixelsHigh - 1)] {
                    #expect(texture.colorAt(x: point.0, y: point.1)?.alphaComponent == 0, Comment(rawValue: name))
                }
                let frame = HaloMotion.preview.frame(at: 0.8, classic: style == .classic)
                let view = HaloLight(frame: frame, radius: 62, warm: true, choice: .init(style: style, texture: name))
                    .frame(width: 360, height: 360).background(ConsolePalette.smoke)
                let image = try #require(ImageRenderer(content: view).cgImage)
                let bitmap = NSBitmapImageRep(cgImage: image)
                let lit = stride(from: 32, to: 328, by: 8).contains { x in
                    stride(from: 32, to: 328, by: 8).contains { y in
                        (bitmap.colorAt(x: x, y: y)?.usingColorSpace(.sRGB)?.redComponent ?? 0) > 0.20
                    }
                }
                #expect(lit, Comment(rawValue: name))
                let png = try #require(bitmap.representation(using: .png, properties: [:]))
                #expect(captures.insert(png).inserted, Comment(rawValue: name))
                if let folder = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] {
                    try png.write(to: URL(fileURLWithPath: folder).appendingPathComponent("halo-\(name).png"))
                }
            }
        }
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

    @Test(.enabled(if: ProcessInfo.processInfo.environment["REACHY_BENCH_HALO"] == "1"))
    @MainActor func fullScreenHaloRasterCost() throws {
        let pixels = 1508
        let context = try #require(CGContext(data: nil, width: pixels, height: pixels, bitsPerComponent: 8,
            bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
        let region = CGRect(x: 0, y: 0, width: pixels, height: pixels)
        let times = try (0..<90).map { index in
            let view = HaloLight(frame: HaloMotion.preview.frame(at: Double(index) / 60),
                                 radius: 130, warm: true, tintRGB: 0xFFC263)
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
                #expect(bytes[pixels / 2 * context.bytesPerRow + pixels / 2 * 4 + 3] > 0)
            }
            return (Double(duration.seconds) * 1000) + (Double(duration.attoseconds) / 1e15)
        }.dropFirst(10).sorted()
        let median = times[times.count / 2].formatted(.number.precision(.fractionLength(2)))
        let p95 = times[95 * times.count / 100].formatted(.number.precision(.fractionLength(2)))
        print("Halo raster @2x: median \(median) ms, p95 \(p95) ms (offscreen, not display FPS)")
    }
}
