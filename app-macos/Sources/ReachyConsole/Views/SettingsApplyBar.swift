import SwiftUI

/// 统一的「保存设置」条：显示将变更的键、重启提示，并触发 PATCH。
struct SettingsApplyBar: View {
    @Binding var draft: [String: String?]
    @Environment(AppModel.self) private var model
    @State private var persist = true
    @State private var restart = false

    private var changes: [SettingItem] {
        guard let items = model.settings?.items else { return [] }
        return items.filter { item in
            guard let value = draft[item.env], let raw = value else { return false }
            return raw != item.value.display
        }
    }

    private var restarts: [String] {
        Array(Set(changes.map(\.restart).filter { $0 != "hot" && $0 != "process" })).sorted()
    }

    var body: some View {
        HStack(spacing: 10) {
            Text(changes.isEmpty ? "没有待应用的改动"
                                : "待应用 \(changes.count) 项：\(changes.prefix(4).map(\.env).joined(separator: "、"))\(changes.count > 4 ? "…" : "")")
                .consoleFont(12)
                .foregroundStyle(changes.isEmpty ? .secondary : .primary)
            Spacer()
            if !restarts.isEmpty {
                Text("需要重启：\(restarts.joined(separator: "、"))")
                    .consoleFont(12).foregroundStyle(.orange)
            }
            Toggle("写入 .env", isOn: $persist).toggleStyle(.checkbox).consoleFont(12)
            Toggle("立即重启子系统", isOn: $restart).toggleStyle(.checkbox).consoleFont(12)
            Button("应用") {
                Task {
                    let values = Dictionary(uniqueKeysWithValues: changes.map {
                        ($0.env, draft[$0.env] ?? nil)
                    })
                    await model.applySettings(values, persist: persist, restart: restart)
                    draft = [:]
                }
            }
            .buttonStyle(.borderedProminent)
            .disabled(changes.isEmpty)
        }
        .padding(.horizontal, 14).padding(.vertical, 8)
        .background(ConsolePalette.panel)
    }
}
