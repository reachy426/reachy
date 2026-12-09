import Foundation

/// A direction and staging authored for each mark. The renderer always reveals the mark itself.
nonisolated struct GlyphOvertureScore: Equatable {
    enum Act { case shutter, pulse, ripple, orbit, fold, scan, bloom, drift, drop }
    let act: Act
    let count: Int
    let angle: Double
    let reach: Double

    init(_ act: Act, _ count: Int, _ angle: Double, _ reach: Double) {
        self.act = act
        self.count = count
        self.angle = angle
        self.reach = reach
    }

    static func forMark(_ mark: ConsolePreferences.Mark) -> Self {
        switch mark {
        case .dots: .init(.pulse, 2, 0, 1.05)
        case .twinCapsules: .init(.shutter, 2, 0, 1.36)
        case .twinHollows: .init(.ripple, 2, 0, 0.88)
        case .twinCrescents: .init(.orbit, 2, -32, 0.77)
        case .twinPixels: .init(.scan, 6, 90, 0.79)
        case .twinAsymmetry: .init(.fold, 3, 23, 1.01)
        case .sleepCross: .init(.drop, 2, 90, 1.05)
        case .twinEyes: .init(.shutter, 3, 0, 0.81)
        case .twinEclipse: .init(.orbit, 2, 34, 1.06)
        case .twinReeds: .init(.drift, 4, -12, 1.41)
        case .almondEye: .init(.shutter, 2, 90, 1.18)
        case .catEye: .init(.shutter, 2, 0, 1.12)
        case .irisEye: .init(.orbit, 7, 40, 0.84)
        case .scanEye: .init(.scan, 4, 0, 1.01)
        case .radarEye: .init(.orbit, 3, -135, 1.16)
        case .dotEye: .init(.scan, 8, 26, 0.93)
        case .crescentEye: .init(.orbit, 3, -48, 0.69)
        case .facetEye: .init(.fold, 4, -30, 0.95)
        case .lensEye: .init(.ripple, 4, 0, 1.01)
        case .eyePinhole: .init(.pulse, 3, 90, 0.65)
        case .fractured: .init(.orbit, 5, -90, 1.14)
        case .circle: .init(.orbit, 2, -90, 0.73)
        case .echo: .init(.ripple, 3, 0, 1.27)
        case .wave: .init(.scan, 4, 5, 1.42)
        case .ribbon: .init(.drift, 4, -14, 1.33)
        case .ink: .init(.bloom, 5, 35, 0.87)
        case .orbit: .init(.orbit, 3, 64, 1.39)
        case .prism: .init(.fold, 6, 30, 1.21)
        case .lattice: .init(.shutter, 7, 90, 1.21)
        case .spectrum: .init(.drop, 7, -90, 1.42)
        case .telegraph: .init(.scan, 7, 0, 1.33)
        case .needle: .init(.orbit, 3, -162, 1.29)
        case .shutter: .init(.orbit, 6, -25, 0.94)
        case .helix: .init(.drift, 6, 17, 1.13)
        case .arcTree: .init(.bloom, 6, -90, 0.96)
        case .magnetic: .init(.pulse, 6, 0, 1.21)
        case .shuttle: .init(.drop, 3, 0, 1.48)
        case .bellows: .init(.shutter, 6, 0, 1.02)
        case .parallax: .init(.fold, 4, 16, 1.47)
        case .starGate: .init(.shutter, 3, 0, 1.57)
        case .terrain: .init(.drift, 7, -26, 1.37)
        case .docking: .init(.pulse, 4, 0, 1.59)
        case .uplink: .init(.ripple, 5, -90, 1.46)
        case .transfer: .init(.orbit, 4, -125, 1.52)
        case .tomogram: .init(.scan, 6, 90, 1.13)
        case .synapse: .init(.bloom, 7, 21, 1.08)
        case .lunarRelay: .init(.orbit, 4, 145, 0.92)
        case .registry: .init(.scan, 8, 0, 1.24)
        case .pixelFocus: .init(.pulse, 5, 45, 1.02)
        case .celCockpit: .init(.fold, 4, 90, 1.33)
        case .mitosis: .init(.pulse, 3, 0, 1.04)
        case .mycelium: .init(.bloom, 7, 190, 1.23)
        case .jellyVeil: .init(.drift, 7, 90, 0.91)
        case .pollen: .init(.bloom, 8, -37, 1.46)
        case .diatom: .init(.fold, 5, 23, 0.86)
        case .shedSkin: .init(.ripple, 4, 30, 1.24)
        case .coilingFern: .init(.orbit, 7, -112, 1.23)
        case .dropletWalk: .init(.drop, 5, 12, 1.16)
        case .murmuration: .init(.drift, 8, -31, 1.50)
        case .tidePool: .init(.ripple, 6, 15, 1.30)
        case .afterimage: .init(.drift, 5, 0, 1.08)
        case .filmSplice: .init(.scan, 5, 90, 1.34)
        case .stencil: .init(.fold, 4, -45, 0.80)
        case .deadChannel: .init(.scan, 8, 90, 1.39)
        case .ditherMoon: .init(.bloom, 8, 120, 0.87)
        case .foldedPrint: .init(.fold, 5, 44, 1.19)
        case .semaphore: .init(.shutter, 4, -75, 1.28)
        case .frameSkip: .init(.scan, 6, 13, 1.49)
        case .inkStamp: .init(.drop, 4, 90, 0.74)
        case .pinholeFilm: .init(.ripple, 3, 12, 0.73)
        case .counterweight: .init(.drop, 3, 90, 1.47)
        case .domino: .init(.drop, 6, -10, 1.25)
        case .flywheel: .init(.orbit, 5, -20, 1.49)
        case .escapement: .init(.fold, 5, 0, 1.28)
        case .hangingYoke: .init(.drop, 3, -90, 1.25)
        case .ratchetLatch: .init(.shutter, 5, 18, 1.15)
        case .marbleTrack: .init(.drop, 5, -19, 1.54)
        case .foldLever: .init(.fold, 3, -54, 1.46)
        case .dropPress: .init(.drop, 2, 90, 1.60)
        case .overstack: .init(.drop, 6, 90, 1.39)
        }
    }
}
