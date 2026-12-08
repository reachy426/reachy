import SwiftUI

nonisolated struct GlyphBrush {
    let context: GraphicsContext
    let center: CGPoint
    let radius: CGFloat
    let width: CGFloat
    let ink: Color
    let cool: Color

    func point(_ x: Double, _ y: Double) -> CGPoint {
        CGPoint(x: center.x + x * radius, y: center.y + y * radius)
    }

    func line(_ points: [CGPoint], closed: Bool = false) -> Path {
        Path { path in
            path.addLines(points)
            if closed { path.closeSubpath() }
        }
    }

    func poly(_ points: [(Double, Double)], closed: Bool = false) -> Path {
        line(points.map { point($0.0, $0.1) }, closed: closed)
    }

    func ellipse(_ x: Double, _ y: Double, _ rx: Double, _ ry: Double) -> Path {
        let p = point(x - rx, y - ry)
        return Path(ellipseIn: CGRect(origin: p, size: CGSize(width: rx * 2 * radius, height: ry * 2 * radius)))
    }

    func stroke(_ path: Path, _ color: Color? = nil, _ multiplier: Double = 1) {
        context.stroke(path, with: .color(color ?? ink),
                       style: StrokeStyle(lineWidth: width * multiplier, lineCap: .round, lineJoin: .round))
    }

    func fill(_ path: Path, _ color: Color) {
        context.fill(path, with: .color(color))
    }
}
