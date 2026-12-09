import SwiftUI

struct CaptionCue: Equatable {
    struct Key: Equatable {
        let speaker: DialogueTypeface.Speaker
        let token: String
    }

    let text: String
    let speaker: DialogueTypeface.Speaker
    let motion: CaptionMotion
    let look: CaptionLook
    var transcriptID: UUID?
    var emphatic = false
    var dimmed = false
    var spokenLabel: String?

    var key: Key { Key(speaker: speaker, token: transcriptID?.uuidString ?? text) }
}

struct DialogueStageCaptions: View {
    @Environment(\.locale) private var locale
    @Environment(\.stageAppearance) private var appearance
    let state: DialogueStageState
    let heard: String?
    let lyric: String?

    var body: some View {
        let reply = state.caption != nil
        let lower = (state.caption ?? lyric).map { text in
            CaptionCue(text: text, speaker: reply ? .robot : .musicLyric,
                       motion: reply ? appearance.replyCueMotion : appearance.lyricCueMotion,
                       look: reply ? appearance.captionLooks.reply : appearance.captionLooks.lyric,
                       spokenLabel: reply ? locale.message("小瑞说：\(text)") : text)
        }
        let transcript = heard.map { text in
            CaptionCue(text: locale.message("你：\(text)"), speaker: .user, motion: appearance.transcriptCueMotion,
                       look: appearance.captionLooks.transcript, transcriptID: state.heardID,
                       emphatic: state.heardEnergy > 0.11 || ["happy", "surprised", "angry"].contains(state.heardEmotion),
                       dimmed: state.transcriptDimmed)
        }
        VStack(spacing: 8) {
            CaptionSlot(cue: transcript, content: artwork).lineLimit(2)
            CaptionSlot(cue: lower, content: artwork).lineLimit(3).minimumScaleFactor(0.74)
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: 680)
        .padding(.horizontal, 28)
        .textSelection(.enabled)
    }

    private func artwork(_ cue: CaptionCue) -> some View {
        CaptionArtwork(text: cue.text, speaker: cue.speaker, look: cue.look)
            .accessibilityLabel(cue.spokenLabel ?? cue.text)
            .opacity(cue.dimmed ? 0.8 : 1)
            .animation(.easeOut(duration: 0.16), value: cue.dimmed)
    }
}

struct CaptionSlot<Content: View>: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.stageAppearance) private var appearance
    let cue: CaptionCue?
    @ViewBuilder let content: (CaptionCue) -> Content
    @State private var mounted = false
    @State private var activeKey: CaptionCue.Key?
    @State private var outgoing: CaptionCue?
    @State private var playback: Playback?

    var body: some View {
        ZStack {
            if let displayed = cue ?? outgoing {
                if let playback, playback.key == displayed.key, playback.exiting == (cue == nil) {
                    TimelineView(.animation(minimumInterval: 1.0 / 60)) { tick in
                        render(displayed, progress: playback.frame(at: tick.date))
                    }
                } else if mounted, activeKey != displayed.key, cue != nil,
                          let pending = makePlayback(displayed, exiting: false) {
                    render(displayed, progress: pending.frame(at: pending.start))
                } else {
                    render(displayed, progress: CaptionProgress())
                }
            }
        }
        .accessibilityHidden(cue == nil)
        .onChange(of: cue, initial: true) { old, new in
            mounted = true
            activeKey = new?.key
            guard old?.key != new?.key else { return }
            update(from: old, to: new)
        }
        .task(id: playback?.id) {
            guard let playback else { return }
            do { try await Task.sleep(for: .seconds(max(0, playback.end.timeIntervalSinceNow))) }
            catch { return }
            guard !Task.isCancelled, self.playback?.id == playback.id else { return }
            self.playback = nil
            if playback.exiting { outgoing = nil }
        }
    }

    private func render(_ cue: CaptionCue, progress: CaptionProgress) -> some View {
        let style = resolved(cue)
        var visible = progress
        visible.effect = visible.effect.resolved(reduceMotion: reduceMotion)
        visible.traceFrame = visible.traceFrame && !reduceMotion
        return content(cue)
            .environment(\.captionProgress, visible)
            .environment(\.captionNeedsGlyphs, style.enter.needsGlyphs || style.exit.needsGlyphs)
    }

    private func update(from old: CaptionCue?, to new: CaptionCue?) {
        if let new {
            outgoing = nil
            playback = makePlayback(new, exiting: false)
        } else if let old {
            let amount = playback?.frame(at: .now).amount ?? 1
            playback = amount > 0 ? makePlayback(old, exiting: true, from: amount) : nil
            outgoing = playback == nil ? nil : old
        }
    }

    private func resolved(_ cue: CaptionCue) -> CaptionMotion {
        let original: CaptionMotion = switch cue.speaker {
        case .user: .transcript(legacy: appearance.transcriptMotion)
        case .robot: .originalReply
        case .musicLyric, .musicTitle: .originalLyric
        }
        return cue.motion.resolved(against: original, reduceMotion: reduceMotion)
    }

    private func makePlayback(_ cue: CaptionCue, exiting: Bool, from: Double = 1) -> Playback? {
        let style = resolved(cue)
        let effect = exiting ? style.exit : style.enter
        let usesDefault = (exiting ? cue.motion.exit : cue.motion.enter) == .original
        let trace = !reduceMotion && cue.look.drawBorder && cue.look.border != .none && (!exiting || effect != .none)
        guard effect != .none || trace else { return nil }
        let duration = usesDefault ? (reduceMotion ? 0.16 : 0.22)
            : (exiting ? min(0.18, effect.duration * 0.76) : max(trace ? 0.16 : 0, effect.duration))
        let progress = CaptionProgress(effect: effect, traceFrame: trace, lift: usesDefault && !exiting ? 2 : 6,
                                       variation: Int(cue.transcriptID?.uuid.0 ?? 0) % 3, emphatic: cue.emphatic)
        return Playback(key: cue.key, duration: duration, exiting: exiting, from: from, progress: progress)
    }
}

private struct Playback {
    let id = UUID()
    let start = Date.now
    let key: CaptionCue.Key
    let duration: TimeInterval
    let exiting: Bool
    let from: Double
    let progress: CaptionProgress
    var end: Date { start.addingTimeInterval(duration) }

    func frame(at time: Date) -> CaptionProgress {
        let t = CaptionProgress.unit(time.timeIntervalSince(start) / duration)
        let eased = progress.effect == .typewriter ? t : 1 - pow(1 - t, 3)
        var result = progress
        result.amount = exiting ? from * (1 - eased) : eased
        return result
    }
}
