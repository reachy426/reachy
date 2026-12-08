import SwiftUI

struct GlassControls: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    var body: some View {
        @Bindable var model = model
        Card(title: locale.ui("玻璃"), subtitle: locale.ui("滑杆调节系统毛玻璃的显露程度，不改变模糊半径。")) {
            slider("磨砂显露程度", $model.preferences.blur)
            slider("透明度", $model.preferences.transparency)
            if reduceTransparency {
                Text(locale.ui("macOS 已启用减少透明度，暂用实色。"))
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .disabled(reduceTransparency)
    }

    private func slider(_ label: String, _ value: Binding<Double>) -> some View {
        HStack(spacing: 12) {
            Slider(value: value, in: 0...1, step: 0.01) { Text(locale.ui(label)) }
            Text(value.wrappedValue.formatted(.percent.locale(locale)))
                .monospacedDigit().frame(width: 46, alignment: .trailing)
                .accessibilityHidden(true)
        }
    }
}
