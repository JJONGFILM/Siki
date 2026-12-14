import AppKit
import Combine
import SikiDesktopCore
import SwiftUI

@MainActor
final class SikiDesktopUIState: ObservableObject {
    @Published var activeTab: SikiSetupTab = .pairing
    @Published var menuCopiedBadge: String?
    @Published var setupToast: String?

    func showMenuBadge(_ text: String) {
        menuCopiedBadge = text
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.0) { [weak self] in
            if self?.menuCopiedBadge == text { self?.menuCopiedBadge = nil }
        }
    }

    func showSetupToast(_ text: String) {
        setupToast = text
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { [weak self] in
            if self?.setupToast == text { self?.setupToast = nil }
        }
    }
}

@MainActor
final class SikiAppDelegate: NSObject, NSApplicationDelegate {
    private let manager = SikiServerManager()
    private let uiState = SikiDesktopUIState()
    private var statusItem: NSStatusItem?
    private var popover: NSPopover?
    private var setupWindow: NSWindow?
    private var cancellables: Set<AnyCancellable> = []

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)

        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let button = item.button {
            button.image = NSImage(systemSymbolName: "waveform.circle.fill", accessibilityDescription: "Siki")
            button.action = #selector(togglePopover(_:))
            button.target = self
        }
        statusItem = item

        let pop = NSPopover()
        pop.behavior = .transient
        pop.contentSize = NSSize(width: 356, height: 420)
        pop.contentViewController = NSHostingController(
            rootView: SikiMenuBarView(
                manager: manager,
                uiState: uiState,
                onOpenSetup: { [weak self] in
                    self?.popover?.performClose(nil)
                    self?.showSetupWindow()
                }
            )
        )
        popover = pop

        manager.$health
            .receive(on: RunLoop.main)
            .sink { [weak self] health in
                let symbol = health.online ? "waveform.circle.fill" : "waveform.circle"
                self?.statusItem?.button?.image = NSImage(
                    systemSymbolName: symbol,
                    accessibilityDescription: "Siki"
                )
            }
            .store(in: &cancellables)

        manager.startMonitoring()

        // If user launched Siki.app directly (or passed --open-setup), show the setup window cleanly
        if CommandLine.arguments.contains("--open-setup") ||
           !FileManager.default.fileExists(atPath: SikiDesktopConfigStore().configURL.path) {
            showSetupWindow()
        }
    }

    @objc private func togglePopover(_ sender: AnyObject?) {
        guard let pop = popover, let button = statusItem?.button else { return }
        if pop.isShown {
            pop.performClose(sender)
        } else {
            Task { await manager.refresh() }
            pop.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    func showSetupWindow() {
        if let existing = setupWindow {
            existing.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }
        let hosting = NSHostingController(
            rootView: SikiSetupWindow(manager: manager, uiState: uiState)
        )
        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 560, height: 620),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        win.title = "Siki Desktop"
        win.contentViewController = hosting
        win.center()
        win.isReleasedWhenClosed = false
        setupWindow = win
        win.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}

@main
struct SikiDesktopMain {
    static func main() {
        let app = NSApplication.shared
        let delegate = SikiAppDelegate()
        app.delegate = delegate
        app.run()
    }
}
