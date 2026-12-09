import AppKit
import SwiftUI
import Testing
@testable import ReachyConsole

struct GlyphCatalogTests {
    typealias Mark = ConsolePreferences.Mark

    @Test @MainActor func eightBalancedCategoriesCoverTheCatalogInBothLanguages() {
        let groups = Mark.Category.allCases
        let english = Locale(identifier: "en")
        #expect(groups.count == 8)
        #expect(groups.allSatisfy { $0.marks.count == 10 && english.ui($0.title) != $0.title })
        let marks = groups.flatMap(\.marks)
        #expect(marks.count == 80)
        #expect(Set(marks) == Set(Mark.allCases))
        #expect(marks.allSatisfy { english.ui($0.title) != $0.title })
        #expect(Array(Mark.Category.paired.marks.prefix(7)) == [
            .dots, .twinCapsules, .twinHollows, .twinCrescents, .twinPixels, .twinAsymmetry, .sleepCross,
        ])
        #expect(!Mark.sleepCross.hasIdleMotion && !Mark.sleepCross.usesSharedPose)
    }

    @Test(arguments: Mark.allCases.filter(\.hasIdleMotion)) @MainActor
    func eachAuthoredLoopChangesWithoutVoice(mark: Mark) throws {
        let rest = try render(mark, at: 0)
        let samples = [0.73, 1.64, 1.72, 1.89, 2.00, 2.22]
        #expect(try samples.contains { try render(mark, at: $0) != rest })
        #expect(!mark.usesSharedPose)
    }

    @Test @MainActor func heldPixelFramesAndOneShotCrossHaveDifferentTiming() throws {
        #expect(try render(.afterimage, at: 0.04) == render(.afterimage, at: 0.17))
        #expect(try render(.afterimage, at: 0.04) != render(.afterimage, at: 0.95))
        #expect(try render(.twinPixels, at: 0.50) == render(.twinPixels, at: 0.70))
        #expect(try render(.twinPixels, at: 0.50) != render(.twinPixels, at: 1.64))
        #expect(try render(.sleepCross, arrival: 0) != render(.sleepCross, arrival: 0.34))
        #expect(try render(.sleepCross, arrival: 0.34) != render(.sleepCross))
        #expect(try render(.sleepCross, arrival: 0.70) == render(.sleepCross))
        #expect(try render(.sleepCross, at: 8) == render(.sleepCross))
    }

    @Test(arguments: Mark.allCases.filter { !$0.usesSharedPose }) @MainActor
    func everyLocalGlyphRespondsToKickAtFixedClockWithoutVoice(mark: Mark) throws {
        let still = try render(mark, at: 0.32)
        let attacks = [0.038, 0.067, 0.115]
        #expect(try attacks.contains { age in
            try render(mark, at: 0.32, kick: GlyphKick(age: age, strength: 0.95), kickIndex: 1) != still
        })
    }

    @Test(arguments: Mark.Category.raster.marks) @MainActor
    func rasterAdvancesOnlyOnKicksAndDoesNotReverseDuringDecay(mark: Mark) throws {
        let exposures = try (0..<4).map { index in
            let frame = try render(mark, at: 0.14, kick: GlyphKick(age: 0.04, strength: 0.9), kickIndex: index)
            #expect(try render(mark, at: 2.19, kickIndex: index) == frame)
            return frame
        }
        for index in exposures.indices {
            #expect(exposures[index] != exposures[(index + 1) % exposures.count])
        }
    }

    @Test(arguments: [false, true]) @MainActor func selectedCrossesBecomeDashesAndReopen(off: Bool) throws {
        func height(_ image: NSBitmapImageRep, _ columns: Range<Int>) -> Int {
            (0..<image.pixelsHigh).filter { y in columns.contains { x in
                (image.colorAt(x: x, y: y)?.alphaComponent ?? 0) > 0.24
            } }.count
        }
        let rest = try bitmap(.sleepCross, off: off)
        let left = 0..<24, right = 24..<48
        for choice in MusicStageBeat.CrossWink.allCases {
            let kick = GlyphKick(age: 0.065, strength: 0.4, crossWink: choice)
            let blink = try bitmap(.sleepCross, kick: kick, off: off)
            let a = height(blink, left), b = height(blink, right)
            #expect(a > 0 && b > 0)
            if choice == .right { #expect(a == height(rest, left)) }
            else { #expect(a < height(rest, left)) }
            if choice == .left { #expect(b == height(rest, right)) }
            else { #expect(b < height(rest, right)) }
            #expect(try render(.sleepCross, kick: kick, off: off) == render(.sleepCross,
                kick: GlyphKick(age: 0.095, strength: 0.4, crossWink: choice), off: off))
            #expect(try render(.sleepCross, kick: GlyphKick(age: 0.22, strength: 0.4, crossWink: choice), off: off)
                == render(.sleepCross, off: off))
        }
    }

    @Test @MainActor func pixelBlinkHoldsItsShape() throws {
        let kick = GlyphKick(age: 0.064, strength: 1)
        for mark in [Mark.dotEye, .twinPixels] {
            let closed = try render(mark, at: 0.5, kick: kick)
            #expect(try closed != render(mark, at: 0.5))
            #expect(try closed == render(mark, at: 0.5, kick: GlyphKick(age: 0.071, strength: 1)))
            #expect(try render(mark, at: 0.5, kick: GlyphKick(age: 0.20, strength: 1)) == render(mark, at: 0.5))
        }
    }

    @Test @MainActor func thumbnailsHaveVisibleDistinctShapesAndCompactEyes() throws {
        var appearances = Set<Data>()
        for mark in Mark.allCases {
            let bitmap = try bitmap(mark)
            let pixels = (0..<48).flatMap { y in (0..<48).compactMap { x -> (Int, Int)? in
                (bitmap.colorAt(x: x, y: y)?.alphaComponent ?? 0) > 0.18 ? (x, y) : nil
            } }
            #expect(pixels.count >= 8, Comment(rawValue: mark.rawValue))
            if mark.isCompactEye {
                let xs = pixels.map { $0.0 }
                #expect((xs.max() ?? 0) - (xs.min() ?? 0) <= 23, Comment(rawValue: mark.rawValue))
            }
            let png = try #require(bitmap.representation(using: .png, properties: [:]))
            #expect(appearances.insert(png).inserted, Comment(rawValue: mark.rawValue))
        }
    }

    @Test @MainActor func exportGlyphAtlas() throws {
        guard let folder = ProcessInfo.processInfo.environment["REACHY_SNAPSHOTS"] else { return }
        let groups = Mark.Category.allCases
        let sheet = HStack(alignment: .top, spacing: 24) {
            column(Array(groups.prefix(4)))
            column(Array(groups.suffix(4)))
        }
        .foregroundStyle(ConsolePalette.ink)
        .padding(20)
        .background(ConsolePalette.smoke)
        let image = try #require(ImageRenderer(content: sheet).cgImage)
        let png = try #require(NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]))
        try png.write(to: URL(fileURLWithPath: folder).appendingPathComponent("stage-glyph-atlas.png"))
    }

    @MainActor private func column(_ groups: [Mark.Category]) -> some View {
        VStack(alignment: .leading, spacing: 20) {
            ForEach(groups) { category in
                Text(Locale(identifier: "en").ui(category.title)).font(.headline)
                LazyVGrid(columns: Array(repeating: GridItem(.fixed(86), spacing: 3), count: 5), spacing: 5) {
                    ForEach(category.marks) { mark in
                        VStack(spacing: 3) {
                            StageGlyph(preset: mark, radius: 20).frame(width: 48, height: 48)
                            Text(Locale(identifier: "en").ui(mark.title)).font(.caption2).lineLimit(1)
                        }
                        .frame(width: 86, height: 68)
                    }
                }
            }
        }
    }

    @MainActor private func bitmap(_ mark: Mark, at time: Double = 0, arrival: Double? = nil,
                                    kick: GlyphKick? = nil, kickIndex: Int? = nil, off: Bool = false) throws -> NSBitmapImageRep {
        let glyph = StageGlyph(preset: mark, radius: 20, time: time, reachyOff: off, arrival: arrival,
                               kick: kick, kickIndex: kickIndex).frame(width: 48, height: 48)
        return try NSBitmapImageRep(cgImage: #require(ImageRenderer(content: glyph).cgImage))
    }

    @MainActor private func render(_ mark: Mark, at time: Double = 0, arrival: Double? = nil,
                                    kick: GlyphKick? = nil, kickIndex: Int? = nil, off: Bool = false) throws -> Data {
        let bitmap = try bitmap(mark, at: time, arrival: arrival, kick: kick, kickIndex: kickIndex, off: off)
        return try #require(bitmap.representation(using: .png, properties: [:]))
    }
}
