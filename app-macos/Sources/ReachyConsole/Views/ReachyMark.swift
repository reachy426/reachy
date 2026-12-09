import SwiftUI

struct ReachyMark: View {
    let phase: DialogueStageState.Phase
    let level: Double
    let startupAt: Date?
    var pitch: Double = 0
    var accent: Double = 0
    var cadence: Double = 0
    var kick: MusicStageBeat.Pulse? = nil
    var kickIndex: Int? = nil
    var reachyOff = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.stageFullScreen) private var fullScreen
    @Environment(\.stageAppearance) private var appearance
    @State private var introFinished = false
    @State private var clock = MarkClock()
    @State private var seed: UInt64 = 0
    @State private var crossStarted: Date?

    private var profile: GlyphProfile { appearance.glyph(reachyOff: reachyOff) }

    var body: some View {
        let voiced = phase == .listening || phase == .speaking
        let rate = profile.speed * (1 + (voiced ? 1.15 * cadence : 0))
        Group {
            if let startupAt, !reduceMotion, !introFinished,
               Date.now.timeIntervalSince(startupAt) < GlyphOverture.duration {
                StageFrames(interval: 1.0 / 60, paused: false) { date in
                    GlyphOverture(mark: profile.mark,
                                  progress: date.timeIntervalSince(startupAt) / GlyphOverture.duration,
                                  reachyOff: reachyOff)
                }
                .task(id: startupAt) {
                    let remaining = GlyphOverture.duration - Date.now.timeIntervalSince(startupAt)
                    do { try await Task.sleep(for: .seconds(max(0, remaining))) }
                    catch { return }
                    clock = MarkClock(anchor: .now)
                    clock.retime(to: rate, at: .now)
                    introFinished = true
                }
            } else {
                GeometryReader { proxy in
                    let radius = StartupRibbon.radius(in: proxy.size)
                    let animate = !reduceMotion && (profile.mark.hasIdleMotion || profile.glitch
                        || (profile.mark.usesSharedPose && profile.motion != .voice) || level > 0 || kick != nil)
                    Group {
                        if profile.mark == .sleepCross {
                            crossGlyph(radius: radius)
                        } else {
                            StageFrames(interval: 1.0 / 60, paused: !animate) { date in
                                let pulse = reduceMotion ? 0 : kick?.energy(at: date) ?? 0
                                animatedGlyph(radius: radius, time: clock.time(at: date), at: date)
                                    .scaleEffect(profile.mark.usesSharedPose ? 1 + 0.16 * pulse : 1)
                            }
                        }
                    }
                    .id(profile.mark)
                    .transition(.opacity)
                    .animation(reduceMotion ? nil : .easeOut(duration: 0.20), value: profile.mark)
                    .frame(width: 2.54 * radius, height: 2.54 * radius)
                    .position(x: proxy.size.width / 2, y: proxy.size.height / 2)
                    .animation(reduceMotion ? nil : .easeOut(duration: 0.15), value: phase)
                    .animation(reduceMotion ? nil : .easeOut(duration: 0.13), value: level)
                    .animation(reduceMotion ? nil : .easeOut(duration: 0.15), value: pitch)
                    .animation(reduceMotion ? nil : .easeOut(duration: 0.18), value: accent)
                }
            }
        }
        .onChange(of: rate, initial: true) { _, rate in
            if seed == 0 { seed = UInt64.random(in: 1 ... .max) }
            clock.retime(to: rate, at: .now)
        }
        // 全屏零模糊/零阴影：阴影也是一次整层高斯，画面几乎看不出差别
        .shadow(color: .black.opacity(fullScreen ? 0 : 0.32),
                radius: fullScreen ? 0 : 7, x: 0, y: fullScreen ? 0 : 4)
        .accessibilityHidden(true)
    }

    private func crossGlyph(radius: CGFloat) -> some View {
        let following = kick != nil
        return TimelineView(.animation(minimumInterval: 1.0 / 60, paused: reduceMotion || (crossStarted == nil && !following))) { tick in
            let time = crossStarted.map { max(0, tick.date.timeIntervalSince($0)) * profile.speed }
            animatedGlyph(radius: radius, time: time ?? 0, at: tick.date, arrival: reduceMotion ? nil : time)
        }
        .task(id: reduceMotion ? nil : reachyOff) {
            guard !reduceMotion else { crossStarted = nil; return }
            crossStarted = .now
            do { try await Task.sleep(for: .seconds(TwinGlyphs.goodbyeDuration / max(0.25, profile.speed))) }
            catch { return }
            crossStarted = nil
        }
    }

    @ViewBuilder private func animatedGlyph(radius: CGFloat, time: Double, at date: Date, arrival: Double? = nil) -> some View {
        let voiced = profile.mark != .sleepCross && (phase == .listening || phase == .speaking)
        let energy = voiced && !reduceMotion ? sqrt(max(0, min(1, level))) : 0
        let tone = voiced && !reduceMotion ? pitch : 0
        let attack = voiced && !reduceMotion ? accent : 0
        let clock = reduceMotion ? 0 : time
        let legacy = profile.mark.usesSharedPose
        let signal = legacy || reduceMotion ? attack : max(attack, (kick?.energy(at: date) ?? 0) * 0.62)
        let localKick = legacy || reduceMotion ? nil : kick.map {
            GlyphKick(age: date.timeIntervalSince($0.at), strength: $0.strength,
                      duration: $0.duration, crossWink: $0.crossWink ?? .both)
        }
        let body = StageGlyph(preset: profile.mark, radius: radius, level: energy, time: clock, pitch: tone,
                              accent: attack, reachyOff: reachyOff, arrival: arrival,
                              kick: localKick, kickIndex: reduceMotion ? nil : kickIndex)
            .modifier(StageEffects(radius: radius, time: clock, signal: signal,
                                   glitch: profile.glitch, stripe: profile.stripe, reduced: reduceMotion))
        if legacy {
            let motion = MarkPose(mode: reduceMotion ? .voice : profile.motion,
                                  phase: reduceMotion ? .ready : phase, level: energy, time: clock,
                                  pitch: tone, accent: attack, seed: seed)
            body.scaleEffect(x: motion.xScale, y: motion.yScale)
                .rotationEffect(.degrees(motion.degrees))
                .offset(x: radius * motion.x, y: radius * motion.y)
        } else {
            body
        }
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
