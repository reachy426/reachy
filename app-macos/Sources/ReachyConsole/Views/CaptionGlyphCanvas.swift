import CoreText
import SwiftUI

struct CaptionGlyphCanvas: View {
    @Environment(\.lineLimit) private var lineLimit
    let text: String
    let fonts: DialogueFonts
    let size: CGFloat
    let speaker: DialogueTypeface.Speaker
    let ink: CaptionInk
    let motion: CaptionProgress

    var body: some View {
        GeometryReader { proxy in
            let layout = CaptionGlyphLayout.resolve(.init(text: text, han: fonts.han, latin: fonts.latin, pointSize: size,
                size: proxy.size, lines: min(3, lineLimit ?? 3), minimumScale: speaker == .user ? 1 : 0.74,
                medium: speaker != .user))
            let painter = CaptionInkPainter(kind: ink, size: layout.pointSize,
                                            base: CaptionInkPainter.color(speaker == .robot ? 0xF7F4EE : 0xD6CFC1))
            // Let strokes, glow and particles extend past the measured face without moving the line.
            let bleed = max(13, layout.pointSize * 0.36)
            Canvas { context, bounds in
                context.withCGContext { ctx in
                    ctx.translateBy(x: bleed, y: bounds.height - bleed)
                    ctx.scaleBy(x: 1, y: -1)
                    draw(layout, painter: painter, width: proxy.size.width, in: ctx)
                }
            }
            .padding(-bleed)
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    private func draw(_ layout: CaptionGlyphLayout, painter: CaptionInkPainter, width: CGFloat, in ctx: CGContext) {
        let progress = motion.text
        guard progress > 0 else { return }
        let effect = progress < 1 ? motion.effect : .none
        let visible = Int(ceil(progress * Double(layout.count)))
        var caret: CGPoint?
        for glyph in layout.glyphs {
            if effect == .typewriter, glyph.cluster >= visible { continue }
            let rank = Double(glyph.cluster) / Double(max(1, layout.count - 1))
            let local = effect == .stagger ? CaptionProgress.unit((progress - 0.55 * rank) / 0.45) : progress
            guard local > 0 else { continue }
            ctx.saveGState()
            ctx.translateBy(x: glyph.origin.x, y: glyph.origin.y)
            if effect == .stagger { ctx.translateBy(x: 0, y: -5 * (1 - local)) }
            if effect == .tracking { ctx.translateBy(x: (width / 2 - glyph.origin.x) * 0.18 * (1 - progress), y: 0) }
            if effect == .stagger || effect == .tracking { ctx.setAlpha(local) }
            if let path = glyph.path, !path.isEmpty {
                paint(path, effect: effect, progress: local, cluster: glyph.cluster, count: layout.count, painter: painter, in: ctx)
                if effect == .typewriter { caret = CGPoint(x: glyph.origin.x + path.boundingBoxOfPath.maxX + 2, y: glyph.origin.y) }
            } else {
                if effect.needsGlyphs && effect != .typewriter { ctx.setAlpha(local) }
                ctx.textMatrix = .identity
                ctx.textPosition = CGPoint(x: -glyph.runPosition.x, y: -glyph.runPosition.y)
                CTRunDraw(glyph.run, ctx, CFRange(location: glyph.index, length: 1))
            }
            ctx.restoreGState()
        }
        if effect == .typewriter, let caret {
            ctx.setFillColor(CaptionInkPainter.color(0xEAC988))
            ctx.fill(CGRect(x: caret.x, y: caret.y, width: 1.15, height: layout.pointSize * 0.72))
        }
    }

    private func paint(_ path: CGPath, effect: CaptionEffect, progress: Double, cluster: Int, count: Int,
                       painter: CaptionInkPainter, in ctx: CGContext) {
        switch effect {
        case .outline:
            painter.trace(path, in: ctx, progress: CaptionProgress.unit(progress / 0.62))
            ctx.setAlpha(CaptionProgress.unit((progress - 0.48) / 0.52))
            painter.paint(path, in: ctx)
        case .assemble:
            assemble(path, progress: progress, cluster: cluster, painter: painter, in: ctx)
        case .glitch:
            glitch(path, progress: progress, painter: painter, in: ctx)
        case .dissolve:
            painter.paintFading(path, opacity: progress * progress, in: ctx)
            if cluster.isMultiple(of: max(1, count / 48)) { particles(path, progress: progress, cluster: cluster, painter: painter, in: ctx) }
        default:
            painter.paint(path, in: ctx)
        }
    }

    private func assemble(_ path: CGPath, progress: Double, cluster: Int, painter: CaptionInkPainter, in ctx: CGContext) {
        let box = path.boundingBoxOfPath.insetBy(dx: -painter.size * 0.2, dy: -painter.size * 0.2)
        for shard in 0..<3 {
            let direction = Double((shard + cluster) % 3 - 1)
            ctx.saveGState()
            ctx.setAlpha(min(1, progress * 1.7))
            ctx.translateBy(x: 10 * direction * (1 - progress), y: Double(shard - 1) * 7 * (1 - progress))
            ctx.clip(to: CGRect(x: box.minX, y: box.minY + box.height * Double(shard) / 3,
                                width: box.width, height: box.height / 3 + 0.25))
            painter.paint(path, in: ctx)
            ctx.restoreGState()
        }
    }

    private func glitch(_ path: CGPath, progress: Double, painter: CaptionInkPainter, in ctx: CGContext) {
        let box = path.boundingBoxOfPath
        let shift = (1 - progress) * 3.2
        for band in 0..<2 {
            ctx.saveGState()
            ctx.setAlpha(min(0.48, progress * 1.7, (1 - progress) * 1.6))
            ctx.translateBy(x: band == 0 ? -shift : shift, y: 0)
            ctx.clip(to: CGRect(x: box.minX, y: box.minY + box.height * Double(band) / 2,
                                width: box.width, height: box.height / 2))
            ctx.setFillColor(CaptionInkPainter.color(band == 0 ? 0x50D9FF : 0xF070A6))
            ctx.addPath(path)
            ctx.fillPath()
            ctx.restoreGState()
        }
        painter.paintFading(path, opacity: progress, in: ctx)
    }

    private func particles(_ path: CGPath, progress: Double, cluster: Int, painter: CaptionInkPainter, in ctx: CGContext) {
        let box = path.boundingBoxOfPath
        ctx.setAlpha(2.8 * progress * (1 - progress))
        ctx.setFillColor(painter.base)
        for index in 0..<12 {
            let seed = Double(index * 17 + cluster * 31)
            let x = box.minX + (sin(seed) * 0.5 + 0.5) * box.width
            let y = box.minY + (cos(seed * 1.72) * 0.5 + 0.5) * box.height
            guard path.contains(CGPoint(x: x, y: y)) else { continue }
            let radius = max(0.7, painter.size * 0.052)
            ctx.fillEllipse(in: CGRect(x: x + 10 * sin(seed * 0.71) * (1 - progress),
                                       y: y + 8 * cos(seed * 2.4) * (1 - progress), width: radius, height: radius))
        }
    }
}

private extension CaptionInkPainter {
    func paintFading(_ path: CGPath, opacity: Double, in ctx: CGContext) {
        ctx.saveGState()
        ctx.setAlpha(opacity)
        paint(path, in: ctx)
        ctx.restoreGState()
    }
}
