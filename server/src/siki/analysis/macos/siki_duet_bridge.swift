// Siki -> Claude Duet (macOS) Direct Real-Time Bridge
//
// Delivers event-driven Siki handoffs directly into a dedicated Claude Duet
// channel (e.g. `#siki`) using official macOS Accessibility (AXUIElement) APIs:
//   - Zero polling / instant (<1s) event push
//   - Silent background delivery (does not steal window focus or touch clipboard)
//   - Never overwrites an active user draft in the composer
//
// Compile:
//   swiftc -O siki_duet_bridge.swift -o siki-duet-bridge

import AppKit
import ApplicationServices
import Foundation

let duetBundleId = "com.anthropic.aibo.macOS"

struct BridgeResult: Encodable {
    let ok: Bool
    let reason: String?
    let trusted: Bool
    let duet_running: Bool
    let channel: String
    let window_title: String?
    let composer_found: Bool
    let composer_busy: Bool
    let composer_value_preview: String?
    let composer_placeholder: String?
    let sent: Bool
    let elapsed_ms: Int
}

func emit(_ result: BridgeResult, exitCode: Int32, resultFile: String? = nil) -> Never {
    let encoder = JSONEncoder()
    let text: String
    if let data = try? encoder.encode(result), let encoded = String(data: data, encoding: .utf8) {
        text = encoded
    } else {
        text = "{\"ok\":false,\"reason\":\"json_encode_error\"}"
    }
    if let path = resultFile, !path.isEmpty {
        try? text.write(toFile: path, atomically: true, encoding: .utf8)
    }
    print(text)
    exit(exitCode)
}

func axCopyAttr(_ elem: AXUIElement, _ attr: String) -> CFTypeRef? {
    var value: CFTypeRef?
    let err = AXUIElementCopyAttributeValue(elem, attr as CFString, &value)
    guard err == .success else { return nil }
    return value
}

func axString(_ elem: AXUIElement, _ attr: String) -> String? {
    guard let ref = axCopyAttr(elem, attr) else { return nil }
    if let s = ref as? String { return s }
    return nil
}

func axChildren(_ elem: AXUIElement) -> [AXUIElement] {
    guard let ref = axCopyAttr(elem, kAXChildrenAttribute),
          let arr = ref as? [AXUIElement] else {
        return []
    }
    return arr
}

func axActions(_ elem: AXUIElement) -> [String] {
    var names: CFArray?
    let err = AXUIElementCopyActionNames(elem, &names)
    guard err == .success, let arr = names as? [String] else { return [] }
    return arr
}

func findFirst(
    in root: AXUIElement,
    maxDepth: Int = 18,
    matching predicate: (AXUIElement) -> Bool
) -> AXUIElement? {
    var queue: [(AXUIElement, Int)] = [(root, 0)]
    var idx = 0
    while idx < queue.count {
        let (node, depth) = queue[idx]
        idx += 1
        if predicate(node) {
            return node
        }
        if depth >= maxDepth { continue }
        for child in axChildren(node) {
            queue.append((child, depth + 1))
        }
    }
    return nil
}

func normalizeChannelText(_ raw: String) -> String {
    // Remove invisible word-joiners / zero-width chars that AppKit inserts after `#`
    let stripped = raw.unicodeScalars.filter { scalar in
        scalar.value != 0x2060 && scalar.value != 0x200B && scalar.value != 0xFEFF
    }
    return String(String.UnicodeScalarView(stripped))
        .trimmingCharacters(in: .whitespacesAndNewlines)
        .lowercased()
}

func findComposer(in window: AXUIElement) -> AXUIElement? {
    return findFirst(in: window, maxDepth: 16) { elem in
        let role = axString(elem, kAXRoleAttribute) ?? ""
        let ident = axString(elem, "AXIdentifier") ?? ""
        return role == kAXTextAreaRole && ident == "chat-input"
    }
}

func findSendButton(in window: AXUIElement) -> AXUIElement? {
    return findFirst(in: window, maxDepth: 16) { elem in
        let role = axString(elem, kAXRoleAttribute) ?? ""
        let ident = axString(elem, "AXIdentifier") ?? ""
        return role == kAXButtonRole && ident == "Send"
    }
}

