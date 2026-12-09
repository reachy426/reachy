import SwiftUI

nonisolated struct HaloSignal {
    static let still = HaloSignal()
    var time = 0.0
    var level = 0.0
    var accent = 0.0
    var pulse = 0.0
    var steps = 0

    var energy: Double { min(1, max(0, level, pulse)) }
    var impact: Double { min(1, max(0, accent, pulse)) }
}

struct HaloArtwork: View {
    let style: HaloStyle
    let radius: CGFloat
    let tint: Color
    let signal: HaloSignal

    var body: some View {
        Canvas { context, size in
            let brush = HaloBrush(context: context, center: CGPoint(x: size.width / 2, y: size.height / 2),
                                  radius: min(radius, min(size.width, size.height) / 5.8), tint: tint, signal: signal)
            switch style.category {
            case .fluid: brush.fluid(style)
            case .particles: brush.particles(style)
            case .optics: brush.optics(style)
            case .retro: brush.retro(style)
            case .mechanical: brush.mechanical(style)
            case .original, .special: break
            }
        }
    }
}

struct HaloBrush {
    let context: GraphicsContext
    let center: CGPoint
    let radius: Double
    let tint: Color
    let signal: HaloSignal

    let turn = 2 * Double.pi
    var t: Double { signal.time }
    var energy: Double { signal.energy }
    var impact: Double { signal.impact }

    func point(_ x: Double, _ y: Double) -> CGPoint {
        CGPoint(x: center.x + x * radius, y: center.y + y * radius)
    }

    func polar(_ r: Double, _ a: Double) -> CGPoint { point(r * cos(a), r * sin(a)) }
    func phase(_ value: Double) -> Double { value - floor(value) }
    func seed(_ i: Int) -> Double { phase(sin(Double(i) * 73.156 + 2.33) * 43758.5453) }

    func trace(_ samples: Int = 40, _ position: (Double) -> CGPoint) -> Path {
        var path = Path()
        path.move(to: position(0))
        for index in 1...samples { path.addLine(to: position(Double(index) / Double(samples))) }
        return path
    }

    func ring(_ r: Double, aspect: Double = 1, tilt: Double = 0, start: Double = 0,
              span: Double = 2 * .pi, x: Double = 0, y: Double = 0) -> Path {
        let c = cos(tilt), s = sin(tilt)
        return trace { p in
            let a = start + span * p, u = r * cos(a), v = r * aspect * sin(a)
            return point(x + c * u - s * v, y + s * u + c * v)
        }
    }

    func polygon(_ corners: [CGPoint]) -> Path {
        var path = Path()
        path.addLines(corners)
        path.closeSubpath()
        return path
    }

    func line(_ path: Path, width: Double, alpha: Double, glow: Bool = false, color: Color? = nil) {
        let color = color ?? tint
        if glow {
            context.stroke(path, with: .color(color.opacity(alpha * 0.16)),
                           style: StrokeStyle(lineWidth: (width + 0.083) * radius, lineCap: .round, lineJoin: .round))
        }
        context.stroke(path, with: .color(color.opacity(alpha)),
                       style: StrokeStyle(lineWidth: max(0.65, width * radius), lineCap: .round, lineJoin: .round))
    }

    func fill(_ path: Path, _ alpha: Double, color: Color? = nil) {
        context.fill(path, with: .color((color ?? tint).opacity(alpha)))
    }

    func rect(_ p: CGPoint, width: Double, height: Double) -> CGRect {
        CGRect(x: p.x - width * radius / 2, y: p.y - height * radius / 2, width: width * radius, height: height * radius)
    }

    func dot(_ p: CGPoint, _ width: Double, _ alpha: Double) {
        fill(Path(ellipseIn: rect(p, width: width, height: width)), alpha)
    }

    func bloom(_ p: CGPoint, _ w: Double, _ h: Double, _ alpha: Double) {
        guard alpha > 0.01 else { return }
        var layer = context
        layer.translateBy(x: p.x, y: p.y)
        layer.scaleBy(x: w * radius, y: h * radius)
        layer.fill(Path(ellipseIn: CGRect(x: -1, y: -1, width: 2, height: 2)),
                   with: .radialGradient(Gradient(stops: [.init(color: tint.opacity(alpha), location: 0),
                                                         .init(color: tint.opacity(alpha * 0.36), location: 0.46),
                                                         .init(color: .clear, location: 1)]),
                                         center: .zero, startRadius: 0, endRadius: 1))
    }
}
