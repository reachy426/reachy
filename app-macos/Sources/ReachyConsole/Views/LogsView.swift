import SwiftUI

struct LogsView: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    @State private var level = "all"
    @State private var query = ""
    @State private var follow = true

    var body: some View {
        VStack(spacing: 0) {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 10) {
                    filters
                    actions
                }
                VStack(alignment: .leading, spacing: 8) {
                    filters
                    actions
                }
            }
            .padding(12)
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 1) {
                        ForEach(rows) { event in
                            Text(render(event))
                                .consoleFont(12).monospacedDigit()
                                .foregroundStyle(color(event))
                                .textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .id(event.seq)
                        }
                    }
                    .padding(10)
                }
                .onChange(of: model.logs.count) { _, _ in
                    if follow, let last = rows.last { proxy.scrollTo(last.seq, anchor: .bottom) }
                }
            }
        }
    }

    private var filters: some View {
        HStack(spacing: 10) {
            Picker("", selection: $level) {
                Text(locale.ui("全部")).tag("all")
                Text(locale.ui("信息")).tag("info")
                Text(locale.ui("警告")).tag("warn")
                Text(locale.ui("错误")).tag("error")
            }
            .pickerStyle(.segmented).fixedSize(horizontal: true, vertical: false)
            TextField(locale.ui("搜索日志"), text: $query)
                .textFieldStyle(.roundedBorder)
                .frame(width: 200)
        }
    }

    private var actions: some View {
        HStack(spacing: 10) {
            Toggle(locale.ui("跟随最新"), isOn: $follow).toggleStyle(.checkbox)
            Text(locale.message("\(rows.count) 条")).consoleFont(12).foregroundStyle(.secondary)
            Spacer()
            Button(locale.ui("复制全部")) {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(rows.map(render).joined(separator: "\n"), forType: .string)
            }
        }
    }

    private var rows: [ServerEvent] { model.filteredLogs(level: level, query: query) }

    private func render(_ event: ServerEvent) -> String {
        switch event.type {
        case "log": return event.data["line"]?.string ?? ""
        case "lab":
            let id = event.data["id"]?.string ?? ""
            let detail = event.data["line"]?.string ?? event.data["event"]?.string ?? ""
            return "[LAB \(id)] \(detail)"
        default:
            let body = event.data.sorted { $0.key < $1.key }
                .map { "\($0.key)=\($0.value.display)" }
                .joined(separator: " ")
            return "[\(event.type)] \(body)"
        }
    }

    private func color(_ event: ServerEvent) -> Color {
        switch event.data["level"]?.string {
        case "error": .red
        case "warn": .orange
        default: .primary
        }
    }
}
