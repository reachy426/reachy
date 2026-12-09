import Foundation

nonisolated struct GlyphDrive {
    let time: Double
    let energy: Double
    let tone: Double
    let accent: Double

    func phase(_ period: Double) -> Double { time.truncatingRemainder(dividingBy: period) / period }
    func wave(_ period: Double, _ offset: Double = 0) -> Double { sin(2 * .pi * (phase(period) + offset)) }
    func frame(_ count: Int, over period: Double) -> Int { min(count - 1, Int(phase(period) * Double(count))) }

    static func ease(_ value: Double) -> Double {
        let t = min(1, max(0, value))
        return t * t * (3 - 2 * t)
    }

    func lid(_ delay: Double = 0) -> Double {
        // Quick close, two held frames, slower release. Offset siblings by a fraction of a frame.
        let cycle = floor(time / 4.2)
        let at = time.truncatingRemainder(dividingBy: 4.2) - (1.55 + 0.63 * abs(sin(cycle * 1.9))) - delay
        if at < 0 || at >= 0.22 { return 1 }
        if at < 0.055 { return 1 - Self.ease(at / 0.055) }
        if at < 0.09 { return 0 }
        return Self.ease((at - 0.09) / 0.13)
    }
}
