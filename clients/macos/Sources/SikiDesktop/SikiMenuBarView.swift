import AppKit
import SikiDesktopCore
import SwiftUI

struct SikiMenuBarView: View {
    @ObservedObject var manager: SikiServerManager
    @ObservedObject var uiState: SikiDesktopUIState
    let onOpenTab: (SikiSetupTab) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            // Header
            HStack(spacing: 8) {
                SikiBrandBadge(size: 24)
                Text("Siki")
                    .font(.system(size: 17, weight: .bold))
                    .foregroundStyle(SikiColor.ink)
                Circle()
                    .fill(manager.health.online ? SikiColor.vermilion : SikiColor.inkMuted.opacity(0.5))
                    .frame(width: 7, height: 7)
                Spacer()
                SikiStatusPill(
                    text: manager.health.online ? "실행 중" : "중지됨",
                    isPositive: manager.health.online
                )
            }

            // Server Control + Live Info
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(manager.health.online ? "내 맥에서 조용히 실행 중" : "서버가 꺼져 있어요")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(SikiColor.ink)
                        Text(
                            manager.health.online
                                ? "STT: \(manager.health.sttBackend) · 판별: \(manager.health.decisionBackend)"
                                : "시작을 누르면 폰과 외부 에이전트가 연결돼요"
                        )
                        .font(.system(size: 11))
                        .foregroundStyle(SikiColor.inkMuted)
                        .lineLimit(1)
                        if let activeApp = manager.activeDictationApp {
                            Text("Speakly 받아쓰기 감지 중 · 폰 녹음 자동 스킵 (\(activeApp))")
                                .font(.system(size: 10.5, weight: .semibold))
                                .foregroundStyle(SikiColor.vermilion)
                                .lineLimit(1)
                        }
                    }
                    Spacer()
                    if manager.health.online {
                        Button("재시작") {
                            Task { await manager.saveConfigAndRestart() }
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(SikiColor.subtle)
                        .clipShape(Capsule())
                        .disabled(manager.isBusy)
                    } else {
                        Button("서버 시작") {
                            Task { await manager.startServer() }
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(Color.white)
                        .padding(.horizontal, 11)
                        .padding(.vertical, 5)
                        .background(SikiColor.vermilion)
                        .clipShape(Capsule())
                        .disabled(manager.isBusy)
                    }
                }
            }
            .sikiCard(padding: 12)

            // Quick Phone QR Pairing Card
            HStack(spacing: 12) {
                QRCodeView(text: manager.pairingPayload.toURIString(), size: 88)
                VStack(alignment: .leading, spacing: 5) {
                    Text("폰 앱 QR 연결")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    Text("Siki 앱 → 설정 → QR 스캔으로 한 번에 연결해요.")
                        .font(.system(size: 11))
                        .foregroundStyle(SikiColor.inkSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 6) {
                        Button("크게 보기") {
                            onOpenTab(.pairing)
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(Color.white)
                        .padding(.horizontal, 9)
                        .padding(.vertical, 4)
                        .background(SikiColor.ink)
                        .clipShape(Capsule())

                        Button("링크 복사") {
                            copyToClipboard(manager.pairingPayload.toURIString(), badge: "페어링 링크 복사됨")
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(SikiColor.inkSecondary)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .background(SikiColor.subtle)
                        .clipShape(Capsule())
                    }
                }
            }
            .sikiCard(padding: 12)

            // MCP + Claude Duet Card
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("외부 에이전트 (MCP)")
                        .font(.system(size: 12.5, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    Spacer()
                    if manager.health.duetBridgeEnabled {
                        Text(manager.health.duetBridgeTrusted ? "Duet 연동됨" : "Duet 권한 필요")
                            .font(.system(size: 10.5, weight: .semibold))
                            .foregroundStyle(manager.health.duetBridgeTrusted ? SikiColor.sage : SikiColor.warning)
                    }
                }
                HStack(spacing: 6) {
                    Text(manager.mcpUrl)
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundStyle(SikiColor.inkSecondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Button("복사") {
                        copyToClipboard(manager.mcpUrl, badge: "MCP 주소 복사됨")
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(SikiColor.slate)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(SikiColor.slateBg)
                    .clipShape(Capsule())
                }
            }
            .sikiCard(padding: 12)

            if let badge = uiState.menuCopiedBadge {
                Text(badge)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(SikiColor.sage)
                    .frame(maxWidth: .infinity, alignment: .center)
            }

            // Footer Actions
            HStack(spacing: 8) {
                Button {
                    onOpenTab(.palace)
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "building.columns.fill")
                            .font(.system(size: 11))
                        Text("기억 궁전 열기")
                            .font(.system(size: 12, weight: .semibold))
                    }
                    .foregroundStyle(Color.white)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 7)
                    .background(SikiColor.ink)
                    .clipShape(RoundedRectangle(cornerRadius: 9))
                }
                .buttonStyle(.plain)

                Button {
                    onOpenTab(.glossary)
                } label: {
                    Text("고유명사")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(SikiColor.vermilion)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .background(SikiColor.vermilionSoft)
                        .clipShape(RoundedRectangle(cornerRadius: 9))
                }
                .buttonStyle(.plain)

                Button {
                    onOpenTab(.pairing)
                } label: {
                    Text("설정")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(SikiColor.inkSecondary)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 7)
                        .background(SikiColor.ivory)
                        .overlay(RoundedRectangle(cornerRadius: 9).stroke(SikiColor.border, lineWidth: 1))
                        .clipShape(RoundedRectangle(cornerRadius: 9))
                }
                .buttonStyle(.plain)

                Button {
                    NSApp.terminate(nil)
                } label: {
                    Text("종료")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(SikiColor.inkMuted)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(14)
        .frame(width: 356)
        .background(SikiColor.paper)
    }

    private func copyToClipboard(_ text: String, badge: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        uiState.showMenuBadge(badge)
    }
}
