import SwiftUI

nonisolated struct MarkPose {
    let xScale: Double
    let yScale: Double
    let degrees: Double
    let x: Double
    let y: Double

    init(mode: ConsolePreferences.MarkMotion, phase: DialogueStageState.Phase, level: Double, time: Double) {
        let pulse: Double
        let skew: Double
        let wander: Double
        switch mode {
        case .voice:
            let voiced = phase == .listening || phase == .speaking
            let signal = voiced ? min(1, max(level, 0.14)) : 0
            pulse = phase == .thinking ? -0.32 : signal * (0.76 + 0.24 * sin(time * 4.2))
            skew = signal * sin(time * 3.25)
            wander = signal * sin(time * 2.2)
        case .breathe:
            pulse = sin(time * 1.65) * 0.82
            skew = sin(time * 1.65 + 0.9) * 0.48
            wander = cos(time * 1.65) * 0.49
        case .drift:
            let points = HaloMotion.preview.frame(at: time).clouds
            pulse = points[0].y * 0.91
            skew = points[1].x * 0.93
            wander = points[2].y * 0.95
        }
        xScale = 1 + 0.23 * pulse + 0.083 * skew
        yScale = 1 + 0.37 * pulse - 0.17 * skew
        degrees = 14 * skew
        x = 0.22 * wander
        y = 0.17 * skew
    }

    static func glitch(at time: Double) -> (position: Double, amount: Double) {
        let cycle = time.truncatingRemainder(dividingBy: 6.3)
        let cues: [(Double, Double)] = [(0.8, -0.27), (2.64, 0.18), (4.52, -0.46), (5.32, 0.43)]
        for (moment, location) in cues where abs(cycle - moment) < 0.13 {
            return (location, 1 - abs(cycle - moment) / 0.13)
        }
        return (0, 0)
    }
}
