import SwiftUI

nonisolated struct LivingGlyphs {
    let pen: GlyphBrush
    let drive: GlyphDrive

    func draw(_ mark: ConsolePreferences.Mark) {
        switch mark {
        case .mitosis: divide()
        case .mycelium: branches()
        case .jellyVeil: jelly()
        case .pollen: scatter()
        case .diatom: diatom()
        case .shedSkin: exuvia()
        case .coilingFern: fern()
        case .dropletWalk: droplets()
        case .murmuration: flock()
        case .tidePool: contours()
        default: break
        }
    }

    private func divide() {
        let stretch = 0.5 + 0.5 * drive.wave(5.6, -0.08)
        let pinch = 0.25 * drive.tap()
        let gap = 0.25 + 0.36 * stretch + 0.20 * pinch
        let r = 0.30 - 0.03 * stretch
        let neck = max(0, 0.27 - 0.39 * stretch - pinch * 0.56)
        let split = GlyphDrive.ease((stretch + pinch - 0.60) / 0.21)
        if split < 1 {
            let outline = Path { p in
                p.move(to: pen.point(0, -neck))
                p.addCurve(to: pen.point(0, neck), control1: pen.point(-gap - r * 1.8, -r * 2),
                           control2: pen.point(-gap - r * 1.8, r * 2))
                p.addCurve(to: pen.point(0, -neck), control1: pen.point(gap + r * 1.8, r * 2),
                           control2: pen.point(gap + r * 1.8, -r * 2))
            }
            pen.stroke(outline, pen.ink.opacity(1 - split), 1.35)
        }
        if split > 0 {
            pen.stroke(pen.ellipse(-gap, 0.016, r, r * 1.10), pen.ink.opacity(split), 1.1)
            pen.stroke(pen.ellipse(gap, -0.025, r * 0.88, r), pen.ink.opacity(split), 1.1)
        }
        pen.fill(pen.ellipse(-gap * 0.64, 0.055, 0.071, 0.079), pen.cool)
        pen.fill(pen.ellipse(gap * (0.63 + 0.22 * stretch), -0.042, 0.045 + 0.047 * drive.energy, 0.056), pen.ink)
    }

    private func branches() {
        let spread = 0.70 + 0.22 * drive.wave(5.3) + 0.07 * drive.energy
        for index in 0..<7 {
            let n = Double(index)
            let a = n * 2.4
            let length = spread * (0.72 + 0.24 * cos(n * 2.1)) + 0.23 * drive.tap(after: n * 0.011)
            let tip = (length * cos(a), length * sin(a))
            let fork = (tip.0 * 0.57 - tip.1 * 0.17, tip.1 * 0.51 + tip.0 * 0.11)
            let twig = (fork.0 - tip.1 * 0.38, fork.1 + tip.0 * 0.38)
            pen.stroke(pen.poly([(0, 0), (fork.0 * 0.5, fork.1 * 0.43), fork, tip]), pen.ink.opacity(0.72), 0.94)
            pen.stroke(pen.poly([fork, twig]), pen.ink.opacity(0.45), 0.71)
            pen.fill(pen.ellipse(tip.0, tip.1, n == 2 ? 0.070 : 0.037, n == 2 ? 0.070 : 0.037), n == 2 || n == 5 ? pen.cool : pen.ink)
        }
    }

    private func jelly() {
        let pump = drive.tap()
        let lift = drive.wave(3.2) * 0.11 - 0.12 * pump
        let span = 0.56 - lift * 0.34 - 0.18 * pump
        let hood = Path { p in
            p.move(to: pen.point(-span, -0.09 + lift))
            p.addQuadCurve(to: pen.point(span, -0.09 + lift), control: pen.point(0, -0.89 + lift * 2.1))
            p.addQuadCurve(to: pen.point(-span, -0.09 + lift), control: pen.point(0.09, 0.18 + lift))
            p.closeSubpath()
        }
        pen.fill(hood, pen.ink.opacity(0.32))
        pen.stroke(hood, pen.ink)
        for i in -2...2 {
            let x = Double(i) * 0.17
            let sway = 0.13 * drive.wave(3.2, x * 0.43 - 0.22) + x * 0.56 * drive.tap(after: 0.035)
            let end = 0.68 - abs(x) * 0.45 + lift * 0.28
            let stream = Path { p in
                p.move(to: pen.point(x, 0.012 + lift))
                p.addCurve(to: pen.point(x + sway * 0.8, end), control1: pen.point(x - sway, 0.31),
                           control2: pen.point(x + sway * 0.68, 0.37))
            }
            pen.stroke(stream, i == 0 ? pen.cool : pen.ink.opacity(0.72), i == 0 ? 1.24 : 0.76)
        }
    }

    private func scatter() {
        pen.stroke(pen.poly([(-0.76, 0.51), (-0.55, 0.22), (-0.43, 0.06), (-0.31, 0.02)]), pen.ink, 1.6)
        let blast = drive.tap(after: 0.015)
        for i in 0..<13 {
            let n = Double(i)
            let t = (drive.phase(3.8) + n * 0.121).truncatingRemainder(dividingBy: 1)
            let x = -0.33 + (0.77 + n * 0.027) * t + 0.28 * blast * (1 - t)
            let y = 0.03 - (0.65 + n * 0.044) * t + (0.38 + 0.26 * sin(n * 1.5)) * t * t - 0.17 * blast
            let size = (0.035 + 0.019 * cos(n * 8)) * (1 + 0.23 * drive.energy)
            let life = GlyphDrive.ease(t / 0.1) * GlyphDrive.ease((1 - t) / 0.26)
            pen.fill(pen.ellipse(x, y, size, size), (i % 4 == 0 ? pen.cool : pen.ink).opacity(life))
        }
    }

    private func diatom() {
        let shell = Path { p in
            p.move(to: pen.point(-0.80, 0.04))
            p.addCurve(to: pen.point(0.76, -0.10), control1: pen.point(-0.44, -0.68), control2: pen.point(0.36, -0.58))
            p.addCurve(to: pen.point(-0.80, 0.04), control1: pen.point(0.56, 0.55), control2: pen.point(-0.44, 0.68))
            p.closeSubpath()
        }
        pen.stroke(shell)
        for i in -5...5 {
            let x = Double(i) * 0.126
            let ripple = drive.tap(after: abs(x) * 0.10)
            let y = (0.33 - x * x * 0.62) * (1 + 0.09 * drive.wave(4.2, x)) + 0.12 * ripple
            let bright = i == (drive.kickIndex.map { $0 % 11 } ?? drive.frame(11, over: 4.1)) - 5
            pen.stroke(pen.poly([(x + 0.078, -y - x * 0.06), (x, 0), (x - 0.080, y - x * 0.06)]),
                       bright ? pen.cool : pen.ink.opacity(0.50), bright ? 1.4 : 0.68)
        }
    }

    private func exuvia() {
        for i in 0..<3 {
            let age = (drive.phase(4.3) + Double(i) * 0.39).truncatingRemainder(dividingBy: 1)
            let peel = drive.tap(after: 0.026 + Double(i) * 0.018)
            let lift = i == 0 ? -0.17 * peel : GlyphDrive.ease(age) + 0.22 * peel
            let fade = GlyphDrive.ease(age / 0.24) * GlyphDrive.ease((1 - age) / 0.28)
            let x = -0.17 + lift * 0.79
            let y = 0.11 - lift * 0.42
            let path = Path { p in
                p.move(to: pen.point(x - 0.52 + lift * 0.27, y + 0.28))
                p.addCurve(to: pen.point(x + 0.42 - lift * 0.19, y - 0.30), control1: pen.point(x - 0.57, y - 0.54),
                           control2: pen.point(x + 0.59, y - 0.62))
                p.addQuadCurve(to: pen.point(x + 0.15, y + 0.33), control: pen.point(x + 0.57, y + 0.32))
            }
            pen.stroke(path, i == 0 ? pen.ink : pen.cool.opacity(0.76 * fade), i == 0 ? 1.39 : 0.87)
        }
    }

    private func fern() {
        let advance = 0.80 + 0.20 * drive.wave(5.7) + 0.64 * drive.tap(after: 0.016)
        let stem = (0...40).map { i -> (Double, Double) in
            let t = Double(i) / 40
            let angle = -0.62 + t * (5.45 + advance)
            let r = 0.82 - t * 0.72
            return (r * sin(angle) - 0.16, r * cos(angle) - 0.16)
        }
        pen.stroke(pen.poly(stem), pen.ink, 1.4)
        for index in [6, 10, 15, 21, 29] {
            let (x, y) = stem[index]
            let f = 0.11 + advance * (0.21 - Double(index) / 220)
            pen.stroke(pen.poly([(x, y), (x * (1 + f) - f * 0.36, y * (1 + f) + f * 0.69)]), pen.cool, 1.1)
        }
    }

    private func droplets() {
        let ledge = [(-0.88, -0.13), (-0.48, -0.12), (-0.23, 0.05), (0.15, 0.075), (0.48, 0.24), (0.86, 0.24)]
        pen.stroke(pen.poly(ledge), pen.ink.opacity(0.64))
        for i in 0..<4 {
            let t = (drive.phase(4.5) + Double(i) * 0.24).truncatingRemainder(dividingBy: 1)
            let slot = t * 5
            let index = min(4, Int(slot))
            let blend = GlyphDrive.ease(slot - Double(index))
            let (ax, ay) = ledge[index], (bx, by) = ledge[index + 1]
            let r = (0.064 + Double(i) * 0.032) * GlyphDrive.ease(t / 0.08) * GlyphDrive.ease((1 - t) / 0.11)
            let wobble = drive.tap(after: 0.018 * Double(i))
            let y = ay + (by - ay) * blend - r
            pen.fill(pen.ellipse(ax + (bx - ax) * blend, y + 0.36 * r * wobble,
                                 r * (1.1 + 0.25 * blend + 0.72 * wobble), r * (1 - 0.36 * wobble)),
                     i.isMultiple(of: 2) ? pen.cool : pen.ink)
        }
    }

    private func flock() {
        for i in 0..<11 {
            let n = Double(i)
            let x = (n - 5) * 0.138 + 0.075 * drive.wave(4.6, n * 0.14)
            let y = 0.36 * sin(n * 0.33 - 1.9) + 0.18 * drive.wave(4.2, n * 0.09)
            let tip = 0.043 + 0.085 * abs(drive.wave(1.64, n * 0.19)) + 0.15 * drive.tap(after: n * 0.008)
            pen.stroke(pen.poly([(x - 0.068, y - tip), (x, y), (x + 0.068, y - tip * 0.73)]),
                       i == 7 ? pen.cool : pen.ink.opacity(0.58 + 0.038 * n), i == 7 ? 1.4 : 0.9)
        }
    }

    private func contours() {
        for i in 0..<4 {
            let n = Double(i)
            let radius = 0.23 + 0.16 * n + 0.13 * drive.tap(after: n * 0.027)
            let path = (0...37).map { j -> (Double, Double) in
                let a = Double(j) * 2 * .pi / 37
                let s = radius + 0.08 * sin(a * 3 + n * 0.71) + 0.052 * drive.wave(5, a / .pi + n * 0.09)
                return (s * cos(a) - 0.12 * cos(n * 0.81), s * 0.61 * sin(a) + 0.057 * n)
            }
            pen.stroke(pen.poly(path, closed: true), i == 1 ? pen.cool : pen.ink.opacity(0.55 + 0.10 * n), 0.88)
        }
    }
}
