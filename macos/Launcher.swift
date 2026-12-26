import AppKit
import SwiftUI

@main
struct OwnBook: App {
    @NSApplicationDelegateAdaptor(Launcher.self) private var launcher
    var body: some Scene {
        Window("OwnBook", id: "launcher") {
            LaunchView(launcher: launcher)
                .onAppear { launcher.start() }
        }
        .windowResizability(.contentSize)
        .windowStyle(.hiddenTitleBar)
    }
}

final class Launcher: NSObject, ObservableObject, NSApplicationDelegate {
    @Published var message = "Checking local services…"
    @Published var ready = false
    @Published var canRetry = true
    @Published var failed = false
    private var process: Process?
    private var input: Pipe?
    @Published private(set) var quitting = false
    @Published private(set) var startedAt = Date()
    private var buffer = ""

    func start() {
        guard process == nil else { return }
        message = "Checking local services…"
        failed = false
        startedAt = Date()
        buffer = ""
        let task = Process(), stream = Pipe(), commands = Pipe()
        task.executableURL = URL(fileURLWithPath: "/bin/bash")
        task.arguments = [Bundle.main.resourceURL!.appendingPathComponent("launch.sh").path]
        if NSEvent.modifierFlags.contains(.option) || CommandLine.arguments.contains("--previous") {
            task.arguments?.append("--previous")
        }
        task.environment = ["HOME": NSHomeDirectory(), "TMPDIR": NSTemporaryDirectory(), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"]
        canRetry = false
        task.standardOutput = stream
        task.standardInput = commands
        process = task
        input = commands
        // A single reader preserves message order, including the final error before exit.
        do { try task.run() } catch {
            process = nil
            canRetry = true
            failed = true
            message = "Couldn’t start OwnBook. Reinstall the app."
            return
        }
        DispatchQueue.global().async {
            while true {
                let data = stream.fileHandleForReading.availableData
                if data.isEmpty { break }
                DispatchQueue.main.async { self.consume(String(decoding: data, as: UTF8.self)) }
            }
            task.waitUntilExit()
            DispatchQueue.main.async {
                self.process = nil
                self.canRetry = true
                self.ready = false
                if self.quitting {
                    NSApp.reply(toApplicationShouldTerminate: true)
                } else if !self.failed {
                    self.failed = true
                    self.message = "Local services stopped. Retry to reconnect. Details are in the launch log."
                }
            }
        }
    }

    func consume(_ chunk: String) {
        buffer += chunk
        while let end = buffer.firstIndex(of: "\n") {
            let line = String(buffer[..<end])
            buffer.removeSubrange(...end)
            if quitting || failed { continue }
            if line == "STATUS Ready" {
                ready = true
                message = "Your workspace is running on this Mac."
                send("open")
            } else if line.hasPrefix("STATUS ") {
                message = String(line.dropFirst(7))
            } else if line.hasPrefix("ERROR ") {
                failed = true
                message = String(line.dropFirst(6))
            }
        }
    }

    func send(_ command: String) {
        try? input?.fileHandleForWriting.write(contentsOf: Data((command + "\n").utf8))
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard process != nil else { return .terminateNow }
        if !quitting {
            quitting = true
            ready = false
            startedAt = Date()
            message = "Stopping local services after any active database work finishes…"
            send("stop")
        }
        return .terminateLater
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

struct LaunchView: View {
    @ObservedObject var launcher: Launcher
    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 12) {
                Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 54, height: 54)
                VStack(alignment: .leading, spacing: 3) {
                    Text("OwnBook").font(.title2.bold())
                    Text("Local preview · Use test data only").foregroundStyle(.secondary)
                }
            }
            Divider()
            HStack(spacing: 10) {
                if launcher.ready || launcher.failed {
                    Image(systemName: launcher.ready ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                        .foregroundColor(launcher.ready ? .green : .orange)
                } else {
                    ProgressView().controlSize(.small)
                }
                Text(launcher.message).fixedSize(horizontal: false, vertical: true)
            }.frame(minHeight: 36, alignment: .leading)
            if launcher.failed {
                HStack {
                    Button("View log") {
                        let support = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support")
                        let folder = FileManager.default.fileExists(atPath: support.appendingPathComponent("OwnBook Mac").path) ? "OwnBook Mac" : "LedgerArchive Mac"
                        NSWorkspace.shared.open(support.appendingPathComponent(folder + "/launch.log"))
                    }
                    Spacer()
                    Button("Retry") { launcher.start() }.keyboardShortcut(.defaultAction).disabled(!launcher.canRetry)
                }
            } else if launcher.ready {
                HStack {
                    Button("Stop and quit") { NSApp.terminate(nil) }
                    Spacer()
                    Button("Open in browser") { launcher.send("open") }.keyboardShortcut(.defaultAction)
                }
            } else {
                if !launcher.quitting {
                    Text("Your browser will open automatically. First setup can take several minutes.")
                        .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                HStack {
                    Text(launcher.startedAt, style: .timer).monospacedDigit().foregroundStyle(.secondary)
                    Spacer()
                    if !launcher.quitting {
                        Button("Stop and quit") { NSApp.terminate(nil) }
                    }
                }
            }
            Divider()
            HStack {
                if let guide = Bundle.main.object(forInfoDictionaryKey: "OwnBookSetupURL") as? String,
                   let url = URL(string: guide) {
                    Link("Setup guide", destination: url)
                }
                Spacer()
                if let report = Bundle.main.object(forInfoDictionaryKey: "OwnBookReportURL") as? String,
                   let url = URL(string: report) {
                    Link("Report a problem", destination: url)
                }
            }.font(.callout)
        }.padding(24).frame(width: 440)
    }
}
