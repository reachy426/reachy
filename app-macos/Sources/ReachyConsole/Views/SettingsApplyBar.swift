import SwiftUI

/// 统一的「保存设置」条：显示将变更的键、重启提示，并触发 PATCH。
struct SettingsApplyBar: View {
    @Environment(\.locale) private var locale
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
        VStack(alignment: .leading, spacing: 8) {
            if !changes.isEmpty {
                let keys = changes.map(\.env).joined(separator: "、")
                HStack(spacing: 10) {
                    Text(locale.message("待应用 \(changes.count) 项：\(keys)")).lineLimit(1).help(keys)
                    Spacer(minLength: 4)
                    if !restarts.isEmpty {
                        Text(locale.message("需要重启：\(restarts.joined(separator: "、"))")).foregroundStyle(.orange)
                    }
                }
                .consoleFont(12)
            }
            HStack(spacing: 10) {
                if changes.isEmpty { Text(locale.ui("没有待应用的改动")).foregroundStyle(.secondary) }
                Spacer()
                Toggle(locale.ui("写入 .env"), isOn: $persist).toggleStyle(.checkbox)
                Toggle(locale.ui("立即重启子系统"), isOn: $restart).toggleStyle(.checkbox)
                Button(locale.ui("应用")) {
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
            .consoleFont(12)
        }
        .padding(.horizontal, 16).padding(.vertical, 12)
        .background(ConsolePalette.smoke.opacity(0.38))
    }
}
