import AppKit
import CoreImage
import Testing
@testable import ReachyConsole

@Suite("Glass and stage motion")
struct GlassOpticsTests {
    @Test func glassControlsRespectEndpointsAndPermission() {
        func state(_ blur: Double, _ transparency: Double, reduce: Bool = false) -> GlassOptics {
            .init(blur: blur, transparency: transparency, tint: 0xCD4433,
                  captureEnabled: true, reduceTransparency: reduce)
        }
        #expect(state(1, 1).mode(authorized: true) == .clear)
        #expect(state(1, 1).radiusInPoints == 0 && state(1, 1).tintAmount == 0)
        #expect(state(1, 1, reduce: true).mode(authorized: true) == .solid)
        #expect(state(0, 0.5).mode(authorized: false) == .tinted)
        #expect(state(1, 0.5).mode(authorized: false) == .system)
        #expect(state(1, 0.5).mode(authorized: true) == .capture)
        #expect(state(1, 0.5).radiusInPoints == 80)
        #expect(state(0.5, 0.5).radiusInPoints == 40)
        #expect(state(1, 0).mode(authorized: true) == .solid)
    }

    @Test func nativeMixIsAdjustableAndFullyClearAtMaximumTransparency() {
        let clear = NativeGlassMix(blur: 1, transparency: 1)
        #expect(clear.material == 0 && clear.tint == 0)
        let tintOnly = NativeGlassMix(blur: 0, transparency: 0.5)
        #expect(tintOnly.material == 0 && tintOnly.tint == 0.5)
        let mixed = NativeGlassMix(blur: 0.5, transparency: 0.5)
        #expect(mixed.material == 0.5 && mixed.tint < tintOnly.tint)
        #expect(NativeGlassMix(blur: 0.5, transparency: 0.95).material < mixed.material)
    }

    @Test func captureCoordinatesClipAndConvertToDisplayLocalTopLeft() throws {
        let region = try #require(GlassRegion(windowSurface: CGRect(x: 250, y: 640, width: 200, height: 340),
                                               display: CGRect(x: 300, y: 480, width: 600, height: 450), displayID: 1))
        #expect(region.source == CGRect(x: 0, y: 0, width: 150, height: 290))
        #expect(region.destination == CGRect(x: 50, y: 0, width: 150, height: 290))
        #expect(region.paddedSource(radius: 20) == CGRect(x: 0, y: 0, width: 190, height: 330))
    }

    @Test @MainActor func capturedPixelsBlurAndTintInOneOpaqueFrame() throws {
        let rgb = try #require(CGColorSpace(name: CGColorSpace.sRGB))
        let bitmap = try #require(CGContext(data: nil, width: 80, height: 64, bitsPerComponent: 8,
            bytesPerRow: 0, space: rgb, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
        for x in stride(from: 0, to: 80, by: 3) {
            bitmap.setFillColor((x / 3).isMultiple(of: 2) ? CGColor.white : CGColor.black)
            bitmap.fill(CGRect(x: x, y: 0, width: 3, height: 64))
        }
        let image = try #require(bitmap.makeImage())
        let context = CIContext(options: [.workingColorSpace: rgb])
        func contrast(_ blur: Double) throws -> Double {
            let optics = GlassOptics(blur: blur, transparency: 0.62, tint: 0xDF3939,
                                    captureEnabled: true, reduceTransparency: false)
            let output = try #require(GlassCapture.composite(image, optics: optics, scale: 1, context: context))
            let rendered = NSBitmapImageRep(cgImage: output)
            let light = try #require(rendered.colorAt(x: 37, y: 32)?.usingColorSpace(.sRGB))
            let dark = try #require(rendered.colorAt(x: 40, y: 32)?.usingColorSpace(.sRGB))
            #expect(light.alphaComponent == 1 && dark.alphaComponent == 1)
            #expect(dark.redComponent > dark.greenComponent)
            return abs(light.greenComponent - dark.greenComponent)
        }
        #expect(try contrast(0) > 0.32)
        #expect(try contrast(1) < 0.07)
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
}
