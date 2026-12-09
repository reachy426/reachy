import SwiftUI

nonisolated struct MediaDevice: Decodable, Sendable, Identifiable {
    let id: String
    let name: String
}

private nonisolated struct CameraDevices: Decodable, Sendable {
    let cameras: [MediaDevice]
}

struct MediaSettings: View {
    @Environment(\.locale) private var locale
    @Environment(AppModel.self) private var model
    @Binding var draft: [String: String?]
    @State private var devices: [String: [MediaDevice]] = [:]
    @State private var refresh = 0
    @State private var loadFailed = false
    @State private var loading = false

    var body: some View {
        let items = model.settings?.items.filter { $0.group == "media" } ?? []
        if !items.isEmpty {
            Card(title: locale.ui("音视频设备"), subtitle: locale.ui("应用设备改动会重启后端并中断当前互动；音量即时生效")) {
                ForEach(SettingsCluster.partition(items, group: "media")) { cluster in
                    if let title = cluster.title {
                        SettingsSubgroup(title: locale.ui(title)) { rows(cluster) }
                    } else {
                        rows(cluster)
                    }
                }
                HStack {
                    if loadFailed {
                        Text(locale.ui("设备列表读取失败")).foregroundStyle(.orange)
                    }
                    Spacer()
                    Button(locale.ui("刷新设备")) { refresh += 1 }
                        .disabled(loading || model.client == nil)
                }
                .font(.caption)
            }
            .task(id: DeviceRequest(token: model.client?.token, refresh: refresh)) {
                guard let client = model.client else { return }
                loading = true
                devices["REACHY_MIC_DEVICE"] = audioDevices(input: true)
                devices["REACHY_OUTPUT_DEVICE"] = audioDevices(input: false)
                let result = try? await client.get("/api/devices", as: CameraDevices.self, timeout: 5)
                guard !Task.isCancelled, model.isCurrent(client) else { return }
                loading = false
                loadFailed = result == nil
                if let result { devices["REACHY_CAMERA_DEVICE"] = result.cameras }
            }
        }
    }

    private func rows(_ cluster: SettingsCluster) -> some View {
        VStack(spacing: 4) {
            ForEach(cluster.items) { item in
                SettingRow(item: item, draft: $draft, devices: choices(for: item.env))
            }
        }
    }

    private func choices(for env: String) -> [MediaDevice]? {
        switch env {
        case "REACHY_CAMERA_DEVICE", "REACHY_MIC_DEVICE", "REACHY_OUTPUT_DEVICE": devices[env] ?? []
        default: nil
        }
    }

    private func audioDevices(input: Bool) -> [MediaDevice] {
        let names = AudioDeviceMonitor.deviceNames(input: input)
        return Dictionary(grouping: names, by: { $0 }).values.filter { $0.count == 1 }
            .compactMap(\.first).sorted { $0.localizedStandardCompare($1) == .orderedAscending }
            .map { MediaDevice(id: $0, name: $0) }
    }

    private struct DeviceRequest: Equatable {
        let token: String?
        let refresh: Int
    }
}
