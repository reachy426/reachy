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

    @Test func everyModeIsReachableAndLocalized() {
        let grouped = StageDisplayMode.Family.allCases.flatMap(\.modes)
        #expect(grouped.count == 16)
        #expect(Set(grouped + [.none]) == Set(StageDisplayMode.allCases))
        let english = Locale(identifier: "en")
        for mode in grouped { #expect(english.stageEffect(mode.title) != mode.title) }
    }

    @Test func displayModesRenderDifferently() throws {
        var frames = Set<Data>()
        for mode in StageDisplayMode.allCases {
            let bitmap = try render(mode, at: 1.25)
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

    @Test(arguments: StageDisplayMode.allCases.filter(\.animates))
    func everyAnimatedModeChangesAcrossFrames(mode: StageDisplayMode) throws {
        let first = try pixels(render(mode, at: 1.25))
        #expect(try first != pixels(render(mode, at: 3.37)), Comment(rawValue: mode.rawValue))
    }

    @Test func tubeSweepTravelsWithTheRasterInsteadOfTearingSideways() throws {
        func tube(at time: Double) throws -> NSBitmapImageRep {
            let clock = StageFrameClock()
            clock.date = Date(timeIntervalSinceReferenceDate: time)
            let field = Color(white: 0.64).frame(width: 240, height: 180)
                .modifier(StageDisplayOptics(mode: .crt)).environment(\.stageClock, clock)
            return NSBitmapImageRep(cgImage: try #require(ImageRenderer(content: field).cgImage))
        }
        func sample(_ bitmap: NSBitmapImageRep, _ x: Int, _ y: Int) throws -> CGFloat {
            try #require(bitmap.colorAt(x: x, y: y)?.usingColorSpace(.sRGB)).greenComponent
        }
        let first = try tube(at: 0.45), second = try tube(at: 1.70)
        let differences = try (12..<168).map { y in try sample(first, 120, y) - sample(second, 120, y) }
        #expect((differences.max() ?? 0) > 0.05 && (differences.min() ?? 0) < -0.05)
        for y in [36, 74, 108, 142] {
            #expect(try abs(sample(first, 54, y) - sample(first, 180, y)) < 0.025)
        }
    }

    @Test func jellyUsesTheKickPastTheBeatEnvelopeAndFreezesWithReducedMotion() throws {
        let date = Date(timeIntervalSinceReferenceDate: 1.25)
        let kick = MusicStageBeat.Pulse(strength: 1, at: date.addingTimeInterval(-0.045), duration: 0.21)
        #expect(try pixels(render(.jelly, at: 1.25, kick: kick)) != pixels(render(.jelly, at: 1.25)))
        let wave = [0.04, 0.14, 0.26, 0.37].map { StageOpticsFrame.recoil(age: $0, strength: 1) }
        #expect(wave[0] > 0 && wave[1] < 0 && wave[2] > 0 && wave[3] < 0)
        #expect(abs(wave[3]) < abs(wave[1]))
        #expect(StageOpticsFrame.recoil(age: 0.49, strength: 1) == 0)
        #expect(StageOpticsFrame.resolve(mode: .jelly, at: date, reduceMotion: true, kick: kick, preview: true) == .still)
        #expect(StageOpticsFrame.resolve(mode: .crt, at: date, reduceMotion: true) == .still)
    }

    private func pixels(_ bitmap: NSBitmapImageRep) throws -> Data {
        try #require(bitmap.representation(using: .png, properties: [:]))
    }

    private func render(_ mode: StageDisplayMode, at time: Double, kick: MusicStageBeat.Pulse? = nil) throws -> NSBitmapImageRep {
        let clock = StageFrameClock()
        clock.date = Date(timeIntervalSinceReferenceDate: time)
        let picture = ZStack {
            Color(hex: 0x1D2229)
            ZStack {
                HaloArtwork(style: .comet, radius: 53, tint: Color(hex: 0x66B5FF), signal: HaloSignal(time: 1.15))
                StageGlyph(preset: .fractured, radius: 50, level: 0.58)
            }
            .frame(width: 320, height: 320)
            .modifier(StageDisplayOptics(mode: mode, kick: kick))
            StageDisplaySurface(mode: mode)
        }
        .environment(\.stageClock, clock)
        .frame(width: 480, height: 320)
        return NSBitmapImageRep(cgImage: try #require(ImageRenderer(content: picture).cgImage))
    }
}
