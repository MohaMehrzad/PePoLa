// Inspect Launch Services in a fresh process after registration, without opening an editor.
import AppKit
import UniformTypeIdentifiers

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

// Compare the full rendered RGBA area. The OS can re-encode or color-match an ICNS.
func pixels(_ image: NSImage) -> [UInt8] {
    let size = 256
    var rect = CGRect(x: 0, y: 0, width: size, height: size)
    guard let cg = image.cgImage(forProposedRect: &rect, context: nil, hints: nil),
          let space = CGColorSpace(name: CGColorSpace.sRGB),
          let ctx = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8,
                              bytesPerRow: size * 4, space: space,
                              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
          let ptr = ctx.data else { fail("Could not render the document icon") }
    ctx.draw(cg, in: CGRect(x: 0, y: 0, width: size, height: size))
    return Array(UnsafeBufferPointer(start: ptr.assumingMemoryBound(to: UInt8.self),
                                     count: size * size * 4))
}

func difference(_ a: [UInt8], _ b: [UInt8]) -> Double {
    let total = zip(a, b).reduce(0) { $0 + abs(Int($1.0) - Int($1.1)) }
    return Double(total) / Double(a.count)
}

let args = CommandLine.arguments
guard args.count == 3, let reference = NSImage(contentsOfFile: args[1]),
      let type = UTType(filenameExtension: "pep") else { fail("Expected an ICNS and an existing .pep path") }
let existing = URL(fileURLWithPath: args[2])
let fm = FileManager.default
guard existing.pathExtension.lowercased() == "pep", fm.isReadableFile(atPath: existing.path)
    else { fail("Pass an existing readable .pep file") }
let temporary = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
try fm.createDirectory(at: temporary, withIntermediateDirectories: false)
let fresh = temporary.appendingPathComponent("fresh.pep")
let control = temporary.appendingPathComponent("control.txt")
let sample = Data("fn main()->u32!{}=42\n".utf8)
try sample.write(to: fresh, options: .withoutOverwriting)
try sample.write(to: control, options: .withoutOverwriting)
let workspace = NSWorkspace.shared
let expected = pixels(reference)
let plain = pixels(workspace.icon(forFile: control.path))
print("Extension resolves to \(type.identifier)")
var ok = type.identifier == "org.pepola.source" && type.conforms(to: .sourceCode)
for (label, file) in [("existing", existing), ("new", fresh)] {
    let editor = workspace.urlForApplication(toOpen: file)?.lastPathComponent ?? "unassigned"
    let observed = pixels(workspace.icon(forFile: file.path))
    let branded = difference(observed, expected)
    let generic = difference(observed, plain)
    print("\(label) editor \(editor), mean channel distance to PePoLa \(branded), plain text \(generic)")
    ok = ok && branded < 4 && branded < generic && editor != "PePoLa Source.app"
}
try fm.removeItem(at: temporary)
if !ok { fail("The PePoLa type and icon were not both confirmed.") }
