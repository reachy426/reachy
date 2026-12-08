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
    case settings = "设置"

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
    @Binding var showSettings: Bool
    @Binding var selection: Panel
    let fullScreen: Bool
    let reduceTransparency: Bool
    var startupAt: Date? = nil

    var body: some View {
        ZStack(alignment: .topTrailing) {
            ConsoleGlass(reduceTransparency: reduceTransparency)
            if showSettings {
                ConsoleSettings(selection: $selection) { showSettings = false }
                    .onExitCommand { showSettings = false }
            } else {
                DialogueStageView(startupAt: startupAt)
            }
            if showSettings || !fullScreen {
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
                .accessibilityLabel(showSettings ? "返回对话舞台" : "展开设置")
                .help(showSettings ? "返回对话舞台（Esc）" : "展开设置（⌘,）")
                .padding(.top, 8)
                .padding(.trailing, 16)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .ignoresSafeArea()
        .environment(\.colorScheme, .dark)
        .font(ConsoleType.font(14))
        .foregroundStyle(ConsolePalette.ink)
        .tint(ConsolePalette.accent)
    }
}

private struct ConsoleSettings: View {
    @Environment(AppModel.self) private var model
    @Binding var selection: Panel
    let close: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            List(selection: $selection) {
                Section("设备") { rows([.overview, .vision]) }
                Section("互动") { rows([.voice, .motion, .music, .models]) }
                Section("工具") { rows([.lab, .logs, .settings]) }
            }
            .listStyle(.sidebar)
            .scrollContentBackground(.hidden)
            .frame(width: 174)
            .accessibilityLabel("设置分类")
            VStack(alignment: .leading, spacing: 0) {
                Text(selection.rawValue)
                    .consoleFont(24, medium: true, relativeTo: .title)
                    .accessibilityAddTraits(.isHeader)
                    .padding(.horizontal, 16)
                StatusBar()
                if let error = model.errorText.nonEmpty {
                    ErrorBanner(message: error) { model.errorText = "" }
                }
                content.frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .padding(.top, 48)
    }

    private func rows(_ panels: [Panel]) -> some View {
        ForEach(panels) { panel in
            Label(panel.rawValue, systemImage: panel.icon)
                .consoleFont(13, medium: selection == panel)
                .tag(panel)
        }
    }

    @ViewBuilder private var content: some View {
        switch selection {
        case .overview: OverviewView(openStage: close)
        case .voice: VoiceView()
        case .motion: MotionView()
        case .music: MusicView()
        case .models: ModelsView()
        case .vision: VisionView()
        case .lab: LabView()
        case .logs: LogsView()
        case .settings: SettingsView()
        }
    }
}

struct ErrorBanner: View {
    let message: String
    let dismiss: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
            Text(message).consoleFont(14).textSelection(.enabled)
            Spacer()
            Button("关闭", action: dismiss).buttonStyle(.link)
        }
        .padding(12)
        .background(.orange.opacity(0.12))
    }
}

extension String {
    var nonEmpty: String? { isEmpty ? nil : self }
}
