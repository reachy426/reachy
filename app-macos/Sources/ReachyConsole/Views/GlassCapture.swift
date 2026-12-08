import CoreImage
@preconcurrency import ScreenCaptureKit

actor GlassCapture {
    private var filters: [CGDirectDisplayID: SCContentFilter] = [:]
    private let context = CIContext(options: [.cacheIntermediates: false,
        .workingColorSpace: CGColorSpace(name: CGColorSpace.sRGB) as Any])

    func render(_ region: GlassRegion, optics: GlassOptics) async throws -> CGImage {
        if filters[region.displayID] == nil {
            let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
            guard let display = content.displays.first(where: { $0.displayID == region.displayID }) else {
                throw CaptureError.displayUnavailable
            }
            let pid = ProcessInfo.processInfo.processIdentifier
            let ownApp = content.applications.filter { $0.processID == pid }
            guard !ownApp.isEmpty else { throw CaptureError.displayUnavailable }
            filters[region.displayID] = SCContentFilter(display: display, excludingApplications: ownApp, exceptingWindows: [])
        }
        guard let filter = filters[region.displayID] else { throw CaptureError.displayUnavailable }
        try Task.checkCancellation()
        let setting = SCStreamConfiguration()
        let area = region.paddedSource(radius: optics.radiusInPoints)
        setting.sourceRect = area
        let scale = min(1, 1152 / max(area.width, area.height))
        setting.width = max(2, Int((area.width * scale).rounded()))
        setting.height = max(2, Int((area.height * scale).rounded()))
        setting.showsCursor = false
        let capture = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: setting)
        try Task.checkCancellation()
        let sx = Double(capture.width) / area.width, sy = Double(capture.height) / area.height
        let visible = CGRect(x: (region.source.minX - area.minX) * sx,
                             y: (area.maxY - region.source.maxY) * sy,
                             width: region.source.width * sx, height: region.source.height * sy)
        guard let frame = Self.composite(capture, optics: optics, scale: (sx + sy) / 2,
                                         context: context, crop: visible) else {
            throw CaptureError.renderFailed
        }
        return frame
    }

    static func composite(_ frame: CGImage, optics: GlassOptics, scale: Double,
                          context: CIContext, crop: CGRect? = nil) -> CGImage? {
        let input = CIImage(cgImage: frame)
        let blurred = input.clampedToExtent().applyingGaussianBlur(sigma: optics.radiusInPoints * scale)
            .cropped(to: input.extent)
        let rgb = optics.channels * optics.tintAmount
        let keep = 1 - optics.tintAmount
        let output = blurred.applyingFilter("CIColorMatrix", parameters: [
            "inputRVector": CIVector(x: keep, y: 0, z: 0, w: 0),
            "inputGVector": CIVector(x: 0, y: keep, z: 0, w: 0),
            "inputBVector": CIVector(x: 0, y: 0, z: keep, w: 0),
            "inputBiasVector": CIVector(x: rgb.x, y: rgb.y, z: rgb.z, w: 0),
        ])
        return context.createCGImage(output, from: crop?.integral.intersection(input.extent) ?? input.extent)
    }

    enum CaptureError: Error { case displayUnavailable, renderFailed }
}
