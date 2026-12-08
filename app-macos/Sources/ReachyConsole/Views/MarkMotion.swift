import SwiftUI

nonisolated struct MarkPose {
    let xScale: Double
    let yScale: Double
    let degrees: Double
    let x: Double
    let y: Double

    init(mode: ConsolePreferences.MarkMotion, phase: DialogueStageState.Phase, level: Double, time: Double,
         pitch: Double = 0, accent: Double = 0) {
        let pulse: Double
        let skew: Double
        let wander: Double
        switch mode {
        case .voice:
            pulse = phase == .thinking ? -0.32 : 0
            skew = level * sin(time * 3.25) * 0.20
            wander = level * sin(time * 2.2) * 0.34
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
        let tone = pitch * level
        let attack = accent * level
        xScale = 1 + 0.18 * pulse + 0.27 * level + 0.16 * attack + 0.12 * tone
        yScale = 1 + 0.26 * pulse + 0.32 * level + 0.18 * attack - 0.21 * tone
        degrees = 14 * skew + 23 * tone
        x = 0.16 * wander + 0.15 * tone
        y = 0.14 * skew - 0.15 * attack
    }
}
