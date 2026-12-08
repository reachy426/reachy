import SwiftUI

enum Panel: String, CaseIterable, Identifiable {
    case overview = "设备概览"
    case voice = "声音"
    case motion = "动作"
    case music = "音乐"
    case models = "模型"
    case vision = "视觉"
    case lab = "实验室"
    case logs = "日志"
    case settings = "高级设置"
    case monitor = "监控"
    case appearance = "外观"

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
        case .logs: "text.alignleft"
        case .settings: "gearshape"
        case .monitor: "gauge.with.dots.needle.50percent"
        case .appearance: "paintbrush.pointed"
        }
    }
}

struct RootView: View {
    let startupAt: Date
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @State private var showSettings = false
    @State private var fullScreen = false
    @State private var selection: Panel = .overview

    var body: some View {
        ConsoleSurface(showSettings: $showSettings, selection: $selection,
                       fullScreen: fullScreen, reduceTransparency: reduceTransparency, startupAt: startupAt)
            .background(FullScreenObserver(fullScreen: $fullScreen))
            .focusedSceneValue(\.consoleSettings, $showSettings)
    }
}

struct ConsoleSurface: View {
    @Environment(AppModel.self) private var model
    @Binding var showSettings: Bool
    @Binding var selection: Panel
    let fullScreen: Bool
    let reduceTransparency: Bool
    var startupAt: Date? = nil

    var body: some View {
        ZStack(alignment: .topTrailing) {
            if showSettings {
                ConsoleGlass(reduceTransparency: reduceTransparency)
                ConsoleSettings(selection: $selection) { showSettings = false }
                    .onExitCommand { showSettings = false }
            } else {
                let black = fullScreen && model.preferences.oledBlack
                let crt = model.preferences.crt
                ZStack {
                    if black { Color.black }
                    else { ConsoleGlass(reduceTransparency: reduceTransparency) }
                    if black && crt {
                        stage(crt: true)
                            .overlay { CRTStageSurface(oledBlack: true).blendMode(.sourceAtop) }
                            .compositingGroup()
                    } else {
                        stage(crt: crt)
                    }
                }
                .overlay {
                    if crt && !black { CRTStageSurface(oledBlack: false) }
                }
            }
            if showSettings || !fullScreen {
                let locale = model.preferences.language.locale
                Button {
                    showSettings.toggle()
                } label: {
                    Image(systemName: showSettings ? "xmark" : "gearshape")
                        .font(.system(size: 15, weight: .medium))
                        .frame(width: 36, height: 36)
                        .background(.white.opacity(0.11), in: Circle())
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(locale.ui(showSettings ? "返回对话舞台" : "展开设置"))
                .help(locale.ui(showSettings ? "返回对话舞台（Esc）" : "展开设置（⌘,）"))
                .padding(.top, 8)
                .padding(.trailing, 16)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .ignoresSafeArea()
        .environment(\.colorScheme, .dark)
        .environment(\.locale, model.preferences.language.locale)
        .environment(\.stageAppearance, model.preferences)
        .consoleFont(14)
        .foregroundStyle(ConsolePalette.ink)
        .tint(ConsolePalette.accent)
    }

    private func stage(crt: Bool) -> some View {
        DialogueStageView(startupAt: startupAt).modifier(CRTPhosphor(enabled: crt))
    }
}

extension String {
    var nonEmpty: String? { isEmpty ? nil : self }
}
