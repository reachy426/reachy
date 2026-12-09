import SwiftUI

struct CaptionFrame: View {
    let kind: CaptionBorder
    let drawn: Double

    var body: some View {
        Canvas { context, size in
            let box = CGRect(origin: .zero, size: size).insetBy(dx: 1.25, dy: 1.25)
            let progress = CaptionProgress.unit(drawn)
            guard box.width > 6, box.height > 6, progress > 0 else { return }
            let dash: [CGFloat] = kind == .dashed ? [4, 3] : []
            for full in paths(in: box) {
                let path = progress < 1 ? full.trimmedPath(from: 0, to: progress) : full
                context.stroke(path, with: .color(ConsolePalette.smoke.opacity(0.85)),
                               style: StrokeStyle(lineWidth: 2.4, lineCap: .round, lineJoin: .round, dash: dash))
                context.stroke(path, with: .color(ConsolePalette.accent),
                               style: StrokeStyle(lineWidth: 1.05, lineCap: .round, lineJoin: .round, dash: dash))
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    private func paths(in box: CGRect) -> [Path] {
        switch kind {
        case .none: []
        case .rectangle, .dashed: [Path(box)]
        case .rounded: [Path(roundedRect: box, cornerRadius: min(9, box.height * 0.25))]
        case .leading: [line([CGPoint(x: box.minX, y: box.minY), CGPoint(x: box.minX, y: box.maxY)])]
        case .underline: [line([CGPoint(x: box.minX, y: box.maxY), CGPoint(x: box.maxX, y: box.maxY)])]
        case .doubleLine: [Path(box), Path(box.insetBy(dx: 3, dy: 3))]
        case .corners: corners(of: box)
        }
    }

    private func corners(of box: CGRect) -> [Path] {
        let arm = min(12, box.width * 0.25, box.height * 0.37)
        return [(box.minX, box.minY, 1, 1), (box.maxX, box.minY, -1, 1),
                (box.minX, box.maxY, 1, -1), (box.maxX, box.maxY, -1, -1)].map { x, y, dx, dy in
            line([CGPoint(x: x, y: y + CGFloat(dy) * arm), CGPoint(x: x, y: y),
                  CGPoint(x: x + CGFloat(dx) * arm, y: y)])
        }
    }

    private func line(_ points: [CGPoint]) -> Path { Path { $0.addLines(points) } }
}
