import Foundation

nonisolated struct GlyphKick {
    let age: TimeInterval
    let strength: Double
    var duration: TimeInterval = 0.21
    var crossWink: MusicStageBeat.CrossWink = .both
}

nonisolated struct GlyphDrive {
    let time: Double
    let energy: Double
    let tone: Double
    let accent: Double
    var kick: GlyphKick? = nil
    var kickIndex: Int? = nil

    var kickDirection: Double { kickIndex?.isMultiple(of: 2) == false ? -1 : 1 }

    func tap(after delay: TimeInterval = 0) -> Double {
        guard let kick, kick.age >= delay, kick.age < kick.duration else { return 0 }
        let attack = min(0.034, (kick.duration - delay) * 0.35)
        let t = kick.age - delay
        if t < attack { return kick.strength * Self.ease(t / attack) }
        let decay = (kick.duration - kick.age) / (kick.duration - delay - attack)
        return kick.strength * decay * decay
    }

    func sway(after delay: TimeInterval = 0) -> Double {
        guard let kick else { return 0 }
        return kickDirection * tap(after: delay) * cos(max(0, kick.age - delay - 0.034) * 24)
    }

    func phase(_ period: Double) -> Double { time.truncatingRemainder(dividingBy: period) / period }
    func wave(_ period: Double, _ offset: Double = 0) -> Double { sin(2 * .pi * (phase(period) + offset)) }
    func frame(_ count: Int, over period: Double) -> Int { min(count - 1, Int(phase(period) * Double(count))) }

    static func ease(_ value: Double) -> Double {
        let t = min(1, max(0, value))
        return t * t * (3 - 2 * t)
    }

    func crossClose(_ side: MusicStageBeat.CrossWink) -> Double {
        guard let kick, kick.strength > 0, kick.age >= 0, kick.age < kick.duration,
              kick.crossWink == side || kick.crossWink == .both else { return 0 }
        let progress = kick.age / kick.duration
        if progress < 0.20 { return Self.ease(progress / 0.20) }
        if progress < 0.60 { return 1 }
        return 1 - Self.ease((progress - 0.60) / 0.40)
    }

    func lid(_ delay: Double = 0, beatLag: Double = 0, squeeze: Double = 0.62) -> Double {
        idleLid(delay) * (1 - squeeze * tap(after: beatLag))
    }

    func pixelLid(_ delay: Double = 0, beatLag: Double = 0) -> Int {
        if let kick, kick.strength > 0 {
            let beatTime = kick.age - beatLag
            if (0..<0.15).contains(beatTime) {
                return kick.strength >= 0.60 && (0.035..<0.087).contains(beatTime) ? 0 : 1
            }
        }
        let open = idleLid(delay)
        return open < 0.24 ? 0 : (open < 0.66 ? 1 : 2)
    }

    private func idleLid(_ delay: Double) -> Double {
        // Quick close, two held frames, slower release. Offset siblings by a fraction of a frame.
        let cycle = floor(time / 4.2)
        let at = time.truncatingRemainder(dividingBy: 4.2) - (1.55 + 0.63 * abs(sin(cycle * 1.9))) - delay
        if at < 0 || at >= 0.22 { return 1 }
        if at < 0.055 { return 1 - Self.ease(at / 0.055) }
        if at < 0.09 { return 0 }
        return Self.ease((at - 0.09) / 0.13)
    }
}
