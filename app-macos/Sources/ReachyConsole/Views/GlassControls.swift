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
        Card(title: locale.ui("玻璃"), subtitle: locale.ui("窗口模式：0% 为实色，100% 露出完整的窗后模糊。")) {
            blurSlider($model.preferences.windowBlur).disabled(reduceTransparency)
            Toggle(locale.ui("实时透底模糊"), isOn: Binding(get: { model.preferences.capture }, set: setCapture))
                .toggleStyle(.switch)
                .disabled(reduceTransparency)
            if reduceTransparency {
                Text(locale.ui("macOS 已启用减少透明度，暂用实色。"))
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Text(locale.ui(model.preferences.capture && authorized
                               ? "全屏舞台使用静态背景；实时模糊画面不保存、不上传。"
                               : "默认使用系统窗后模糊。实时模糊需要屏幕录制权限；全屏舞台使用静态背景。"))
                    .font(.caption).foregroundStyle(.secondary)
                if (model.preferences.capture || asked) && !authorized {
                    Button(locale.ui("打开屏幕录制设置")) {
                        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture") {
                            NSWorkspace.shared.open(url)
                        }
                    }
                }
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            authorized = CGPreflightScreenCaptureAccess()
        }
    }

    private func blurSlider(_ value: Binding<Double>) -> some View {
        let percent = Binding(get: { Int((value.wrappedValue * 100).rounded()) },
                              set: { value.wrappedValue = Double($0) / 100 })
        return HStack(spacing: 10) {
            Slider(value: value, in: 0...1) { Text(locale.ui("窗体模糊")) }
                .accessibilityValue(value.wrappedValue.formatted(.percent.locale(locale)))
            HStack(spacing: 3) {
                TextField(locale.ui("窗体模糊百分比"), value: percent, format: .number.locale(locale))
                    .labelsHidden()
                    .accessibilityLabel(locale.ui("窗体模糊百分比"))
                    .multilineTextAlignment(.trailing)
                    .monospacedDigit().frame(width: 46)
                Text("%").accessibilityHidden(true)
            }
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
