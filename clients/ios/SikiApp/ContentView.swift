import SikiCore
import SwiftUI

enum SikiTab: String, CaseIterable, Identifiable {
    case record = "녹음"
    case records = "기록"
    case settings = "설정"

    var id: String { rawValue }
    var icon: String {
        switch self {
        case .record: return "mic"
        case .records: return "doc.text"
        case .settings: return "slider.horizontal.3"
        }
    }
}

struct ContentView: View {
    @ObservedObject var model: SikiAppModel
    @State private var activeTab: SikiTab = .record
    @State private var showQrScanner = false

    var body: some View {
        ZStack(alignment: .bottom) {
            SikiColor.canvas.ignoresSafeArea()

            VStack(spacing: 0) {
                Group {
                    switch activeTab {
                    case .record:
                        RecordHomeTab(model: model, onOpenRecords: { activeTab = .records })
                    case .records:
                        RecordsTab(model: model)
                    case .settings:
                        SettingsTab(model: model, onOpenQrScanner: { showQrScanner = true })
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .clipped()

                SikiBottomNavBar(activeTab: $activeTab)
            }

            if let toast = model.toastMessage {
                Text(toast)
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(Color.white)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 10)
                    .background(SikiColor.ink)
                    .clipShape(Capsule())
                    .shadow(radius: 6)
                    .padding(.bottom, 76)
                    .transition(.opacity.combined(with: .move(edge: .bottom)))
            }
        }
        .sheet(isPresented: $showQrScanner) {
            QrScannerSheet { payload in
                Task { await model.applyPairing(payload) }
            }
        }
        .task {
            await model.syncDashboard()
        }
    }
}

// ============================================================================
// SCREEN 1 — 녹음 (Acoustic Paper Minimal Home Tab)
// ============================================================================
private struct RecordHomeTab: View {
    @ObservedObject var model: SikiAppModel
    let onOpenRecords: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            // Top Bar
            HStack {
                HStack(spacing: 8) {
                    SikiBrandMark(size: 26)
                    Text("Siki")
                        .font(.system(size: 20, weight: .bold))
                        .tracking(-0.5)
                        .foregroundStyle(SikiColor.ink)
                    Circle()
                        .fill(model.isActiveListening ? SikiColor.accent : SikiColor.inkFaded)
                        .frame(width: 7, height: 7)
                }
                Spacer()
                HStack(spacing: 8) {
                    HStack(spacing: 5) {
                        Circle()
                            .fill(model.isConnected ? SikiColor.sage : SikiColor.warning)
                            .frame(width: 6, height: 6)
                        Text(model.connectionLabel)
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(model.isConnected ? SikiColor.sage : SikiColor.warning)
                    }
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(model.isConnected ? SikiColor.sageBg : SikiColor.warningBg)
                    .overlay(Capsule().stroke(model.isConnected ? SikiColor.sageBorder : SikiColor.warningBorder, lineWidth: 1))
                    .clipShape(Capsule())

                    Button {
                        Task { await model.syncDashboard() }
                    } label: {
                        Image(systemName: "arrow.clockwise")
                            .font(.system(size: 14, weight: .medium))
                            .foregroundStyle(SikiColor.inkSecondary)
                            .frame(width: 34, height: 34)
                            .background(SikiColor.surface)
                            .overlay(Circle().stroke(SikiColor.border, lineWidth: 1))
                            .clipShape(Circle())
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.horizontal, 20)
            .padding(.top, 8)

            Spacer()

            // Center Precision Dial Orb
            AcousticPrecisionOrb(
                isActiveListening: model.isActiveListening,
                speechProbability: model.speechProbability,
                onTap: { model.togglePrimaryOrb() }
            )

            Text(primaryStatus)
                .font(.system(size: 20, weight: .bold))
                .tracking(-0.4)
                .foregroundStyle(SikiColor.ink)
                .padding(.top, 18)

            HStack(spacing: 7) {
                Text(secondaryStatus)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(SikiColor.inkSecondary)
                if let pill = statusPill {
                    Text(pill)
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(model.isActiveListening ? SikiColor.accent : SikiColor.inkMuted)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 2)
                        .background(model.isActiveListening ? SikiColor.accentSoft : SikiColor.subtle)
                        .overlay(Capsule().stroke(model.isActiveListening ? SikiColor.accentHalo : SikiColor.border, lineWidth: 1))
                        .clipShape(Capsule())
                }
            }
            .padding(.top, 6)

            Spacer()

            // Mic Mode Segmented Switch
            HStack(spacing: 0) {
                micOption(title: "내 목소리 집중", icon: "person", selected: model.config.micDirectional) {
                    if !model.config.micDirectional { model.updateMicMode(directional: true) }
                }
                micOption(title: "주변까지 함께", icon: "person.2", selected: !model.config.micDirectional) {
                    if model.config.micDirectional { model.updateMicMode(directional: false) }
                }
            }
            .padding(3)
            .background(SikiColor.stone)
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(SikiColor.border, lineWidth: 1))
            .clipShape(RoundedRectangle(cornerRadius: 14))
            .padding(.horizontal, 20)

