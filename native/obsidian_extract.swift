import AppKit
import Foundation
import PDFKit
import Vision

struct Extracted: Codable {
    let text: String
    let method: String
    let used_ocr: Bool
}

enum ExtractionFailure: Error {
    case unreadable
    case noText
}

func recognize(_ image: CGImage) throws -> String {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    let handler = VNImageRequestHandler(cgImage: image)
    try handler.perform([request])
    return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
}

func imageCGImage(_ image: NSImage) -> CGImage? {
    var proposed = CGRect(origin: .zero, size: image.size)
    return image.cgImage(forProposedRect: &proposed, context: nil, hints: nil)
}

func extractPDF(_ url: URL) throws -> Extracted {
    guard let document = PDFDocument(url: url) else { throw ExtractionFailure.unreadable }
    var pages: [String] = []
    var usedOCR = false
    for pageIndex in 0..<document.pageCount {
        guard let page = document.page(at: pageIndex) else { continue }
        let direct = page.string?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let content: String
        if direct.count >= 20 {
            content = direct
        } else {
            guard let image = imageCGImage(page.thumbnail(of: CGSize(width: 2200, height: 2200), for: .mediaBox)) else {
                throw ExtractionFailure.unreadable
            }
            content = try recognize(image)
            usedOCR = true
        }
        if !content.isEmpty { pages.append("## Page \(pageIndex + 1)\n\n\(content)") }
    }
    let text = pages.joined(separator: "\n\n")
    guard !text.isEmpty else { throw ExtractionFailure.noText }
    return Extracted(text: text, method: usedOCR ? "pdfkit-vision" : "pdfkit", used_ocr: usedOCR)
}

func extractImage(_ url: URL) throws -> Extracted {
    guard let image = NSImage(contentsOf: url), let cgImage = imageCGImage(image) else {
        throw ExtractionFailure.unreadable
    }
    let text = try recognize(cgImage)
    guard !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { throw ExtractionFailure.noText }
    return Extracted(text: text, method: "vision", used_ocr: true)
}

do {
    guard CommandLine.arguments.count == 2 else { throw ExtractionFailure.unreadable }
    let url = URL(fileURLWithPath: CommandLine.arguments[1])
    let suffix = url.pathExtension.lowercased()
    let result = suffix == "pdf" ? try extractPDF(url) : try extractImage(url)
    let encoded = try JSONEncoder().encode(result)
    FileHandle.standardOutput.write(encoded)
} catch {
    FileHandle.standardError.write(Data("extraction failed\n".utf8))
    exit(1)
}
