import AppKit
import Combine
import SikiDesktopCore
import SwiftUI

@MainActor
final class SikiDesktopUIState: ObservableObject {
    @Published var activeTab: SikiSetupTab = .palace
    @Published var hoveredTab: SikiSetupTab?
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
        NSApp.setActivationPolicy(.regular)
        setupMainMenu()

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
                onOpenTab: { [weak self] tab in
                    self?.popover?.performClose(nil)
                    self?.showMainWindow(tab: tab)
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

        // Open Memory Palace by default when launched directly (or pairing if first-time setup)
        let firstTime = !FileManager.default.fileExists(atPath: SikiDesktopConfigStore().configURL.path)
        if CommandLine.arguments.contains("--open-setup") {
            showMainWindow(tab: .pairing)
        } else if firstTime {
            showMainWindow(tab: .palace)
        } else {
            showMainWindow(tab: .palace)
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showMainWindow(tab: uiState.activeTab)
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        manager.stopMonitoring()
    }

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Siki 열기", action: #selector(openMainWindowFromMenu), keyEquivalent: "0")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Siki 가리기", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Siki 종료", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appMenuItem.submenu = appMenu

        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "편집")
        editMenu.addItem(withTitle: "실행 취소", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "다시 실행", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "오려두기", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "복사", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "붙여넣기", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "전체 선택", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editMenuItem.submenu = editMenu

        let windowMenuItem = NSMenuItem()
        mainMenu.addItem(windowMenuItem)
        let windowMenu = NSMenu(title: "윈도우")
        windowMenu.addItem(withTitle: "닫기", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowMenu.addItem(withTitle: "최소화", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenuItem.submenu = windowMenu

        NSApp.mainMenu = mainMenu
    }

    @objc private func openMainWindowFromMenu() {
        showMainWindow(tab: uiState.activeTab)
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

    func showMainWindow(tab: SikiSetupTab = .palace) {
        uiState.activeTab = tab
        if let existing = setupWindow {
            if existing.isMiniaturized {
                existing.deminiaturize(nil)
            }
            existing.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }
        let hosting = NSHostingController(
            rootView: SikiSetupWindow(manager: manager, uiState: uiState)
        )
        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 780, height: 650),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        win.title = "Siki Desktop — 기억 궁전"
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