            // Clean Bottom Peek Card (NO left accent stripe)
            Button(action: onOpenRecords) {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        HStack(spacing: 6) {
                            Text("방금 잡힌 말")
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(SikiColor.accent)
                            if let latest = model.transcripts.first {
                                let ts = SikiFormatters.formatKoreanTimestamp(latest.createdAt)
                                if !ts.isEmpty {
                                    Text("·").foregroundStyle(SikiColor.inkFaded)
                                    Text(ts).font(.system(size: 11)).foregroundStyle(SikiColor.inkMuted)
                                }
                            }
                        }
                        Spacer()
                        if let latest = model.transcripts.first, !latest.chunkId.isEmpty {
                            PlayClipButton(
                                isPlaying: model.playingChunkId == latest.chunkId,
                                isLoading: model.loadingAudioChunkId == latest.chunkId,
                                onTap: { Task { await model.togglePlayback(chunkId: latest.chunkId) } }
                            )
                        }
                    }

                    if let latest = model.transcripts.first {
                        let lines = SikiFormatters.buildDialogueLines(latest.segments)
                        if !lines.isEmpty {
                            VStack(alignment: .leading, spacing: 3) {
                                ForEach(lines.prefix(2)) { line in
                                    DialogueTurnRow(line: line, lineLimit: 1)
                                }
                            }
                        } else {
                            Text(latest.fullText)
                                .font(.system(size: 14))
                                .foregroundStyle(SikiColor.ink)
                                .lineLimit(2)
                        }
                    } else {
                        Text("아직 잡힌 말이 없어요. 평소처럼 말씀하시면 여기에 바로 나타납니다.")
                            .font(.system(size: 13))
                            .foregroundStyle(SikiColor.inkMuted)
                    }
                }
                .padding(.horizontal, 15)
                .padding(.vertical, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(SikiColor.surface)
                .overlay(RoundedRectangle(cornerRadius: 16).stroke(SikiColor.border, lineWidth: 1))
                .clipShape(RoundedRectangle(cornerRadius: 16))
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 20)
            .padding(.top, 12)
            .padding(.bottom, 12)
        }
    }

    private func micOption(title: String, icon: String, selected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: icon)
                    .font(.system(size: 12, weight: .medium))
                Text(title)
                    .font(.system(size: 12.5, weight: selected ? .semibold : .medium))
            }
            .foregroundStyle(selected ? SikiColor.ink : SikiColor.inkSecondary)
            .frame(maxWidth: .infinity)
            .frame(height: 36)
            .background(selected ? SikiColor.surface : Color.clear)
            .clipShape(RoundedRectangle(cornerRadius: 11))
        }
        .buttonStyle(.plain)
    }

    private var primaryStatus: String {
        if !model.isRunning { return "눌러서 상시 녹음 시작" }
        if model.isYieldedForCall { return "통화 중 잠시 양보" }
        if model.isPaused { return "일시정지됨" }
        if model.isSpeaking { return "말소리 듣는 중" }
        return "조용히 듣고 있어요"
    }

    private var secondaryStatus: String {
        if !model.isRunning { return "말할 때만 자동으로 저장돼요" }
        if model.isYieldedForCall { return "통화가 끝나면 자동으로 다시 켜져요" }
        if model.isPaused { return "가운데 버튼을 누르면 다시 들어요" }
        if model.pendingWalCount > 0 { return "전송 대기 \(model.pendingWalCount)건 · 오늘 \(model.capturedCount)건" }
        return "오늘 \(model.capturedCount)건 기록됨"
    }

    private var statusPill: String? {
        guard model.isRunning else { return nil }
        if model.isPaused { return "일시정지" }
        if model.isSpeaking { return "목소리 감지" }
        return "듣는 중"
    }
}

