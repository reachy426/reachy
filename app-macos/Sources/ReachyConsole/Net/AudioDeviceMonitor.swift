import AppKit
import CoreAudio
import Foundation

@MainActor
final class AudioDeviceMonitor {
    struct Devices: Equatable {
        let input: AudioDeviceID
        let output: AudioDeviceID

        var ready: Bool { input != kAudioObjectUnknown && output != kAudioObjectUnknown }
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

    var devices: Devices {
        Devices(input: Self.device(kAudioHardwarePropertyDefaultInputDevice),
                output: Self.device(kAudioHardwarePropertyDefaultOutputDevice))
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
