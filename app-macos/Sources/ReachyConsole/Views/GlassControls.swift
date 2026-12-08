import AppKit
import SwiftUI

struct GlassControls: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @State private var authorized = CGPreflightScreenCaptureAccess()
    @State private var asked = false

    var body: some View {
        @Bindable var model = model
        Card(title: locale.ui("玻璃"), subtitle: locale.ui("100% 透明时移除窗体颜色和模糊，保留前景。")) {
            slider(model.preferences.capture && authorized ? "模糊程度" : "系统模糊混合", $model.preferences.blur)
            slider("透明度", $model.preferences.transparency)
            if reduceTransparency {
                Text(locale.ui("macOS 已启用减少透明度，暂用实色。"))
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Toggle(locale.ui("实时透底模糊"), isOn: Binding(get: { model.preferences.capture }, set: setCapture))
                    .toggleStyle(.switch)
                if model.preferences.capture && authorized {
                    Text(locale.ui("全屏舞台暂停实时模糊；画面不保存、不上传。"))
                        .font(.caption).foregroundStyle(.secondary)
                } else {
                    Text(locale.ui("未启用时，两条滑杆调节系统模糊的混合量和窗体染色透明度。实时模糊需要屏幕录制权限。"))
                        .font(.caption).foregroundStyle(.secondary)
                    if asked && !authorized {
                        Button(locale.ui("打开屏幕录制设置")) {
                            if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture") {
                                NSWorkspace.shared.open(url)
                            }
                        }
                    }
                }
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            authorized = CGPreflightScreenCaptureAccess()
        }
    }

    private func slider(_ label: String, _ value: Binding<Double>) -> some View {
        HStack(spacing: 12) {
            Slider(value: value.quantized(in: 0...1, step: 0.01), in: 0...1) { Text(locale.ui(label)) }
            Text(value.wrappedValue.formatted(.percent.locale(locale)))
                .monospacedDigit().frame(width: 46, alignment: .trailing)
                .accessibilityHidden(true)
        }
    }

    private func setCapture(_ enabled: Bool) {
        if enabled && !authorized {
            asked = true
            authorized = CGPreflightScreenCaptureAccess() || CGRequestScreenCaptureAccess()
        }
        model.preferences.capture = enabled
    }
}
