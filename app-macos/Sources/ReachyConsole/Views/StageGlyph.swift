import SwiftUI

struct StageGlyph: View {
    @Environment(\.stageAppearance) private var appearance
    let preset: ConsolePreferences.Mark
    let radius: CGFloat
    var level: Double = 0
    var time: TimeInterval = 0
    var pitch: Double = 0
    var accent: Double = 0
    var reachyOff = false
    var arrival: Double? = nil
    var kick: GlyphKick? = nil
    var kickIndex: Int? = nil

    var body: some View {
        Canvas { context, size in
            let center = CGPoint(x: size.width / 2, y: size.height / 2)
            let r = radius * (preset.isCompactEye ? 0.67 : 1)
            let ink = reachyOff ? Color(hex: appearance.offRGB) : ConsolePalette.ink
            let cool = reachyOff ? ink.mix(with: .white, by: 0.18) : Color(hex: appearance.accentRGB)
            let custom = reachyOff || appearance.glyphAccent != nil ? cool : nil
            let width = max(1.25, r * (0.026 + 0.018 * accent))
            let energy = level
            let tone = pitch * energy
            let pi = Double.pi
            let drive = GlyphDrive(time: time, energy: energy, tone: tone, accent: accent,
                                   kick: reachyOff && preset == .sleepCross ? nil : kick, kickIndex: kickIndex)
            let pen = GlyphBrush(context: context, center: center, radius: r, width: width, ink: ink, cool: cool)
            let point = pen.point
            let ellipse = pen.ellipse
            func trace(_ n: Int = 60, _ f: (Double) -> CGPoint) -> Path {
                pen.line((0...n).map { f(Double($0) / Double(n)) })
            }
            func stroke(_ path: Path, _ value: Color? = nil, _ multiplier: Double = 1) {
                pen.stroke(path, value, multiplier)
            }
            switch preset {
            case .circle:
                func ring(_ t: Double) -> CGPoint {
                    let a = t * 2 * pi
                    let rim = 0.9 + 0.10 * energy * sin(3 * a + time * 4)
                    return point(cos(a) * rim * (1 + tone * 0.18), sin(a) * rim * (1 - tone * 0.18))
                }
                stroke(trace(60, ring))
                if let custom { stroke(trace(12) { ring(0.73 + 0.17 * $0) }, custom, 1.6) }
            case .fractured:
                for i in 0..<5 {
                    let angle = Double(i) * 2 * pi / 5
                    let gap = 0.045 + energy * (0.085 + 0.05 * sin(angle + time * 4))
                    let shift = (energy * 0.13 + accent * 0.16) * sin(angle * 2 + time * 3)
                    stroke(trace(18) { t in
                        let a = angle + gap + t * (2 * pi / 5 - 2 * gap)
                        return point(cos(a) * (0.87 + shift) + tone * 0.14, sin(a) * (0.87 + shift))
                    }, i == 1 && custom != nil ? cool : i.isMultiple(of: 2) ? ink : ink.opacity(0.65))
                }
            case .echo:
                for i in 0..<3 {
                    let k = Double(i)
                    let spread = 0.33 + k * (0.22 + energy * 0.085)
                    stroke(ellipse(tone * (k - 1) * 0.16, (k - 1) * accent * 0.14,
                                   spread, spread * (1 + tone * 0.25)), (i == 0 ? custom ?? ink : ink).opacity(1 - k * 0.25))
                }
            case .wave:
                func wave(_ t: Double) -> CGPoint {
                    let x = t * 2 - 1
                    let a = x * (2.1 + tone * 0.65) * pi + time * energy * 4
                    return point(x, sin(a) * (1 - x * x) * (0.14 + energy * 0.52 + accent * 0.17))
                }
                stroke(trace(60, wave))
                if let custom { stroke(trace(18) { wave(0.41 + 0.18 * $0) }, custom, 1.6) }
            case .dots:
                for side in [-1.0, 1.0] {
                    let x = side * (0.27 + energy * 0.30)
                    let y = side * (tone * 0.31 + accent * 0.11)
                    let dot = 0.11 + energy * 0.14
                    context.fill(ellipse(x, y, dot, dot), with: .color(side > 0 ? custom ?? ink : ink))
                    if accent > 0.08 {
                        stroke(ellipse(x, y, dot + 0.09, dot + 0.09), cool.opacity(accent * 0.8), 0.6)
                    }
                }
            case .ribbon:
                for layer in [-1.0, 0, 1] {
                    stroke(trace { t in
                        let a = t * 2 * pi
                        let x = sin(a) * (0.84 + energy * 0.16)
                        let y = sin(2 * a) * (0.25 + energy * 0.34) + x * tone * 0.34
                        return point(x, y + layer * (0.035 + accent * 0.10) * cos(a + time * energy * 3))
                    }, layer == 0 ? ink : cool.opacity(0.55), layer == 0 ? 1.1 : 0.62)
                }
            case .ink:
                for i in 0..<3 {
                    let k = Double(i)
                    stroke(trace { t in
                        let a = t * 2 * pi
                        let rim = 0.73 + k * 0.083 + (0.045 + energy * 0.12) * sin(7 * a + k * 2 + time * 2)
                        return point(cos(a) * rim, sin(a) * rim + tone * sin(a * 3) * 0.19)
                    }, (i == 0 ? custom ?? ink : ink).opacity([0.4, 1.0, 0.23][i]), [0.7, 1.8, 0.58][i])
                }
            case .orbit:
                for i in 0..<3 {
                    let k = Double(i)
                    let tilt = k * pi / 3 + tone * 0.7
                    stroke(trace { t in
                        let a = t * 2 * pi
                        let x = cos(a) * (0.91 + accent * 0.08)
                        let y = sin(a) * (0.26 + energy * 0.38)
                        return point(x * cos(tilt) - y * sin(tilt), x * sin(tilt) + y * cos(tilt))
                    }, i == 1 ? cool : ink.opacity(0.78), 0.78)
                }
            case .prism:
                let vertices = (0..<6).map { i in
                    let a = Double(i) * pi / 3 - pi / 2 + tone * 0.38
                    return point(cos(a) * (0.70 + energy * 0.28), sin(a) * (0.77 + accent * 0.19))
                }
                stroke(pen.line(vertices, closed: true))
                let core = point(tone * 0.30, (energy - 0.5) * 0.40)
                for v in vertices { stroke(pen.line([core, v]), cool.opacity(0.60), 0.68) }
            case .lattice:
                for i in -3...3 {
                    let k = Double(i)
                    stroke(trace(32) { t in
                        let x = 2 * t - 1
                        let y = k * (0.13 + energy * 0.073) + sin(x * 5 + k * 0.49 + time * 3) * (0.06 + 0.24 * energy)
                        return point(x * (0.78 + 0.13 * cos(k / 2)), y + x * tone * 0.32)
                    }, i == 0 ? ink : cool.opacity(0.56 - abs(k) * 0.07), i == 0 ? 1 : 0.7)
                }
            case .almondEye, .catEye, .irisEye, .scanEye, .radarEye, .dotEye,
                 .crescentEye, .facetEye, .lensEye, .eyePinhole:
                EyeGlyphs(pen: pen, drive: drive).draw(preset)
            case .twinEyes, .twinCapsules, .twinHollows, .twinCrescents, .twinPixels,
                 .twinAsymmetry, .sleepCross, .twinEclipse, .twinReeds:
                TwinGlyphs(pen: pen, drive: drive).draw(preset, arrival: arrival)
            case .mitosis, .mycelium, .jellyVeil, .pollen, .diatom, .shedSkin,
                 .coilingFern, .dropletWalk, .murmuration, .tidePool:
                LivingGlyphs(pen: pen, drive: drive).draw(preset)
            case .afterimage, .filmSplice, .stencil, .deadChannel, .ditherMoon, .foldedPrint,
                 .semaphore, .frameSkip, .inkStamp, .pinholeFilm:
                RasterGlyphs(pen: pen, drive: drive).draw(preset)
            case .counterweight, .domino, .flywheel, .escapement, .hangingYoke, .ratchetLatch,
                 .marbleTrack, .foldLever, .dropPress, .overstack:
                KineticGlyphs(pen: pen, drive: drive).draw(preset)
            case .spectrum, .telegraph, .needle, .shutter, .helix, .arcTree, .magnetic, .shuttle, .bellows, .parallax, .pixelFocus:
                InstrumentGlyphs(pen: pen, drive: drive, customizedAccent: custom != nil).draw(preset)
            case .starGate, .terrain, .docking, .uplink, .transfer, .tomogram, .synapse,
                 .lunarRelay, .registry, .celCockpit:
                CinemaGlyphs(pen: pen, energy: energy, tone: tone, accent: accent, time: time).draw(preset)
            }
        }
    }
}
