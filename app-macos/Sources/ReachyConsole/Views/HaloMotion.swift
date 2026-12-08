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

    func frame(at seconds: TimeInterval) -> HaloFlowFrame {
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
        let clouds = (0..<3).map { i in
            HaloFlowFrame.Cloud(x: value(i * 3) * 1.22, y: value(i * 3 + 1) * 1.22,
                                spread: 0.96 + 0.24 * value(i * 3 + 2),
                                opacity: 0.21 + 0.11 * value(i * 3 + 2))
        }
        return HaloFlowFrame(clouds: clouds, spread: 1.62 + 0.16 * value(9),
                             tint: value(10), brightness: 0.72 + 0.22 * value(11))
    }
}

nonisolated struct HaloFlowFrame {
    struct Cloud {
        let x: Double
        let y: Double
        let spread: Double
        let opacity: Double

        func center(around origin: CGPoint, radius: CGFloat) -> CGPoint {
            CGPoint(x: origin.x + x * radius, y: origin.y + y * radius)
        }
    }

    let clouds: [Cloud]
    let spread: Double
    let tint: Double
    let brightness: Double
}
