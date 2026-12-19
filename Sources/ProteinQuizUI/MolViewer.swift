import SwiftUI
import WebKit

/// How a structure is drawn. One value is applied to every viewer of a question, so no answer
/// option can differ from the others by its rendering.
struct ViewerStyle: Equatable {
    var representation = "cartoon"          // cartoon | ball-and-stick | surface
    var color = "secondary-structure"       // secondary-structure | rainbow | chain | element
    var dark = false
}

/// A Mol* viewer in a WKWebView. The page is the bundled viewer.html; structure TEXT is passed
/// in, and a content rule list blocks every http(s) request, so the viewer works offline and
/// cannot load anything from the network.
struct MolViewer: NSViewRepresentable {
    let fileURL: URL?
    let format: String                     // "mmcif" | "sdf"
    var contextURL: URL? = nil             // surrounding residues, drawn muted (motifs)
    var seed: Int?
    var style: ViewerStyle
    var resetToken: Int = 0

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.userContentController.add(context.coordinator, name: "proteinquiz")
        let web = WKWebView(frame: .zero, configuration: config)
        web.setValue(false, forKey: "drawsBackground")
        context.coordinator.web = web
        Coordinator.withBlockList { list in
            // never load the page without the network block in place
            guard let list else { NSLog("ProteinQuiz: network block list failed to compile; viewer not loaded"); return }
            config.userContentController.add(list)
            if let dir = Resources.viewerDirectory {
                web.loadFileURL(dir.appendingPathComponent("viewer.html"), allowingReadAccessTo: dir)
            }
        }
        return web
    }

    func updateNSView(_ web: WKWebView, context: Context) {
        let c = context.coordinator
        let request = Coordinator.Request(fileURL: fileURL, contextURL: contextURL, format: format, seed: seed, style: style)
        if c.request != request {
            c.request = request
            c.send()
        } else if c.resetToken != resetToken {
            c.resetToken = resetToken
            web.evaluateJavaScript("ProteinQuiz.resetView()")
        }
    }

    static func dismantleNSView(_ web: WKWebView, coordinator: Coordinator) {
        web.configuration.userContentController.removeScriptMessageHandler(forName: "proteinquiz")
    }

    final class Coordinator: NSObject, WKScriptMessageHandler {
        struct Request: Equatable {
            var fileURL: URL?
            var contextURL: URL?
            var format: String
            var seed: Int?
            var style: ViewerStyle
        }
        weak var web: WKWebView?
        var request: Request?
        var ready = false
        var resetToken = 0
        private var sent: Request?

        private static var cachedList: WKContentRuleList?
        static func withBlockList(_ done: @escaping (WKContentRuleList?) -> Void) {
            if let l = cachedList { done(l); return }
            let rules = #"[{"trigger":{"url-filter":"^https?://.*"},"action":{"type":"block"}}]"#
            WKContentRuleListStore.default().compileContentRuleList(
                forIdentifier: "proteinquiz-block-network", encodedContentRuleList: rules) { list, _ in
                cachedList = list
                done(list)
            }
        }

        func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage) {
            guard let body = message.body as? [String: Any], let event = body["event"] as? String else { return }
            if event == "ready" {
                ready = true
                sent = nil
                send()
            } else if event == "error" {
                NSLog("ProteinQuiz viewer error: %@", String(describing: body["message"] ?? ""))
            }
        }

        func send() {
            guard ready, let web, let r = request, r != sent, let url = r.fileURL,
                  let text = try? String(contentsOf: url, encoding: .utf8) else { return }
            sent = r
            let context: Any = r.contextURL.flatMap { try? String(contentsOf: $0, encoding: .utf8) } ?? NSNull()
            let args: [String: Any] = ["o": ["text": text, "contextText": context, "format": r.format, "style": r.style.representation,
                                             "color": r.style.color, "background": r.style.dark ? "dark" : "light",
                                             "orientationSeed": r.seed.map { $0 as Any } ?? NSNull()]]
            web.callAsyncJavaScript("ProteinQuiz.show(o)", arguments: args, in: nil, in: .page) { _ in }
        }
    }
}

/// Locations of bundled resources. In the built app they are in Contents/Resources; when run
/// from the package during development, the project folders are used.
enum Resources {
    static var projectRoot: URL {
        URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    }
    static var viewerDirectory: URL? {
        for c in [Bundle.main.resourceURL?.appendingPathComponent("viewer"),
                  projectRoot.appendingPathComponent("App/Resources/viewer")] {
            if let c, FileManager.default.fileExists(atPath: c.appendingPathComponent("molstar/molstar.js").path) { return c }
        }
        return nil
    }
    static var contentDirectory: URL? {
        for c in [Bundle.main.resourceURL?.appendingPathComponent("content"),
                  projectRoot.appendingPathComponent("output/content")] {
            if let c, FileManager.default.fileExists(atPath: c.appendingPathComponent("proteinquiz_content.sqlite").path) { return c }
        }
        return nil
    }
}