func isComposerEmpty(_ composer: AXUIElement, channel: String) -> (empty: Bool, value: String, placeholder: String) {
    let rawVal = axString(composer, kAXValueAttribute) ?? ""
    let rawPlaceholder = axString(composer, "AXPlaceholderValue")
        ?? axString(composer, kAXDescriptionAttribute)
        ?? ""
    let normVal = normalizeChannelText(rawVal)
    let normPlaceholder = normalizeChannelText(rawPlaceholder)
    let trimmed = rawVal.trimmingCharacters(in: .whitespacesAndNewlines)

    if trimmed.isEmpty {
        return (true, rawVal, rawPlaceholder)
    }
    if !normPlaceholder.isEmpty && normVal == normPlaceholder {
        return (true, rawVal, rawPlaceholder)
    }
    // Claude Duet renders "#⁠<channel> 채널에 메시지 보내기" / "Message #<channel>" as value when empty
    if normVal.contains("#\(channel.lowercased())") && (normVal.contains("메시지 보내기") || normVal.contains("message #")) {
        return (true, rawVal, rawPlaceholder)
    }
    return (false, rawVal, rawPlaceholder)
}

func windowMatchesChannel(_ window: AXUIElement, channel: String) -> Bool {
    let want = channel.lowercased()
    if let composer = findComposer(in: window) {
        let desc = normalizeChannelText(axString(composer, kAXDescriptionAttribute) ?? "")
        let placeholder = normalizeChannelText(axString(composer, "AXPlaceholderValue") ?? "")
        if !desc.isEmpty || !placeholder.isEmpty {
            return desc.contains("#\(want)") || placeholder.contains("#\(want)")
        }
    }
    let title = normalizeChannelText(axString(window, kAXTitleAttribute) ?? "")
    return title == want || title == "#\(want)"
}

func getDuetWindows(_ appElem: AXUIElement) -> [AXUIElement] {
    guard let ref = axCopyAttr(appElem, kAXWindowsAttribute),
          let wins = ref as? [AXUIElement] else {
        return []
    }
    return wins
}

func isAnyComposerBusy(_ appElem: AXUIElement) -> Bool {
    for win in getDuetWindows(appElem) {
        guard let composer = findComposer(in: win) else { continue }
        let title = axString(win, kAXTitleAttribute) ?? ""
        let state = isComposerEmpty(composer, channel: title)
        if !state.empty {
            return true
        }
    }
    return false
}

func trySwitchChannelInSidebar(_ appElem: AXUIElement, channel: String) -> Bool {
    let want = channel.lowercased()
    for win in getDuetWindows(appElem) {
        let target = findFirst(in: win, maxDepth: 12) { elem in
            let role = axString(elem, kAXRoleAttribute) ?? ""
            if role != kAXStaticTextRole && role != kAXButtonRole { return false }
            let val = normalizeChannelText(axString(elem, kAXValueAttribute) ?? "")
            let title = normalizeChannelText(axString(elem, kAXTitleAttribute) ?? "")
            let desc = normalizeChannelText(axString(elem, kAXDescriptionAttribute) ?? "")
            for candidate in [val, title, desc] {
                if candidate == want || candidate.hasPrefix("\(want),") {
                    return true
                }
            }
            return false
        }
        guard let item = target else { continue }
        // Switch silently inside the existing Duet window (avoids spawning extra floating windows)
        if AXUIElementPerformAction(item, kAXPressAction as CFString) == .success {
            return true
        }
    }
    return false
}

// MARK: - CLI parsing

let startedAt = Date()
func elapsedMs() -> Int {
    Int(Date().timeIntervalSince(startedAt) * 1000.0)
}

var checkOnly = false
var channel = "siki"
var messageArg: String? = nil
var messageFile: String? = nil
var resultFile: String? = nil
var readStdin = false
var waitBusyMs = 4000
var allowSwitch = false
var promptTrust = false

