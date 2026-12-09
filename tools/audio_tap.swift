// audio_tap.swift — macOS 14.2+ Process Tap：抓取指定进程音频，原生 float32 PCM 写 stdout。
// 编译：swiftc -O tools/audio_tap.swift -o ~/.reachy-mini/bin/audio_tap
// 用法：audio_tap [bundle.id ...]（默认只抓下列播放器与网易云音频子进程）
import CoreAudio
import Foundation

let defaultBundles = [
    "com.spotify.client", "com.apple.Music", "org.cogx.cog", "com.foobar2000.mac",
    "com.colliderli.iina", "com.netease.163music", "com.netease.163music.helper",
    "com.netease.163music.helper.renderer", "com.netease.163music.helper.gpu",
    "com.netease.163music.helper.plugin",
]

func log(_ message: String) {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
}

func propertyAddress(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: selector,
                               mScope: kAudioObjectPropertyScopeGlobal,
                               mElement: kAudioObjectPropertyElementMain)
}

@available(macOS 14.2, *)
func processObjects(for bundles: Set<String>) -> Set<AudioObjectID>? {
    let system = AudioObjectID(kAudioObjectSystemObject)
    var address = propertyAddress(kAudioHardwarePropertyProcessObjectList)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr else { return nil }
    let stride = UInt32(MemoryLayout<AudioObjectID>.stride)
    guard size >= stride else { return [] }
    var objects = [AudioObjectID](repeating: kAudioObjectUnknown, count: Int(size / stride))
    let result = objects.withUnsafeMutableBufferPointer {
        AudioObjectGetPropertyData(system, &address, 0, nil, &size, $0.baseAddress!)
    }
    guard result == noErr else { return nil }
    address = propertyAddress(kAudioProcessPropertyBundleID)
    return Set(objects.prefix(Int(size / stride)).filter { object in
        var bundle: Unmanaged<CFString>?
        var length = UInt32(MemoryLayout.size(ofValue: bundle))
        guard AudioObjectGetPropertyData(object, &address, 0, nil, &length, &bundle) == noErr,
              let bundle else { return false }
        return bundles.contains(bundle.takeRetainedValue() as String)
    })
}

@available(macOS 14.2, *)
final class TapEngine {
    private var tapID = AudioObjectID(kAudioObjectUnknown)
    private var aggregateID = AudioObjectID(kAudioObjectUnknown)
    private var ioProcID: AudioDeviceIOProcID?
    private var description: CATapDescription?

    func start(objects: Set<AudioObjectID>) -> Bool {
        let tapDescription = CATapDescription(stereoMixdownOfProcesses: objects.sorted())
        tapDescription.name = "Reachy Audio Tap"
        tapDescription.uuid = UUID()
        tapDescription.isPrivate = true
        description = tapDescription

        var tap = AudioObjectID(kAudioObjectUnknown)
        var status = AudioHardwareCreateProcessTap(tapDescription, &tap)
        guard status == noErr else {
            log("[TAP] AudioHardwareCreateProcessTap 失败：\(status)")
            return false
        }
        tapID = tap

        // Tap 格式由系统决定（通常 48kHz float32 立体声）：读出来交给 Python 重采样。
        var format = AudioStreamBasicDescription()
        var formatSize = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
        var address = propertyAddress(kAudioTapPropertyFormat)
        status = AudioObjectGetPropertyData(tapID, &address, 0, nil, &formatSize, &format)
        guard status == noErr else {
            log("[TAP] 读取 tap 格式失败：\(status)")
            return false
        }
        let channels = max(1, Int(format.mChannelsPerFrame))
        log("[TAP] format sr=\(Int(format.mSampleRate)) ch=\(channels)")

        let aggregateUID = "reachy.tap.\(UUID().uuidString)"
        let aggregate: [String: Any] = [
            kAudioAggregateDeviceNameKey: "Reachy Tap Aggregate",
            kAudioAggregateDeviceUIDKey: aggregateUID,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceTapListKey: [[
                kAudioSubTapUIDKey: tapDescription.uuid.uuidString,
                kAudioSubTapDriftCompensationKey: false,
            ]],
        ]
        var aggregateDevice = AudioObjectID(kAudioObjectUnknown)
        status = AudioHardwareCreateAggregateDevice(aggregate as CFDictionary, &aggregateDevice)
        guard status == noErr else {
            log("[TAP] AudioHardwareCreateAggregateDevice 失败：\(status)")
            return false
        }
        aggregateID = aggregateDevice

        var procID: AudioDeviceIOProcID?
        status = AudioDeviceCreateIOProcIDWithBlock(&procID, aggregateID, nil) {
            _, input, _, _, _ in
            let buffers = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input))
            guard let first = buffers.first, let data = first.mData else { return }
            let bytes = Int(first.mDataByteSize)
            if bytes > 0 {
                FileHandle.standardOutput.write(Data(bytes: data, count: bytes))
            }
        }
        guard status == noErr, let ioProc = procID else {
            log("[TAP] 创建 IOProc 失败：\(status)")
            return false
        }
        ioProcID = ioProc
        log("[TAP] state=requesting")
        status = AudioDeviceStart(aggregateID, ioProc)
        guard status == noErr else {
            log("[TAP] AudioDeviceStart 失败：\(status)")
            return false
        }
        log("[TAP] 已启动抓音，等待有效 PCM（\(objects.count) 个目标音频进程）")
        return true
    }

    func stop() {
        if let ioProc = ioProcID, aggregateID != AudioObjectID(kAudioObjectUnknown) {
            AudioDeviceStop(aggregateID, ioProc)
            AudioDeviceDestroyIOProcID(aggregateID, ioProc)
        }
        ioProcID = nil
        if aggregateID != AudioObjectID(kAudioObjectUnknown) {
            AudioHardwareDestroyAggregateDevice(aggregateID)
        }
        aggregateID = AudioObjectID(kAudioObjectUnknown)
        if tapID != AudioObjectID(kAudioObjectUnknown) {
            AudioHardwareDestroyProcessTap(tapID)
        }
        tapID = AudioObjectID(kAudioObjectUnknown)
        description = nil
    }
}

let requested = Array(CommandLine.arguments.dropFirst())
let bundles = Set(requested.isEmpty ? defaultBundles : requested)

if #available(macOS 14.2, *) {
    guard let objects = processObjects(for: bundles), !objects.isEmpty else {
        log("[TAP] 尚无目标音频进程")
        exit(3)
    }
    let engine = TapEngine()
    guard engine.start(objects: objects) else { engine.stop(); exit(3) }
    let signals = [SIGINT, SIGTERM].map { sig in
        signal(sig, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
        source.setEventHandler { engine.stop(); exit(0) }
        source.resume()
        return source
    }
    let watch = DispatchSource.makeTimerSource(queue: .main)
    watch.schedule(deadline: .now() + 1, repeating: 1)
    watch.setEventHandler {
        guard let current = processObjects(for: bundles), current != objects else { return }
        log("[TAP] 播放器音频进程变化，重新绑定")
        engine.stop()
        exit(3) // Python 重启 Tap，并重新读取 PCM 格式。
    }
    watch.resume()
    withExtendedLifetime((signals, watch)) { RunLoop.main.run() }
} else {
    log("[TAP] 需要 macOS 14.2 或更高版本")
    exit(2)
}
