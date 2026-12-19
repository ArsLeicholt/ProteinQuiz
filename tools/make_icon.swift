// Draws the ProteinQuiz app icon: an alpha-helix coil (purple) above a beta-strand arrow (gold) on a deep indigo-to-teal tile, the app's secondary-structure colours.
// usage: swift tools/make_icon.swift App/AppIcon.png   (1024 x 1024 PNG; build_app.sh makes the .icns)
import AppKit
import CoreGraphics
import Foundation

let size: CGFloat = 1024
let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "App/AppIcon.png"
let cs = CGColorSpace(name: CGColorSpace.sRGB)!
let ctx = CGContext(data: nil, width: Int(size), height: Int(size), bitsPerComponent: 8, bytesPerRow: 0,
                    space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!

func rgb(_ hex: UInt32, _ a: CGFloat = 1) -> CGColor {
    CGColor(srgbRed: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255,
            blue: CGFloat(hex & 0xFF) / 255, alpha: a)
}

// Tile on the macOS icon grid: 824 pt square, corner radius 185, with a soft shadow.
let tile = CGRect(x: 100, y: 100, width: 824, height: 824)
let tilePath = CGPath(roundedRect: tile, cornerWidth: 185, cornerHeight: 185, transform: nil)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -12), blur: 28, color: rgb(0x000000, 0.35))
ctx.addPath(tilePath); ctx.setFillColor(rgb(0x2D3F73)); ctx.fillPath()
ctx.restoreGState()
ctx.saveGState()
ctx.addPath(tilePath); ctx.clip()
let bg = CGGradient(colorsSpace: cs, colors: [rgb(0x2D3F73), rgb(0x2F7F8F)] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(bg, start: CGPoint(x: 200, y: 924), end: CGPoint(x: 824, y: 100), options: [])
// faint highlight in the upper half
let hl = CGGradient(colorsSpace: cs, colors: [rgb(0xFFFFFF, 0.10), rgb(0xFFFFFF, 0)] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(hl, start: CGPoint(x: 512, y: 924), end: CGPoint(x: 512, y: 560), options: [])

// Helix as a stylised coil: per turn a thin dark back band (top-left to bottom) and a broad light
// front band (bottom to top-right); back bands are drawn first so the front bands cover them.
let top: CGFloat = 700, bottom: CGFloat = 400, turnWidth: CGFloat = 150, startX: CGFloat = 230
let turnsN = 3
func band(from p: CGPoint, to q: CGPoint, width: CGFloat, color: CGColor) {
    let path = CGMutablePath()
    path.move(to: p)
    path.addCurve(to: q, control1: CGPoint(x: p.x + (q.x - p.x) * 0.15, y: p.y + (q.y - p.y) * 0.45),
                  control2: CGPoint(x: p.x + (q.x - p.x) * 0.85, y: p.y + (q.y - p.y) * 0.55))
    ctx.addPath(path); ctx.setStrokeColor(color); ctx.setLineWidth(width); ctx.setLineCap(.round); ctx.strokePath()
}
for k in 0..<turnsN {   // back bands
    let x = startX + CGFloat(k) * turnWidth
    band(from: CGPoint(x: x, y: top), to: CGPoint(x: x + turnWidth / 2, y: bottom), width: 30, color: rgb(0x4A2466))
}
// Beta strand: a broad flat arrow along the bottom, pointing right
let shaft = CGRect(x: 300, y: 232, width: 340, height: 76)
let arrow: [CGPoint] = [CGPoint(x: shaft.minX, y: shaft.minY), CGPoint(x: shaft.maxX, y: shaft.minY),
                        CGPoint(x: shaft.maxX, y: shaft.minY - 46), CGPoint(x: 800, y: shaft.midY),
                        CGPoint(x: shaft.maxX, y: shaft.maxY + 46), CGPoint(x: shaft.maxX, y: shaft.maxY),
                        CGPoint(x: shaft.minX, y: shaft.maxY)]
func fill(_ q: [CGPoint], _ color: CGColor) {
    ctx.beginPath(); ctx.move(to: q[0]); for p in q.dropFirst() { ctx.addLine(to: p) }; ctx.closePath()
    ctx.setFillColor(color); ctx.fillPath()
}
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -6), blur: 12, color: rgb(0x000000, 0.30))
fill(arrow, rgb(0xFBB92D))
ctx.restoreGState()
let topFace = [arrow[0], arrow[1], arrow[2], arrow[3], CGPoint(x: shaft.minX, y: shaft.midY)]
ctx.saveGState()
ctx.beginPath(); ctx.move(to: arrow[0]); for p in arrow.dropFirst() { ctx.addLine(to: p) }; ctx.closePath(); ctx.clip()
fill(topFace, rgb(0xD99A1E))
ctx.restoreGState()

// Front bands over everything else (lighter, with a highlight stroke)
for k in 0..<turnsN {
    let x = startX + CGFloat(k) * turnWidth + turnWidth / 2
    band(from: CGPoint(x: x, y: bottom), to: CGPoint(x: x + turnWidth / 2, y: top), width: 64, color: rgb(0x9E7BB5))
    band(from: CGPoint(x: x + 8, y: bottom + 18), to: CGPoint(x: x + turnWidth / 2 + 8, y: top - 18), width: 16,
         color: rgb(0xD2BFE3))
}
ctx.restoreGState()

let image = ctx.makeImage()!
let rep = NSBitmapImageRep(cgImage: image)
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
print("wrote \(out)")
