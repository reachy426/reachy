import Foundation

nonisolated struct GlassOptics {
    let materialOpacity: Double
    let tintOpacity: Double

    init(blur: Double, transparency: Double, reduceTransparency: Bool) {
        tintOpacity = reduceTransparency ? 1 : 1 - min(1, max(0, transparency))
        materialOpacity = tintOpacity == 1 ? 0 : min(1, max(0, blur)) * sqrt(tintOpacity)
    }
}
