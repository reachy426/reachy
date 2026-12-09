import AppKit
import CoreAudio
import Foundation

@MainActor
final class AudioDeviceMonitor {
    struct Devices: Equatable {
        let input: AudioDeviceID
        let output: AudioDeviceID

        var topology: [AudioDeviceID] = []
        var requiresInput = true
        var inputSelected = false
        var outputSelected = false

        var ready: Bool {
            (!requiresInput || inputSelected || input != kAudioObjectUnknown)
                && (outputSelected || output != kAudioObjectUnknown)
        }
    }

    private let selectors = [kAudioHardwarePropertyDevices, kAudioHardwarePropertyDefaultInputDevice,
                             kAudioHardwarePropertyDefaultOutputDevice]
    private var registered: [AudioObjectPropertySelector] = []
    private var listener: AudioObjectPropertyListenerBlock?

    private var foregroundObserver: (any NSObjectProtocol)?
    private var continuation: AsyncStream<Void>.Continuation?
    private static func address(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        .init(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
              mElement: kAudioObjectPropertyElementMain)
    }

    private static func device(_ selector: AudioObjectPropertySelector) -> AudioDeviceID {
        var address = address(selector)
        var device = AudioDeviceID(kAudioObjectUnknown)
        var size = UInt32(MemoryLayout<AudioDeviceID>.size)
        let status = AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address,
                                                0, nil, &size, &device)
        return status == noErr ? device : AudioDeviceID(kAudioObjectUnknown)
    }

    func changes() -> AsyncStream<Void> {
        stop()
        let (stream, continuation) = AsyncStream<Void>.makeStream(bufferingPolicy: .bufferingNewest(1))
        self.continuation = continuation
        let callback: AudioObjectPropertyListenerBlock = { _, _ in
            continuation.yield(())
        }
        listener = callback
        for selector in selectors {
            var address = Self.address(selector)
            if AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject),
                                                   &address, .main, callback) == noErr {
                registered.append(selector)
            }
        }
        foregroundObserver = NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification,
                                                                   object: nil, queue: .main) { _ in
            continuation.yield(())
        }
        continuation.yield(())
        return stream
    }

    func devices(mic: Bool, inputSelected: Bool, outputSelected: Bool) -> Devices {
        Devices(input: mic && !inputSelected ? Self.device(kAudioHardwarePropertyDefaultInputDevice) : 0,
                output: outputSelected ? 0 : Self.device(kAudioHardwarePropertyDefaultOutputDevice),
                topology: inputSelected || outputSelected ? Self.topology() : [],
                requiresInput: mic, inputSelected: inputSelected, outputSelected: outputSelected)
    }

    // Enumerate live CoreAudio devices rather than PortAudio's open-stream snapshot.
    static func deviceNames(input: Bool) -> [String] {
        topology().compactMap { id in
            var streams = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreams,
                mScope: input ? kAudioDevicePropertyScopeInput : kAudioDevicePropertyScopeOutput,
                mElement: kAudioObjectPropertyElementMain)
            var size: UInt32 = 0
            guard AudioObjectGetPropertyDataSize(id, &streams, 0, nil, &size) == noErr, size > 0 else { return nil }
            var nameAddress = address(kAudioObjectPropertyName)
            var name: Unmanaged<CFString>?
            size = UInt32(MemoryLayout.size(ofValue: name))
            guard AudioObjectGetPropertyData(id, &nameAddress, 0, nil, &size, &name) == noErr else { return nil }
            return name?.takeRetainedValue() as String?
        }
    }

    private static func topology() -> [AudioDeviceID] {
        let system = AudioObjectID(kAudioObjectSystemObject)
        var address = address(kAudioHardwarePropertyDevices)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr, size > 0 else { return [] }
        var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.stride)
        let status = ids.withUnsafeMutableBufferPointer {
            guard let buffer = $0.baseAddress else { return OSStatus(kAudioHardwareUnspecifiedError) }
            return AudioObjectGetPropertyData(system, &address, 0, nil, &size, buffer)
        }
        return status == noErr ? ids.sorted() : []
    }

    func stop() {
        if let foregroundObserver { NotificationCenter.default.removeObserver(foregroundObserver) }
        foregroundObserver = nil
        continuation?.finish()
        continuation = nil
        if let listener {
            for selector in registered {
                var address = Self.address(selector)
                AudioObjectRemovePropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject),
                                                       &address, .main, listener)
            }
        }
        registered = []
        listener = nil
    }
}
