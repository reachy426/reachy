import AppKit
import SwiftUI

nonisolated struct ConsolePreferences: Codable, Equatable {
    enum Language: String, Codable, CaseIterable, Identifiable {
        case system, zh, en
        var id: Self { self }
        var locale: Locale {
            switch self {
            case .system: Locale(identifier: Locale.preferredLanguages.first ?? Locale.current.identifier)
            case .zh: Locale(identifier: "zh-Hans")
            case .en: Locale(identifier: "en")
            }
        }
    }

    enum MarkMotion: String, Codable, CaseIterable, Identifiable {
        case voice, breathe, drift
        var id: Self { self }
    }

    enum Mark: String, Codable, CaseIterable, Identifiable {
        case dots, twinCapsules, twinHollows, twinCrescents, twinPixels, twinAsymmetry, sleepCross, twinEyes, twinEclipse, twinReeds
        case almondEye, catEye, irisEye, scanEye, radarEye, dotEye, crescentEye, facetEye, lensEye, eyePinhole
        case fractured, circle, echo, wave, ribbon, ink, orbit, prism, lattice
        case spectrum, telegraph, needle, shutter, helix, arcTree, magnetic, shuttle, bellows, parallax
        case starGate, terrain, docking, uplink, transfer, tomogram, synapse, lunarRelay, registry, pixelFocus, celCockpit
        case mitosis, mycelium, jellyVeil, pollen, diatom, shedSkin, coilingFern, dropletWalk, murmuration, tidePool
        case afterimage, filmSplice, stencil, deadChannel, ditherMoon, foldedPrint, semaphore, frameSkip, inkStamp, pinholeFilm
        case counterweight, domino, flywheel, escapement, hangingYoke, ratchetLatch, marbleTrack, foldLever, dropPress, overstack
        var id: Self { self }
    }

    var language = Language.system
    var transparency = 0.57 // Legacy two-slider preferences.
    var windowTint: UInt32 = 0x282B34
    var glassBlur: Double?
    var windowBlurAmount: Double?
    var glassCaptureEnabled: Bool?
    var listenTint: UInt32 = 0x60CFFF
    var speakTint: UInt32 = 0xFFC263
    var stageHaloStyle: HaloStyle?
    var stageHaloColorEffect: HaloColorEffect?
    var transcriptTint: UInt32 = 0x65B6BF
    var mark = Mark.fractured
    var markSpeed: Double?
    var markMotion: MarkMotion?
    var markGlitch: Bool?
    var markCRT: Bool? // Legacy key: the glyph-only Stripe effect.
    var stageCRT: Bool? // Legacy whole-stage CRT toggle.
    var stageDisplayMode: StageDisplayMode?
    var stageOLED: Bool?
    var stageAutoHide: Bool?
    var transcriptMotion: String? // Legacy transcript entrance preset.
    var savedTranscriptMotion: CaptionMotion?
    var savedReplyMotion: CaptionMotion?
    var savedLyricMotion: CaptionMotion?
    var savedCaptionLooks: CaptionLooks?
    var glyphAccent: UInt32?
    var reachyOffColor: UInt32?
    var reachyOffHaloTint: UInt32?
    var savedOffGlyph: GlyphProfile?
    var reachyOffHalo: Bool? // Legacy setting used only to choose the initial Off halo.
    var offLabelStyle: OffStageLabel?
    var offLabelCustomText: String?
    var transcriptHanTypeface: HanTypeface? // Legacy preset keys.
    var transcriptLatinTypeface: LatinTypeface?
    var transcriptFonts: DialogueFonts?
    var replyFonts: DialogueFonts?
    var musicTitleStyle: MusicTextStyle?
    var musicLyricStyle: MusicTextStyle?

    var musicTitle: MusicTextStyle {
        get { musicTitleStyle ?? MusicTextStyle(size: 14) }
        set { musicTitleStyle = newValue }
    }
    var musicLyric: MusicTextStyle {
        get { musicLyricStyle ?? MusicTextStyle(size: 20.3) }
        set { musicLyricStyle = newValue }
    }

    static let defaultGlyphAccent: UInt32 = 0x83CCD9
    var accentRGB: UInt32 { get { glyphAccent ?? Self.defaultGlyphAccent } set { glyphAccent = newValue } }
    var transcriptTypefaces: DialogueFonts {
        get { transcriptFonts ?? DialogueFonts(han: transcriptHanTypeface?.postScriptName,
                                               latin: transcriptLatinTypeface?.postScriptName) }
        set { transcriptFonts = newValue }
    }
    var replyTypefaces: DialogueFonts {
        get { replyFonts ?? DialogueFonts() }
        set { replyFonts = newValue }
    }
    var transcriptSize: Double {
        get { transcriptTypefaces.size ?? 10.5 }
        set { transcriptTypefaces.size = newValue }
    }
    var replySize: Double {
        get { replyTypefaces.size ?? 20.3 }
        set { replyTypefaces.size = newValue }
    }

    var haloStyle: HaloStyle { get { stageHaloStyle ?? .fog } set { stageHaloStyle = newValue } }
    var offRGB: UInt32 { get { reachyOffColor ?? 0x9B9CA1 } set { reachyOffColor = newValue } }
    var offHaloRGB: UInt32 { get { reachyOffHaloTint ?? offRGB } set { reachyOffHaloTint = newValue } }
    var offLabel: OffStageLabel { get { offLabelStyle ?? .notConnected } set { offLabelStyle = newValue } }
    var offLabelText: String { get { offLabelCustomText ?? "" } set { offLabelCustomText = String(newValue.prefix(80)) } }

    var onGlyph: GlyphProfile {
        get { GlyphProfile(mark: mark, motion: motion, speed: speed, glitch: glitch, stripe: stripe,
                           halo: haloStyle, haloColorEffect: stageHaloColorEffect) }
        set {
            mark = newValue.mark; motion = newValue.motion; speed = newValue.speed
            glitch = newValue.glitch; stripe = newValue.stripe; haloStyle = newValue.halo
            stageHaloColorEffect = newValue.haloColorEffect
        }
    }

    var offGlyph: GlyphProfile {
        get { savedOffGlyph ?? GlyphProfile(halo: reachyOffHalo == false ? haloStyle : .reachyOff) }
        set { savedOffGlyph = newValue }
    }

    func glyph(reachyOff: Bool) -> GlyphProfile { reachyOff ? offGlyph : onGlyph }
    var windowBlur: Double {
        get { GlassOptics.percent(windowBlurAmount ?? transparency) }
        set { windowBlurAmount = GlassOptics.percent(newValue) }
    }
    var capture: Bool { get { glassCaptureEnabled ?? false } set { glassCaptureEnabled = newValue } }
    var speed: Double { get { markSpeed ?? 1 } set { markSpeed = newValue } }
    var motion: MarkMotion { get { markMotion ?? .voice } set { markMotion = newValue } }
    var glitch: Bool { get { markGlitch ?? false } set { markGlitch = newValue } }
    var stripe: Bool { get { markCRT ?? false } set { markCRT = newValue } }
    var displayMode: StageDisplayMode {
        get { stageDisplayMode ?? (stageCRT == true ? .crt : .none) }
        set { stageDisplayMode = newValue }
    }
    var oledBlack: Bool { get { stageOLED ?? false } set { stageOLED = newValue } }
    var hideControls: Bool { get { stageAutoHide ?? false } set { stageAutoHide = newValue } }
    var transcriptCueMotion: CaptionMotion {
        get { savedTranscriptMotion ?? .init() }
        set { savedTranscriptMotion = newValue }
    }
    var replyCueMotion: CaptionMotion {
        get { savedReplyMotion ?? .init() }
        set { savedReplyMotion = newValue }
    }
    var lyricCueMotion: CaptionMotion {
        get { savedLyricMotion ?? .init() }
        set { savedLyricMotion = newValue }
    }

    mutating func restoreCaptionDefaults() {
        savedTranscriptMotion = nil
        savedReplyMotion = nil
        savedLyricMotion = nil
        savedCaptionLooks = nil
    }

    static func load(_ defaults: UserDefaults = .standard) -> Self {
        guard let data = defaults.data(forKey: "consoleAppearance"),
              var saved = try? JSONDecoder().decode(Self.self, from: data) else { return .init() }
        if saved.glassBlur == nil, saved.windowTint == 0xEAC988 { saved.windowTint = Self().windowTint }
        return saved
    }

    func save(_ defaults: UserDefaults = .standard) {
        if let data = try? JSONEncoder().encode(self) { defaults.set(data, forKey: "consoleAppearance") }
    }
}

nonisolated struct MusicTextStyle: Codable, Equatable {
    var size: Double
    var visible = true
    var fonts = DialogueFonts()
}

nonisolated struct DialogueFonts: Codable, Equatable {
    var han: String?
    var latin: String?
    var size: Double?
}

extension EnvironmentValues {
    @Entry var stageAppearance = ConsolePreferences()
    /// 全屏态：关掉动态背景模糊及舞台阴影。
    @Entry var stageFullScreen = false
}

extension Color {
    var consoleRGB: UInt32? {
        guard let rgb = NSColor(self).usingColorSpace(.sRGB) else { return nil }
        func channel(_ value: CGFloat) -> UInt32 { UInt32((255 * min(1, max(0, value))).rounded()) }
        return (channel(rgb.redComponent) << 16) | (channel(rgb.greenComponent) << 8) | channel(rgb.blueComponent)
    }
}
