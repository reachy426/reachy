import SwiftUI

struct GlyphOverture: View {
    static let duration = StartupRibbon.duration
    let mark: ConsolePreferences.Mark
    let progress: Double
    var reachyOff = false
    @Environment(\.stageAppearance) private var appearance

    var body: some View {
        GeometryReader { proxy in
            let t = min(1, max(0, progress))
            let radius = StartupRibbon.radius(in: proxy.size)
            let score = GlyphOvertureScore.forMark(mark)
            let ink = Color(hex: reachyOff ? appearance.offRGB : appearance.accentRGB)
            ZStack {
                if mark == .fractured && t < 0.78 {
                    StartupRibbon(progress: min(1, t / 0.78))
                        .opacity(1 - ease((t - 0.42) / 0.36))
                }
                Canvas { context, size in
                    guard let glyph = context.resolveSymbol(id: mark) else { return }
                    let paint = ArrivalPaint(context: context, glyph: glyph, size: size, radius: radius,
                                             score: score, time: t, accent: ink)
                    paint.draw()
                } symbols: {
                    StageGlyph(preset: mark, radius: radius, reachyOff: reachyOff)
                        .frame(width: radius * 2.54, height: radius * 2.54)
                        .tag(mark)
                }
            }
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}

private struct ArrivalPaint {
    let context: GraphicsContext
    let glyph: GraphicsContext.ResolvedSymbol
    let size: CGSize
    let radius: Double
    let score: GlyphOvertureScore
    let time: Double
    let accent: Color

    private var center: CGPoint { CGPoint(x: size.width / 2, y: size.height / 2) }
    private var heading: Double { score.angle * .pi / 180 }
    private var assembly: Double { ease((time - 0.67) / 0.23) }

    func draw() {
        if assembly < 1 {
            for index in 0..<score.count { drawPiece(index) }
        }
        var settled = context
        settled.opacity = assembly
        settled.draw(glyph, at: center)
    }

    private func drawPiece(_ index: Int) {
        let u = Double(index) / Double(max(1, score.count - 1))
        let ordering = score.act == .shutter ? abs(2 * u - 1) : u
        let p = ease((time - 0.08 - ordering * 0.25) / 0.53)
        let tail = 1 - p
        let spring = sin(p * .pi * 2) * tail * 0.16
        let turn = heading + (score.act == .orbit || score.act == .bloom ? u * 2 * .pi : 0)
        let side = index.isMultiple(of: 2) ? -1.0 : 1.0
        let distance = tail * score.reach * radius
        let (motion, rotation, width, height): (Double, Double, Double, Double) = switch score.act {
        case .shutter: (side * distance, 0, 1 - 0.75 * tail, 1 + 0.38 * tail)
        case .pulse: (side * distance, 0, 1 + spring, 1 + spring)
        case .ripple: (0, 0, 1 + tail * (u - 0.45) * score.reach, 1 - 0.42 * tail)
        case .orbit: (distance * 0.9, side * tail * score.reach * 52, 1 + tail * 0.5, 1 + tail * 0.5)
        case .fold: (side * distance * 0.8, side * tail * 35, 1 - 0.7 * tail, 1 + 0.28 * tail)
        case .scan: (distance * 0.7, 0, 1 + tail * 0.72, 1 - 0.48 * tail)
        case .bloom: (-distance * 0.6, tail * 39, 1 - tail * 0.68, 1 - tail * 0.48)
        case .drift: (side * distance, tail * side * 16, 1 + spring, 1 + tail * 0.48)
        case .drop: (-distance, side * spring * 45, 1 + spring * 1.7, 1 - spring)
        }
        let x = motion * cos(turn), y = motion * sin(turn)
        let clip = aperture(index, expansion: tail * 1.65)
        var piece = context
        piece.opacity = ease(p * 3.5) * (1 - assembly)
        piece.clip(to: clip, style: FillStyle(eoFill: score.act == .ripple))
        piece.translateBy(x: center.x + x, y: center.y + y)
        piece.rotate(by: .degrees(rotation))
        piece.scaleBy(x: width, y: height)
        piece.draw(glyph, at: .zero)
        drawTrail(index, heading: turn, p: p, x: x, y: y)
    }

    private func aperture(_ index: Int, expansion: Double) -> Path {
        let count = Double(score.count)
        let i = Double(index)
        let extent = radius * 1.85
        if score.act == .orbit || score.act == .bloom {
            let start = heading + i / count * 2 * .pi - expansion * 0.27
            let stop = heading + (i + 1) / count * 2 * .pi + expansion * 0.27
            return Path { path in
                path.move(to: center)
                path.addArc(center: center, radius: extent * (1 + expansion), startAngle: .radians(start),
                            endAngle: .radians(stop), clockwise: false)
                path.closeSubpath()
            }
        }
        if score.act == .ripple {
            func ring(_ extent: Double) -> CGRect {
                CGRect(x: center.x - extent, y: center.y - extent, width: 2 * extent, height: 2 * extent)
            }
            return Path { path in
                path.addEllipse(in: ring(extent * ((i + 1) / count + expansion)))
                let inner = extent * (i / count - expansion)
                if inner > 0 { path.addEllipse(in: ring(inner)) }
            }
        }
        let pieceWidth = 2 * extent / count
        let grow = radius * expansion
        let bounds = CGRect(x: -extent + pieceWidth * i - grow, y: -extent - grow,
                            width: pieceWidth + 2 * grow + (index + 1 == score.count ? 0 : 0.5),
                            height: 2 * (extent + grow))
        let placement = CGAffineTransform(translationX: center.x, y: center.y).rotated(by: heading)
        return Path(bounds).applying(placement)
    }

    private func drawTrail(_ index: Int, heading: Double, p: Double, x: Double, y: Double) {
        let opacity = sin(p * .pi) * (1 - assembly) * 0.56
        guard opacity > 0.01 else { return }
        let direction = score.act == .orbit || score.act == .ripple ? heading + .pi / 2 : heading
        let spread = radius * (0.34 + Double(index) * 0.075) * score.reach
        let px = center.x + x + spread * cos(heading + .pi / 2)
        let py = center.y + y + spread * sin(heading + .pi / 2)
        let length = radius * (0.32 + (1 - p) * 1.25) * score.reach
        let end = CGPoint(x: px + cos(direction) * length, y: py + sin(direction) * length)
        let tail = Path { path in
            path.move(to: CGPoint(x: px, y: py))
            path.addQuadCurve(to: end, control: CGPoint(x: (px + end.x) / 2 - sin(direction) * spread * 0.22,
                                                       y: (py + end.y) / 2 + cos(direction) * spread * 0.22))
        }
        context.stroke(tail, with: .color(accent.opacity(opacity)), style: StrokeStyle(lineWidth: max(1, radius * 0.021), lineCap: .round))
    }
}

private func ease(_ value: Double) -> Double {
    let p = min(1, max(0, value))
    return p * p * (3 - 2 * p)
}
