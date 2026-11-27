import Foundation
import PDFKit
import AppKit

let root = URL(fileURLWithPath: CommandLine.arguments[1])
let document = PDFDocument(url: root.appendingPathComponent("长篇小说创作系统项目构建说明书_v1.0.pdf"))!
let output = root.appendingPathComponent("docs/reference-pages")
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
for index in [0, 7, 21] {
    let page = document.page(at: index)!
    let image = page.thumbnail(of: NSSize(width: 1000, height: 1415), for: .mediaBox)
    let rep = NSBitmapImageRep(data: image.tiffRepresentation!)!
    try rep.representation(using: .png, properties: [:])!.write(to: output.appendingPathComponent("page-\(index + 1).png"))
}
