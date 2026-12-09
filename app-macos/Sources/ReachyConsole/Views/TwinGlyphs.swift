import SwiftUI

nonisolated struct TwinGlyphs {
    static let goodbyeDuration = 0.62
    let pen: GlyphBrush
    let drive: GlyphDrive

    func draw(_ preset: ConsolePreferences.Mark, arrival: Double?) {
        if preset == .twinPixels {
            pixels()
            return
        }
        let gap = 0.43 + 0.035 * drive.energy
        for side in [-1.0, 1.0] {
            let x = side * gap
            let lag = side > 0 ? 0.032 : 0
            let open = drive.lid(lag, beatLag: lag)
            let color = side > 0 ? pen.cool : pen.ink
            switch preset {
            case .twinEyes:
                let h = 0.035 + open * 0.21
                let gaze = drive.tone * 0.071 + drive.wave(5.8) * 0.027
                pen.fill(pen.ellipse(x, 0, 0.15, h), color)
                if open > 0.4 {
                    pen.stroke(pen.poly([(x + gaze - 0.050, -0.067), (x + gaze + 0.002, -0.105)]),
                               side > 0 ? pen.ink : pen.cool, 0.95)
                }
            case .twinCapsules:
                let height = 0.045 + open * (0.20 + drive.energy * 0.07)
                let origin = pen.point(x - 0.108, -height * 0.67)
                let rect = CGRect(origin: origin, size: CGSize(width: pen.radius * 0.216, height: pen.radius * 2 * height))
                pen.fill(Path(roundedRect: rect, cornerRadius: pen.radius * min(0.108, height)), color)
            case .twinHollows:
                pen.stroke(pen.ellipse(x, 0, 0.19 + drive.accent * 0.022, 0.022 + 0.169 * open), color, 1.23)
            case .twinCrescents:
                let a = (0.07 + (1 - open) * 0.13) * (1 + side * drive.tone * 0.40)
                pen.fill(crescent(x, a, 0.04 + open * 0.066), color)
            case .twinAsymmetry:
                let wink = side < 0 ? drive.lid(0.22, squeeze: 0.85) : 1 - 0.25 * (1 - open)
                let radius = side < 0 ? 0.22 : 0.098
                let y = side * (0.048 + drive.tone * 0.064)
                pen.fill(pen.ellipse(x, y, radius, radius * (0.22 + 0.78 * wink)), color)
                pen.fill(pen.ellipse(x + 0.029, y - 0.04 * wink, 0.024, 0.025), side < 0 ? pen.cool : pen.ink)
            case .sleepCross:
                goodbye(x, side: side, color: color, arrival: arrival)
            case .twinEclipse:
                let offset = 0.073 * drive.wave(4.6, side * 0.14) + 0.047 * drive.tone
                let r = 0.212
                let band = 0.019 + 0.16 * open
                let aperture = CGRect(origin: pen.point(x - r, -band), size: CGSize(width: r * 2 * pen.radius, height: band * 2 * pen.radius))
                var context = pen.context
                context.clip(to: Path(aperture))
                let cutout = Path { p in
                    p.addPath(pen.ellipse(x, 0, r, r))
                    p.addPath(pen.ellipse(x + side * (0.055 + offset), -0.055, 0.160, 0.173))
                }
                context.fill(cutout, with: .color(color), style: FillStyle(eoFill: true))
            case .twinReeds:
                let lean = 0.047 * drive.tone + 0.060 * drive.wave(5.2, 0.08 * side)
                reed(x, top: lean * side, open: open, color: color)
            default: break
            }
        }
    }

    private func pixels() {
        let lids = [drive.pixelLid(), drive.pixelLid(0.035, beatLag: 0.024)]
        GlyphPixels.draw(pen, columns: 15, rows: 5, step: 0.104) { x, y in
            let side = x < 0 ? 0 : 1
            let dx = abs(x) - 4
            guard abs(dx) <= 1 else { return .blank }
            let open = lids[side]
            if open == 0 { return y == 0 ? (side == 1 ? .accent : .ink) : .blank }
            if open == 1 && abs(y) > 1 { return .blank }
            if abs(y) == 2 && dx != 0 { return .blank }
            if dx == 0 && y == 0 { return .ghost }
            return side == 1 ? .accent : .ink
        }
    }

    private func crescent(_ x: Double, _ height: Double, _ depth: Double) -> Path {
        Path { path in
            path.move(to: pen.point(x - 0.23, 0.037))
            path.addQuadCurve(to: pen.point(x + 0.23, 0.037), control: pen.point(x, 2 * height))
            path.addQuadCurve(to: pen.point(x - 0.23, 0.037), control: pen.point(x, 2 * height - 2 * depth))
            path.closeSubpath()
        }
    }

    private func reed(_ x: Double, top: Double, open: Double, color: Color) {
        let height = 0.041 + 0.198 * open
        let path = Path { path in
            path.move(to: pen.point(x - 0.21, 0.065))
            path.addQuadCurve(to: pen.point(x + 0.20, -0.05), control: pen.point(x - 0.19 + top, -height))
            path.addQuadCurve(to: pen.point(x - 0.21, 0.065), control: pen.point(x - 0.021 + top, height * 0.54))
            path.closeSubpath()
        }
        pen.fill(path, color)
    }

    private func goodbye(_ x: Double, side: Double, color: Color, arrival: Double?) {
        let t = arrival.map { max(0, $0 - (side > 0 ? 0.053 : 0)) } ?? Self.goodbyeDuration
        let droop = GlyphDrive.ease(t / 0.32)
        let strike = GlyphDrive.ease((t - 0.24) / 0.18)
        let settle = GlyphDrive.ease((t - 0.36) / 0.19)
        let y = 0.11 * droop - 0.053 * settle
        if strike < 1 {
            pen.fill(pen.ellipse(x, y, 0.165 - 0.044 * droop, 0.17 - 0.137 * droop), color.opacity(1 - strike))
        }
        guard strike > 0 else { return }
        let open = 1 - drive.crossClose(side < 0 ? .left : .right) * settle
        let arm = 0.041 + 0.128 * strike
        let height = arm * open
        let skew = side * (0.031 - 0.025 * settle) * open
        let ink = color.opacity(strike)
        pen.stroke(pen.poly([(x - arm - skew, y - height), (x + arm + skew, y + height)]), ink, 1.75)
        if open > 0 {
            pen.stroke(pen.poly([(x - arm + skew, y + height), (x + arm - skew, y - height)]), ink, 1.75)
        }
    }
}
