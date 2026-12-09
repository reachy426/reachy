import SwiftUI

struct StageTextInput: View {
    @Environment(AppModel.self) private var model
    @Environment(\.locale) private var locale
    @FocusState private var focused: Bool
    @State private var draft = ""
    @State private var sending = false
    @State private var issue: String?
    @Binding var isPresented: Bool
    let stageVisible: Bool

    var body: some View {
        if stageVisible && isPresented {
            VStack(spacing: 6) {
                if let issue {
                    Text(locale.ui(issue)).consoleFont(12)
                        .foregroundStyle(ConsolePalette.muted)
                        .accessibilityAddTraits(.updatesFrequently)
                }
                TextField(locale.ui("输入消息给小瑞…"), text: $draft)
                    .textFieldStyle(.plain)
                    .consoleFont(16)
                    .multilineTextAlignment(.center)
                    .focused($focused)
                    .onSubmit(submit)
                    .onExitCommand { isPresented = false }
                    .onChange(of: draft) { _, _ in issue = nil }
                    .accessibilityLabel(locale.ui("与 Reachy 文字对话"))
                    .accessibilityHint(locale.ui("回车发送，Esc 收起"))
                    .frame(minHeight: 28)
            }
            .padding(.horizontal, 18).padding(.vertical, 6)
            .frame(maxWidth: 560)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14))
            .task { focused = true }
            .onDisappear { issue = nil }
        }
    }

    private func submit() {
        let original = draft
        let text = original.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !sending, !text.isEmpty else { return }
        guard text.unicodeScalars.count <= 600 else { issue = "最多可发送 600 个字符。"; return }
        if model.session.llmEngine == "qwen_live" { issue = "千问 Live 暂不支持文字输入。"; return }
        if model.session.state == "DANCING" { issue = "请在跳舞结束后发送。"; return }
        guard !model.demo.running, model.session.active, model.session.ttsReady else {
            issue = model.session.music ? "音乐对话未就绪，请检查麦克风、扬声器和语音设置。" : "请先开始语音互动。"
            return
        }
        sending = true
        issue = nil
        Task {
            defer { sending = false }
            if await model.sendStageText(text) {
                if draft == original { draft = "" }
            } else if isPresented {
                issue = "未能发送，请重试。"
            }
        }
    }
}
