import SwiftUI

nonisolated struct VersionInventory: Decodable, Sendable {
    struct Package: Decodable, Sendable, Identifiable {
        let name: String
        let installed: String?
        let latest: String?
        let constraint: String?
        let status: String
        var id: String { name }

        var advice: String {
            switch status {
            case "current": "没有更新的稳定版"
            case "blocked": "不建议更新 · 超出项目约束"
            case "unverified": "有更新 · 兼容性未验证，建议保留"
            case "unknown": "未能确认可用更新"
            case "not_installed": "未安装"
            default: "尚未检查"
            }
        }
    }

    let python: String
    let daemon: String?
    let firmware: String
    let mode: String
    let packages: [Package]
}

struct VersionsView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    @State private var inventory: VersionInventory?
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        Card(title: locale.ui("版本与兼容性"), subtitle: locale.ui("只读检查 · 不安装依赖，也不刷固件")) {
            LabeledContent(locale.ui("电机固件"), value: locale.ui("无法读取（Lite daemon 未公开）"))
            if let inventory {
                LabeledContent("Reachy Mini daemon", value: inventory.daemon ?? locale.ui("未读取"))
                LabeledContent(locale.ui("后端 Python"), value: inventory.python)
                DisclosureGroup(locale.message("关键依赖 · \(inventory.packages.count) 项")) {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(inventory.packages) { package in
                            VStack(alignment: .leading, spacing: 3) {
                                LabeledContent(package.name, value: package.installed ?? locale.ui("未安装"))
                                    .monospacedDigit().textSelection(.enabled)
                                Text([package.latest.map { locale.message("稳定版 \($0)") },
                                      package.constraint.map { locale.message("项目约束 \($0)") }, locale.ui(package.advice)]
                                    .compactMap { $0 }.joined(separator: " · "))
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    .padding(.vertical, 10)
                }
                if inventory.mode == "checked" {
                    Text(locale.ui("仅比较与当前 Python 匹配的 PyPI 稳定版，不代表整套依赖兼容。"))
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if let error { Text(error).font(.caption).foregroundStyle(ConsolePalette.accent) }
            if model.launchWithoutRobot || model.state?.fake == true || inventory?.mode == "demo" {
                Text(locale.ui("演示模式不读取真机或联网检查。"))
                    .font(.caption).foregroundStyle(.secondary)
            } else if model.offline {
                Text(locale.ui("离线模式：只显示本机版本。"))
                    .font(.caption).foregroundStyle(.secondary)
            } else if model.client == nil {
                Text(locale.ui("启动后端后可读取依赖版本。"))
                    .font(.caption).foregroundStyle(.secondary)
            }
            HStack {
                if busy { ProgressView().controlSize(.small).accessibilityLabel(locale.ui("正在读取版本")) }
                Button(locale.ui("检查稳定版更新")) { Task { await load(check: true) } }
                    .disabled(busy || model.offline || model.launchWithoutRobot || model.state?.fake == true || model.client == nil)
                    .help(locale.ui("联网查询 PyPI，仅发送包名，不上传本机版本"))
            }
        }
        .task(id: model.client?.base) { await load(check: false) }
    }

    private func load(check: Bool) async {
        guard let client = model.client else {
            inventory = nil
            busy = false
            error = nil
            return
        }
        if !check { inventory = nil }
        busy = true
        error = nil
        defer { if model.client?.base == client.base { busy = false } }
        do {
            let result: VersionInventory = if check { try await client.post("/api/versions/check") }
                else { try await client.get("/api/versions") }
            if !Task.isCancelled && model.client?.base == client.base { inventory = result }
        } catch {
            if !Task.isCancelled && model.client?.base == client.base { self.error = error.localizedDescription }
        }
    }
}
