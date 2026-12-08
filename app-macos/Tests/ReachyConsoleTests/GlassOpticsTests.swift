import AppKit
import CoreImage
import Testing
@testable import ReachyConsole

@Suite("Glass and stage motion")
struct GlassOpticsTests {
    @Test func everyBlurPercentChangesTheBackingWithoutADeadZone() {
        var preferences = ConsolePreferences(transparency: 0.62, glassBlur: 0.32)
        #expect(preferences.windowBlur == 0.62)
        var previous = 2.0
        for percent in 0...100 {
            preferences.windowBlur = Double(percent) / 100
            let state = GlassOptics(amount: preferences.windowBlur, reduceTransparency: false)
            #expect(abs(state.paperOpacity - Double(100 - percent) / 100) < 1e-9)
            #expect(state.paperOpacity < previous)
            #expect(state.backdrop(fullScreen: false, live: false, authorized: true) == (percent == 0 ? .none : .system))
            previous = state.paperOpacity
        }
        preferences.windowBlur = 1.5
        #expect(preferences.windowBlur == 1)
        preferences.windowBlur = -0.1
        #expect(preferences.windowBlur == 0)
    }

    @Test func liveUsesTheSamePaperAndHonorsPermissionAndFullScreen() {
        let fullBlur = GlassOptics(amount: 1, reduceTransparency: false)
        #expect(fullBlur.paperOpacity == 0)
        #expect(fullBlur.backdrop(fullScreen: false, live: true, authorized: true) == .live)
        #expect(fullBlur.backdrop(fullScreen: false, live: true, authorized: false) == .system)
        #expect(fullBlur.backdrop(fullScreen: true, live: true, authorized: true) == .none)
        let accessibility = GlassOptics(amount: 1, reduceTransparency: true)
        #expect(accessibility.paperOpacity == 1)
        #expect(accessibility.backdrop(fullScreen: false, live: true, authorized: true) == .none)
    }

    @Test func captureCoordinatesClipAndConvertToDisplayLocalTopLeft() throws {
        let region = try #require(GlassRegion(windowSurface: CGRect(x: 250, y: 640, width: 200, height: 340),
                                               display: CGRect(x: 300, y: 480, width: 600, height: 450), displayID: 1))
        #expect(region.source == CGRect(x: 0, y: 0, width: 150, height: 290))
        #expect(region.destination == CGRect(x: 50, y: 0, width: 150, height: 290))
        #expect(region.paddedSource(radius: 20) == CGRect(x: 0, y: 0, width: 190, height: 330))
    }

    @Test @MainActor func liveCaptureProvidesAnUntintedBlurredBackdrop() throws {
        let rgb = try #require(CGColorSpace(name: CGColorSpace.sRGB))
        let bitmap = try #require(CGContext(data: nil, width: 80, height: 64, bitsPerComponent: 8,
            bytesPerRow: 0, space: rgb, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
        for x in stride(from: 0, to: 80, by: 3) {
            bitmap.setFillColor((x / 3).isMultiple(of: 2) ? CGColor.white : CGColor.black)
            bitmap.fill(CGRect(x: x, y: 0, width: 3, height: 64))
        }
        let image = try #require(bitmap.makeImage())
        let context = CIContext(options: [.workingColorSpace: rgb])
        func contrast(_ radius: Double) throws -> Double {
            let output = try #require(GlassCapture.blur(image, radius: radius, context: context))
            let rendered = NSBitmapImageRep(cgImage: output)
            let light = try #require(rendered.colorAt(x: 37, y: 32)?.usingColorSpace(.sRGB))
            let dark = try #require(rendered.colorAt(x: 40, y: 32)?.usingColorSpace(.sRGB))
            #expect(light.alphaComponent == 1 && dark.alphaComponent == 1)
            #expect(abs(dark.redComponent - dark.greenComponent) < 0.01)
            return abs(light.greenComponent - dark.greenComponent)
        }
        #expect(try contrast(0) > 0.32)
        #expect(try contrast(40) < 0.07)
    }

    @Test @MainActor func nativeBackdropIsNotAlphaBlendedOrHitTestable() {
        let material = NativeGlass.Material(frame: CGRect(x: 0, y: 0, width: 80, height: 60))
        #expect(material.blendingMode == .behindWindow && material.material == .underWindowBackground)
        #expect(material.alphaValue == 1)
        #expect(material.hitTest(CGPoint(x: 40, y: 30)) == nil)
    }

    @Test func motionStylesAreDistinctAndGlitchOnlyPulsesBriefly() {
        let idle = MarkPose(mode: .voice, phase: .ready, level: 0, time: 1)
        let speaking = MarkPose(mode: .voice, phase: .speaking, level: 1, time: 0.3)
        #expect(idle.yScale == 1)
        #expect(speaking.yScale > 1.20)
        #expect(MarkPose(mode: .breathe, phase: .ready, level: 0, time: 1).yScale != idle.yScale)
        #expect(MarkPose(mode: .drift, phase: .ready, level: 0, time: 1).x !=
                MarkPose(mode: .drift, phase: .ready, level: 0, time: 2).x)
        #expect(StageEffects.strength(at: 0, signal: 0) == 0)
        #expect(StageEffects.strength(at: 1.27, signal: 0) > 0.6)
        #expect(StageEffects.strength(at: 2, signal: 0.9) > 0.75)
    }

    @Test(arguments: ConsolePreferences.MarkMotion.allCases)
    func glyphPathTurnsBothWaysWithoutJumping(mode: ConsolePreferences.MarkMotion) {
        func pose(_ time: Double, seed: UInt64 = 42, level: Double = 0.8) -> MarkPose {
            MarkPose(mode: mode, phase: .listening, level: level, time: time, pitch: 0.75, seed: seed)
        }
        let samples = (0...1200).map { pose(Double($0) / 60) }
        let turns = zip(samples, samples.dropFirst()).map { $1.degrees - $0.degrees }
        #expect(samples.contains { $0.degrees < -4 } && samples.contains { $0.degrees > 4 })
        #expect(turns.contains { $0 < -0.15 } && turns.contains { $0 > 0.15 })
        #expect(turns.allSatisfy { abs($0) < 6 })
        #expect(zip(samples, samples.dropFirst()).allSatisfy { hypot($1.x - $0.x, $1.y - $0.y) < 0.02 })
        #expect(samples.contains { $0.y < -0.01 } && samples.contains { $0.y > 0.01 })
        #expect(pose(1).degrees != pose(1, seed: 43).degrees)
        #expect(pose(1, level: 0.8).yScale > pose(1, level: 0.2).yScale)
    }

    @Test func changingGlyphSpeedPreservesItsPositionInTime() {
        let start = Date(timeIntervalSince1970: 100)
        let change = start.addingTimeInterval(4)
        var clock = MarkClock(anchor: start)
        let before = clock.time(at: change)
        clock.retime(to: 2, at: change)
        #expect(clock.time(at: change) == before)
        #expect(clock.time(at: change.addingTimeInterval(0.5)) == before + 1)
    }
}
