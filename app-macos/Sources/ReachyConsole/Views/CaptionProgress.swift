import SwiftUI

nonisolated struct CaptionProgress {
    var effect: CaptionEffect = .none
    var amount = 1.0
    var traceFrame = false
    var lift = 6.0
    var variation = 0
    var emphatic = false

    var text: Double {
        if effect == .none { return 1 }
        return Self.unit(traceFrame ? (amount - 0.12) / 0.88 : amount)
    }

    var frame: Double { traceFrame ? Self.unit(amount / 0.35) : 1 }
    var frameOpacity: Double { traceFrame ? 1 : text }

    static func unit(_ value: Double) -> Double { min(1, max(0, value)) }
}

extension EnvironmentValues {
    @Entry var captionProgress = CaptionProgress()
    @Entry var captionNeedsGlyphs = false
}

struct CaptionReveal: ViewModifier {
    var progress: Double

    func body(content: Content) -> some View {
        content.mask {
            Rectangle().scaleEffect(x: CaptionProgress.unit(progress), y: 1, anchor: .leading)
        }
    }
}

struct CaptionTextEffects: ViewModifier {
    let motion: CaptionProgress

    @ViewBuilder func body(content: Content) -> some View {
        let p = motion.text
        if p >= 1 || motion.effect.needsGlyphs {
            content
        } else {
            switch motion.effect {
            case .none, .original: content
            case .fade: content.opacity(p)
            case .lift: content.offset(y: motion.lift * (1 - p)).opacity(p)
            case .slide: content.offset(y: 18 * (1 - p)).opacity(p)
            case .slideSide: content.offset(x: -26 * (1 - p)).opacity(p)
            case .wipe: content.modifier(CaptionReveal(progress: p))
            case .wipeUp: content.mask { Rectangle().scaleEffect(x: 1, y: p, anchor: .bottom) }
            case .wipeCenter: content.mask { Rectangle().scaleEffect(x: p, y: 1) }
            case .zoom: content.scaleEffect(0.78 + 0.22 * p).opacity(p)
            case .pop: content.scaleEffect(0.78 + 0.22 * p + 0.17 * sin(p * .pi)).opacity(p)
            case .slam: content.scaleEffect(1 + 0.28 * (1 - p)).offset(y: -10 * (1 - p)).opacity(p)
            case .focus: content.blur(radius: 5 * (1 - p)).opacity(p)
            case .flip:
                content.rotation3DEffect(.degrees(77 * (1 - p)), axis: (x: 0, y: 1, z: 0), perspective: 0.55).opacity(p)
            case .foreground: foreground(content, progress: p)
            case .voice, .random: speech(content, progress: p)
            default: content
            }
        }
    }

    @ViewBuilder private func speech(_ content: Content, progress p: Double) -> some View {
        switch motion.effect == .random ? motion.variation : (motion.emphatic ? 1 : 0) {
        case 1: content.scaleEffect(0.96 + 0.04 * p).offset(y: 7 * (1 - p)).opacity(p)
        case 2: content.offset(x: -9 * (1 - p)).opacity(p)
        default: content.offset(y: 3 * (1 - p)).opacity(p)
        }
    }

    private func foreground(_ content: Content, progress: Double) -> some View {
        content.modifier(CaptionReveal(progress: progress))
            .overlay {
                GeometryReader { proxy in
                    let width = min(22, proxy.size.width * 0.15)
                    Rectangle().fill(ConsolePalette.smoke)
                        .overlay(alignment: .leading) { Rectangle().fill(ConsolePalette.accent).frame(width: 1) }
                        .frame(width: width, height: proxy.size.height)
                        .position(x: proxy.size.width * progress + width / 2, y: proxy.size.height / 2)
                        .opacity(min(1, progress * 12, (1 - progress) * 8))
                }
                .clipped()
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            }
    }
}
