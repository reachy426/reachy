import SwiftUI

enum Panel: String, CaseIterable, Identifiable {
    case overview = "概览"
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
    @Environment(AppModel.self) private var model
    @State private var selection: Panel = .overview

    var body: some View {
        NavigationSplitView {
            List(Panel.allCases, selection: $selection) { panel in
                Label(panel.rawValue, systemImage: panel.icon).tag(panel)
            }
            .navigationSplitViewColumnWidth(min: 168, ideal: 188)
        } detail: {
            VStack(spacing: 0) {
                StatusBar()
                Divider()
                if let error = model.errorText.nonEmpty {
                    ErrorBanner(message: error) { model.errorText = "" }
                }
                content
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .tint(.teal)
    }

    @ViewBuilder private var content: some View {
        switch selection {
        case .overview: OverviewView()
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
            Text(message).font(.callout).textSelection(.enabled)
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
