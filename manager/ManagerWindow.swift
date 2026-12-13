import Cocoa
import WebKit

final class ManagerWindow: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    var window: NSWindow!
    var view: WKWebView!
    var server: Process?
    var timer: Timer?
    var tries = 0
    var port: Int = 5099
    func applicationDidFinishLaunching(_ notification: Notification) {
        guard let configURL = Bundle.main.url(forResource: "launch", withExtension: "plist"),
              let config = NSDictionary(contentsOf: configURL),
              let python = config["python"] as? String,
              let runner = config["runner"] as? String,
              let state = config["state"] as? String else {
            fail("The local launch configuration is missing."); return
        }
        port = Int.random(in: 42000...59000)
        let process = Process()
        process.executableURL = URL(fileURLWithPath: python)
        let runnerPath = runner.hasPrefix("/") ? runner : Bundle.main.resourceURL!.appendingPathComponent(runner).path
        process.arguments = [runnerPath, "--state-dir", state, "--port", String(port)]
        process.environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": NSHomeDirectory(),
                               "PYTHON_DOTENV_DISABLED": "1", "TELEMETRY_ENABLED": "false"]
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do { try process.run(); server = process } catch { fail("The local Python runtime could not start."); return }
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1180, height: 780), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Image Library Manager · Local demonstration"
        window.delegate = self
        window.center()
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        view = WKWebView(frame: window.contentView!.bounds, configuration: configuration)
        view.autoresizingMask = [.width, .height]
        view.navigationDelegate = self
        view.uiDelegate = self
        window.contentView!.addSubview(view)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        let menu = NSMenu()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Quit Image Library Manager", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let item = NSMenuItem(); item.submenu = appMenu; menu.addItem(item)
        let edit = NSMenu(); for (title, command, key) in [("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")] { edit.addItem(withTitle: title, action: Selector(command), keyEquivalent: key) }
        let editItem = NSMenuItem(title: "Edit", action: nil, keyEquivalent: ""); editItem.submenu = edit; menu.addItem(editItem)
        NSApp.mainMenu = menu
        view.loadHTMLString("<html><body style='font:20px -apple-system;padding:50px'>Opening Image Library Manager…</body></html>", baseURL: nil)
        timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in self?.checkServer() }
    }
    func checkServer() {
        tries += 1
        guard server?.isRunning == true else { timer?.invalidate(); fail("The local server stopped before it was ready."); return }
        if tries > 80 { timer?.invalidate(); fail("The local server did not become ready in 20 seconds."); return }
        let url = URL(string: "http://127.0.0.1:\(port)/")!
        var request = URLRequest(url: url); request.timeoutInterval = 0.2
        URLSession.shared.dataTask(with: request) { [weak self] _, response, _ in
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { return }
            DispatchQueue.main.async {
                guard let self = self, self.timer?.isValid == true else { return }
                self.timer?.invalidate(); self.view.load(URLRequest(url: url))
            }
        }.resume()
    }
    func fail(_ message: String) { let alert = NSAlert(); alert.messageText = "Manager could not open"; alert.informativeText = message; alert.runModal(); NSApp.terminate(nil) }
    func applicationWillTerminate(_ notification: Notification) { timer?.invalidate(); if server?.isRunning == true { server?.terminate() } }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { return true }
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.cancel); return }
        if url.scheme == "about" || (url.scheme == "http" && url.host == "127.0.0.1" && url.port == port) { decisionHandler(navigationAction.shouldPerformDownload ? .download : .allow) } else { decisionHandler(.cancel) }
    }
    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let attachment = (navigationResponse.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition")?.lowercased().hasPrefix("attachment") == true
        decisionHandler(attachment || !navigationResponse.canShowMIMEType ? .download : .allow)
    }
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel(); panel.nameFieldStringValue = suggestedFilename
        panel.beginSheetModal(for: window) { result in completionHandler(result == .OK ? panel.url : nil) }
    }
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel(); panel.allowsMultipleSelection = parameters.allowsMultipleSelection; panel.canChooseDirectories = false; panel.canChooseFiles = true
        panel.beginSheetModal(for: window) { response in completionHandler(response == .OK ? panel.urls : nil) }
    }
}
let application = NSApplication.shared
let delegate = ManagerWindow()
application.delegate = delegate
application.setActivationPolicy(.regular)
application.run()
