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
        .consoleFont(14)
        .foregroundStyle(ConsolePalette.ink)
        .tint(ConsolePalette.accent)
    }
}

private struct ConsoleSettings: View {
    @Environment(AppModel.self) private var model
    @Binding var selection: Panel
    @FocusState private var focusedPanel: Panel?
    let close: () -> Void

    private let groups: [(title: String, panels: [Panel])] = [
        ("设备", [.overview, .vision]),
        ("互动", [.voice, .motion, .music, .models]),
        ("工具", [.lab, .logs, .settings]),
    ]

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            rail
            VStack(alignment: .leading, spacing: 0) {
                VStack(alignment: .leading, spacing: 12) {
                    Text(selection.rawValue)
                        .consoleFont(32, medium: true, relativeTo: .title)
                        .accessibilityAddTraits(.isHeader)
                    StatusBar()
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 20)
                if let error = model.errorText.nonEmpty {
                    ErrorBanner(message: error) { model.errorText = "" }
                }
                content.frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            .padding(.horizontal, 12)
        }
        .padding(.top, 56)
        .padding(.horizontal, 12)
        .tint(ConsolePalette.ink)
    }

    private var rail: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("设置")
                .consoleFont(26, medium: true, relativeTo: .title2)
                .accessibilityAddTraits(.isHeader)
                .padding(.leading, 12)
            ScrollView {
                VStack(alignment: .leading, spacing: 15) {
                    ForEach(groups.indices, id: \.self) { index in
                        section(groups[index].title, panels: groups[index].panels)
                    }
                }
                .padding(.horizontal, 4)
                .padding(.vertical, 3)
            }
            .accessibilityLabel("设置分类")
            .onMoveCommand { direction in
                guard direction == .up || direction == .down, let focusedPanel else { return }
                let ordered = groups.flatMap { $0.panels }
                guard let index = ordered.firstIndex(of: focusedPanel) else { return }
                let next = index + (direction == .up ? -1 : 1)
                guard ordered.indices.contains(next) else { return }
                selection = ordered[next]
                self.focusedPanel = selection
            }
        }
        .frame(width: 160)
        .padding(.trailing, 8)
    }

    private func section(_ title: String, panels: [Panel]) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title).consoleFont(12).foregroundStyle(ConsolePalette.muted)
                .padding(.leading, 8)
                .accessibilityAddTraits(.isHeader)
            ForEach(panels) { panel in
                Button { selection = panel } label: {
                    Label(panel.rawValue, systemImage: panel.icon)
                        .consoleFont(14, medium: selection == panel)
                        .padding(.horizontal, 10)
                        .frame(maxWidth: .infinity, minHeight: 31, alignment: .leading)
                        .contentShape(Capsule())
                        .selectionBubble(selection == panel)
                }
                .buttonStyle(.plain)
                .focused($focusedPanel, equals: panel)
                .accessibilityAddTraits(selection == panel ? .isSelected : [])
            }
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

extension String {
    var nonEmpty: String? { isEmpty ? nil : self }
}
