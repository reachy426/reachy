import AppKit
import Testing
@testable import ReachyConsole

@Suite("Native glass and stage motion")
struct GlassOpticsTests {
    @Test func glassControlsKeepTheClearEndpointAndAccessibility() {
        let clear = GlassOptics(blur: 1, transparency: 1, reduceTransparency: false)
        #expect(clear.materialOpacity == 0 && clear.tintOpacity == 0)
        let solid = GlassOptics(blur: 1, transparency: 1, reduceTransparency: true)
        #expect(solid.materialOpacity == 0 && solid.tintOpacity == 1)
        let noBlur = GlassOptics(blur: 0, transparency: 0.6, reduceTransparency: false)
        let frosted = GlassOptics(blur: 1, transparency: 0.6, reduceTransparency: false)
        #expect(noBlur.materialOpacity == 0 && noBlur.tintOpacity == frosted.tintOpacity)
        #expect(frosted.materialOpacity > 0.6)
    }

    @Test @MainActor func backgroundUsesThePaiMaterialAndTracksWindowActivation() {
        let backdrop = WindowBackdrop.makeBackdrop()
        #expect(backdrop.material == .underWindowBackground)
        #expect(backdrop.blendingMode == .behindWindow)
        #expect(backdrop.state == .followsWindowActiveState)
    }

    @Test func motionStylesAreDistinctAndGlitchOnlyPulsesBriefly() {
        let idle = MarkPose(mode: .voice, phase: .ready, level: 0, time: 1)
        let speaking = MarkPose(mode: .voice, phase: .speaking, level: 1, time: 0.3)
        #expect(idle.yScale == 1)
        #expect(speaking.yScale > 1.20)
        #expect(MarkPose(mode: .breathe, phase: .ready, level: 0, time: 1).yScale != idle.yScale)
        #expect(MarkPose(mode: .drift, phase: .ready, level: 0, time: 1).x !=
                MarkPose(mode: .drift, phase: .ready, level: 0, time: 2).x)
        #expect(MarkPose.glitch(at: 0).amount == 0)
        #expect(MarkPose.glitch(at: 0.8).amount > 0.9)
    }
}
