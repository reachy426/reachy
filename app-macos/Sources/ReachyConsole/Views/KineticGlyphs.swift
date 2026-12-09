import SwiftUI

nonisolated struct KineticGlyphs {
    let pen: GlyphBrush
    let drive: GlyphDrive

    func draw(_ mark: ConsolePreferences.Mark) {
        switch mark {
        case .counterweight: balance()
        case .domino: dominoes()
        case .flywheel: governor()
        case .escapement: escapement()
        case .hangingYoke: pendulums()
        case .ratchetLatch: latch()
        case .marbleTrack: marble()
        case .foldLever: hinge()
        case .dropPress: press()
        case .overstack: stack()
        default: break
        }
    }

    private func balance() {
        let tilt = 0.25 * drive.wave(3.7) + 0.19 * drive.tone + 0.40 * drive.sway()
        let x = cos(tilt) * 0.72, y = sin(tilt) * 0.72
        pen.stroke(pen.poly([(0, -0.69), (0, -0.23)]), pen.ink.opacity(0.55))
        pen.stroke(pen.poly([(-x, -0.23 - y), (x, -0.23 + y)]), pen.ink, 1.5)
        for s in [-1.0, 1.0] {
            let length = s < 0 ? 0.56 : 0.34
            let shift = 0.12 * drive.wave(3.7, -0.20 * s) * s - 0.21 * drive.sway(after: 0.050)
            let tip = (s * x + shift, -0.23 + s * y + length)
            pen.stroke(pen.poly([(s * x, -0.23 + s * y), tip]), pen.ink.opacity(0.68))
            if s < 0 {
                pen.fill(pen.poly([(tip.0 - 0.15, tip.1 - 0.02), (tip.0 + 0.15, tip.1 - 0.02),
                                   (tip.0 + 0.12, tip.1 + 0.24), (tip.0 - 0.12, tip.1 + 0.24)], closed: true), pen.cool)
            } else {
                pen.fill(pen.ellipse(tip.0, tip.1, 0.092, 0.092), pen.ink)
            }
        }
    }

    private func dominoes() {
        let time = drive.phase(4.8)
        for i in 0..<5 {
            let n = Double(i), x = -0.79 + n * 0.34
            let at = time - 0.15 - n * 0.064
            let fall = GlyphDrive.ease(at / 0.20) * (1 - GlyphDrive.ease((time - 0.68 - n * 0.036) / 0.15))
            let angle = min(1.27, fall * 1.13 + 0.82 * drive.tap(after: n * 0.027))
            let h = 0.64 - 0.048 * n
            let top = (x + h * sin(angle), 0.27 - h * cos(angle))
            pen.stroke(pen.poly([(x, 0.27), top]), i == 2 ? pen.cool : pen.ink, 2.7 - 0.19 * n)
        }
        pen.stroke(pen.poly([(-0.89, 0.39), (0.91, 0.39)]), pen.ink.opacity(0.43), 0.72)
    }

    private func governor() {
        let spin = drive.wave(4.3, 0.14)
        let speed = 0.24 + 0.48 * abs(spin) + 0.22 * drive.energy + 0.34 * drive.tap()
        let lift = 0.08 - 0.29 * speed
        pen.stroke(pen.poly([(0, -0.69), (0, 0.60)]), pen.ink.opacity(0.62))
        pen.stroke(pen.ellipse(0, -0.49, 0.24, 0.081), pen.ink, 1.2)
        for s in [-1.0, 1.0] {
            let x = s * speed * 0.92 * (0.78 + s * spin * 0.19)
            pen.stroke(pen.poly([(0, -0.38), (x, lift), (0, lift + 0.33)]), pen.ink.opacity(s > 0 ? 0.92 : 0.52))
            pen.fill(pen.ellipse(x, lift, s > 0 ? 0.097 : 0.071, 0.103), s > 0 ? pen.cool : pen.ink)
        }
        pen.stroke(pen.poly([(-0.28, 0.61), (0.28, 0.61)]), pen.ink, 1.4)
    }

    private func escapement() {
        let beat = drive.phase(4.2) * 6
        let advances = floor(beat) + GlyphDrive.ease((beat - floor(beat)) * 3.4)
        let turn = advances * .pi / 3 + 0.30 * drive.tap(after: 0.021)
        let teeth = (0..<24).map { i -> (Double, Double) in
            let angle = Double(i) * .pi / 12 + turn
            let r = i % 4 < 2 ? 0.48 : 0.35
            return (r * cos(angle), 0.18 + r * sin(angle))
        }
        pen.stroke(pen.poly(teeth, closed: true), pen.ink, 1.13)
        pen.fill(pen.ellipse(0, 0.18, 0.070, 0.070), pen.ink)
        let swing = drive.wave(1.4) * 0.22 - 0.30 * drive.sway()
        pen.stroke(pen.poly([(-0.49 + swing, -0.33), (-0.38 + swing, -0.61), (0.38 + swing, -0.61),
                             (0.49 + swing, -0.33)]), pen.cool, 1.50)
        pen.stroke(pen.poly([(0, -0.73), (swing, -0.61)]), pen.ink.opacity(0.55))
    }

    private func pendulums() {
        let hinge = (0.32 * drive.wave(3.8) + 0.24 * drive.sway(), -0.06)
        let lag = drive.wave(3.8, -0.21) * 0.28 + 0.35 * drive.sway(after: 0.046)
        let mass = (hinge.0 + lag, 0.51 + 0.09 * abs(hinge.0))
        pen.stroke(pen.poly([(-0.25, -0.67), (0.25, -0.67)]), pen.ink, 1.4)
        pen.stroke(pen.poly([(0, -0.67), hinge, mass]), pen.ink.opacity(0.83), 1.12)
        pen.stroke(pen.ellipse(hinge.0, hinge.1, 0.085, 0.085), pen.ink)
        pen.fill(pen.ellipse(mass.0, mass.1, 0.15, 0.17), pen.cool)
        pen.stroke(pen.poly([(-0.42, 0.78), (0.42, 0.78)]), pen.ink.opacity(0.29), 0.6)
    }

    private func latch() {
        let t = drive.phase(4.0)
        let slide = -0.66 + 1.30 * GlyphDrive.ease(t * 2.1) - 1.30 * GlyphDrive.ease((t - 0.72) / 0.24)
        let notch = drive.kickIndex.map { -0.48 + 0.48 * Double([0, 1, 2, 1][$0 % 4]) } ?? slide
        let tooth = 0.10 * drive.sway(after: 0.014)
        for i in -3...3 {
            let x = Double(i) * 0.24
            pen.stroke(pen.poly([(x - 0.12, -0.23), (x + 0.06, -0.23), (x + 0.13, -0.37)]), pen.ink.opacity(0.75))
            pen.stroke(pen.poly([(x - 0.12, 0.23), (x + 0.06, 0.23), (x + 0.13, 0.37)]), pen.ink.opacity(0.75))
        }
        pen.fill(pen.poly([(notch - 0.20, -0.12), (notch + 0.06, -0.12), (notch + 0.21 + tooth, 0),
                           (notch + 0.06, 0.12), (notch - 0.20, 0.12)], closed: true), pen.cool)
    }

    private func marble() {
        let points = [(-0.79, -0.48), (-0.39, -0.48), (-0.15, -0.22), (0.49, -0.22),
                      (0.72, 0.16), (0.38, 0.47), (-0.48, 0.47)]
        for y in [-0.106, 0.106] {
            pen.stroke(pen.poly(points.map { ($0.0, $0.1 + y) }), pen.ink.opacity(y < 0 ? 0.83 : 0.48))
        }
        let t = drive.phase(4.1)
        let roll = t < 0.66 ? GlyphDrive.ease(t / 0.66) : 1 - GlyphDrive.ease((t - 0.66) / 0.34)
        let shove = drive.tap() * (t < 0.66 ? 0.14 : -0.14)
        let progress = min(1, max(0, roll + shove)) * 5.999
        let index = Int(progress), f = progress - Double(index)
        let (ax, ay) = points[index], (bx, by) = points[index + 1]
        pen.fill(pen.ellipse(ax + (bx - ax) * f, ay + (by - ay) * f, 0.100, 0.100), pen.cool)
    }

    private func hinge() {
        let resting = 0.20 + 0.75 * (0.50 + 0.50 * drive.wave(4.8))
        let a = max(0.08, resting + 0.37 * drive.sway())
        let lift = -a * 0.49
        let spine = [(-0.36, -0.48), (0.06, -0.32), (0.09, 0.51), (-0.38, 0.32)]
        let wing = [(0.06, -0.32), (0.78 * cos(a), -0.36 + lift), (0.78 * cos(a), 0.45 + lift), (0.09, 0.51)]
        pen.fill(pen.poly(spine, closed: true), pen.ink.opacity(0.49))
        pen.stroke(pen.poly(spine, closed: true), pen.ink)
        pen.fill(pen.poly(wing, closed: true), pen.cool.opacity(0.36 + a * 0.40))
        pen.stroke(pen.poly(wing, closed: true), pen.cool, 1.15)
        for y in [-0.20, 0.03, 0.26] {
            pen.fill(pen.ellipse(0.07, y, 0.040, 0.040), pen.ink)
        }
    }

    private func press() {
        let t = drive.phase(3.4)
        let z = min(1, t / 0.24)
        let impact = t < 0.24 ? z * z : exp(-(t - 0.24) * 12) * cos((t - 0.24) * 33)
        let strike = impact + (1 - impact) * drive.tap() * 0.92
        let y = -0.39 + 0.58 * strike
        pen.stroke(pen.poly([(-0.42, 0.14), (-0.42, -0.53), (0.42, -0.53), (0.42, 0.14)]), pen.ink.opacity(0.64))
        pen.stroke(pen.poly([(0, -0.68), (0, y)]), pen.ink, 1.6)
        pen.fill(pen.poly([(-0.28, y - 0.076), (0.28, y - 0.076), (0.23, y + 0.095), (-0.23, y + 0.095)], closed: true), pen.cool)
        let arc = 0.10 * max(0, strike)
        pen.stroke(pen.poly([(-0.71, 0.49 - arc), (-0.29, 0.54), (0.29, 0.54), (0.71, 0.49 - arc)]), pen.ink, 1.5)
    }

    private func stack() {
        let rock = drive.wave(3.2) * 0.16 + drive.accent * 0.13
        for i in 0..<5 {
            let n = Double(i)
            let y = 0.60 - n * 0.245
            let kick = 0.16 * drive.sway(after: n * 0.022)
            let lean = n * (rock * (0.48 + n * 0.14) + 0.12 * drive.wave(3.2, -n * 0.052) + kick)
            let x = lean * 0.62 - 0.14
            let half = 0.58 - n * 0.079
            let slab = [(x - half, y - lean * 0.23), (x + half, y + lean * 0.23),
                        (x + half - 0.04, y + 0.134 + lean * 0.23), (x - half - 0.04, y + 0.134 - lean * 0.23)]
            pen.fill(pen.poly(slab, closed: true), i == 4 ? pen.cool : pen.ink.opacity(0.46 + 0.13 * n))
        }
    }
}
