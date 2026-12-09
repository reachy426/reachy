import AppKit
import SwiftUI

struct VoiceHalo: View {
    let phase: DialogueStageState.Phase
    let level: Double
    let radius: CGFloat
    var accent = 0.0
    var musicAccent: MusicStageBeat.Pulse? = nil
    var reachyOff = false
    var musicPlaying = false
    var kickIndex: Int? = nil
    var cover: AlbumCover.Source? = nil
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.stageAppearance) private var appearance
    @State private var startedAt: Date?
    @State private var elapsed: TimeInterval = 0
    @State private var motion: HaloMotion?
    @State private var lastWarm = false
    @State private var choice: HaloChoice?
    @State private var accentSteps = 0
    @State private var artwork: (source: AlbumCover.Source, rgb: UInt32)?

    private var visible: Bool { phase == .listening || phase == .speaking }
    private var style: HaloStyle { appearance.glyph(reachyOff: reachyOff).halo }
    private var effect: HaloColorEffect { appearance.glyph(reachyOff: reachyOff).haloEffect }
    private var colorMode: HaloColorEffect { musicPlaying ? effect : .fixed }
    private var coverRequest: AlbumCover.Source? { colorMode != .fixed ? cover : nil }
    private var moving: Bool { !reduceMotion && (visible || musicAccent != nil || colorMode == .flow) }

    var body: some View {
        let intensity = reduceMotion ? 0.75 : 0.65 + level * 0.30
        let warm = visible ? phase == .speaking : (musicAccent != nil || lastWarm)
        let selected = choice.flatMap { $0.style == style || (style == .random && $0.style != .reachyOff) ? $0 : nil }
            ?? .preview(style, warm: warm)
        let idle = style == .reachyOff ? 0.68 : colorMode == .fixed ? 0 : 0.48
        let base = reachyOff ? appearance.offHaloRGB : (warm ? appearance.speakTint : appearance.listenTint)
        let dominant = coverRequest == artwork?.source ? artwork?.rgb ?? base : base
        let palette = colorMode == .fixed ? nil : HaloPalette(rgb: dominant)
        StageFrames(interval: 1.0 / 60, paused: !moving) { date in
            let runTime = startedAt.map { max(0, date.timeIntervalSince($0)) } ?? 0
            let time = reduceMotion ? 0 : elapsed + runTime
            let pulse = reduceMotion ? 0 : musicAccent?.energy(at: date) ?? 0
            let kickStep = musicPlaying ? max(0, kickIndex ?? 0) % 28 : 0
            let signal = reduceMotion ? .still : HaloSignal(time: time, level: visible ? level : 0,
                accent: visible ? accent : 0, pulse: pulse, steps: accentSteps + kickStep)
            let frame = (motion ?? .preview).frame(at: time, classic: selected.style == .classic)
            let light = HaloLight(frame: frame, radius: radius, warm: warm, tintRGB: base,
                                  tintColor: colorMode == .kick ? palette?.kickColor(reduceMotion ? nil : kickIndex) : nil,
                                  choice: selected, signal: signal)
            Group {
                if colorMode == .flow, let palette {
                    palette.gradient(angle: reduceMotion ? 0 : (elapsed + runTime) * 24).mask { light }
                } else {
                    light
                }
            }
                .scaleEffect(selected.style == .reachyOff ? 1 + 0.18 * pulse : 1)
                .opacity(max(visible ? intensity : idle, pulse))
                .animation(reduceMotion ? nil : .easeOut(duration: 0.24), value: visible)
                .animation(reduceMotion ? nil : .easeOut(duration: 0.16), value: intensity)
        }
        .task(id: coverRequest) {
            guard let source = coverRequest else { artwork = nil; return }
            if let rgb = await AlbumCover.color(for: source), !Task.isCancelled, coverRequest == source {
                withAnimation(reduceMotion ? nil : .easeOut(duration: 0.24)) { artwork = (source, rgb) }
            }
        }
        .onChange(of: phase, initial: true) { _, phase in
            guard visible else { return }
            lastWarm = phase == .speaking
            choice = .next(for: style, after: choice)
        }
        .onChange(of: style) { _, style in
            choice = visible ? .next(for: style, after: choice) : nil
        }
        .onChange(of: visible && accent >= 0.36) { _, stressed in
            if stressed { accentSteps = (accentSteps + 1) % 28 }
        }
        .onChange(of: moving, initial: true) { _, moving in
            if moving {
                if motion == nil { motion = HaloMotion(seed: UInt64.random(in: .min ... .max)) }
                startedAt = .now
            } else if let startedAt {
                elapsed += max(0, Date.now.timeIntervalSince(startedAt))
                self.startedAt = nil
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

struct HaloLight: View {
    let frame: HaloFlowFrame
    let radius: CGFloat
    let warm: Bool
    var tintRGB: UInt32? = nil
    var tintColor: Color? = nil
    var choice = HaloChoice.preview(.fog)
    var signal = HaloSignal.still

    private static let textures = Dictionary(uniqueKeysWithValues: HaloStyle.fixed.flatMap(\.textures).compactMap { name in
        ConsoleAssets.bundle.url(forResource: name, withExtension: "png", subdirectory: "Halo")
            .flatMap(NSImage.init(contentsOf:)).map { (name, $0) }
    })

    var body: some View {
        let tint = tintColor ?? Color(hex: tintRGB ?? (warm ? 0xFFC263 : 0x60CFFF))
        if choice.style == .reachyOff {
            offArcs(tint)
        } else if choice.style.category != .original {
            HaloArtwork(style: choice.style, radius: radius, tint: tint, signal: signal)
        } else if choice.style == .classic, let classic = frame.classic, let mask = Self.textures["classic"] {
            let shade = tint.mix(with: classic.tint >= 0 ? .white : .black, by: abs(classic.tint) * 0.14)
            ZStack {
                cloud(mask, extent: classic.extent, tint: shade).opacity(0.43 * classic.brightness)
                ForEach(classic.clouds.indices, id: \.self) { index in
                    let patch = classic.clouds[index]
                    cloud(mask, extent: patch.extent, tint: shade)
                        .offset(x: radius * patch.x, y: radius * patch.y)
                        .opacity(patch.opacity * classic.brightness)
                }
            }
            .scaleEffect(1 + signal.pulse * 0.12)
        } else if let texture = Self.textures[choice.texture] ?? Self.textures["fog"] {
            let pose = HaloTexturePose(style: choice.style, drift: frame, signal: signal)
            mask(texture, tint: tint)
                .frame(width: radius * 5.4, height: radius * 4.78)
                .scaleEffect(x: pose.width, y: pose.height)
                .rotationEffect(.degrees(pose.tilt))
                .offset(x: radius * pose.x, y: radius * pose.y)
                .opacity(pose.brightness)
        }
    }

    private func offArcs(_ tint: Color) -> some View {
        Canvas { context, size in
            let center = CGPoint(x: size.width / 2, y: size.height / 2)
            for (start, end) in [(20.0, 150.0), (200.0, 330.0)] {
                var arc = Path()
                arc.addArc(center: center, radius: radius * 1.48, startAngle: .degrees(start),
                           endAngle: .degrees(end), clockwise: false)
                context.stroke(arc, with: .color(tint.opacity(0.10)),
                               style: StrokeStyle(lineWidth: radius * 0.15, lineCap: .round))
                context.stroke(arc, with: .color(tint.opacity(0.82)),
                               style: StrokeStyle(lineWidth: max(1.4, radius * 0.034), lineCap: .round))
            }
        }
    }

    private func cloud(_ image: NSImage, extent: Double, tint: Color) -> some View {
        let diameter = 2 * radius * extent
        return mask(image, tint: tint).frame(width: diameter, height: diameter)
    }

    private func mask(_ image: NSImage, tint: Color) -> some View {
        Image(nsImage: image)
            .renderingMode(.template)
            .resizable()
            .interpolation(.high)
            .foregroundStyle(tint)
    }
}
