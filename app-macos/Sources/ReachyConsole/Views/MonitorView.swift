import SwiftUI

struct MonitorView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @State private var host: MacCounters?
    @State private var bridge: BridgeCounters?
    @State private var hostCPU: Double?
    @State private var bridgeCPU: Double?
    @State private var roundTrip: Double?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Card(title: locale.ui("系统负载"), subtitle: locale.ui("仅在此页每秒采样。")) {
                    metric(locale.ui("Mac CPU"), value: percent(hostCPU))
                    metric(locale.ui("Mac 内存（估算）"), value: bytes(host?.memoryBytes.map(Double.init)))
                    metric(locale.ui("后端 CPU（单核为 100%）"), value: percent(bridgeCPU))
                    metric(locale.ui("后端峰值常驻内存"), value: bytes(bridge?.peakResidentBytes))
                }
                Card(title: locale.ui("延迟"), subtitle: locale.ui("本地往返不含模型推理；对话延迟从语音检测结束算到首段输出。")) {
                    metric(locale.ui("本地后端往返"), value: time(roundTrip))
                    metric(locale.ui("最近一次对话延迟"), value: time(model.conversationLatency.milliseconds))
                }
                if model.client == nil || model.state?.fake == true {
                    Text(locale.ui("没有真机对话样本时显示 —。Mac 指标仍为实测。"))
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            .padding(16)
        }
        .task(id: model.client?.base) { await sample() }
    }

    private func sample() async {
        bridge = nil
        bridgeCPU = nil
        roundTrip = nil
        let client = model.client
        while !Task.isCancelled {
            let next = MacCounters.sample()
            hostCPU = next.cpuPercent(since: host)
            host = next
            if let client {
                let clock = ContinuousClock()
                let start = clock.now
                let result: BridgeCounters? = try? await client.get("/api/monitor", timeout: 1)
                guard !Task.isCancelled else { return }
                bridgeCPU = result?.cpuPercent(since: bridge)
                bridge = result
                let delta = start.duration(to: clock.now).components
                roundTrip = result == nil ? nil : Double(delta.seconds) * 1000 + Double(delta.attoseconds) / 1e15
            }
            do { try await Task.sleep(for: .seconds(1)) } catch { return }
        }
    }

    private func metric(_ label: String, value: String) -> some View {
        LabeledContent(label, value: value).monospacedDigit()
    }

    private func percent(_ value: Double?) -> String {
        value.map { ($0 / 100).formatted(.percent.precision(.fractionLength(0)).locale(locale)) } ?? "—"
    }

    private func bytes(_ value: Double?) -> String {
        value.map { ByteCountFormatter.string(fromByteCount: Int64($0), countStyle: .memory) } ?? "—"
    }

    private func time(_ value: Double?) -> String {
        value.map { $0.formatted(.number.precision(.fractionLength(1)).locale(locale)) + " ms" } ?? "—"
    }
}
