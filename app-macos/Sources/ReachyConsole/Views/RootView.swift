import SwiftUI

enum Panel: String, CaseIterable, Identifiable {
    case overview = "设备概览"
    case voice = "声音"
    case motion = "动作"
    case music = "音乐"
    case models = "模型"
    case vision = "视觉"
    case lab = "实验室"
    case agents = "Agent"
    case logs = "日志"
    case settings = "高级设置"
    case monitor = "监控"
    case appearance = "外观"
    case shortcuts = "快捷键"

    var id: String { rawValue }
    var icon: String {
        switch self {
        case .overview: "dot.radiowaves.left.and.right"
        case .voice: "waveform"
        case .motion: "figure.dance"
        case .music: "music.note"
        case .models: "brain"
        case .vision: "eye"
        case .lab: "flask"
        case .agents: "person.2"
        case .logs: "text.alignleft"
        case .settings: "gearshape"
        case .monitor: "gauge.with.dots.needle.50percent"
        case .appearance: "paintbrush.pointed"
        case .shortcuts: "keyboard"
        }
    }
}

struct RootView: View {
    let startupAt: Date
    @Binding var launchFullScreen: Bool
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    private static let opensVoiceSettings = CommandLine.arguments.contains("--voice-settings")
    @State private var showSettings = RootView.opensVoiceSettings
    @State private var fullScreen = false
    @State private var pinned = false
    @State private var inputMode = false
    @State private var visibleCorners: Set<StageCorner> = []
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityEnabled) private var accessibilityEnabled
    @State private var selection: Panel = RootView.opensVoiceSettings ? .voice : .overview

    var body: some View {
        ConsoleSurface(showSettings: $showSettings, selection: $selection,
                       fullScreen: fullScreen, reduceTransparency: reduceTransparency, startupAt: startupAt,
                       visibleCorners: visibleCorners, inputMode: $inputMode)
            .background(WindowControlHover(enabled: model.preferences.hideControls && !accessibilityEnabled && !showSettings,
                                           visible: $visibleCorners))
            .background(FullScreenObserver(fullScreen: $fullScreen, launchFullScreen: $launchFullScreen,
                                           pinned: pinned).frame(width: 0, height: 0))
            .focusedSceneValue(\.consoleSettings, $showSettings)
            .focusedSceneValue(\.consolePinned, $pinned)
            .focusedSceneValue(\.consoleInput, Binding(get: { inputMode && !showSettings }, set: { visible in
                if visible { showSettings = false }
                inputMode = visible
            }))
    }
}

struct ConsoleSurface: View {
    @Environment(AppModel.self) private var model
    @Binding var showSettings: Bool
    @Binding var selection: Panel
    @Environment(\.accessibilityEnabled) private var accessibilityEnabled
    let fullScreen: Bool
    let reduceTransparency: Bool
    var startupAt: Date? = nil
    var visibleCorners: Set<StageCorner> = []
    var inputMode: Binding<Bool> = .constant(false)

    var body: some View {
        ZStack {
            if showSettings {
                ConsoleGlass(reduceTransparency: reduceTransparency)
                ConsoleSettings(selection: $selection) { showSettings = false }
                    .onExitCommand { showSettings = false }
            } else {
                let black = fullScreen && model.preferences.oledBlack
                let display = model.preferences.displayMode
                ZStack {
                    if black { Color.black }
                    else { ConsoleGlass(reduceTransparency: reduceTransparency, fullScreen: fullScreen) }
                    if display == .crt { StageDisplaySurface(mode: display) }
                    DialogueStageView(startupAt: startupAt)
                    if display != .crt { StageDisplaySurface(mode: display) }
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .overlay(alignment: .topTrailing) {
            if showSettings || !model.preferences.hideControls || accessibilityEnabled || visibleCorners.contains(.settings) {
                let locale = model.preferences.language.locale
                Button { showSettings.toggle() } label: { cornerIcon(showSettings ? "xmark" : "gearshape") }
                    .buttonStyle(CornerButtonStyle())
                    .accessibilityLabel(locale.ui(showSettings ? "返回对话舞台" : "展开设置"))
                    .help(showSettings ? locale.ui("返回对话舞台（Esc）")
                          : "\(locale.ui("展开设置")) (\(model.shortcuts[.settings].display))")
                    .padding(.top, 4)
                    .padding(.trailing, 12)
            }
        }
        .overlay(alignment: .bottom) {
            StageTextInput(isPresented: inputMode, stageVisible: !showSettings)
                .padding(.horizontal, 80).padding(.bottom, 26)
        }
        .overlay(alignment: .bottomLeading) {
            if !showSettings && (!model.preferences.hideControls || accessibilityEnabled) {
                let locale = model.preferences.language.locale
                Button { inputMode.wrappedValue.toggle() } label: { cornerIcon("keyboard") }
                    .buttonStyle(CornerButtonStyle())
                    .accessibilityLabel(locale.ui("文字输入模式"))
                    .help("\(locale.ui("文字输入模式")) (\(model.shortcuts[.textInput].display))")
                    .padding(.leading, 12).padding(.bottom, 4)
            }
        }
        .overlay(alignment: .bottomTrailing) {
            if !showSettings, model.session.muted == true {
                let label = model.preferences.language.locale.ui("Reachy 已静音")
                Image(systemName: "speaker.slash")
                    .font(.system(size: 14))
                    .foregroundStyle(ConsolePalette.muted)
                    .accessibilityLabel(label)
                    .help("\(label) (\(model.shortcuts[.mute].display))")
                    .padding(24)
            }
        }
        .ignoresSafeArea()
        .environment(\.colorScheme, .dark)
        .focusEffectDisabled()
        .environment(\.locale, model.preferences.language.locale)
        .environment(\.stageAppearance, model.preferences)
        .environment(\.stageFullScreen, fullScreen)
        .consoleFont(14)
        .foregroundStyle(ConsolePalette.ink)
        .tint(ConsolePalette.accent)
    }

    private func cornerIcon(_ name: String) -> some View {
        Image(systemName: name)
            .font(.system(size: 16, weight: .medium))
            .frame(width: 44, height: 44)
            .contentShape(Rectangle())
    }
}

private struct CornerButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.55 : 1)
    }
}

extension String {
    var nonEmpty: String? { isEmpty ? nil : self }
}
