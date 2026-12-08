import SwiftUI

struct CRTPhosphor: ViewModifier {
    let enabled: Bool
    @Environment(\.accessibilityReduceTransparency) private var reducedTransparency

    func body(content: Content) -> some View {
        if enabled, !reducedTransparency {
            content.compositingGroup()
                .shadow(color: Color(hex: 0x8EF4AD).opacity(0.28), radius: 3.5)
                .shadow(color: Color(hex: 0x83DDB8).opacity(0.15), radius: 0.8, x: 1.5)
        } else {
            content
        }
    }
}

/// A screen-sized tube surface, separate from the glyph's Stripe mask and native glass.
struct CRTStageSurface: View {
    let oledBlack: Bool

    var body: some View {
        GeometryReader { proxy in
            let size = proxy.size
            let edge = min(size.width, size.height)
            ZStack {
                if !oledBlack {
                    RoundedRectangle(cornerRadius: edge * 0.071)
                        .strokeBorder(.white.opacity(0.14), lineWidth: 0.8)
                        .padding(edge * 0.018)
                    EllipticalGradient(colors: [Color(hex: 0x9EAE9F).opacity(0.10), .clear],
                                       center: .topLeading, endRadiusFraction: 0.69)
                }
                Canvas { context, size in
                    var fine = Path(), wide = Path()
                    let center = size.height / 2
                    let bend = size.width * 0.009
                    // Barrel-shaped scan traces are darkest between rows, even off the glyph.
                    for row in stride(from: 1, to: Int(size.height), by: 4) {
                        let y = CGFloat(row)
                        let lift = (y - center) / max(1, center) * bend
                        let left = CGPoint(x: 0, y: y - lift), right = CGPoint(x: size.width, y: y - lift)
                        let crest = CGPoint(x: size.width / 2, y: y + lift)
                        if row.isMultiple(of: 3) {
                            wide.move(to: left)
                            wide.addQuadCurve(to: right, control: crest)
                        } else {
                            fine.move(to: left)
                            fine.addQuadCurve(to: right, control: crest)
                        }
                    }
                    context.stroke(fine, with: .color(.black.opacity(0.26)), lineWidth: 1)
                    context.stroke(wide, with: .color(.black.opacity(0.42)), lineWidth: 1.45)
                }
                EllipticalGradient(stops: [
                    .init(color: .clear, location: 0.44),
                    .init(color: .black.opacity(0.13), location: 0.74),
                    .init(color: .black.opacity(0.69), location: 1),
                ], center: .center, endRadiusFraction: 0.69)
            }
        }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }
}
