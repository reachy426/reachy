import Foundation

nonisolated struct MarkPose {
    let xScale: Double
    let yScale: Double
    let degrees: Double
    let x: Double
    let y: Double

    init(mode: ConsolePreferences.MarkMotion, phase: DialogueStageState.Phase, level: Double, time: Double,
         pitch: Double = 0, accent: Double = 0, seed: UInt64 = 0) {
        let travel: Double
        let tempo: Double
        switch mode {
        case .voice: (travel, tempo) = (level, 1.35)
        case .breathe: (travel, tempo) = (0.28 + 0.32 * level, 0.62)
        case .drift: (travel, tempo) = (0.76 + 0.24 * level, 1)
        }

        let clock = time * tempo
        func noise(_ position: Double, _ channel: UInt64) -> Double {
            Self.noise(at: position, seed: seed &+ channel &* 0xD1B5_4A32_D192_ED03)
        }
        // Warp the clock without reversing it; signed waypoints determine the actual direction.
        let path = travel == 0 ? 0 : clock + 0.34 * (1 + noise(clock * 0.55, 0))
        let shape = travel == 0 ? 0 : noise(path * 0.90 + 0.80, 1)
        let pulse = switch mode {
        case .voice: phase == .thinking ? -0.32 : 0.0
        case .breathe: sin(time * 1.65) * 0.82
        case .drift: shape * 0.67
        }
        let tone = pitch * level
        let attack = accent * level
        let expansion = level * (0.27 + 0.06 * shape) + 0.13 * attack
        let stretch = 0.055 * travel * shape
        xScale = 1 + 0.18 * pulse + expansion + stretch + 0.06 * tone
        yScale = 1 + 0.24 * pulse + expansion - stretch - 0.09 * tone
        degrees = travel == 0 ? 0 : (24 + 9 * abs(tone) + 7 * attack) * travel * noise(path * 1.50, 2)
        x = travel == 0 ? 0 : 0.15 * travel * noise(path * 0.82 + 0.35, 3)
        y = travel == 0 ? 0 : 0.12 * travel * noise(path * 1.11 + 0.68, 4)
    }

    private static func noise(at position: Double, seed: UInt64) -> Double {
        let index = UInt64(position)
        let fraction = position - Double(index)
        let weight = fraction * fraction * (3 - 2 * fraction)
        func sample(_ i: UInt64) -> Double {
            var bits = seed &+ i &* 0x9E37_79B9_7F4A_7C15
            bits = (bits ^ (bits >> 30)) &* 0xBF58_476D_1CE4_E5B9
            bits = (bits ^ (bits >> 27)) &* 0x94D0_49BB_1331_11EB
            return Double((bits ^ (bits >> 31)) >> 11) / 4_503_599_627_370_496 - 1
        }
        let start = sample(index)
        return start + (sample(index &+ 1) - start) * weight
    }
}

nonisolated struct MarkClock {
    private var anchor: Date
    private var elapsed = 0.0
    private var rate = 1.0

    init(anchor: Date = .now) { self.anchor = anchor }

    func time(at date: Date) -> Double {
        elapsed + max(0, date.timeIntervalSince(anchor)) * rate
    }

    mutating func retime(to rate: Double, at date: Date) {
        elapsed = time(at: date)
        anchor = date
        self.rate = rate
    }
}
