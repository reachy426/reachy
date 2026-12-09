import SwiftUI

struct CaptionInkPainter {
    let kind: CaptionInk
    let size: CGFloat
    let base: CGColor

    private var width: CGFloat { max(0.9, size * 0.10) }
    private var black: CGColor { Self.color(0x171620) }
    private var ivory: CGColor { Self.color(0xFFF7E8) }

    func paint(_ path: CGPath, in ctx: CGContext) {
        var fill = base
        ctx.saveGState()
        defer { ctx.restoreGState() }
        switch kind {
        case .original: break
        case .fine:
            fill = ivory
            stroke(path, black, width, in: ctx)
        case .heavy:
            fill = Self.color(0xFFBC68)
            stroke(path, black, width * 1.85, in: ctx)
        case .sticker:
            fill = Self.color(0x623742)
            ctx.saveGState()
            ctx.translateBy(x: width * 0.55, y: -width * 0.63)
            ctx.setShadow(offset: .zero, blur: width * 0.75, color: black)
            stroke(path, black, width * 2.05, in: ctx)
            ctx.restoreGState()
            stroke(path, ivory, width * 2.05, in: ctx)
        case .doubleOutline:
            fill = Self.color(0xFFDB75)
            stroke(path, ivory, width * 2.2, in: ctx)
            stroke(path, black, width * 1.22, in: ctx)
        case .hollow:
            stroke(path, black, width * 1.5, in: ctx)
            stroke(path, ivory, width * 0.68, in: ctx)
            return
        case .metal:
            fill = Self.color(0xEBEDFA)
            metal(path, in: ctx)
        case .neon:
            fill = Self.color(0xDAFEFF)
            ctx.saveGState()
            ctx.setShadow(offset: .zero, blur: width * 2.0, color: Self.color(0x46CBEC))
            stroke(path, Self.color(0x59DAF4), width * 1.1, in: ctx)
            ctx.restoreGState()
            stroke(path, Self.color(0xA1F8FF), width * 0.72, in: ctx)
        case .handDrawn:
            fill = Self.color(0xFDECCD)
            stroke(roughened(path), Self.color(0x493329), width * 1.18, in: ctx)
        case .worn:
            fill = Self.color(0xF3D5A7)
            ctx.setLineDash(phase: width * 0.4, lengths: [width * 2.6, width * 0.56, width * 1.15, width * 0.36])
            stroke(path, Self.color(0x503B47), width * 1.5, in: ctx)
        }
        ctx.setFillColor(fill)
        ctx.addPath(path)
        ctx.fillPath()
    }

    func trace(_ path: CGPath, in ctx: CGContext, progress: Double) {
        let contour = progress < 1 ? Path(path).trimmedPath(from: 0, to: progress).cgPath : path
        stroke(contour, black, width * 1.25, in: ctx)
        stroke(contour, ivory, width * 0.62, in: ctx)
    }

    private func stroke(_ path: CGPath, _ color: CGColor, _ width: CGFloat, in ctx: CGContext) {
        ctx.setStrokeColor(color)
        ctx.setLineWidth(width)
        ctx.setLineCap(.round)
        ctx.setLineJoin(.round)
        ctx.addPath(path)
        ctx.strokePath()
    }

    private func metal(_ path: CGPath, in ctx: CGContext) {
        let edge = path.copy(strokingWithWidth: width * 1.6, lineCap: .round, lineJoin: .round, miterLimit: 2)
        let colors = [0x42354F, 0xB19AB8, 0xFCF2CC, 0x716278, 0xC4D7F0].map { Self.color(UInt32($0)) }
        guard let gradient = CGGradient(colorsSpace: CGColorSpace(name: CGColorSpace.sRGB),
                                        colors: colors as CFArray, locations: [0, 0.32, 0.53, 0.59, 1]) else { return }
        let box = edge.boundingBoxOfPath
        guard box.width > 0, box.height > 0 else { return }
        ctx.saveGState()
        ctx.addPath(edge)
        ctx.clip()
        ctx.drawLinearGradient(gradient, start: CGPoint(x: box.minX, y: box.minY), end: CGPoint(x: box.maxX, y: box.maxY), options: [])
        ctx.restoreGState()
    }

    private func roughened(_ path: CGPath) -> CGPath {
        let irregular = CGMutablePath()
        let amplitude = max(0.16, size * 0.018)
        func nudge(_ p: CGPoint) -> CGPoint {
            CGPoint(x: p.x + amplitude * sin(p.y * 1.6 + p.x * 0.79),
                    y: p.y + amplitude * cos(p.x * 1.44 - p.y * 0.67))
        }
        path.applyWithBlock { point in
            let element = point.pointee
            let p = element.points
            switch element.type {
            case .moveToPoint: irregular.move(to: nudge(p[0]))
            case .addLineToPoint: irregular.addLine(to: nudge(p[0]))
            case .addQuadCurveToPoint: irregular.addQuadCurve(to: nudge(p[1]), control: nudge(p[0]))
            case .addCurveToPoint: irregular.addCurve(to: nudge(p[2]), control1: nudge(p[0]), control2: nudge(p[1]))
            case .closeSubpath: irregular.closeSubpath()
            @unknown default: break
            }
        }
        return irregular
    }

    static func color(_ rgb: UInt32) -> CGColor {
        CGColor(srgbRed: CGFloat(rgb >> 16) / 255, green: CGFloat(rgb >> 8 & 255) / 255,
                blue: CGFloat(rgb & 255) / 255, alpha: 1)
    }
}
