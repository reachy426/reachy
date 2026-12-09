import SwiftUI

nonisolated struct HaloMotion {
    static let preview = HaloMotion(seed: 0x6F_23_B9)

    private static let step = 0.10
    private static let count = 1200
    private let tracks: [[Double]]

    init(seed: UInt64) {
        tracks = (0..<12).map { channel in
            var random = seed &+ UInt64(channel) &* 0x9E37_79B9_7F4A_7C15
            func impulse() -> Double {
                random = random &* 2_862_933_555_777_941_757 &+ 3_037_000_493
                return Double(random >> 40) / 8_388_608 - 1
            }
            var position = impulse() * 0.6
            var velocity = 0.0
            return (0..<Self.count).map { _ in
                // Damped random impulses with a weak pull toward the center, not an orbit.
                velocity = velocity * 0.89 + impulse() * 0.055 - position * 0.021
                position += velocity
                return tanh(position * 1.5)
            }
        }
    }

    func frame(at seconds: TimeInterval, classic: Bool = false) -> HaloFlowFrame {
        let sample = (max(0, seconds) / Self.step).truncatingRemainder(dividingBy: Double(Self.count - 16))
        let index = Int(sample)
        let fraction = sample - Double(index)
        func value(_ channel: Int) -> Double {
            let track = tracks[channel]
            func segment(_ i: Int) -> Double {
                let a = track[max(0, i - 1)], b = track[i], c = track[i + 1], d = track[i + 2]
                let t = fraction
                return b + 0.5 * t * (c - a + t * (2 * a - 5 * b + 4 * c - d + t * (3 * (b - c) + d - a)))
            }
            let fade = min(1, sample / 12)
            if fade == 1 { return segment(index) }
            let smooth = fade * fade * (3 - 2 * fade)
            return segment(index + Self.count - 16) * (1 - smooth) + segment(index) * smooth
        }
        let drift: HaloFlowFrame.Classic? = classic ? .init(clouds: (0..<3).map { i in
            let spread = value(i * 3 + 2)
            return .init(x: 1.22 * value(i * 3), y: 1.22 * value(i * 3 + 1),
                         extent: 0.96 + 0.24 * spread, opacity: 0.21 + 0.11 * spread)
        }, extent: 1.62 + 0.16 * value(9), tint: value(10), brightness: 0.72 + 0.22 * value(11)) : nil
        return HaloFlowFrame(x: 0.42 * value(0), y: 0.30 * value(1),
                             width: 5.40 + 0.49 * value(2), height: 4.78 + 0.34 * value(3),
                             tilt: 14 * value(4), brightness: 0.73 + 0.20 * value(5), classic: drift)
    }
}

nonisolated struct HaloFlowFrame {
    struct Classic {
        struct Cloud {
            let x: Double
            let y: Double
            let extent: Double
            let opacity: Double
        }

        let clouds: [Cloud]
        let extent: Double
        let tint: Double
        let brightness: Double
    }

    let x: Double
    let y: Double
    let width: Double
    let height: Double
    let tilt: Double
    let brightness: Double
    let classic: Classic?
}

nonisolated struct HaloTexturePose {
    var x: Double
    var y: Double
    var width: Double
    var height: Double
    var tilt: Double
    var brightness: Double

    init(style: HaloStyle, drift: HaloFlowFrame, signal: HaloSignal) {
        x = drift.x; y = drift.y; tilt = drift.tilt
        width = drift.width / 5.4; height = drift.height / 4.78
        brightness = drift.brightness
        let t = signal.time, e = signal.energy, hit = signal.impact
        switch style {
        case .gameVortex:
            tilt = 26 * t + 15 * sin(t * 0.9)
            width += 0.17 * e; height += 0.17 * e
        case .gameCut:
            x = 0.36 * sin(t * 2.4) + hit * 0.40; y *= 0.32
            tilt = -7 * sin(t * 1.36) - 12 * hit
            width += 0.18 * hit; height -= 0.13 * hit
        case .gameMagic:
            tilt = 5.8 * t; x *= 0.25; y *= 0.25
            let wave = 0.10 * sin(t * 2.4) + 0.13 * e
            width += wave; height += wave
        case .vector:
            tilt = 21 * sin(t * 1.06); width += 0.14 * hit; height -= 0.09 * hit
        case .aurora:
            x = 0.51 * sin(t * 0.54); y *= 0.44
            height += 0.15 * sin(t * 0.72) + 0.09 * e
        case .caustics:
            let ripple = 0.11 * sin(t * 2.18) + 0.16 * e
            width += ripple; height -= ripple * 0.60; tilt *= 0.30
        case .dust:
            tilt *= 0.16; x *= 0.42; y = 0.35 * cos(t * 0.44)
            brightness += 0.17 * hit
        case .leak:
            tilt *= 0.21; x = 0.50 * sin(t * 0.42); y *= 0.32
            brightness += 0.08 * sin(t * 0.84) + 0.10 * hit
        case .contours:
            x *= 0.41; y *= 0.36; tilt *= 0.22
            width += 0.09 * sin(t * 1.46); height += 0.10 * e
        default:
            width += 0.12 * signal.pulse; height += 0.12 * signal.pulse
        }
        brightness = min(1, brightness)
    }
}
