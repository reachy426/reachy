import SwiftUI

struct DialogueStageCaptions: View {
    @Environment(\.locale) private var locale
    @Environment(\.stageAppearance) private var appearance
    let state: DialogueStageState
    let heard: String?
    let lyric: String?

    private struct LowerCue: Hashable {
        let text: String
        let reply: Bool
    }

    var body: some View {
        let reply = state.caption != nil
        let lower = (state.caption ?? lyric).map { LowerCue(text: $0, reply: reply) }
        let emphatic = state.heardEnergy > 0.11 || ["happy", "surprised", "angry"].contains(state.heardEmotion)
        VStack(spacing: 8) {
            CaptionSlot(key: heard.map { _ in state.heardID }, motion: appearance.transcriptCueMotion, speaker: .user,
                        variation: Int(state.heardID.uuid.0) % 3, emphatic: emphatic) {
                if let heard {
                    DialogueTypeface(text: locale.message("你：\(heard)"), speaker: .user)
                        .foregroundStyle(ConsolePalette.muted).lineLimit(2)
                        .opacity(state.transcriptDimmed ? 0.8 : 1)
                        .animation(.easeOut(duration: 0.16), value: state.transcriptDimmed)
                }
            }
            CaptionSlot(key: lower, motion: reply ? appearance.replyCueMotion : appearance.lyricCueMotion,
                        speaker: reply ? .robot : .musicLyric) {
                if let lower {
                    if lower.reply {
                        DialogueTypeface(text: lower.text, speaker: .robot)
                            .accessibilityLabel(locale.message("小瑞说：\(lower.text)"))
                    } else {
                        DialogueTypeface(text: lower.text, speaker: .musicLyric)
                            .foregroundStyle(ConsolePalette.muted)
                    }
                }
            }
            .lineLimit(3).minimumScaleFactor(0.74)
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: 680)
        .padding(.horizontal, 28)
        .textSelection(.enabled)
    }
}

struct CaptionSlot<Key: Hashable, Content: View>: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.stageAppearance) private var appearance
    let key: Key?
    let motion: CaptionMotion
    let speaker: DialogueTypeface.Speaker
    var variation = 0
    var emphatic = false
    @ViewBuilder let content: Content

    var body: some View {
        let original: CaptionMotion = switch speaker {
        case .user: .transcript(legacy: appearance.transcriptMotion)
        case .robot: .originalReply
        case .musicLyric, .musicTitle: .originalLyric
        }
        let style = motion.resolved(against: original, reduceMotion: reduceMotion)
        let enterTime = motion.enter == .original && !reduceMotion ? 0.22 : 0.16
        let exitTime = motion.exit == .original ? (reduceMotion ? 0.16 : 0.22) : 0.12
        let enter = transition(style.enter, lift: motion.enter == .original ? 2 : 6)
            .animation(style.enter == .none ? nil : .easeOut(duration: enterTime))
        let exit = transition(style.exit, lift: 6)
            .animation(style.exit == .none ? nil : .easeOut(duration: exitTime))
        ZStack {
            if let key {
                ZStack {
                    content.id(key)
                        .transition(.asymmetric(insertion: enter, removal: .identity.animation(nil)))
                }
                .animation(style.enter == .none ? nil : .easeOut(duration: enterTime), value: key)
                // A new cue replaces the previous line on time. Only a disappearing slot plays its exit.
                .transition(.asymmetric(insertion: enter, removal: exit))
            }
        }
        .animation(.easeOut(duration: 0.16), value: key != nil)
    }

    private func transition(_ effect: CaptionEffect, lift: CGFloat) -> AnyTransition {
        switch effect {
        case .original, .none: return .identity
        case .fade: return .opacity
        case .lift: return .opacity.combined(with: .offset(y: lift))
        case .wipe: return .modifier(active: CaptionReveal(progress: 0), identity: CaptionReveal(progress: 1))
        case .voice, .random:
            let movement: AnyTransition = switch effect == .random ? variation : (emphatic ? 1 : 0) {
            case 1: .scale(scale: 0.96).combined(with: .offset(y: 7))
            case 2: .offset(x: -9)
            default: .offset(y: 3)
            }
            return .opacity.combined(with: movement)
        }
    }
}

struct CaptionReveal: ViewModifier, Animatable {
    var progress: Double
    var animatableData: Double {
        get { progress }
        set { progress = newValue }
    }

    func body(content: Content) -> some View {
        content.mask {
            Rectangle().scaleEffect(x: max(0, min(1, progress)), y: 1, anchor: .leading)
        }
    }
}
