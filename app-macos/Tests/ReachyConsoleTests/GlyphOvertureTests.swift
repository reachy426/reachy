import AppKit
import SwiftUI
import Testing
@testable import ReachyConsole

struct GlyphOvertureTests {
    @Test @MainActor func everyMarkHasVisibleDistinctMotionThatResolvesToItself() throws {
        let size = CGSize(width: 270, height: 146)
        let radius = StartupRibbon.radius(in: size)
        let marks = ConsolePreferences.Mark.allCases
        let scores = marks.map(GlyphOvertureScore.forMark)
        for (index, score) in scores.enumerated() { #expect(!scores.prefix(index).contains(score)) }
        var previews = Set<Data>()
        for mark in marks {
            func render(_ time: Double) throws -> Data {
                try png(GlyphOverture(mark: mark, progress: time).frame(width: size.width, height: size.height))
            }
            let first = try render(0.22)
            let moving = try render(0.53)
            let final = try render(1)
            let steady = try png(StageGlyph(preset: mark, radius: radius)
                .frame(width: radius * 2.54, height: radius * 2.54)
                .frame(width: size.width, height: size.height))
            #expect(previews.insert(moving).inserted, Comment(rawValue: mark.rawValue))
            #expect(first != moving && moving != final, Comment(rawValue: mark.rawValue))
            // SwiftUI canvas symbols may antialias differently; compare a pixel-quantized silhouette.
            let assembled = try silhouette(final)
            let target = try silhouette(steady)
            #expect(assembled[2] > assembled[0] && assembled[3] > assembled[1])
            #expect(zip(assembled, target).allSatisfy { abs($0 - $1) <= 4 }, Comment(rawValue: mark.rawValue))
        }
    }

    @Test func robotSpeaksWithoutCaptionAndAcceptsLateCaptionWithoutResettingLevel() {
        var state = DialogueStageState()
        state.apply("speaking", level: 0.08)
        #expect(state.phase == .speaking && state.caption == nil && state.level > 0)
        state.apply("output", level: 0.12)
        let level = state.level
        state.apply("caption", text: "Received later")
        #expect(state.caption == "Received later" && state.level == level)
        state.apply("ready")
        #expect(state.phase == .ready && state.caption == nil)
    }

    @MainActor private func png(_ view: some View) throws -> Data {
        let image = try #require(ImageRenderer(content: view).cgImage)
        return try #require(NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]))
    }

    private func silhouette(_ data: Data) throws -> [Int] {
        let bitmap = try #require(NSBitmapImageRep(data: data))

        var bounds = [bitmap.pixelsWide, bitmap.pixelsHigh, -1, -1]
        for y in stride(from: 0, to: bitmap.pixelsHigh, by: 2) {
            for x in stride(from: 0, to: bitmap.pixelsWide, by: 2) where (bitmap.colorAt(x: x, y: y)?.alphaComponent ?? 0) > 0.18 {
                bounds = [min(bounds[0], x), min(bounds[1], y), max(bounds[2], x), max(bounds[3], y)]
            }
        }
        return bounds
    }
}
