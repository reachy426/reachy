import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

let directory = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let rgb = CGColorSpace(name: CGColorSpace.sRGB)!

func render(size: Int, at url: URL) {
    let ctx = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8,
                        bytesPerRow: 0, space: rgb,
                        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    let scale = CGFloat(size) / 1024
    ctx.translateBy(x: 0, y: CGFloat(size))
    ctx.scaleBy(x: scale, y: -scale)

    let tile = CGPath(roundedRect: CGRect(x: 96, y: 96, width: 832, height: 832),
                      cornerWidth: 184, cornerHeight: 184, transform: nil)
    ctx.saveGState()
    ctx.addPath(tile)
    ctx.clip()
    let navy = [CGColor(red: 0.17, green: 0.25, blue: 0.30, alpha: 1),
                CGColor(red: 0.07, green: 0.11, blue: 0.16, alpha: 1)] as CFArray
    let gradient = CGGradient(colorsSpace: rgb, colors: navy, locations: [0, 1])!
    ctx.drawLinearGradient(gradient, start: CGPoint(x: 256, y: 96),
                           end: CGPoint(x: 768, y: 928), options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
    ctx.restoreGState()

    ctx.setStrokeColor(CGColor(red: 1, green: 0.95, blue: 0.84, alpha: 1))
    ctx.setLineCap(.round)
    ctx.setLineWidth(size <= 32 ? 50 : 39)
    ctx.addPath(CGPath(roundedRect: CGRect(x: 267, y: 368, width: 490, height: 326),
                       cornerWidth: 108, cornerHeight: 108, transform: nil))
    ctx.strokePath()

    // One angled antenna keeps the silhouette distinct from the physical Reachy.
    ctx.move(to: CGPoint(x: 512, y: 368))
    ctx.addLine(to: CGPoint(x: 555, y: 278))
    ctx.move(to: CGPoint(x: 430, y: 500))
    ctx.addLine(to: CGPoint(x: 430, y: 555))
    ctx.move(to: CGPoint(x: 594, y: 500))
    ctx.addLine(to: CGPoint(x: 594, y: 555))
    ctx.strokePath()
    ctx.strokeEllipse(in: CGRect(x: 548, y: 218, width: 48, height: 48))

    let output = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil)!
    CGImageDestinationAddImage(output, ctx.makeImage()!, nil)
    precondition(CGImageDestinationFinalize(output))
}

for points in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let suffix = scale == 1 ? "" : "@2x"
        render(size: points * scale, at: directory.appendingPathComponent("icon_\(points)x\(points)\(suffix).png"))
    }
}