let args = CommandLine.arguments
var i = 1
while i < args.count {
    switch args[i] {
    case "--check":
        checkOnly = true
    case "--channel":
        i += 1
        if i < args.count { channel = args[i] }
    case "--message":
        i += 1
        if i < args.count { messageArg = args[i] }
    case "--message-file":
        i += 1
        if i < args.count { messageFile = args[i] }
    case "--result-file":
        i += 1
        if i < args.count { resultFile = args[i] }
    case "--message-stdin":
        readStdin = true
    case "--wait-busy-ms":
        i += 1
        if i < args.count, let v = Int(args[i]) { waitBusyMs = max(0, v) }
    case "--allow-switch":
        allowSwitch = true
    case "--prompt-trust":
        promptTrust = true
    default:
        break
    }
    i += 1
}

let trusted: Bool
if promptTrust {
    let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
    trusted = AXIsProcessTrustedWithOptions(opts)
} else {
    trusted = AXIsProcessTrusted()
}

guard trusted else {
    emit(BridgeResult(
        ok: false, reason: "accessibility_not_trusted", trusted: false, duet_running: false,
        channel: channel, window_title: nil, composer_found: false, composer_busy: false,
        composer_value_preview: nil, composer_placeholder: nil, sent: false, elapsed_ms: elapsedMs()
    ), exitCode: 2, resultFile: resultFile)
}

guard let runningDuet = NSRunningApplication.runningApplications(withBundleIdentifier: duetBundleId).first else {
    emit(BridgeResult(
        ok: false, reason: "duet_not_running", trusted: true, duet_running: false,
        channel: channel, window_title: nil, composer_found: false, composer_busy: false,
        composer_value_preview: nil, composer_placeholder: nil, sent: false, elapsed_ms: elapsedMs()
    ), exitCode: 3, resultFile: resultFile)
}

let appElem = AXUIElementCreateApplication(runningDuet.processIdentifier)

func locateChannelWindow() -> AXUIElement? {
    for win in getDuetWindows(appElem) {
        if windowMatchesChannel(win, channel: channel), findComposer(in: win) != nil {
            return win
        }
    }
    return nil
}

var targetWindow = locateChannelWindow()
if targetWindow == nil && allowSwitch {
    // Never switch channels while the user is actively typing a draft in another channel
    let switchDeadline = Date().addingTimeInterval(Double(waitBusyMs) / 1000.0)
    while isAnyComposerBusy(appElem) && Date() < switchDeadline {
        usleep(250_000)
    }
    if !isAnyComposerBusy(appElem), trySwitchChannelInSidebar(appElem, channel: channel) {
        for _ in 0..<25 {
            usleep(100_000) // 100ms
            if let found = locateChannelWindow() {
                targetWindow = found
                break
            }
        }
    }
}

guard let win = targetWindow, let composer = findComposer(in: win) else {
    emit(BridgeResult(
        ok: false, reason: "channel_window_not_found", trusted: true, duet_running: true,
        channel: channel, window_title: nil, composer_found: false, composer_busy: false,
        composer_value_preview: nil, composer_placeholder: nil, sent: false, elapsed_ms: elapsedMs()
    ), exitCode: 4, resultFile: resultFile)
}

let winTitle = axString(win, kAXTitleAttribute)
var state = isComposerEmpty(composer, channel: channel)

if checkOnly {
    emit(BridgeResult(
        ok: true, reason: nil, trusted: true, duet_running: true,
        channel: channel, window_title: winTitle, composer_found: true, composer_busy: !state.empty,
        composer_value_preview: String(state.value.prefix(80)),
        composer_placeholder: String(state.placeholder.prefix(80)),
        sent: false, elapsed_ms: elapsedMs()
    ), exitCode: 0, resultFile: resultFile)
}

let rawMessage: String
if let path = messageFile {
    rawMessage = (try? String(contentsOfFile: path, encoding: .utf8)) ?? ""
} else if readStdin {
    let data = FileHandle.standardInput.readDataToEndOfFile()
    rawMessage = String(data: data, encoding: .utf8) ?? ""
} else {
    rawMessage = messageArg ?? ""
}

