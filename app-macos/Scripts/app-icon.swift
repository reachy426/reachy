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
    let navy = [CGColor(red: 0.20, green: 0.13, blue: 0.17, alpha: 1),
                CGColor(red: 0.09, green: 0.07, blue: 0.11, alpha: 1)] as CFArray
    let gradient = CGGradient(colorsSpace: rgb, colors: navy, locations: [0, 1])!
    ctx.drawLinearGradient(gradient, start: CGPoint(x: 256, y: 96),
                           end: CGPoint(x: 768, y: 928), options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
    ctx.restoreGState()

    ctx.setStrokeColor(CGColor(red: 1, green: 0.89, blue: 0.76, alpha: 1))
    ctx.setLineCap(.round)
    ctx.setLineWidth(size <= 32 ? 63 : 45)
    // Two antenna strokes; a single elliptical arc suggests the head without drawing a face.
    ctx.move(to: CGPoint(x: 374, y: 418))
    ctx.addQuadCurve(to: CGPoint(x: 308, y: 275), control: CGPoint(x: 352, y: 316))
    ctx.move(to: CGPoint(x: 652, y: 409))
    ctx.addQuadCurve(to: CGPoint(x: 713, y: 252), control: CGPoint(x: 676, y: 312))
    ctx.strokePath()

    ctx.move(to: CGPoint(x: 270, y: 559))
    ctx.addCurve(to: CGPoint(x: 755, y: 546), control1: CGPoint(x: 316, y: 420),
                 control2: CGPoint(x: 697, y: 418))
    ctx.addCurve(to: CGPoint(x: 380, y: 661), control1: CGPoint(x: 778, y: 661),
                 control2: CGPoint(x: 502, y: 718))
    ctx.strokePath()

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
