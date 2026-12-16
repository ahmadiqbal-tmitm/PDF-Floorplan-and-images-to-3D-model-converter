// Reads the words on a picture with the text reader built into macOS (the Vision framework).
// Nothing leaves the computer. Prints JSON: [{"text": "...", "x": 0.5, "y": 0.5}] with x, y as fractions
// of the picture measured from its top left corner, and "w", "h" the size of the box round the words.
import Foundation
import Vision
import AppKit

guard CommandLine.arguments.count > 1,
      let image = NSImage(contentsOfFile: CommandLine.arguments[1]),
      let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    print("[]")
    exit(0)
}
var found: [[String: Any]] = []
let request = VNRecognizeTextRequest { request, _ in
    for case let seen as VNRecognizedTextObservation in request.results ?? [] {
        guard let best = seen.topCandidates(1).first else { continue }
        let box = seen.boundingBox
        // which way the words run, in picture terms (x to the right, y down): 0 across, 90 down the page, -90 up it, 180 upside down
        let dx = Double(seen.topRight.x - seen.topLeft.x) * Double(cg.width)
        let dy = -Double(seen.topRight.y - seen.topLeft.y) * Double(cg.height)
        found.append(["text": best.string, "x": Double(box.midX), "y": Double(1 - box.midY), "w": Double(box.width), "h": Double(box.height),
                      "angle": atan2(dy, dx) * 180 / Double.pi])
    }
}
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false
try? VNImageRequestHandler(cgImage: cg, options: [:]).perform([request])
let data = try! JSONSerialization.data(withJSONObject: found)
print(String(data: data, encoding: .utf8)!)