// ============================================================================
// SCREEN 2 — 기록 (Compact Transcripts + Aligned Speaker-Divided Dialogue)
// ============================================================================
private struct RecordsTab: View {
    @ObservedObject var model: SikiAppModel
    @State private var activeFilter: RecordFilter = .all
    @State private var editingId: String?
    @State private var draftText: String = ""

    private var filtered: [TranscriptCardItem] {
        model.transcripts.filter { SikiFormatters.matchesFilter(activeFilter, item: $0) }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("기록")
                            .font(.system(size: 23, weight: .bold))
                            .foregroundStyle(SikiColor.ink)
                        Text("틀린 글자를 고치면 다음부터 더 정확해져요")
                            .font(.system(size: 12))
                            .foregroundStyle(SikiColor.inkMuted)
                    }
                    Spacer()
                    Button {
                        Task { await model.syncDashboard() }
                    } label: {
                        Image(systemName: "arrow.clockwise")
                            .font(.system(size: 14, weight: .medium))
                            .foregroundStyle(SikiColor.inkSecondary)
                            .frame(width: 34, height: 34)
                            .background(SikiColor.surface)
                            .overlay(Circle().stroke(SikiColor.border, lineWidth: 1))
                            .clipShape(Circle())
                    }
                    .buttonStyle(.plain)
                }

                // Filter Strip
                HStack {
                    Text("최근 · \(filtered.count)건")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(SikiColor.inkSecondary)
                    Spacer()
                    HStack(spacing: 5) {
                        ForEach(RecordFilter.allCases) { filter in
                            let selected = filter == activeFilter
                            Button {
                                activeFilter = filter
                            } label: {
                                Text(filter.rawValue)
                                    .font(.system(size: 11, weight: selected ? .semibold : .medium))
                                    .foregroundStyle(selected ? Color.white : SikiColor.inkSecondary)
                                    .padding(.horizontal, 9)
                                    .padding(.vertical, 4)
                                    .background(selected ? SikiColor.ink : SikiColor.subtle)
                                    .overlay(Capsule().stroke(selected ? SikiColor.ink : SikiColor.border, lineWidth: 1))
                                    .clipShape(Capsule())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }

                if filtered.isEmpty {
                    VStack(spacing: 5) {
                        Text(model.transcripts.isEmpty ? "아직 기록된 말이 없어요" : "해당 조건의 기록이 없어요")
                            .font(.system(size: 15, weight: .semibold))
                            .foregroundStyle(SikiColor.ink)
                        Text("녹음 탭에서 상시 녹음을 켜두면 내 말들이 여기에 차곡차곡 정리돼요.")
                            .font(.system(size: 12))
                            .foregroundStyle(SikiColor.inkMuted)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(22)
                    .background(SikiColor.surface)
                    .overlay(RoundedRectangle(cornerRadius: 16).stroke(SikiColor.border, lineWidth: 1))
                    .clipShape(RoundedRectangle(cornerRadius: 16))
                } else {
                    ForEach(filtered) { item in
                        recordCard(item)
                    }
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
        }
    }

    @ViewBuilder
    private func recordCard(_ item: TranscriptCardItem) -> some View {
        let isEditing = editingId == item.transcriptId
        let isRetranscribing = model.retranscribingId == item.transcriptId
        let dialogueLines = SikiFormatters.buildDialogueLines(item.segments)

        VStack(alignment: .leading, spacing: 6) {
            // Compact 24pt Metadata Row
            HStack {
                HStack(spacing: 6) {
                    Circle()
                        .fill(item.hasSelfSpeech ? SikiColor.accent : SikiColor.slate)
                        .frame(width: 6, height: 6)
                    Text("\(item.hasSelfSpeech ? "내 목소리" : "주변 사람") · \(SikiFormatters.formatKindKorean(item.kind))")
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    let ts = SikiFormatters.formatKoreanTimestamp(item.createdAt)
                    if !ts.isEmpty {
                        Text("·").font(.system(size: 11)).foregroundStyle(SikiColor.inkFaded)
                        Text(ts).font(.system(size: 11)).foregroundStyle(SikiColor.inkMuted)
                    }
                }
                Spacer()
                if !item.chunkId.isEmpty {
                    PlayClipButton(
                        isPlaying: model.playingChunkId == item.chunkId,
                        isLoading: model.loadingAudioChunkId == item.chunkId,
                        onTap: { Task { await model.togglePlayback(chunkId: item.chunkId) } }
                    )
                }
            }

            if isEditing {
                TextField("전사 내용 수정", text: $draftText, axis: .vertical)
                    .font(.system(size: 14.5))
                    .padding(10)
                    .background(SikiColor.canvas)
                    .overlay(RoundedRectangle(cornerRadius: 10).stroke(SikiColor.borderStrong, lineWidth: 1))
                    .clipShape(RoundedRectangle(cornerRadius: 10))
                HStack(spacing: 8) {
                    Button {
                        let edited = draftText
                        editingId = nil
                        Task { await model.saveCorrection(item: item, editedText: edited) }
                    } label: {
                        Label("고쳐서 기억시키기", systemImage: "checkmark")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(Color.white)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 8)
                            .background(SikiColor.ink)
                            .clipShape(Capsule())
                    }
                    .buttonStyle(.plain)

                    Button("취소") { editingId = nil }
                        .buttonStyle(.plain)
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(SikiColor.inkSecondary)
                        .padding(.horizontal, 13)
                        .padding(.vertical, 8)
                        .background(SikiColor.subtle)
                        .clipShape(Capsule())
                }
            } else {
                if !dialogueLines.isEmpty {
                    VStack(alignment: .leading, spacing: 5) {
                        ForEach(dialogueLines) { line in
                            DialogueTurnRow(line: line)
                        }
                    }
                } else {
                    Text(item.fullText.isEmpty ? "(비어 있는 기록)" : item.fullText)
                        .font(.system(size: 14.5))
                        .foregroundStyle(SikiColor.ink)
                        .lineSpacing(3)
                }

                if !item.scheduleTitles.isEmpty {
                    Text("일정 · \(item.scheduleTitles.joined(separator: ", "))")
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(SikiColor.slate)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(SikiColor.slateBg)
                        .overlay(RoundedRectangle(cornerRadius: 7).stroke(SikiColor.slateBorder, lineWidth: 1))
                        .clipShape(RoundedRectangle(cornerRadius: 7))
                }

                Divider().overlay(SikiColor.subtle)

                // Slim 1-line action bar
                HStack(spacing: 9) {
                    Button {
                        draftText = item.fullText
                        editingId = item.transcriptId
                    } label: {
                        Label("고치기", systemImage: "pencil")
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(SikiColor.inkMuted)
                    }
                    .buttonStyle(.plain)

                    Text("·").font(.system(size: 11)).foregroundStyle(SikiColor.inkFaded)

                    Button {
                        Task { await model.retranscribe(item: item) }
                    } label: {
                        Label(isRetranscribing ? "다시 받아쓰는 중..." : "다시 받아쓰기", systemImage: "arrow.clockwise")
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(isRetranscribing ? SikiColor.inkFaded : SikiColor.inkMuted)
                    }
                    .buttonStyle(.plain)
                    .disabled(isRetranscribing)

                    Text("·").font(.system(size: 11)).foregroundStyle(SikiColor.inkFaded)

                    Button(item.hasSelfSpeech ? "내 목소리 아님" : "내 목소리 맞음") {
                        Task { await model.toggleSelfSpeaker(item: item, markAsSelf: !item.hasSelfSpeech) }
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11.5, weight: .medium))
                    .foregroundStyle(item.hasSelfSpeech ? SikiColor.inkMuted : SikiColor.slate)
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(SikiColor.surface)
        .overlay(
            RoundedRectangle(cornerRadius: 16)
                .stroke(isEditing ? SikiColor.accent : SikiColor.border, lineWidth: isEditing ? 1.5 : 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 16))
    }
}

private struct DialogueTurnRow: View {
    let line: DialogueLine
    var lineLimit: Int? = nil

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Text(line.speakerLabel)
                .font(.system(size: 10.5, weight: .semibold))
                .foregroundStyle(line.isSelf ? SikiColor.accent : SikiColor.slate)
                .frame(minWidth: 44)
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(line.isSelf ? SikiColor.accentSoft : SikiColor.slateBg)
                .overlay(
                    RoundedRectangle(cornerRadius: 6)
                        .stroke(line.isSelf ? SikiColor.accentHalo : SikiColor.slateBorder, lineWidth: 1)
                )
                .clipShape(RoundedRectangle(cornerRadius: 6))
                .padding(.top, 1)

            Text(line.text)
                .font(.system(size: 14))
                .foregroundStyle(SikiColor.ink)
                .lineLimit(lineLimit)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

private struct PlayClipButton: View {
    let isPlaying: Bool
    let isLoading: Bool
    let onTap: () -> Void

    var body: some View {
        Button(action: onTap) {
            ZStack {
                Circle()
                    .fill(isPlaying ? SikiColor.accentSoft : SikiColor.subtle)
                    .overlay(Circle().stroke(isPlaying ? SikiColor.accentHalo : SikiColor.border, lineWidth: 1))
                    .frame(width: 24, height: 24)
                if isLoading {
                    Circle().fill(SikiColor.inkMuted).frame(width: 6, height: 6)
                } else {
                    Image(systemName: isPlaying ? "stop.fill" : "play.fill")
                        .font(.system(size: 9, weight: .bold))
                        .foregroundStyle(isPlaying ? SikiColor.accent : SikiColor.inkSecondary)
                }
            }
        }
        .buttonStyle(.plain)
        .disabled(isLoading)
    }
}

// ============================================================================
// SCREEN 3 — 설정 (Voice Memory, Voiceprint, Sensitivity, QR PC Pairing)
// ============================================================================
private struct SettingsTab: View {
    @ObservedObject var model: SikiAppModel
    let onOpenQrScanner: () -> Void

    @State private var advancedExpanded = false
    @State private var serverUrlDraft = ""
    @State private var apiKeyDraft = ""

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text("설정")
                        .font(.system(size: 23, weight: .bold))
                        .foregroundStyle(SikiColor.ink)
                    Spacer()
                    Text("v0.6.0")
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(SikiColor.inkSecondary)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 4)
                        .background(SikiColor.subtle)
                        .overlay(Capsule().stroke(SikiColor.border, lineWidth: 1))
                        .clipShape(Capsule())
                }

                // 1. 내가 가르친 단어
                VStack(alignment: .leading, spacing: 8) {
                    Label("내가 가르친 단어", systemImage: "sparkle")
                        .font(.system(size: 15.5, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    if let mem = model.speechMemory {
                        Text("교정 \(mem.totalCorrections)회 · 내 목소리 \(Int(mem.selfVoiceSeconds))초 학습")
                            .font(.system(size: 12))
                            .foregroundStyle(SikiColor.inkMuted)
                        if !mem.terms.isEmpty {
                            ScrollView(.horizontal, showsIndicators: false) {
                                HStack(spacing: 6) {
                                    ForEach(mem.terms, id: \.self) { term in
                                        HStack(spacing: 5) {
                                            Circle().fill(SikiColor.accent).frame(width: 4.5, height: 4.5)
                                            Text(term).font(.system(size: 12, weight: .medium)).foregroundStyle(SikiColor.ink)
                                        }
                                        .padding(.horizontal, 10)
                                        .padding(.vertical, 5)
                                        .background(SikiColor.canvas)
                                        .overlay(Capsule().stroke(SikiColor.border, lineWidth: 1))
                                        .clipShape(Capsule())
                                    }
                                }
                            }
                        }
                    } else {
                        Text("서버와 연결되면 기억 중인 단어가 표시돼요.")
                            .font(.system(size: 12))
                            .foregroundStyle(SikiColor.inkMuted)
                    }
                }
                .padding(14)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(SikiColor.surface)
                .overlay(RoundedRectangle(cornerRadius: 16).stroke(SikiColor.border, lineWidth: 1))
                .clipShape(RoundedRectangle(cornerRadius: 16))

                // 2. 내 목소리
                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Label("내 목소리", systemImage: "person")
                                .font(.system(size: 15.5, weight: .semibold))
                                .foregroundStyle(SikiColor.ink)
                            Text("내 말과 TV·주변 사람 소리를 구분해요")
                                .font(.system(size: 12))
                                .foregroundStyle(SikiColor.inkMuted)
                        }
                        Spacer()
                        Text(model.config.selfVoiceEnrolled ? "✓ 등록 완료" : "미등록")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(model.config.selfVoiceEnrolled ? SikiColor.sage : SikiColor.warning)
                            .padding(.horizontal, 9)
                            .padding(.vertical, 4)
                            .background(model.config.selfVoiceEnrolled ? SikiColor.sageBg : SikiColor.warningBg)
                            .clipShape(Capsule())
                    }

                    if model.enrolling {
                        ProgressView(value: Double(model.enrollSeconds), total: 30)
                            .tint(SikiColor.accent)
                        Text("평소 말투로 편하게 말씀해 주세요 (\(model.enrollSeconds) / 30초)")
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(SikiColor.accent)
                    }

                    HStack {
                        HStack(spacing: 8) {
                            VoiceprintMiniWaveform(enrolled: model.config.selfVoiceEnrolled)
                            Text(model.config.selfVoiceEnrolled ? "내 음색 프로필" : "등록 필요")
                                .font(.system(size: 11.5))
                                .foregroundStyle(SikiColor.inkMuted)
                        }
                        Spacer()
                        Button {
                            Task { await model.startSelfVoiceEnrollment() }
                        } label: {
                            Label(
                                model.enrolling ? "\(model.enrollSeconds)초..." : (model.config.selfVoiceEnrolled ? "30초 다시 등록" : "30초 등록"),
                                systemImage: "mic.fill"
                            )
                            .font(.system(size: 11.5, weight: .semibold))
                            .foregroundStyle(SikiColor.ink)
                            .padding(.horizontal, 11)
                            .padding(.vertical, 6)
                            .background(SikiColor.surface)
                            .overlay(Capsule().stroke(SikiColor.borderStrong, lineWidth: 1))
                            .clipShape(Capsule())
                        }
                        .buttonStyle(.plain)
                        .disabled(model.enrolling)
                    }
                    .padding(.horizontal, 10)
                    .padding(.vertical, 8)
                    .background(SikiColor.canvas)
                    .overlay(RoundedRectangle(cornerRadius: 12).stroke(SikiColor.border, lineWidth: 1))
                    .clipShape(RoundedRectangle(cornerRadius: 12))
                }
                .padding(14)
                .background(SikiColor.surface)
                .overlay(RoundedRectangle(cornerRadius: 16).stroke(SikiColor.border, lineWidth: 1))
                .clipShape(RoundedRectangle(cornerRadius: 16))

                // 3. 마이크 감도
                let activePreset = SensitivityPreset.nearest(to: model.config.vadThreshold)
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Label("마이크 감도", systemImage: "waveform.path.ecg")
                            .font(.system(size: 15.5, weight: .semibold))
                            .foregroundStyle(SikiColor.ink)
                        Spacer()
                        Text("\(Int(model.config.vadThreshold * 100))%")
                            .font(.system(size: 14, weight: .bold))
                            .foregroundStyle(SikiColor.accent)
                    }

                    HStack(spacing: 6) {
                        ForEach(SensitivityPreset.allCases) { preset in
                            let selected = preset == activePreset && abs(model.config.vadThreshold - preset.threshold) < 0.11
                            Button {
                                model.updateThreshold(preset.threshold)
                            } label: {
                                Text(preset.label)
                                    .font(.system(size: 12, weight: selected ? .semibold : .medium))
                                    .foregroundStyle(selected ? Color.white : SikiColor.inkSecondary)
                                    .frame(maxWidth: .infinity)
                                    .padding(.vertical, 8)
                                    .background(selected ? SikiColor.ink : SikiColor.subtle)
                                    .clipShape(RoundedRectangle(cornerRadius: 10))
                            }
                            .buttonStyle(.plain)
                        }
                    }

                    Text(activePreset.caption)
                        .font(.system(size: 12))
                        .foregroundStyle(SikiColor.inkMuted)

                    Slider(
                        value: Binding(
                            get: { model.config.vadThreshold },
                            set: { model.updateThreshold($0) }
                        ),
                        in: 0.20...0.80
                    )
                    .tint(SikiColor.accent)
                }
                .padding(14)
                .background(SikiColor.surface)
                .overlay(RoundedRectangle(cornerRadius: 16).stroke(SikiColor.border, lineWidth: 1))
                .clipShape(RoundedRectangle(cornerRadius: 16))

                // 4. 고급 설정 & QR 코드 PC 연결
                VStack(alignment: .leading, spacing: 10) {
                    Button {
                        withAnimation { advancedExpanded.toggle() }
                    } label: {
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text("고급 설정")
                                    .font(.system(size: 14, weight: .semibold))
                                    .foregroundStyle(SikiColor.ink)
                                Text("서버 연결 · QR 페어링")
                                    .font(.system(size: 12))
                                    .foregroundStyle(SikiColor.inkMuted)
                            }
                            Spacer()
                            Circle()
                                .fill(model.isConnected ? SikiColor.sage : SikiColor.warning)
                                .frame(width: 7, height: 7)
                            Image(systemName: advancedExpanded ? "chevron.up" : "chevron.down")
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(SikiColor.inkMuted)
                        }
                    }
                    .buttonStyle(.plain)

                    Button(action: onOpenQrScanner) {
                        HStack {
                            Label("QR 코드로 PC 연결", systemImage: "qrcode.viewfinder")
                                .font(.system(size: 12.5, weight: .semibold))
                            Spacer()
                            Text("스캔하기 →")
                                .font(.system(size: 11.5, weight: .semibold))
                        }
                        .foregroundStyle(SikiColor.accent)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 10)
                        .background(SikiColor.accentSoft)
                        .overlay(RoundedRectangle(cornerRadius: 10).stroke(SikiColor.accentHalo, lineWidth: 1))
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                    }
                    .buttonStyle(.plain)

                    if advancedExpanded {
                        VStack(alignment: .leading, spacing: 8) {
                            TextField("서버 주소", text: $serverUrlDraft)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                                .padding(10)
                                .background(SikiColor.canvas)
                                .overlay(RoundedRectangle(cornerRadius: 10).stroke(SikiColor.border, lineWidth: 1))
                                .clipShape(RoundedRectangle(cornerRadius: 10))
                                .font(.system(size: 12.5, design: .monospaced))

                            SecureField("API Key", text: $apiKeyDraft)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                                .padding(10)
                                .background(SikiColor.canvas)
                                .overlay(RoundedRectangle(cornerRadius: 10).stroke(SikiColor.border, lineWidth: 1))
                                .clipShape(RoundedRectangle(cornerRadius: 10))
                                .font(.system(size: 12.5, design: .monospaced))
                        }
                    }

                    Button {
                        Task { await model.saveConnection(serverUrl: serverUrlDraft, apiKey: apiKeyDraft) }
                    } label: {
                        Label("저장 및 연결 확인", systemImage: "checkmark")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(Color.white)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 11)
                            .background(SikiColor.ink)
                            .clipShape(RoundedRectangle(cornerRadius: 12))
                    }
                    .buttonStyle(.plain)
                }
                .padding(14)
                .background(SikiColor.surface)
                .overlay(RoundedRectangle(cornerRadius: 16).stroke(SikiColor.border, lineWidth: 1))
                .clipShape(RoundedRectangle(cornerRadius: 16))
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
        }
        .onAppear {
            serverUrlDraft = model.config.serverUrl
            apiKeyDraft = model.config.apiKey
        }
        .onChange(of: model.config.serverUrl) { _, newVal in serverUrlDraft = newVal }
        .onChange(of: model.config.apiKey) { _, newVal in apiKeyDraft = newVal }
    }
}

private struct SikiBottomNavBar: View {
    @Binding var activeTab: SikiTab

    var body: some View {
        VStack(spacing: 0) {
            Divider().overlay(SikiColor.border)
            HStack {
                ForEach(SikiTab.allCases) { tab in
                    let selected = tab == activeTab
                    let tint = selected ? (tab == .record ? SikiColor.accent : SikiColor.ink) : SikiColor.inkMuted
                    let pillBg = selected ? (tab == .record ? SikiColor.accentSoft : SikiColor.subtle) : Color.clear
                    Button {
                        activeTab = tab
                    } label: {
                        VStack(spacing: 3) {
                            Image(systemName: tab.icon)
                                .font(.system(size: 17, weight: selected ? .semibold : .regular))
                                .foregroundStyle(tint)
                                .padding(.horizontal, 14)
                                .padding(.vertical, 4)
                                .background(pillBg)
                                .clipShape(Capsule())
                            Text(tab.rawValue)
                                .font(.system(size: 11, weight: selected ? .semibold : .medium))
                                .foregroundStyle(tint)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 6)
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.horizontal, 16)
            .background(SikiColor.surface)
        }
    }
}
