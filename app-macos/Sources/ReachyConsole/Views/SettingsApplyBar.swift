import SwiftUI

/// 统一的「保存设置」条：显示将变更的键、重启提示，并触发 PATCH。
struct SettingsApplyBar: View {
    @Environment(\.locale) private var locale
    @Binding var draft: [String: String?]
    @Environment(AppModel.self) private var model
    @State private var persist = true
    @State private var restart = false
    @State private var submitting = false

    private var changes: [SettingItem] {
        guard let items = model.settings?.items else { return [] }
        return items.filter { item in
            guard let value = draft[item.env], let raw = value else { return false }
            return raw != item.value.display
        }
    }

    private var restarts: [String] {
        Array(Set(changes.map(\.restart).filter { $0 != "hot" })).sorted()
    }

    private var requiresPersist: Bool { restarts.contains("process") }
    private var restartsBridge: Bool {
        changes.contains { $0.env == "REACHY_VOICE_BACKEND" || ($0.group == "media" && $0.restart == "process") }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !changes.isEmpty {
                let keys = changes.map(\.env).joined(separator: "、")
                HStack(spacing: 10) {
                    Text(locale.message("待应用 \(changes.count) 项：\(keys)")).lineLimit(1).help(keys)
                    Spacer(minLength: 4)
                    if !restarts.isEmpty {
                        let labels = restarts.map { $0 == "process" ? locale.ui("重启后端") : $0 }
                        Text(locale.message("需要重启：\(labels.joined(separator: "、"))")).foregroundStyle(.orange)
                    }
                }
                .consoleFont(12)
            }
            HStack(spacing: 10) {
                if changes.isEmpty { Text(locale.ui("没有待应用的改动")).foregroundStyle(.secondary) }
                Spacer()
                Toggle(locale.ui("写入 .env"), isOn: Binding(get: { persist || requiresPersist }, set: { persist = $0 }))
                    .toggleStyle(.checkbox).disabled(requiresPersist || submitting)
                Toggle(locale.ui("立即重启子系统"), isOn: $restart).toggleStyle(.checkbox)
                    .disabled(submitting || restarts.allSatisfy { $0 == "process" })
                Button(locale.ui(restartsBridge ? "应用并重启后端" : "应用")) {
                    let values = Dictionary(uniqueKeysWithValues: changes.map { ($0.env, draft[$0.env] ?? nil) })
                    let write = persist || requiresPersist
                    let restartBridge = restartsBridge
                    let reload = restart && !restartBridge
                    submitting = true
                    Task {
                        defer { submitting = false }
                        if await model.applySettings(values, persist: write, restart: reload) {
                            for key in values.keys where draft[key] == values[key] {
                                draft.removeValue(forKey: key)
                            }
                            if restartBridge { await model.restartBridge() }
                        }
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(changes.isEmpty || submitting)
            }
            .consoleFont(12)
        }
        .padding(.horizontal, 16).padding(.vertical, 12)
        .background(ConsolePalette.smoke.opacity(0.38))
    }
}
