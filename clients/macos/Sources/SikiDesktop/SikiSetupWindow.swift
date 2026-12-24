import AppKit
import SikiDesktopCore
import SwiftUI

enum SikiSetupTab: String, CaseIterable, Identifiable {
    case palace = "기억 궁전"
    case glossary = "고유명사 사전"
    case pairing = "폰 연결 (QR)"
    case speech = "음성 인식"
    case agents = "외부 에이전트"

    var id: String { rawValue }

    var symbolName: String {
        switch self {
        case .palace: return "building.columns"
        case .glossary: return "person.text.rectangle"
        case .pairing: return "qrcode"
        case .speech: return "waveform"
        case .agents: return "sparkles"
        }
    }
}

struct SikiSetupWindow: View {
    @ObservedObject var manager: SikiServerManager
    @ObservedObject var uiState: SikiDesktopUIState

    var body: some View {
        VStack(spacing: 0) {
            // Top Header
            HStack(spacing: 10) {
                SikiBrandBadge(size: 28)
                VStack(alignment: .leading, spacing: 1) {
                    Text("Siki Desktop")
                        .font(.system(size: 18, weight: .bold))
                        .foregroundStyle(SikiColor.ink)
                    Text("내 맥에서 돌아가는 개인 음성 허브")
                        .font(.system(size: 11.5))
                        .foregroundStyle(SikiColor.inkMuted)
                }
                Spacer()
                SikiStatusPill(
                    text: manager.health.online ? "서버 실행 중" : "서버 중지됨",
                    isPositive: manager.health.online
                )
            }
            .padding(.horizontal, 20)
            .padding(.top, 18)
            .padding(.bottom, 12)

            // Natural-width Top Navigation Pills (generous hit area, never stretched full width)
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(SikiSetupTab.allCases) { tab in
                        let selected = tab == uiState.activeTab
                        let hovered = uiState.hoveredTab == tab
                        Button {
                            uiState.activeTab = tab
                        } label: {
                            HStack(spacing: 6) {
                                Image(systemName: tab.symbolName)
                                    .font(.system(size: 12, weight: selected ? .semibold : .medium))
                                Text(tab.rawValue)
                                    .font(.system(size: 12.5, weight: selected ? .semibold : .medium))
                            }
                            .foregroundStyle(selected ? SikiColor.ink : SikiColor.inkSecondary)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 8)
                            .background(
                                selected
                                    ? SikiColor.ivory
                                    : (hovered ? SikiColor.subtle.opacity(0.95) : Color.clear)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 9, style: .continuous)
                                    .stroke(selected ? SikiColor.borderStrong : Color.clear, lineWidth: 1)
                            )
                            .clipShape(RoundedRectangle(cornerRadius: 9, style: .continuous))
                            .contentShape(RoundedRectangle(cornerRadius: 9, style: .continuous))
                        }
                        .buttonStyle(.plain)
                        .onHover { inside in
                            uiState.hoveredTab = inside ? tab : (uiState.hoveredTab == tab ? nil : uiState.hoveredTab)
                        }
                    }
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 4)
            }
            .padding(.bottom, 6)

            Divider().overlay(SikiColor.border)

            // Tab Content
            if uiState.activeTab == .palace {
                SikiMemoryPalaceView(manager: manager)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if uiState.activeTab == .glossary {
                SikiGlossaryView(manager: manager)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        switch uiState.activeTab {
                        case .palace, .glossary:
                            EmptyView()
                        case .pairing:
                            pairingSection
                        case .speech:
                            speechSection
                        case .agents:
                            agentsSection
                        }
                    }
                    .padding(20)
                }

                Divider().overlay(SikiColor.border)

                // Bottom Action Bar (Settings tabs)
                HStack(spacing: 10) {
                    if let msg = uiState.setupToast ?? (manager.statusMessage.isEmpty ? nil : manager.statusMessage) {
                        Text(msg)
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(SikiColor.sage)
                            .lineLimit(1)
                    }
                    Spacer()
                    if manager.health.online {
                        Button("서버 중지") {
                            Task { await manager.stopServer() }
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(SikiColor.inkSecondary)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                        .background(SikiColor.subtle)
                        .clipShape(RoundedRectangle(cornerRadius: 9))
                        .disabled(manager.isBusy)
                    }
                    Button {
                        Task { await manager.saveConfigAndRestart() }
                    } label: {
                        Text(manager.isBusy ? "적용 중..." : "저장 및 서버 적용")
                            .font(.system(size: 12.5, weight: .semibold))
                            .foregroundStyle(Color.white)
                            .padding(.horizontal, 16)
                            .padding(.vertical, 8)
                            .background(SikiColor.ink)
                            .clipShape(RoundedRectangle(cornerRadius: 9))
                    }
                    .buttonStyle(.plain)
                    .disabled(manager.isBusy)
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 12)
                .background(SikiColor.ivory)
            }
        }
        .frame(minWidth: 680, idealWidth: 780, minHeight: 560, idealHeight: 650)
        .background(SikiColor.paper)
    }

    private var pairingSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 18) {
                QRCodeView(text: manager.pairingPayload.toURIString(), size: 172)

                VStack(alignment: .leading, spacing: 8) {
                    Text("폰으로 QR을 찍으면 바로 연결돼요")
                        .font(.system(size: 15, weight: .bold))
                        .foregroundStyle(SikiColor.ink)
                    Text("1. Android Siki 앱을 열고 설정 탭으로 가세요.\n2. 'QR 코드로 PC 연결' 버튼을 누르세요.\n3. 왼쪽 QR을 비추면 서버 주소와 보안 키가 자동으로 저장됩니다.")
                        .font(.system(size: 12.5))
                        .foregroundStyle(SikiColor.inkSecondary)
                        .lineSpacing(3)

                    HStack(spacing: 8) {
                        Button("페어링 링크 복사") {
                            copy(manager.pairingPayload.toURIString(), label: "페어링 링크를 복사했어요.")
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(Color.white)
                        .padding(.horizontal, 11)
                        .padding(.vertical, 6)
                        .background(SikiColor.vermilion)
                        .clipShape(Capsule())

                        Button("새로 감지") {
                            Task { await manager.refresh() }
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(SikiColor.ink)
                        .padding(.horizontal, 11)
                        .padding(.vertical, 6)
                        .background(SikiColor.subtle)
                        .clipShape(Capsule())
                    }
                    .padding(.top, 4)
                }
            }
            .sikiCard()

            VStack(alignment: .leading, spacing: 8) {
                Text("자동 감지된 접속 주소")
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(SikiColor.ink)
                endpointRow("집 Wi-Fi (LAN)", value: manager.endpoints.lanUrl ?? "감지 안 됨")
                endpointRow("외출 / 5G (Tailscale)", value: manager.endpoints.tailscaleUrl ?? "Tailscale 미실행")
                endpointRow("외부 HTTPS 도메인", value: manager.endpoints.publicUrl ?? "선택 사항 (아래 입력)")

                TextField("선택: Cloudflare/도메인 주소 (예: https://siki.example.com)", text: $manager.config.publicBaseUrl)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 12))
            }
            .sikiCard()

            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("서버 API 보안 키")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    Spacer()
                    Button("새 키 생성") {
                        manager.regenerateApiKey()
                        uiState.showSetupToast("새 보안 키를 만들었어요. 저장 후 QR을 다시 스캔해 주세요.")
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(SikiColor.vermilion)
                }
                SecureField("SIKI_API_KEY", text: $manager.config.apiKey)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 12, design: .monospaced))
            }
            .sikiCard()
        }
    }

    private var speechSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 10) {
                Text("한국어 음성 인식 엔진")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(SikiColor.ink)

                ForEach(SikiSttBackendOption.allCases) { option in
                    let selected = manager.config.sttBackend == option
                    Button {
                        manager.config.sttBackend = option
                    } label: {
                        HStack(spacing: 10) {
                            Circle()
                                .strokeBorder(selected ? SikiColor.vermilion : SikiColor.borderStrong, lineWidth: selected ? 5 : 1.5)
                                .frame(width: 16, height: 16)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(option.displayName)
                                    .font(.system(size: 13, weight: .semibold))
                                    .foregroundStyle(SikiColor.ink)
                                Text(option.subtitle)
                                    .font(.system(size: 11.5))
                                    .foregroundStyle(SikiColor.inkMuted)
                            }
                            Spacer()
                        }
                        .padding(10)
                        .background(selected ? SikiColor.vermilionSoft : SikiColor.paper)
                        .overlay(
                            RoundedRectangle(cornerRadius: 10)
                                .stroke(selected ? SikiColor.vermilionHalo : SikiColor.border, lineWidth: 1)
                        )
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                    }
                    .buttonStyle(.plain)
                }

                if manager.config.sttBackend == .mai {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Azure Speech 엔드포인트")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(SikiColor.inkSecondary)
                        TextField("https://이름.cognitiveservices.azure.com", text: $manager.config.azureSpeechEndpoint)
                            .textFieldStyle(.roundedBorder)
                            .font(.system(size: 12, design: .monospaced))

                        Text("Azure Speech 키")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(SikiColor.inkSecondary)
                        SecureField("키 1 또는 키 2", text: $manager.config.azureSpeechKey)
                            .textFieldStyle(.roundedBorder)
                            .font(.system(size: 12, design: .monospaced))
                    }
                    .padding(.top, 4)
                }

                if manager.config.sttBackend == .gemini {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Gemini 전사 모델")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(SikiColor.inkSecondary)
                        Picker("Gemini 전사 모델", selection: $manager.config.geminiModel) {
                            Text("gemini-transcribe-1 (전용 한국어 전사 · 추천)").tag("gemini-transcribe-1")
                        }
                        .labelsHidden()

                        Text("Google AI Studio API 키 (Gemini)")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(SikiColor.inkSecondary)
                        SecureField("AIza...", text: $manager.config.geminiApiKey)
                            .textFieldStyle(.roundedBorder)
                            .font(.system(size: 12, design: .monospaced))
                    }
                    .padding(.top, 4)
                }

                Toggle("Speakly 스타일 앞뒤 문맥 다듬기 (더듬기 제거 · 고유명사 문맥 교정)", isOn: $manager.config.sttPolishEnabled)
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(SikiColor.ink)
                    .padding(.top, 4)

                if manager.config.sttPolishEnabled {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("문맥 다듬기 모델 (Claude API)")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(SikiColor.inkSecondary)
                        Picker("문맥 다듬기 모델", selection: $manager.config.sttPolishModel) {
                            Text("claude-haiku-5-5 (저비용 · 추천)").tag("claude-haiku-5-5")
                            Text("claude-sonnet-5-6 (균형)").tag("claude-sonnet-5-6")
                            Text("claude-opus-5-6 (최고 정밀)").tag("claude-opus-5-6")
                        }
                        .labelsHidden()

                        Text("Anthropic API 키 (Claude)")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(SikiColor.inkSecondary)
                        SecureField("sk-ant-...", text: $manager.config.anthropicApiKey)
                            .textFieldStyle(.roundedBorder)
                            .font(.system(size: 12, design: .monospaced))
                    }
                    .padding(.top, 2)
                }

                Divider().overlay(SikiColor.border).padding(.vertical, 4)

                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("고유명사 · 인물 사전 관리")
                            .font(.system(size: 12.5, weight: .semibold))
                            .foregroundStyle(SikiColor.ink)
                        Text("가족·반려동물·친구·동료 이름을 등록하면 전사와 문맥 다듬기에 자동 반영됩니다.")
                            .font(.system(size: 11))
                            .foregroundStyle(SikiColor.inkMuted)
                    }
                    Spacer()
                    Button("사전 열기 →") {
                        uiState.activeTab = .glossary
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundStyle(SikiColor.vermilion)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(SikiColor.vermilionSoft)
                    .clipShape(Capsule())
                }
            }
            .sikiCard()

            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("Mac 받아쓰기(Speakly) 중복 방지")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    Spacer()
                    if let activeApp = manager.activeDictationApp {
                        Text("감지 중 · \(activeApp)")
                            .font(.system(size: 10.5, weight: .semibold))
                            .foregroundStyle(SikiColor.vermilion)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 3)
                            .background(SikiColor.vermilionSoft)
                            .clipShape(Capsule())
                    } else if manager.config.dictationSuppressionEnabled {
                        Text("대기 중 · 스킵 \(manager.skippedDictationChunks)건")
                            .font(.system(size: 10.5, weight: .medium))
                            .foregroundStyle(SikiColor.sage)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 3)
                            .background(SikiColor.sageBg)
                            .clipShape(Capsule())
                    }
                }

                Toggle(
                    "Genspark Speakly 등 Mac 받아쓰기 앱이 마이크를 쓸 때 폰 녹음 자동 스킵",
                    isOn: $manager.config.dictationSuppressionEnabled
                )
                .font(.system(size: 12.5, weight: .medium))
                .foregroundStyle(SikiColor.ink)
                .onChange(of: manager.config.dictationSuppressionEnabled) { _, _ in
                    manager.startDictationMonitor()
                }

                if manager.config.dictationSuppressionEnabled {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("감시 대상 받아쓰기 앱 (번들 ID / 이름 쉼표 구분 · 화상회의 Zoom/Meet은 유지)")
                            .font(.system(size: 11, weight: .medium))
                            .foregroundStyle(SikiColor.inkSecondary)
                        TextField(
                            MacDictationMonitor.defaultPatterns,
                            text: $manager.config.dictationSuppressionApps
                        )
                        .textFieldStyle(.roundedBorder)
                        .font(.system(size: 11.5, design: .monospaced))
                    }
                }
            }
            .sikiCard()

            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("내 목소리 구분 엄격도")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    Spacer()
                    Text(String(format: "%.2f", manager.config.speakerMatchThreshold))
                        .font(.system(size: 13, weight: .bold, design: .monospaced))
                        .foregroundStyle(SikiColor.vermilion)
                }
                Slider(value: $manager.config.speakerMatchThreshold, in: 0.35...0.55, step: 0.01)
                    .tint(SikiColor.vermilion)
                Text("값이 낮을수록(0.42~0.45) 남의 목소리를 더 엄격하게 걸러냅니다.")
                    .font(.system(size: 11.5))
                    .foregroundStyle(SikiColor.inkMuted)
            }
            .sikiCard()

            VStack(alignment: .leading, spacing: 8) {
                Toggle("맥 로그인 시 Siki 서버 자동 시작", isOn: $manager.config.launchAtLogin)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(SikiColor.ink)
                TextField("Siki 서버 경로", text: $manager.config.serverRepoPath)
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 11.5, design: .monospaced))
            }
            .sikiCard()
        }
    }

    private var agentsSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 8) {
                Text("MCP 커넥터 주소 (Claude Duet · Dot · Grok Bot · 피클)")
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(SikiColor.ink)
                Text("Claude Duet 커스텀 커넥터 설정에 아래 주소를 그대로 붙여넣으세요.")
                    .font(.system(size: 11.5))
                    .foregroundStyle(SikiColor.inkMuted)
                HStack(spacing: 8) {
                    Text(manager.mcpUrl)
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(SikiColor.ink)
                        .padding(8)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(SikiColor.paper)
                        .overlay(RoundedRectangle(cornerRadius: 8).stroke(SikiColor.border, lineWidth: 1))
                        .clipShape(RoundedRectangle(cornerRadius: 8))
                    Button("복사") {
                        copy(manager.mcpUrl, label: "MCP 주소를 복사했어요.")
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Color.white)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                    .background(SikiColor.ink)
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                }
            }
            .sikiCard()

            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text("Claude Duet 실시간 자동 전달 (macOS)")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    Spacer()
                    Toggle("", isOn: $manager.config.duetBridgeEnabled)
                        .labelsHidden()
                }
                Text("녹음 중 조사·여행·예약 언급이 감지되면 Claude Duet 채널에 바로 메시지를 넣어 선제 조사합니다.")
                    .font(.system(size: 11.5))
                    .foregroundStyle(SikiColor.inkMuted)

                HStack {
                    Text("주제별 채널 라우팅")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(SikiColor.inkSecondary)
                    TextField("travel=여행,work=업무,shopping=쇼핑,life=일상", text: $manager.config.duetChannelRoutes)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(size: 11.5))
                }

                HStack {
                    SikiStatusPill(
                        text: manager.health.duetBridgeTrusted ? "손쉬운 사용 권한 허용됨" : "손쉬운 사용 권한 확인 필요",
                        isPositive: manager.health.duetBridgeTrusted
                    )
                    Spacer()
                    Button("시스템 설정 열기") {
                        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility") {
                            NSWorkspace.shared.open(url)
                        }
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundStyle(SikiColor.slate)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(SikiColor.slateBg)
                    .clipShape(Capsule())
                }
            }
            .sikiCard()

            VStack(alignment: .leading, spacing: 8) {
                Text("분석 모드")
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(SikiColor.ink)
                Picker("분석 모드", selection: $manager.config.analysisMode) {
                    ForEach(SikiAnalysisModeOption.allCases) { mode in
                        Text(mode.displayName).tag(mode)
                    }
                }
                .labelsHidden()
            }
            .sikiCard()

            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text("기억 궁전 & Jev 실시간 즉답 (Fast Lane)")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    Spacer()
                    if manager.health.online {
                        SikiStatusPill(
                            text: manager.health.decisionBackend.hasPrefix("jev") ? "Jev 활성" : "기본 모드",
                            isPositive: manager.health.decisionBackend.hasPrefix("jev")
                        )
                    }
                }
                Toggle("기억 궁전 자동 정리 (대화 묶기 · 주제 방 축적)", isOn: $manager.config.memoryPalaceEnabled)
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(SikiColor.ink)
                Toggle("실시간 즉석 궁금증 Fast Lane (Duet 즉시 전달)", isOn: $manager.config.fastLaneEnabled)
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(SikiColor.ink)
                VStack(alignment: .leading, spacing: 5) {
                    Text("TypeSafe AI Jev API 키 (선택 · 넣으면 0.2초 System One 판별 활성)")
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(SikiColor.inkSecondary)
                    SecureField("SIKI_JEV_API_KEY", text: $manager.config.jevApiKey)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(size: 12, design: .monospaced))
                }
            }
            .sikiCard()
        }
    }

    private func endpointRow(_ title: String, value: String) -> some View {
        HStack {
            Text(title)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(SikiColor.inkSecondary)
            Spacer()
            Text(value)
                .font(.system(size: 11.5, design: .monospaced))
                .foregroundStyle(SikiColor.ink)
        }
    }

    private func copy(_ text: String, label: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        uiState.showSetupToast(label)
    }
}
