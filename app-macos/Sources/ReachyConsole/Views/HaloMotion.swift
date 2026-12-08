import SwiftUI

nonisolated struct HaloMotion {
    static let preview = HaloMotion(seed: 0x6F_23_B9)

    private let speed: NoiseLane
    private let span: NoiseLane
    private let width: NoiseLane
    private let spread: NoiseLane
    private let distortion: NoiseLane
    private let tint: NoiseLane
    private let saturation: NoiseLane
    private let breathRate: NoiseLane
    private let peak: NoiseLane

    init(seed: UInt64) {
        speed = NoiseLane(seed: seed ^ 1, interval: 2.4, range: -1.42...1.42,
                          opening: [0.55 + 0.7 * NoiseLane.unit(seed ^ 10), -0.32 - 0.85 * NoiseLane.unit(seed ^ 11)])
        span = NoiseLane(seed: seed ^ 2, interval: 1.8, range: 1.62...4.18)
        width = NoiseLane(seed: seed ^ 3, interval: 1.3, range: 0.34...0.81)
        spread = NoiseLane(seed: seed ^ 4, interval: 2.15, range: 1.38...1.94)
        distortion = NoiseLane(seed: seed ^ 5, interval: 0.91, range: -0.39...0.39)
        tint = NoiseLane(seed: seed ^ 6, interval: 1.86, range: -1...1)
        saturation = NoiseLane(seed: seed ^ 7, interval: 2.35, range: 0.43...0.85)
        breathRate = NoiseLane(seed: seed ^ 8, interval: 2.65, range: 1.07...2.63)
        peak = NoiseLane(seed: seed ^ 9, interval: 3.2, range: 0.52...1)
    }

    func frame(at seconds: TimeInterval) -> HaloFlowFrame {
        let breath = pow((1 + cos(breathRate.integral(at: seconds))) / 2, 1.25)
        return HaloFlowFrame(orbit: .pi / 2 + speed.integral(at: seconds),
                             velocity: speed.value(at: seconds), span: span.value(at: seconds),
                             width: width.value(at: seconds), spread: spread.value(at: seconds),
                             distortion: distortion.value(at: seconds), tint: tint.value(at: seconds),
                             saturation: saturation.value(at: seconds),
                             brightness: 0.24 + 0.76 * peak.value(at: seconds) * breath)
    }
}

nonisolated struct HaloFlowFrame {
    let orbit: Double
    let velocity: Double
    let span: Double
    let width: Double
    let spread: Double
    let distortion: Double
    let tint: Double
    let saturation: Double
    let brightness: Double

    func diffusion(center: CGPoint, radius: Double) -> CGRect {
        let xRadius = radius * spread * (1 + max(0, distortion) * 0.13)
        let yRadius = radius * spread * (1 + max(0, -distortion) * 0.13)
        let offset = radius * 0.16
        return CGRect(x: center.x + offset * cos(orbit) - xRadius,
                      y: center.y + offset * sin(orbit) - yRadius,
                      width: xRadius * 2, height: yRadius * 2)
    }

    struct Section {
        let angle: Double
        let distance: Double
        let halfWidth: Double

        func point(center: CGPoint, edge: Double = 0) -> CGPoint {
            let radius = distance + edge * halfWidth
            return CGPoint(x: center.x + radius * cos(angle), y: center.y + radius * sin(angle))
        }
    }

    func section(_ fraction: Double, radius: Double) -> Section {
        // Swap the leading edge continuously as the flow slows down and reverses.
        let lead = tanh(velocity * 1.45)
        let angle = orbit + span * (fraction - 0.5 - 0.12 * lead)
        let ripple = distortion * sin(7.1 * fraction + orbit)
            + 0.09 * sin(15.7 * fraction - 2.2 * orbit)
        let taper = sin(.pi * fraction) * (0.67 + 0.92 * (fraction - 0.5) * lead)
        let swell = 1 + 0.26 * sin(9.4 * fraction - 2.1 * orbit)
        return Section(angle: angle, distance: radius * (1.02 + ripple),
                       halfWidth: radius * width * taper * swell)
    }
}

// A short, seeded knot track. Analytic integration keeps angle continuous on reversals and wraps.
private nonisolated struct NoiseLane {
    let interval: Double
    let knots: [Double]
    let area: [Double]

    init(seed: UInt64, interval: Double, range: ClosedRange<Double>, opening: [Double] = []) {
        self.interval = interval
        knots = (0..<48).map { index in
            if opening.indices.contains(index) { return opening[index] }
            let key = seed &+ UInt64(index) &* 0x9E37_79B9_7F4A_7C15
            return range.lowerBound + (range.upperBound - range.lowerBound) * Self.unit(key)
        }
        var accumulated = [0.0]
        for index in knots.indices {
            accumulated.append(accumulated[index] + (knots[index] + knots[(index + 1) % knots.count]) * interval / 2)
        }
        area = accumulated
    }

    static func unit(_ key: UInt64) -> Double {
        var mixed = key
        mixed = (mixed ^ (mixed >> 30)) &* 0xBF58_476D_1CE4_E5B9
        mixed = (mixed ^ (mixed >> 27)) &* 0x94D0_49BB_1331_11EB
        return Double((mixed ^ (mixed >> 31)) >> 11) / 9_007_199_254_740_992
    }

    func value(at seconds: Double) -> Double {
        let (index, t, _) = position(seconds)
        let a = knots[index], b = knots[(index + 1) % knots.count]
        return a + (b - a) * t * t * (3 - 2 * t)
    }

    func integral(at seconds: Double) -> Double {
        let (index, t, cycles) = position(seconds)
        let a = knots[index], b = knots[(index + 1) % knots.count]
        let curveArea = a * t + (b - a) * t * t * t * (1 - t / 2)
        return cycles * area[knots.count] + area[index] + interval * curveArea
    }

    private func position(_ seconds: Double) -> (Int, Double, Double) {
        let time = max(0, seconds) / interval
        let cycles = floor(time / Double(knots.count))
        let local = time.truncatingRemainder(dividingBy: Double(knots.count))
        let index = Int(local)
        return (index, local - Double(index), cycles)
    }
}
