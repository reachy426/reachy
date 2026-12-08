nonisolated enum QuickStageControl: String, CaseIterable, Codable, Identifiable {
    case none, crt, oled, transcript, stripe

    var id: Self { self }

    var title: String {
        switch self {
        case .none: "不显示"
        case .crt: "CRT 舞台显像管"
        case .oled: "全屏 OLED 纯黑背景"
        case .transcript: "显示我的转录"
        case .stripe: "Stripe 图形条纹"
        }
    }

    func icon(on: Bool) -> String {
        switch self {
        case .none: ""
        case .crt: on ? "tv.fill" : "tv"
        case .oled: on ? "moon.fill" : "moon"
        case .transcript: on ? "text.bubble.fill" : "text.bubble"
        case .stripe: on ? "line.3.horizontal.decrease" : "line.3.horizontal"
        }
    }
}

extension AppModel {
    var quickControlIsOn: Bool {
        switch preferences.quickControl {
        case .none: false
        case .crt: preferences.crt
        case .oled: preferences.oledBlack
        case .transcript: showMyTranscript
        case .stripe: preferences.stripe
        }
    }

    func toggleQuickStageControl() {
        switch preferences.quickControl {
        case .none: break
        case .crt: preferences.crt.toggle()
        case .oled: preferences.oledBlack.toggle()
        case .transcript: showMyTranscript.toggle()
        case .stripe: preferences.stripe.toggle()
        }
    }
}
