import SwiftUI

struct ReachyMark: View {
    let phase: DialogueStageState.Phase
    let level: Double
    let startupAt: Date?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.stageAppearance) private var appearance
    @State private var introFinished = false
    @State private var anchor = Date.now
    @State private var accumulated = 0.0

    var body: some View {
        Group {
            if let startupAt, !reduceMotion, !introFinished,
               Date.now.timeIntervalSince(startupAt) < StartupRibbon.duration {
                TimelineView(.animation(minimumInterval: 1.0 / 60)) { tick in
                    StartupRibbon(progress: tick.date.timeIntervalSince(startupAt) / StartupRibbon.duration)
                }
                .task(id: startupAt) {
                    let remaining = StartupRibbon.duration - Date.now.timeIntervalSince(startupAt)
                    do { try await Task.sleep(for: .seconds(max(0, remaining))) }
                    catch { return }
                    introFinished = true
                }
            } else {
                GeometryReader { proxy in
                    let radius = StartupRibbon.radius(in: proxy.size)
                    let animate = !reduceMotion && (appearance.motion != .voice || appearance.glitch || level > 0)
                    TimelineView(.animation(minimumInterval: 1.0 / 30, paused: !animate)) { tick in
                        let time = accumulated + max(0, tick.date.timeIntervalSince(anchor)) * appearance.speed
                        animatedGlyph(radius: radius, time: time)
                    }
                    .frame(width: 2.54 * radius, height: 2.54 * radius)
                    .position(x: proxy.size.width / 2, y: proxy.size.height / 2)
                    .animation(reduceMotion ? nil : .easeOut(duration: 0.15), value: phase)
                    .animation(reduceMotion ? nil : .easeOut(duration: 0.13), value: level)
                }
            }
        }
        .onChange(of: appearance.speed) { previous, _ in
            let now = Date.now
            accumulated += max(0, now.timeIntervalSince(anchor)) * previous
            anchor = now
        }
        .shadow(color: .black.opacity(0.32), radius: 7, x: 0, y: 4)
        .accessibilityHidden(true)
    }

    private func animatedGlyph(radius: CGFloat, time: Double) -> some View {
        let glitch = appearance.glitch && !reduceMotion
        let motion = reduceMotion ? MarkPose(mode: .voice, phase: .ready, level: 0, time: 0)
            : MarkPose(mode: appearance.motion, phase: phase, level: level, time: time)
        let glyph = StageGlyph(preset: appearance.mark, radius: radius, level: reduceMotion ? 0 : level,
                               time: time, glitch: glitch)
        let tear = MarkPose.glitch(at: time)
        return glyph.overlay {
            if glitch, appearance.mark != .fractured, tear.amount > 0 {
                glyph
                    .colorMultiply(Color(hex: 0x86CFF6))
                    .offset(x: radius * 0.15 * tear.amount)
                    .mask { Rectangle().frame(height: radius * 0.13).offset(y: radius * tear.position) }
                    .opacity(tear.amount * 0.62)
            }
        }
        .scaleEffect(x: motion.xScale, y: motion.yScale)
        .rotationEffect(.degrees(motion.degrees))
        .offset(x: radius * motion.x, y: radius * motion.y)
    }
}

struct StartupRibbon: View {
    static let duration: TimeInterval = 2.45
    let progress: Double

    nonisolated static func radius(in size: CGSize) -> CGFloat { min(size.height * 0.27, size.width * 0.11) }
    nonisolated static func ringWidth(_ radius: CGFloat) -> CGFloat { max(2, radius * 0.034) }

    var body: some View {
        Canvas { context, size in
            let samples = 144
            let radius = Self.radius(in: size)
            let ringWidth = Self.ringWidth(radius)
            let time = min(1, max(0, progress))
            let spread = smooth(time / 0.27) * (1 - smooth((time - 0.56) / 0.44))
            let spin = time * 2.5
            let cx = size.width / 2, cy = size.height / 2
            let wide = size.width * 0.465, tall = min(size.height * 0.33, size.width * 0.105)

            func point(_ angle: Double) -> CGPoint {
                CGPoint(x: cx + mix(radius, wide, spread) * cos(angle),
                        y: cy + mix(radius * sin(angle), tall * sin(3 * angle + spin), spread))
            }

            let edges = (0...samples).map { index -> Edge in
                let angle = Double(index) / Double(samples) * 2 * .pi
                let pointOnRibbon = point(angle)
                let left = point(angle - 0.002), right = point(angle + 0.002)
                let dx = right.x - left.x, dy = right.y - left.y
                let d = max(hypot(dx, dy), 0.001)
                let twist = cos(2 * angle - spin)
                let ribbonWidth = wide * (0.006 + 0.064 * abs(twist))
                let halfWidth = mix(ringWidth, ribbonWidth, spread) / 2
                let nx = -dy / d * halfWidth, ny = dx / d * halfWidth
                return Edge(outer: CGPoint(x: pointOnRibbon.x + nx, y: pointOnRibbon.y + ny),
                            inner: CGPoint(x: pointOnRibbon.x - nx, y: pointOnRibbon.y - ny),
                            depth: sin(angle), highlight: 0.60 + 0.40 * abs(twist))
            }

            for index in (0..<samples).sorted(by: { edges[$0].depth < edges[$1].depth }) {
                let a = edges[index], b = edges[index + 1]
                let shape = Path { path in
                    path.move(to: a.outer)
                    path.addLines([b.outer, b.inner, a.inner])
                    path.closeSubpath()
                }
                let shade = mix(1, a.highlight, spread)
                let color = Color(red: 0.97 * shade, green: 0.956 * shade, blue: 0.93 * shade)
                context.fill(shape, with: .color(color))
                context.stroke(shape, with: .color(color), lineWidth: 0.5)
            }
        }
    }

    private struct Edge {
        let outer: CGPoint
        let inner: CGPoint
        let depth: Double
        let highlight: Double
    }

    nonisolated private func mix(_ a: Double, _ b: Double, _ t: Double) -> Double { a + (b - a) * t }

    nonisolated private func smooth(_ value: Double) -> Double {
        let t = min(1, max(0, value))
        return t * t * (3 - 2 * t)
    }
}
