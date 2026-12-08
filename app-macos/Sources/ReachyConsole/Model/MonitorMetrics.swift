import Darwin
import Foundation

nonisolated struct ConversationLatency {
    private var speechEnd: Double?
    private(set) var milliseconds: Double?

    mutating func apply(_ phase: String, at time: Double) {
        switch phase {
        case "recognizing": speechEnd = time
        case "listening", "interrupted": speechEnd = nil
        case "caption":
            if let speechEnd {
                let elapsed = time - speechEnd
                if (0...120).contains(elapsed) { milliseconds = elapsed * 1000 }
            }
            speechEnd = nil
        default: break
        }
    }
}

nonisolated struct BridgeCounters: Decodable, Sendable {
    let cpuSeconds: Double
    let uptimeSeconds: Double
    let peakResidentBytes: Double

    func cpuPercent(since previous: Self?) -> Double? {
        guard let previous, uptimeSeconds > previous.uptimeSeconds, cpuSeconds >= previous.cpuSeconds else { return nil }
        return (cpuSeconds - previous.cpuSeconds) / (uptimeSeconds - previous.uptimeSeconds) * 100
    }
}

nonisolated struct MacCounters {
    let ticks: [UInt32]?
    let memoryBytes: UInt64?

    static func sample() -> Self {
        let host = mach_host_self()
        defer { mach_port_deallocate(mach_task_self_, host) }
        var cpu = host_cpu_load_info_data_t()
        var cpuCount = mach_msg_type_number_t(MemoryLayout.size(ofValue: cpu) / MemoryLayout<integer_t>.size)
        let cpuResult = withUnsafeMutablePointer(to: &cpu) { pointer in
            pointer.withMemoryRebound(to: integer_t.self, capacity: Int(cpuCount)) {
                host_statistics(host, HOST_CPU_LOAD_INFO, $0, &cpuCount)
            }
        }
        var memory = vm_statistics64_data_t()
        var vmCount = mach_msg_type_number_t(MemoryLayout.size(ofValue: memory) / MemoryLayout<integer_t>.size)
        let vmResult = withUnsafeMutablePointer(to: &memory) { pointer in
            pointer.withMemoryRebound(to: integer_t.self, capacity: Int(vmCount)) {
                host_statistics64(host, HOST_VM_INFO64, $0, &vmCount)
            }
        }
        let ticks = cpuResult == KERN_SUCCESS ? [cpu.cpu_ticks.0, cpu.cpu_ticks.1, cpu.cpu_ticks.2, cpu.cpu_ticks.3] : nil
        let used = UInt64(memory.active_count) + UInt64(memory.wire_count) + UInt64(memory.compressor_page_count)
        return Self(ticks: ticks, memoryBytes: vmResult == KERN_SUCCESS ? used * UInt64(getpagesize()) : nil)
    }

    func cpuPercent(since previous: Self?) -> Double? {
        guard let ticks, let prior = previous?.ticks else { return nil }
        let delta = zip(ticks, prior).map { UInt64($0 &- $1) }
        let total = delta.reduce(0, +)
        guard total > 0 else { return nil }
        return Double(total - delta[Int(CPU_STATE_IDLE)]) / Double(total) * 100
    }
}
