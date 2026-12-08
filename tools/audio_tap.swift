// audio_tap.swift — macOS 14.2+ Process Tap：抓取指定进程音频，原生 float32 PCM 写 stdout。
// 编译：swiftc -O tools/audio_tap.swift -o ~/.reachy-mini/bin/audio_tap
// 用法：audio_tap [bundle.id ...]（默认 com.spotify.client 与 com.apple.Music）
import AppKit
import AVFoundation
import AudioToolbox
import CoreAudio
import Foundation

let defaultBundles = ["com.spotify.client", "com.apple.Music"]

func log(_ message: String) {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
}

func propertyAddress(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: selector,
                               mScope: kAudioObjectPropertyScopeGlobal,
                               mElement: kAudioObjectPropertyElementMain)
}

func processObject(for bundleID: String) -> AudioObjectID? {
    guard let app = NSRunningApplication.runningApplications(withBundleIdentifier: bundleID).first else {
        return nil
    }
    var pid = app.processIdentifier
    var address = propertyAddress(kAudioHardwarePropertyTranslatePIDToProcessObject)
    var objectID = AudioObjectID(kAudioObjectUnknown)
    var size = UInt32(MemoryLayout<AudioObjectID>.size)
    let status = AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address,
                                            UInt32(MemoryLayout<pid_t>.size), &pid, &size, &objectID)
    guard status == noErr, objectID != AudioObjectID(kAudioObjectUnknown) else { return nil }
    return objectID
}

@available(macOS 14.2, *)
final class TapEngine {
    private var tapID = AudioObjectID(kAudioObjectUnknown)
    private var aggregateID = AudioObjectID(kAudioObjectUnknown)
    private var ioProcID: AudioDeviceIOProcID?
    private var description: CATapDescription?
    private var inputChannels = 2
    private var inputBytesPerFrame = 8

    func start(bundles: [String]) -> Bool {
        let objects = bundles.compactMap { processObject(for: $0) }
        guard !objects.isEmpty else {
            log("[TAP] 找不到目标进程（\(bundles.joined(separator: ", "))）")
            return false
        }
        let tapDescription = CATapDescription(stereoMixdownOfProcesses: objects)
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
        let bytesPerFrame = max(4, Int(format.mBytesPerFrame))
        log("[TAP] format sr=\(Int(format.mSampleRate)) ch=\(channels)")
        self.inputChannels = channels
        self.inputBytesPerFrame = bytesPerFrame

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
        log("[TAP] 已启动抓音，等待有效 PCM：\(bundles.joined(separator: ", "))")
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

let bundles = CommandLine.arguments.dropFirst().isEmpty
    ? defaultBundles : Array(CommandLine.arguments.dropFirst())

if #available(macOS 14.2, *) {
    let engine = TapEngine()
    guard engine.start(bundles: bundles) else { exit(3) }
    var terminating = false
    let cleanup = {
        if !terminating {
            terminating = true
            engine.stop()
        }
        exit(0)
    }
    for sig in [SIGINT, SIGTERM] {
        signal(sig, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
        source.setEventHandler(handler: cleanup)
        source.resume()
        _ = source
    }
    RunLoop.main.run()
} else {
    log("[TAP] 需要 macOS 14.2 或更高版本")
    exit(2)
}