let message = rawMessage.trimmingCharacters(in: .whitespacesAndNewlines)
guard !message.isEmpty else {
    emit(BridgeResult(
        ok: false, reason: "empty_message", trusted: true, duet_running: true,
        channel: channel, window_title: winTitle, composer_found: true, composer_busy: !state.empty,
        composer_value_preview: nil, composer_placeholder: nil, sent: false, elapsed_ms: elapsedMs()
    ), exitCode: 5, resultFile: resultFile)
}

// Wait briefly if user is actively typing a draft in #siki (never overwrite!)
let busyDeadline = Date().addingTimeInterval(Double(waitBusyMs) / 1000.0)
while !state.empty && Date() < busyDeadline {
    usleep(250_000)
    state = isComposerEmpty(composer, channel: channel)
}

guard state.empty else {
    emit(BridgeResult(
        ok: false, reason: "composer_busy", trusted: true, duet_running: true,
        channel: channel, window_title: winTitle, composer_found: true, composer_busy: true,
        composer_value_preview: String(state.value.prefix(40)),
        composer_placeholder: String(state.placeholder.prefix(80)),
        sent: false, elapsed_ms: elapsedMs()
    ), exitCode: 6, resultFile: resultFile)
}

// Silent background value injection (zero focus steal, zero clipboard use)
let setErr = AXUIElementSetAttributeValue(composer, kAXValueAttribute as CFString, message as CFTypeRef)
guard setErr == .success else {
    emit(BridgeResult(
        ok: false, reason: "set_value_failed_\(setErr.rawValue)", trusted: true, duet_running: true,
        channel: channel, window_title: winTitle, composer_found: true, composer_busy: false,
        composer_value_preview: nil, composer_placeholder: nil, sent: false, elapsed_ms: elapsedMs()
    ), exitCode: 7, resultFile: resultFile)
}

// Wait for native Send button (AXIdentifier == "Send") to appear
var sendBtn: AXUIElement? = nil
for _ in 0..<40 {
    usleep(50_000) // 50ms
    if let btn = findSendButton(in: win) {
        sendBtn = btn
        break
    }
}

guard let btn = sendBtn else {
    // Clean up injected draft so we never leave stray text
    _ = AXUIElementSetAttributeValue(composer, kAXValueAttribute as CFString, "" as CFTypeRef)
    emit(BridgeResult(
        ok: false, reason: "send_button_not_found", trusted: true, duet_running: true,
        channel: channel, window_title: winTitle, composer_found: true, composer_busy: false,
        composer_value_preview: nil, composer_placeholder: nil, sent: false, elapsed_ms: elapsedMs()
    ), exitCode: 8, resultFile: resultFile)
}

let pressErr = AXUIElementPerformAction(btn, kAXPressAction as CFString)
guard pressErr == .success else {
    emit(BridgeResult(
        ok: false, reason: "send_press_failed_\(pressErr.rawValue)", trusted: true, duet_running: true,
        channel: channel, window_title: winTitle, composer_found: true, composer_busy: false,
        composer_value_preview: nil, composer_placeholder: nil, sent: false, elapsed_ms: elapsedMs()
    ), exitCode: 9, resultFile: resultFile)
}

// Confirm composer cleared after press
var verifiedSent = false
for _ in 0..<40 {
    usleep(50_000)
    let after = isComposerEmpty(composer, channel: channel)
    if after.empty || findSendButton(in: win) == nil {
        verifiedSent = true
        break
    }
}

emit(BridgeResult(
    ok: verifiedSent,
    reason: verifiedSent ? nil : "send_unconfirmed",
    trusted: true,
    duet_running: true,
    channel: channel,
    window_title: winTitle,
    composer_found: true,
    composer_busy: false,
    composer_value_preview: nil,
    composer_placeholder: nil,
    sent: verifiedSent,
    elapsed_ms: elapsedMs()
), exitCode: verifiedSent ? 0 : 10, resultFile: resultFile)
