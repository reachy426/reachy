import SwiftUI

private struct AgentStatus: Decodable {
    struct Provider: Decodable, Identifiable { let id: String; let name: String; let available: Bool; let installed: Bool }
    struct Job: Decodable { let id: String; let provider: String; let prompt: String; let status: String; let result: String }
    let enabled: Bool
    let simulated: Bool
    let workspace: String
    let providers: [Provider]
    let job: Job?
}

struct AgentView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @State private var state: AgentStatus?
    @State private var provider = "pi"
    @State private var prompt = ""
    @State private var approval: AgentStatus.Job?
    @State private var confirm = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Card(title: locale.ui("本地 Agent"), subtitle: locale.ui("真实执行尚未通过隔离验证")) {
                    Toggle(locale.ui("允许提交本地 Agent 任务"), isOn: Binding(
                        get: { state?.enabled == true }, set: { enabled in
                            Task {
                                await model.applySettings(["REACHY_AGENT_ENABLED": enabled ? "1" : "0"],
                                                          persist: true, restart: false)
                                if !enabled { await action("cancel") }
                                await refresh()
                            }
                        }))
                        .disabled(model.offline || state?.simulated != true)
                    if let state {
                        Text(state.workspace).consoleFont(11).foregroundStyle(.secondary).textSelection(.enabled)
                        Picker(locale.ui("Agent"), selection: $provider) {
                            ForEach(state.providers) { item in
                                Text(item.available || item.installed ? item.name : item.name + " —").tag(item.id)
                            }
                        }
                        TextField(locale.ui("要委托的任务"), text: $prompt)
                        Button(locale.ui("预览任务")) { Task { await action("propose", ["provider": provider, "prompt": prompt]) } }
                            .disabled(!state.enabled || prompt.isEmpty || ["pending", "running"].contains(state.job?.status ?? ""))
                    }
                }
                if let job = state?.job {
                    Card(title: locale.ui("Agent 任务"), subtitle: job.provider + " · " + job.status) {
                        Text(job.prompt).textSelection(.enabled)
                        if !job.result.isEmpty { Text(job.result).textSelection(.enabled) }
                        HStack {
                            if job.status == "pending" {
                                Button(locale.ui("确认运行")) { approval = job; confirm = true }.buttonStyle(.borderedProminent)
                            }
                            if ["pending", "running"].contains(job.status) {
                                Button(locale.ui("取消任务")) { Task { await action("cancel") } }
                            }
                        }
                    }
                }
            }
            .padding(16)
        }
        .task {
            while !Task.isCancelled {
                await refresh()
                do { try await Task.sleep(for: .seconds(1)) } catch { break }
            }
        }
        .confirmationDialog(locale.ui("确认模拟 Agent 任务？"), isPresented: $confirm,
                            titleVisibility: .visible, presenting: approval) { job in
            Button(locale.ui("确认运行")) { Task { await action("approve", ["id": job.id]) } }
            Button(locale.ui("取消"), role: .cancel) { }
        } message: { job in
            Text(job.provider + " · " + job.prompt)
        }
    }

    private func refresh() async {
        guard let client = model.client else { return }
        state = try? await client.get("/api/agents", as: AgentStatus.self, timeout: 3)
    }

    private func action(_ name: String, _ body: [String: String] = [:]) async {
        await model.call { client in
            state = try await client.post("/api/agents/\(name)", body: body, as: AgentStatus.self)
            return true
        }
    }
}
