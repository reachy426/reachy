import SwiftUI

struct ConsoleSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @Binding var selection: Panel
    @FocusState private var focusedPanel: Panel?
    let close: () -> Void

    private let groups: [(title: String, panels: [Panel])] = [
        ("设备与系统", [.overview, .settings]),
        ("互动", [.voice, .vision, .motion, .music, .models]),
        ("外观与操作", [.appearance, .shortcuts]),
        ("诊断", [.monitor, .logs, .lab]),
    ]

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            rail
            VStack(alignment: .leading, spacing: 0) {
                VStack(alignment: .leading, spacing: 12) {
                    Text(label(selection))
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
        .padding(.bottom, 48)
        .padding(.horizontal, 12)
        .tint(ConsolePalette.ink)
    }

    private var rail: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(locale.ui("设置"))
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
            .accessibilityLabel(locale.ui("设置分类"))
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
            Text(locale.ui(title)).consoleFont(12).foregroundStyle(ConsolePalette.muted)
                .padding(.leading, 8)
                .accessibilityAddTraits(.isHeader)
            ForEach(panels) { panel in
                Button { selection = panel } label: {
                    HStack(spacing: 9) {
                        Image(systemName: panel.icon)
                            .font(.system(size: 13, weight: .medium))
                            .frame(width: 20, height: 20)
                            .accessibilityHidden(true)
                        Text(label(panel))
                            .underline(focusedPanel == panel)
                            .consoleFont(14, medium: selection == panel)
                            .lineLimit(1)
                    }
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

    private func label(_ panel: Panel) -> String {
        locale.ui(panel == .settings ? "本机设置" : panel.rawValue)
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
        case .monitor: MonitorView()
        case .appearance: AppearanceView()
        case .shortcuts: ShortcutSettings()
        case .agents: AgentView()
        }
    }
}
