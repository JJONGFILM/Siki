import AVFoundation
import SikiDesktopCore
import SwiftUI

enum PalaceSubMode: String, CaseIterable, Identifiable {
    case rooms = "주제 방"
    case episodes = "대화 묶음"
    case transcripts = "원문 · 튜닝"

    var id: String { rawValue }
}

private struct DomainOption: Identifiable {
    let key: String
    let label: String
    var id: String { key }
}

private let domainOptions: [DomainOption] = [
    DomainOption(key: "all", label: "전체"),
    DomainOption(key: "travel", label: "여행"),
    DomainOption(key: "work", label: "업무"),
    DomainOption(key: "shopping", label: "쇼핑"),
    DomainOption(key: "life", label: "일상"),
    DomainOption(key: "people", label: "사람"),
    DomainOption(key: "ideas", label: "아이디어"),
    DomainOption(key: "general", label: "일반"),
]

private func domainKoreanLabel(_ domain: String) -> String {
    domainOptions.first(where: { $0.key == domain.lowercased() })?.label ?? domain
}

private func factKindLabel(_ kind: String) -> String {
    switch kind.lowercased() {
    case "decision": return "결정"
    case "preference": return "취향"
    case "open_question": return "미결"
    case "prep_result": return "Duet 조사"
    default: return "사실"
    }
}

private func factKindColor(_ kind: String) -> (fg: Color, bg: Color) {
    switch kind.lowercased() {
    case "decision": return (SikiColor.vermilion, SikiColor.vermilionSoft)
    case "preference": return (SikiColor.sage, SikiColor.sageBg)
    case "prep_result": return (SikiColor.slate, SikiColor.slateBg)
    case "open_question": return (SikiColor.warning, SikiColor.warningBg)
    default: return (SikiColor.inkSecondary, SikiColor.subtle)
    }
}

private func shortTimestamp(_ iso: String) -> String {
    let fmt = ISO8601DateFormatter()
    fmt.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    let fallbackFmt = ISO8601DateFormatter()
    guard let date = fmt.date(from: iso) ?? fallbackFmt.date(from: iso) else {
        return String(iso.prefix(16)).replacingOccurrences(of: "T", with: " ")
    }
    let out = DateFormatter()
    out.locale = Locale(identifier: "ko_KR")
    out.dateFormat = "M/d HH:mm"
    return out.string(from: date)
}

@MainActor
private final class SikiAudioPlayerDelegateProxy: NSObject, AVAudioPlayerDelegate {
    var onFinished: (() -> Void)?

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor [weak self] in
            self?.onFinished?()
        }
    }
}

@MainActor
final class SikiMemoryPalaceViewModel: ObservableObject {
    @Published var subMode: PalaceSubMode = .rooms
    @Published var searchQuery: String = ""
    @Published var selectedDomain: String = "all"
    @Published var includeSuperseded: Bool = false

    @Published var rooms: [MemoryRoomSummaryCard] = []
    @Published var selectedRoomId: String?
    @Published var selectedRoomDetail: MemoryRoomDetail?
    @Published var episodes: [EpisodeRow] = []
    @Published var transcripts: [TranscriptRow] = []
    @Published var speechMemory: SpeechMemoryOverview?

    @Published var isLoading: Bool = false
    @Published var isFlushing: Bool = false
    @Published var errorMessage: String?
    @Published var toastMessage: String?

    @Published var editingRoomTitle: String = ""
    @Published var isEditingTitle: Bool = false
    @Published var isEditingSummary: Bool = false
    @Published var editingRoomSummary: String = ""
    @Published var editingFactId: String?
    @Published var editingFactContent: String = ""
    @Published var editingEpisodeId: String?
    @Published var editingEpisodeTitle: String = ""
    @Published var editingEpisodeSummary: String = ""
    @Published var editingEpisodePolished: String = ""
    @Published var isAddingGlossary: Bool = false
    @Published var newGlossaryTerm: String = ""
    @Published var newGlossaryCategory: String = "가족"
    @Published var newGlossaryDescription: String = ""
    @Published var newGlossaryAliases: String = ""
    @Published var expandedEpisodeIds: Set<String> = []
    @Published var episodeDetails: [String: EpisodeDetail] = [:]
    @Published var editingTranscriptId: String?
    @Published var editingTranscriptText: String = ""

    @Published var playingChunkId: String?
    @Published var loadingAudioChunkId: String?
    @Published var playingEpisodeId: String?

    private var audioPlayer: AVAudioPlayer?
    private let playerDelegate = SikiAudioPlayerDelegateProxy()
    private var tempAudioURL: URL?
    private var queuedEpisodeChunks: [String] = []
    private var activeAudioClient: SikiMemoryPalaceClient?

    func loadAll(client: SikiMemoryPalaceClient) async {
        isLoading = true
        errorMessage = nil
        defer { isLoading = false }

        do {
            async let fetchedRooms = client.fetchRooms(
                query: searchQuery.isEmpty ? nil : searchQuery,
                domain: selectedDomain == "all" ? nil : selectedDomain,
                limit: 60
            )
            async let fetchedEpisodes = client.fetchEpisodes(
                query: searchQuery.isEmpty ? nil : searchQuery,
                includeOpen: true,
                limit: 30
            )
            async let fetchedTranscripts = client.fetchTranscripts(
                query: searchQuery.isEmpty ? nil : searchQuery,
                limit: 25
            )
            async let fetchedSpeech = client.fetchSpeechMemory(limit: 80)

            rooms = try await fetchedRooms
            episodes = try await fetchedEpisodes
            transcripts = try await fetchedTranscripts
            speechMemory = try? await fetchedSpeech

            if let currentId = selectedRoomId, rooms.contains(where: { $0.room.roomId == currentId }) {
                await loadRoomDetail(client: client, roomId: currentId)
            } else if let first = rooms.first {
                selectedRoomId = first.room.roomId
                await loadRoomDetail(client: client, roomId: first.room.roomId)
            } else {
                selectedRoomId = nil
                selectedRoomDetail = nil
            }
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func loadRoomDetail(client: SikiMemoryPalaceClient, roomId: String) async {
        selectedRoomId = roomId
        isEditingTitle = false
        do {
            let detail = try await client.fetchRoomDetail(
                roomId: roomId,
                includeSuperseded: includeSuperseded
            )
            selectedRoomDetail = detail
            editingRoomTitle = detail.room.title
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func flushOpenEpisodes(client: SikiMemoryPalaceClient) async {
        isFlushing = true
        defer { isFlushing = false }
        do {
            let count = try await client.flushEpisodes()
            showToast(count > 0 ? "열린 대화 \(count)건을 기억 궁전에 정리했어요." : "정리할 열린 대화가 없어요.")
            await loadAll(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func saveRoomTitle(client: SikiMemoryPalaceClient) async {
        guard let roomId = selectedRoomId else { return }
        let trimmed = editingRoomTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        do {
            _ = try await client.updateRoom(roomId: roomId, title: trimmed)
            isEditingTitle = false
            showToast("주제 방 이름을 바꿨어요.")
            await loadAll(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func saveRoomSummary(client: SikiMemoryPalaceClient) async {
        guard let roomId = selectedRoomId else { return }
        let trimmed = editingRoomSummary.trimmingCharacters(in: .whitespacesAndNewlines)
        do {
            _ = try await client.updateRoom(roomId: roomId, livingSummary: trimmed)
            isEditingSummary = false
            showToast("방 요약을 수정했어요.")
            await loadAll(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func saveFactEdit(client: SikiMemoryPalaceClient, factId: String) async {
        let trimmed = editingFactContent.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        do {
            let res = try await client.updateFact(factId: factId, content: trimmed, learnFromEdits: true)
            editingFactId = nil
            if res.learnedPairs.isEmpty {
                showToast("기억 항목을 수정했어요.")
            } else {
                let learned = res.learnedPairs.map { "\($0.wrong)→\($0.right)" }.joined(separator: ", ")
                showToast("수정 완료 · 자동 학습: \(learned)")
            }
            await loadAll(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func saveEpisodeEdit(client: SikiMemoryPalaceClient, episodeId: String) async {
        do {
            let res = try await client.updateEpisode(
                episodeId: episodeId,
                title: editingEpisodeTitle,
                summary: editingEpisodeSummary,
                polishedText: editingEpisodePolished,
                learnFromEdits: true
            )
            editingEpisodeId = nil
            if res.learnedPairs.isEmpty {
                showToast("대화 정리를 수정했어요.")
            } else {
                let learned = res.learnedPairs.map { "\($0.wrong)→\($0.right)" }.joined(separator: ", ")
                showToast("수정 완료 · 자동 튜닝: \(learned)")
            }
            episodeDetails.removeValue(forKey: episodeId)
            await loadAll(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func saveNewGlossaryTerm(client: SikiMemoryPalaceClient) async {
        let cleanTerm = newGlossaryTerm.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanTerm.isEmpty else { return }
        let aliasList = newGlossaryAliases
            .split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        do {
            _ = try await client.upsertGlossaryTerm(
                term: cleanTerm,
                category: newGlossaryCategory,
                description: newGlossaryDescription.trimmingCharacters(in: .whitespacesAndNewlines),
                aliases: aliasList
            )
            newGlossaryTerm = ""
            newGlossaryDescription = ""
            newGlossaryAliases = ""
            isAddingGlossary = false
            showToast("고유명사 '\(cleanTerm)'을 등록했어요. 다음 전사·다듬기부터 바로 반영됩니다.")
            await loadAll(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func deleteGlossaryTerm(client: SikiMemoryPalaceClient, term: String) async {
        do {
            try await client.deleteGlossaryTerm(term: term)
            showToast("'\(term)' 항목을 삭제했어요.")
            await loadAll(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func deleteFact(client: SikiMemoryPalaceClient, factId: String) async {
        do {
            try await client.deleteFact(factId: factId)
            showToast("선택한 기억 항목을 삭제했어요.")
            if let roomId = selectedRoomId {
                await loadRoomDetail(client: client, roomId: roomId)
            }
            await loadAll(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func saveTranscriptCalibration(
        client: SikiMemoryPalaceClient,
        transcriptId: String,
        correctedText: String?,
        isSelfConfirmed: Bool?
    ) async {
        do {
            try await client.calibrateTranscript(
                transcriptId: transcriptId,
                correctedText: correctedText,
                isSelfConfirmed: isSelfConfirmed
            )
            editingTranscriptId = nil
            showToast("교정 내용을 음성 메모리에 기억시켰어요.")
            await loadAll(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func retranscribe(client: SikiMemoryPalaceClient, transcriptId: String) async {
        do {
            try await client.retranscribeTranscript(transcriptId: transcriptId)
            showToast("학습된 단어를 반영해 다시 받아썼어요.")
            await loadAll(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func showToast(_ message: String) {
        toastMessage = message
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { [weak self] in
            if self?.toastMessage == message { self?.toastMessage = nil }
        }
    }

    func toggleEpisodeExpansion(client: SikiMemoryPalaceClient, episodeId: String) async {
        if expandedEpisodeIds.contains(episodeId) {
            expandedEpisodeIds.remove(episodeId)
            return
        }
        expandedEpisodeIds.insert(episodeId)
        if episodeDetails[episodeId] == nil {
            if let detail = try? await client.fetchEpisodeDetail(episodeId: episodeId) {
                episodeDetails[episodeId] = detail
            }
        }
    }

    func stopAudio() {
        audioPlayer?.stop()
        audioPlayer = nil
        playingChunkId = nil
        loadingAudioChunkId = nil
        playingEpisodeId = nil
        queuedEpisodeChunks = []
        if let url = tempAudioURL {
            try? FileManager.default.removeItem(at: url)
            tempAudioURL = nil
        }
    }

    func togglePlayChunk(client: SikiMemoryPalaceClient, chunkId: String) async {
        if playingChunkId == chunkId && playingEpisodeId == nil {
            stopAudio()
            return
        }
        stopAudio()
        activeAudioClient = client
        await startSingleChunk(client: client, chunkId: chunkId)
    }

    func togglePlayEpisode(client: SikiMemoryPalaceClient, episodeId: String) async {
        if playingEpisodeId == episodeId {
            stopAudio()
            return
        }
        stopAudio()
        activeAudioClient = client
        var detail = episodeDetails[episodeId]
        if detail == nil {
            detail = try? await client.fetchEpisodeDetail(episodeId: episodeId)
            if let detail { episodeDetails[episodeId] = detail }
        }
        let chunkIds = detail?.transcripts.map(\.chunkId) ?? []
        guard !chunkIds.isEmpty else {
            showToast("재생할 녹음 조각을 찾지 못했어요.")
            return
        }
        playingEpisodeId = episodeId
        queuedEpisodeChunks = Array(chunkIds.dropFirst())
        await startSingleChunk(client: client, chunkId: chunkIds[0])
    }

    private func startSingleChunk(client: SikiMemoryPalaceClient, chunkId: String) async {
        loadingAudioChunkId = chunkId
        errorMessage = nil
        defer {
            if loadingAudioChunkId == chunkId {
                loadingAudioChunkId = nil
            }
        }

        do {
            let data = try await client.downloadChunkAudio(chunkId: chunkId)
            let ext = Self.sniffAudioExtension(data)
            let tmp = FileManager.default.temporaryDirectory
                .appendingPathComponent("siki-play-\(chunkId)-\(UUID().uuidString.prefix(6)).\(ext)")
            try data.write(to: tmp, options: .atomic)
            if let old = tempAudioURL {
                try? FileManager.default.removeItem(at: old)
            }
            tempAudioURL = tmp

            let player = try AVAudioPlayer(contentsOf: tmp)
            playerDelegate.onFinished = { [weak self] in
                guard let self else { return }
                if let nextChunk = self.queuedEpisodeChunks.first, let activeClient = self.activeAudioClient {
                    self.queuedEpisodeChunks.removeFirst()
                    Task { await self.startSingleChunk(client: activeClient, chunkId: nextChunk) }
                } else {
                    self.stopAudio()
                }
            }
            player.delegate = playerDelegate
            player.prepareToPlay()
            guard player.play() else {
                stopAudio()
                errorMessage = "오디오 재생을 시작하지 못했습니다."
                return
            }
            audioPlayer = player
            playingChunkId = chunkId
        } catch {
            let hadEpisode = playingEpisodeId != nil
            stopAudio()
            if hadEpisode {
                showToast(error.localizedDescription)
            } else {
                errorMessage = error.localizedDescription
            }
        }
    }

    private static func sniffAudioExtension(_ data: Data) -> String {
        let prefix = [UInt8](data.prefix(12))
        if prefix.count >= 4, prefix[0] == 0x52, prefix[1] == 0x49, prefix[2] == 0x46, prefix[3] == 0x46 {
            return "wav"
        }
        if prefix.count >= 8, prefix[4] == 0x66, prefix[5] == 0x74, prefix[6] == 0x79, prefix[7] == 0x70 {
            return "m4a"
        }
        if prefix.count >= 4, prefix[0] == 0x4F, prefix[1] == 0x67, prefix[2] == 0x67, prefix[3] == 0x53 {
            return "ogg"
        }
        return "m4a"
    }
}

struct SikiMemoryPalaceView: View {
    @ObservedObject var manager: SikiServerManager
    @StateObject private var vm = SikiMemoryPalaceViewModel()

    var body: some View {
        VStack(spacing: 10) {
            topToolbar

            if let err = vm.errorMessage {
                HStack(spacing: 8) {
                    Image(systemName: "exclamationmark.triangle.fill")
                        .foregroundStyle(SikiColor.warning)
                    Text(err)
                        .font(.system(size: 11.5))
                        .foregroundStyle(SikiColor.ink)
                        .lineLimit(2)
                    Spacer()
                }
                .padding(10)
                .background(SikiColor.warningBg)
                .clipShape(RoundedRectangle(cornerRadius: 10))
                .padding(.horizontal, 20)
            }

            if let toast = vm.toastMessage {
                Text(toast)
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundStyle(SikiColor.sage)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 20)
            }

            if !manager.health.online {
                offlineBanner
            } else {
                switch vm.subMode {
                case .rooms:
                    roomsWorkspace
                case .episodes:
                    episodesListView
                case .transcripts:
                    transcriptsView
                }
            }
        }
        .padding(.top, 12)
        .padding(.bottom, 12)
        .task {
            if manager.health.online {
                await vm.loadAll(client: manager.palaceClient)
            }
        }
        .onChange(of: manager.health.online) { _, isOnline in
            if isOnline {
                Task { await vm.loadAll(client: manager.palaceClient) }
            }
        }
    }

    private var topToolbar: some View {
        VStack(spacing: 8) {
            HStack(spacing: 8) {
                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass")
                        .font(.system(size: 12))
                        .foregroundStyle(SikiColor.inkMuted)
                    TextField("기억 궁전 검색 (예: 도쿄, 예산, 메구미)...", text: $vm.searchQuery)
                        .textFieldStyle(.plain)
                        .font(.system(size: 12.5))
                        .onSubmit {
                            Task { await vm.loadAll(client: manager.palaceClient) }
                        }
                    if !vm.searchQuery.isEmpty {
                        Button {
                            vm.searchQuery = ""
                            Task { await vm.loadAll(client: manager.palaceClient) }
                        } label: {
                            Image(systemName: "xmark.circle.fill")
                                .font(.system(size: 12))
                                .foregroundStyle(SikiColor.inkMuted)
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .background(SikiColor.ivory)
                .overlay(RoundedRectangle(cornerRadius: 9).stroke(SikiColor.border, lineWidth: 1))
                .clipShape(RoundedRectangle(cornerRadius: 9))

                Button {
                    Task { await vm.flushOpenEpisodes(client: manager.palaceClient) }
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: "sparkles")
                            .font(.system(size: 11))
                        Text(vm.isFlushing ? "정리 중..." : "지금 정리")
                            .font(.system(size: 11.5, weight: .semibold))
                    }
                    .foregroundStyle(Color.white)
                    .padding(.horizontal, 11)
                    .padding(.vertical, 6)
                    .background(SikiColor.vermilion)
                    .clipShape(RoundedRectangle(cornerRadius: 9))
                }
                .buttonStyle(.plain)
                .disabled(vm.isFlushing || !manager.health.online)

                Button {
                    Task { await vm.loadAll(client: manager.palaceClient) }
                } label: {
                    Image(systemName: "arrow.clockwise")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(SikiColor.inkSecondary)
                        .padding(7)
                        .background(SikiColor.ivory)
                        .overlay(RoundedRectangle(cornerRadius: 9).stroke(SikiColor.border, lineWidth: 1))
                        .clipShape(RoundedRectangle(cornerRadius: 9))
                }
                .buttonStyle(.plain)
                .disabled(vm.isLoading)
            }

            HStack(spacing: 6) {
                ForEach(PalaceSubMode.allCases) { mode in
                    let active = vm.subMode == mode
                    Button {
                        vm.subMode = mode
                    } label: {
                        Text(subModeLabel(mode))
                            .font(.system(size: 12, weight: active ? .semibold : .medium))
                            .foregroundStyle(active ? Color.white : SikiColor.inkSecondary)
                            .padding(.horizontal, 13)
                            .padding(.vertical, 6)
                            .background(active ? SikiColor.ink : SikiColor.subtle)
                            .clipShape(Capsule())
                            .contentShape(Capsule())
                    }
                    .buttonStyle(.plain)
                }

                Spacer()

                if manager.health.online {
                    let isJev = manager.health.decisionBackend.hasPrefix("jev")
                    HStack(spacing: 4) {
                        Circle()
                            .fill(isJev ? SikiColor.sage : SikiColor.inkMuted)
                            .frame(width: 6, height: 6)
                        Text(isJev ? "Jev Fast Lane 활성" : manager.health.decisionBackend)
                            .font(.system(size: 10.5, weight: .medium))
                            .foregroundStyle(SikiColor.inkSecondary)
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(SikiColor.ivory)
                    .overlay(Capsule().stroke(SikiColor.border, lineWidth: 1))
                    .clipShape(Capsule())
                }
            }
        }
        .padding(.horizontal, 20)
    }

    private func subModeLabel(_ mode: PalaceSubMode) -> String {
        switch mode {
        case .rooms: return "주제 방 (\(vm.rooms.count))"
        case .episodes: return "대화 묶음 (\(vm.episodes.count))"
        case .transcripts: return "원문 · 튜닝 (\(vm.transcripts.count))"
        }
    }

    private var offlineBanner: some View {
        VStack(spacing: 10) {
            Spacer()
            Image(systemName: "waveform.slash")
                .font(.system(size: 28))
                .foregroundStyle(SikiColor.inkMuted)
            Text("Siki 서버가 꺼져 있어요")
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(SikiColor.ink)
            Text("서버를 켜면 기억 궁전 방과 대화 묶음이 바로 나타납니다.")
                .font(.system(size: 12))
                .foregroundStyle(SikiColor.inkMuted)
            Button("서버 시작") {
                Task { await manager.startServer() }
            }
            .buttonStyle(.plain)
            .font(.system(size: 12.5, weight: .semibold))
            .foregroundStyle(Color.white)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .background(SikiColor.vermilion)
            .clipShape(Capsule())
            Spacer()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    // MARK: - Rooms Master-Detail Workspace

    private var roomsWorkspace: some View {
        VStack(spacing: 8) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(domainOptions) { opt in
                        let selected = vm.selectedDomain == opt.key
                        Button {
                            vm.selectedDomain = opt.key
                            Task { await vm.loadAll(client: manager.palaceClient) }
                        } label: {
                            Text(opt.label)
                                .font(.system(size: 11, weight: selected ? .semibold : .medium))
                                .foregroundStyle(selected ? SikiColor.vermilion : SikiColor.inkSecondary)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 4)
                                .background(selected ? SikiColor.vermilionSoft : SikiColor.ivory)
                                .overlay(
                                    Capsule().stroke(
                                        selected ? SikiColor.vermilionHalo : SikiColor.border,
                                        lineWidth: 1
                                    )
                                )
                                .clipShape(Capsule())
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.horizontal, 20)
            }

            if vm.rooms.isEmpty {
                VStack(spacing: 8) {
                    Spacer()
                    Image(systemName: "building.columns")
                        .font(.system(size: 28))
                        .foregroundStyle(SikiColor.inkMuted)
                    Text("아직 만들어진 기억 궁전 방이 없어요")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    Text("폰으로 대화를 녹음하면 주제를 기준으로 방이 자동으로 생기고 최신 요약이 쌓입니다.")
                        .font(.system(size: 12))
                        .foregroundStyle(SikiColor.inkMuted)
                        .multilineTextAlignment(.center)
                    Spacer()
                }
                .padding(24)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                HStack(alignment: .top, spacing: 12) {
                    // Left: Room list
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 8) {
                            ForEach(vm.rooms) { card in
                                let isSelected = card.room.roomId == vm.selectedRoomId
                                Button {
                                    Task {
                                        await vm.loadRoomDetail(
                                            client: manager.palaceClient,
                                            roomId: card.room.roomId
                                        )
                                    }
                                } label: {
                                    VStack(alignment: .leading, spacing: 5) {
                                        HStack(spacing: 6) {
                                            Text(domainKoreanLabel(card.room.domain))
                                                .font(.system(size: 10, weight: .semibold))
                                                .foregroundStyle(SikiColor.slate)
                                                .padding(.horizontal, 6)
                                                .padding(.vertical, 2)
                                                .background(SikiColor.slateBg)
                                                .clipShape(Capsule())
                                            Spacer()
                                            Text("대화 \(card.room.episodeCount)건")
                                                .font(.system(size: 10.5))
                                                .foregroundStyle(SikiColor.inkMuted)
                                        }
                                        Text(card.room.title)
                                            .font(.system(size: 13.5, weight: .bold))
                                            .foregroundStyle(SikiColor.ink)
                                            .lineLimit(1)
                                        if !card.room.livingSummary.isEmpty {
                                            Text(card.room.livingSummary)
                                                .font(.system(size: 11.5))
                                                .foregroundStyle(SikiColor.inkSecondary)
                                                .lineLimit(2)
                                        }
                                    }
                                    .padding(11)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .background(isSelected ? SikiColor.vermilionSoft : SikiColor.ivory)
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                                            .stroke(
                                                isSelected ? SikiColor.vermilionHalo : SikiColor.border,
                                                lineWidth: isSelected ? 1.5 : 1
                                            )
                                    )
                                    .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                                }
                                .buttonStyle(.plain)
                            }
                        }
                        .padding(.bottom, 12)
                    }
                    .frame(width: 245)

                    // Right: Room detail
                    ScrollView {
                        if let detail = vm.selectedRoomDetail {
                            roomDetailPanel(detail)
                        } else {
                            Text("왼쪽에서 주제 방을 선택해 주세요.")
                                .font(.system(size: 12.5))
                                .foregroundStyle(SikiColor.inkMuted)
                                .frame(maxWidth: .infinity, minHeight: 240)
                        }
                    }
                    .frame(maxWidth: .infinity)
                }
                .padding(.horizontal, 20)
            }
        }
    }

    private func roomDetailPanel(_ detail: MemoryRoomDetail) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            // Room Header + Rename
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 8) {
                    Text(domainKoreanLabel(detail.room.domain))
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(SikiColor.slate)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(SikiColor.slateBg)
                        .clipShape(Capsule())
                    Text("대화 \(detail.room.episodeCount)건 · 갱신 \(shortTimestamp(detail.room.updatedAt))")
                        .font(.system(size: 11))
                        .foregroundStyle(SikiColor.inkMuted)
                    Spacer()
                    if !vm.isEditingTitle {
                        Button("이름 수정") {
                            vm.editingRoomTitle = detail.room.title
                            vm.isEditingTitle = true
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(SikiColor.inkSecondary)
                    }
                }

                if vm.isEditingTitle {
                    HStack(spacing: 6) {
                        TextField("주제 방 이름", text: $vm.editingRoomTitle)
                            .textFieldStyle(.roundedBorder)
                            .font(.system(size: 14, weight: .semibold))
                        Button("저장") {
                            Task { await vm.saveRoomTitle(client: manager.palaceClient) }
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(Color.white)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(SikiColor.ink)
                        .clipShape(RoundedRectangle(cornerRadius: 7))
                        Button("취소") {
                            vm.isEditingTitle = false
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11.5))
                        .foregroundStyle(SikiColor.inkMuted)
                    }
                } else {
                    Text(detail.room.title)
                        .font(.system(size: 18, weight: .bold))
                        .foregroundStyle(SikiColor.ink)
                }

                if vm.isEditingSummary {
                    VStack(alignment: .leading, spacing: 6) {
                        TextEditor(text: $vm.editingRoomSummary)
                            .font(.system(size: 12.5))
                            .frame(minHeight: 62)
                            .padding(4)
                            .background(SikiColor.paper)
                            .overlay(RoundedRectangle(cornerRadius: 8).stroke(SikiColor.vermilionHalo, lineWidth: 1))
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                        HStack(spacing: 8) {
                            Button("요약 저장") {
                                Task { await vm.saveRoomSummary(client: manager.palaceClient) }
                            }
                            .buttonStyle(.plain)
                            .font(.system(size: 11.5, weight: .semibold))
                            .foregroundStyle(Color.white)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 5)
                            .background(SikiColor.vermilion)
                            .clipShape(Capsule())
                            Button("취소") {
                                vm.isEditingSummary = false
                            }
                            .buttonStyle(.plain)
                            .font(.system(size: 11.5))
                            .foregroundStyle(SikiColor.inkMuted)
                        }
                    }
                } else {
                    HStack(alignment: .top, spacing: 8) {
                        Text(detail.room.livingSummary.isEmpty ? "아직 요약이 없습니다." : detail.room.livingSummary)
                            .font(.system(size: 12.5))
                            .foregroundStyle(SikiColor.inkSecondary)
                            .lineSpacing(3)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Button("요약 수정") {
                            vm.editingRoomSummary = detail.room.livingSummary
                            vm.isEditingSummary = true
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(SikiColor.slate)
                    }
                    .padding(10)
                    .background(SikiColor.paper)
                    .clipShape(RoundedRectangle(cornerRadius: 9))
                }
            }
            .sikiCard(padding: 14)

            // Facts / Decisions / Preferences / Duet Prep Results
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("축적된 기억 & Duet 조사 이력 (\(detail.facts.count))")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(SikiColor.ink)
                    Spacer()
                    Toggle("이전 이력 포함", isOn: $vm.includeSuperseded)
                        .toggleStyle(.checkbox)
                        .font(.system(size: 11))
                        .foregroundStyle(SikiColor.inkSecondary)
                        .onChange(of: vm.includeSuperseded) { _, _ in
                            if let rid = vm.selectedRoomId {
                                Task { await vm.loadRoomDetail(client: manager.palaceClient, roomId: rid) }
                            }
                        }
                }

                if detail.facts.isEmpty {
                    Text("아직 추출된 핵심 사실이 없습니다.")
                        .font(.system(size: 12))
                        .foregroundStyle(SikiColor.inkMuted)
                } else {
                    ForEach(detail.facts) { fact in
                        let superseded = fact.status == "superseded"
                        let colors = factKindColor(fact.kind)
                        let isEditingThisFact = vm.editingFactId == fact.factId
                        HStack(alignment: .top, spacing: 8) {
                            Text(factKindLabel(fact.kind))
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(superseded ? SikiColor.inkMuted : colors.fg)
                                .padding(.horizontal, 7)
                                .padding(.vertical, 2)
                                .background(superseded ? SikiColor.subtle : colors.bg)
                                .clipShape(Capsule())
                                .padding(.top, 1)

                            VStack(alignment: .leading, spacing: 4) {
                                if isEditingThisFact {
                                    TextField("기억 내용 수정", text: $vm.editingFactContent)
                                        .textFieldStyle(.roundedBorder)
                                        .font(.system(size: 12.5))
                                    HStack(spacing: 8) {
                                        Button("저장 · 자동 학습") {
                                            Task {
                                                await vm.saveFactEdit(
                                                    client: manager.palaceClient,
                                                    factId: fact.factId
                                                )
                                            }
                                        }
                                        .buttonStyle(.plain)
                                        .font(.system(size: 11, weight: .semibold))
                                        .foregroundStyle(Color.white)
                                        .padding(.horizontal, 9)
                                        .padding(.vertical, 4)
                                        .background(SikiColor.vermilion)
                                        .clipShape(Capsule())
                                        Button("취소") {
                                            vm.editingFactId = nil
                                        }
                                        .buttonStyle(.plain)
                                        .font(.system(size: 11))
                                        .foregroundStyle(SikiColor.inkMuted)
                                    }
                                } else {
                                    Text(fact.content)
                                        .font(.system(size: 12.5))
                                        .foregroundStyle(superseded ? SikiColor.inkMuted : SikiColor.ink)
                                        .strikethrough(superseded)
                                    if !fact.factKey.isEmpty || superseded {
                                        Text(
                                            [
                                                fact.factKey.isEmpty ? nil : "항목: \(fact.factKey)",
                                                superseded ? "새 결정으로 대체됨" : nil,
                                            ]
                                            .compactMap { $0 }
                                            .joined(separator: " · ")
                                        )
                                        .font(.system(size: 10.5))
                                        .foregroundStyle(SikiColor.inkMuted)
                                    }
                                }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)

                            if !isEditingThisFact {
                                Button {
                                    vm.editingFactId = fact.factId
                                    vm.editingFactContent = fact.content
                                } label: {
                                    Image(systemName: "pencil")
                                        .font(.system(size: 10.5, weight: .semibold))
                                        .foregroundStyle(SikiColor.slate)
                                        .padding(4)
                                }
                                .buttonStyle(.plain)
                                .help("이 기억 항목 수정 및 자동 튜닝")
                            }

                            Button {
                                Task { await vm.deleteFact(client: manager.palaceClient, factId: fact.factId) }
                            } label: {
                                Image(systemName: "xmark")
                                    .font(.system(size: 10, weight: .semibold))
                                    .foregroundStyle(SikiColor.inkMuted)
                                    .padding(4)
                            }
                            .buttonStyle(.plain)
                            .help("이 기억 항목 삭제")
                        }
                        .padding(9)
                        .background(SikiColor.paper.opacity(superseded ? 0.55 : 1.0))
                        .clipShape(RoundedRectangle(cornerRadius: 9))
                    }
                }
            }
            .sikiCard(padding: 14)

            // Linked Episodes
            VStack(alignment: .leading, spacing: 8) {
                Text("연결된 대화 묶음 (\(detail.episodes.count))")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(SikiColor.ink)
                if detail.episodes.isEmpty {
                    Text("연결된 대화가 아직 없습니다.")
                        .font(.system(size: 12))
                        .foregroundStyle(SikiColor.inkMuted)
                } else {
                    ForEach(detail.episodes) { ep in
                        episodeCard(ep, roomTitle: nil)
                    }
                }
            }
            .sikiCard(padding: 14)
        }
        .padding(.bottom, 12)
    }

    // MARK: - Episodes Timeline View

    private var episodesListView: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 10) {
                if vm.episodes.isEmpty {
                    Text("아직 묶인 대화가 없어요. 대화가 끝나면(75초 침묵 또는 '지금 정리') 여기에 한 덩어리로 정리됩니다.")
                        .font(.system(size: 12.5))
                        .foregroundStyle(SikiColor.inkMuted)
                        .padding(20)
                } else {
                    ForEach(vm.episodes) { row in
                        episodeCard(row.episode, roomTitle: row.room?.title)
                            .sikiCard(padding: 13)
                    }
                }
            }
            .padding(.horizontal, 20)
            .padding(.bottom, 14)
        }
    }

    private func episodeCard(_ ep: EpisodeItem, roomTitle: String?) -> some View {
        let expanded = vm.expandedEpisodeIds.contains(ep.episodeId)
        let isOpen = ep.status == "open"
        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Text(isOpen ? "진행 중" : "정리됨")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(isOpen ? SikiColor.warning : SikiColor.sage)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .background(isOpen ? SikiColor.warningBg : SikiColor.sageBg)
                    .clipShape(Capsule())

                if let rTitle = roomTitle {
                    Text(rTitle)
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(SikiColor.slate)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(SikiColor.slateBg)
                        .clipShape(Capsule())
                }

                if ep.continuityAction == "continue" {
                    Text("직전 대화 이어짐")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(SikiColor.vermilion)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(SikiColor.vermilionSoft)
                        .clipShape(Capsule())
                }

                Spacer()
                Text("조각 \(ep.transcriptIds.count)개 · \(shortTimestamp(ep.endedAt))")
                    .font(.system(size: 10.5))
                    .foregroundStyle(SikiColor.inkMuted)
            }

            Text(ep.title.isEmpty ? "(진행 중인 대화)" : ep.title)
                .font(.system(size: 13.5, weight: .bold))
                .foregroundStyle(SikiColor.ink)

            if !ep.summary.isEmpty {
                Text(ep.summary)
                    .font(.system(size: 12))
                    .foregroundStyle(SikiColor.inkSecondary)
                    .lineSpacing(2)
            }

            HStack(spacing: 10) {
                Button(expanded ? "원문 접기" : "전체 대화 원문 보기") {
                    Task {
                        await vm.toggleEpisodeExpansion(
                            client: manager.palaceClient,
                            episodeId: ep.episodeId
                        )
                    }
                }
                .buttonStyle(.plain)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(SikiColor.slate)

                let isPlayingEp = vm.playingEpisodeId == ep.episodeId
                Button {
                    Task {
                        await vm.togglePlayEpisode(
                            client: manager.palaceClient,
                            episodeId: ep.episodeId
                        )
                    }
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: isPlayingEp ? "stop.fill" : "play.fill")
                            .font(.system(size: 9.5))
                        Text(isPlayingEp ? "재생 정지" : "전체 이어 듣기")
                            .font(.system(size: 11, weight: .semibold))
                    }
                    .foregroundStyle(isPlayingEp ? Color.white : SikiColor.vermilion)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 3)
                    .background(isPlayingEp ? SikiColor.vermilion : SikiColor.vermilionSoft)
                    .clipShape(Capsule())
                }
                .buttonStyle(.plain)
            }

            if expanded {
                let isEditingThisEp = vm.editingEpisodeId == ep.episodeId
                if isEditingThisEp {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("✏️ 기억 궁전 정리 수정 (저장 시 바뀐 단어를 자동 학습)")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(SikiColor.vermilion)
                        TextField("대화 제목", text: $vm.editingEpisodeTitle)
                            .textFieldStyle(.roundedBorder)
                            .font(.system(size: 12.5, weight: .semibold))
                        TextField("요약", text: $vm.editingEpisodeSummary)
                            .textFieldStyle(.roundedBorder)
                            .font(.system(size: 12))
                        TextEditor(text: $vm.editingEpisodePolished)
                            .font(.system(size: 12.5))
                            .frame(minHeight: 84)
                            .padding(4)
                            .background(SikiColor.paper)
                            .overlay(RoundedRectangle(cornerRadius: 8).stroke(SikiColor.vermilionHalo, lineWidth: 1))
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                        HStack(spacing: 8) {
                            Button("저장 · 단어 자동 튜닝") {
                                Task {
                                    await vm.saveEpisodeEdit(
                                        client: manager.palaceClient,
                                        episodeId: ep.episodeId
                                    )
                                }
                            }
                            .buttonStyle(.plain)
                            .font(.system(size: 11.5, weight: .semibold))
                            .foregroundStyle(Color.white)
                            .padding(.horizontal, 11)
                            .padding(.vertical, 5)
                            .background(SikiColor.vermilion)
                            .clipShape(Capsule())
                            Button("취소") {
                                vm.editingEpisodeId = nil
                            }
                            .buttonStyle(.plain)
                            .font(.system(size: 11.5))
                            .foregroundStyle(SikiColor.inkMuted)
                        }
                    }
                    .padding(10)
                    .background(SikiColor.vermilionSoft.opacity(0.35))
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(SikiColor.vermilionHalo, lineWidth: 1))
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                } else {
                    let polished = (ep.polishedText ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text("✨ 문맥 다듬기 본문")
                                .font(.system(size: 10.5, weight: .semibold))
                                .foregroundStyle(SikiColor.vermilion)
                            Spacer()
                            Button("수정 · 자동 튜닝") {
                                vm.editingEpisodeId = ep.episodeId
                                vm.editingEpisodeTitle = ep.title
                                vm.editingEpisodeSummary = ep.summary
                                vm.editingEpisodePolished = polished.isEmpty ? ep.combinedText : polished
                            }
                            .buttonStyle(.plain)
                            .font(.system(size: 10.5, weight: .semibold))
                            .foregroundStyle(SikiColor.slate)
                        }
                        if !polished.isEmpty {
                            Text(polished)
                                .font(.system(size: 12.5))
                                .foregroundStyle(SikiColor.ink)
                                .lineSpacing(3)
                                .textSelection(.enabled)
                        }
                    }
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(SikiColor.vermilionSoft.opacity(0.45))
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(SikiColor.vermilionHalo, lineWidth: 1))
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                }

                if let detail = vm.episodeDetails[ep.episodeId], !detail.transcripts.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(detail.transcripts) { tr in
                            let playingThis = vm.playingChunkId == tr.chunkId
                            let loadingThis = vm.loadingAudioChunkId == tr.chunkId
                            HStack(alignment: .top, spacing: 8) {
                                Button {
                                    Task {
                                        await vm.togglePlayChunk(
                                            client: manager.palaceClient,
                                            chunkId: tr.chunkId
                                        )
                                    }
                                } label: {
                                    Image(
                                        systemName: loadingThis
                                            ? "ellipsis"
                                            : (playingThis ? "stop.circle.fill" : "play.circle.fill")
                                    )
                                    .font(.system(size: 16))
                                    .foregroundStyle(playingThis ? SikiColor.vermilion : SikiColor.slate)
                                }
                                .buttonStyle(.plain)
                                .help(playingThis ? "정지" : "이 조각 녹음 듣기")

                                VStack(alignment: .leading, spacing: 2) {
                                    transcriptBodyView(tr)
                                    Text("\(tr.hasSelfSpeech ? "내 목소리" : "주변/타인") · \(tr.kind) · \(shortTimestamp(tr.createdAt))")
                                        .font(.system(size: 10))
                                        .foregroundStyle(SikiColor.inkMuted)
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                            }
                            .padding(8)
                            .background(playingThis ? SikiColor.vermilionSoft.opacity(0.6) : SikiColor.paper)
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                        }
                    }
                } else {
                    Text(ep.combinedText)
                        .font(.system(size: 12))
                        .foregroundStyle(SikiColor.ink)
                        .padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(SikiColor.paper)
                        .clipShape(RoundedRectangle(cornerRadius: 8))
                        .textSelection(.enabled)
                }
            }
        }
    }

    @ViewBuilder
    private func transcriptBodyView(_ tr: TranscriptItemModel) -> some View {
        let segs = (tr.segments ?? []).filter { !$0.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        let uniqueSpeakers = Set(segs.map(\.speakerId))
        if uniqueSpeakers.count >= 2 {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(segs.enumerated()), id: \.offset) { _, seg in
                    HStack(alignment: .top, spacing: 6) {
                        Text(seg.isSelf ? "나" : "상대방")
                            .font(.system(size: 10, weight: .bold))
                            .foregroundStyle(seg.isSelf ? SikiColor.sage : SikiColor.slate)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 1.5)
                            .background(seg.isSelf ? SikiColor.sageBg : SikiColor.slateBg)
                            .clipShape(Capsule())
                        Text(seg.text)
                            .font(.system(size: 12.5))
                            .foregroundStyle(SikiColor.ink)
                            .textSelection(.enabled)
                    }
                }
            }
        } else {
            Text(tr.fullText)
                .font(.system(size: 12.5))
                .foregroundStyle(SikiColor.ink)
                .textSelection(.enabled)
        }
    }

    // MARK: - Transcripts & Speech Memory Tuning View

    private var transcriptsView: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 10) {
                if let mem = vm.speechMemory {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text("고유명사 · 인물 사전 & 음성 메모리")
                                .font(.system(size: 13, weight: .semibold))
                                .foregroundStyle(SikiColor.ink)
                            Spacer()
                            Text("교정 \(mem.totalCorrections)회 · 성문 \(Int(mem.selfVoiceSeconds))초")
                                .font(.system(size: 11))
                                .foregroundStyle(SikiColor.inkMuted)
                            Button(vm.isAddingGlossary ? "닫기" : "+ 인물·고유명사 추가") {
                                vm.isAddingGlossary.toggle()
                            }
                            .buttonStyle(.plain)
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(Color.white)
                            .padding(.horizontal, 9)
                            .padding(.vertical, 4)
                            .background(SikiColor.vermilion)
                            .clipShape(Capsule())
                        }

                        if vm.isAddingGlossary {
                            VStack(alignment: .leading, spacing: 7) {
                                HStack(spacing: 8) {
                                    Picker("분류", selection: $vm.newGlossaryCategory) {
                                        Text("가족").tag("가족")
                                        Text("반려동물").tag("반려동물")
                                        Text("친구").tag("친구")
                                        Text("직장").tag("직장")
                                        Text("장소").tag("장소")
                                        Text("용어").tag("용어")
                                    }
                                    .labelsHidden()
                                    .frame(width: 96)

                                    TextField("이름/단어 (예: 제법이)", text: $vm.newGlossaryTerm)
                                        .textFieldStyle(.roundedBorder)
                                        .font(.system(size: 12))

                                    TextField("관계/설명 (예: 우리집 강아지)", text: $vm.newGlossaryDescription)
                                        .textFieldStyle(.roundedBorder)
                                        .font(.system(size: 12))
                                }

                                HStack(spacing: 8) {
                                    TextField("별명·호칭 (쉼표 구분, 예: 제법, 댕댕이)", text: $vm.newGlossaryAliases)
                                        .textFieldStyle(.roundedBorder)
                                        .font(.system(size: 12))

                                    Button("등록") {
                                        Task { await vm.saveNewGlossaryTerm(client: manager.palaceClient) }
                                    }
                                    .buttonStyle(.plain)
                                    .font(.system(size: 11.5, weight: .semibold))
                                    .foregroundStyle(Color.white)
                                    .padding(.horizontal, 12)
                                    .padding(.vertical, 5)
                                    .background(SikiColor.ink)
                                    .clipShape(Capsule())
                                }
                            }
                            .padding(10)
                            .background(SikiColor.paper)
                            .overlay(RoundedRectangle(cornerRadius: 8).stroke(SikiColor.border, lineWidth: 1))
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                        }

                        if mem.terms.isEmpty {
                            Text("가족·강아지·친구·동료 이름이나 자주 틀리는 단어를 등록해 두면 전사와 문맥 다듬기 정확도가 크게 올라갑니다.")
                                .font(.system(size: 11.5))
                                .foregroundStyle(SikiColor.inkMuted)
                        } else {
                            ScrollView(.horizontal, showsIndicators: false) {
                                HStack(spacing: 6) {
                                    ForEach(mem.terms) { term in
                                        let cat = (term.category ?? "").trimmingCharacters(in: .whitespaces)
                                        let desc = (term.description ?? "").trimmingCharacters(in: .whitespaces)
                                        let prefix = term.confusedForms.isEmpty
                                            ? ""
                                            : "\(term.confusedForms.joined(separator: "/")) → "
                                        HStack(spacing: 4) {
                                            if !cat.isEmpty {
                                                Text(cat)
                                                    .font(.system(size: 9.5, weight: .bold))
                                                    .foregroundStyle(SikiColor.vermilion)
                                                    .padding(.horizontal, 5)
                                                    .padding(.vertical, 1)
                                                    .background(SikiColor.vermilionSoft)
                                                    .clipShape(Capsule())
                                            }
                                            Text("\(prefix)\(term.term)\(desc.isEmpty ? "" : " (\(desc))")")
                                                .font(.system(size: 11, weight: .medium))
                                                .foregroundStyle(SikiColor.ink)
                                            Button {
                                                Task {
                                                    await vm.deleteGlossaryTerm(
                                                        client: manager.palaceClient,
                                                        term: term.term
                                                    )
                                                }
                                            } label: {
                                                Image(systemName: "xmark")
                                                    .font(.system(size: 8.5, weight: .bold))
                                                    .foregroundStyle(SikiColor.inkMuted)
                                            }
                                            .buttonStyle(.plain)
                                            .help("삭제")
                                        }
                                        .padding(.horizontal, 9)
                                        .padding(.vertical, 4)
                                        .background(SikiColor.subtle)
                                        .clipShape(Capsule())
                                    }
                                }
                            }
                        }
                    }
                    .sikiCard(padding: 13)
                }

                ForEach(vm.transcripts) { row in
                    let tr = row.transcript
                    let editing = vm.editingTranscriptId == tr.transcriptId
                    VStack(alignment: .leading, spacing: 7) {
                        HStack(spacing: 6) {
                            Text(tr.hasSelfSpeech ? "내 목소리" : "주변/타인")
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(tr.hasSelfSpeech ? SikiColor.sage : SikiColor.warning)
                                .padding(.horizontal, 7)
                                .padding(.vertical, 2)
                                .background(tr.hasSelfSpeech ? SikiColor.sageBg : SikiColor.warningBg)
                                .clipShape(Capsule())
                            Text("\(tr.kind) · \(tr.sttEngine)")
                                .font(.system(size: 10.5))
                                .foregroundStyle(SikiColor.inkMuted)
                            Spacer()
                            Text(shortTimestamp(tr.createdAt))
                                .font(.system(size: 10.5))
                                .foregroundStyle(SikiColor.inkMuted)
                        }

                        if editing {
                            TextEditor(text: $vm.editingTranscriptText)
                                .font(.system(size: 12.5))
                                .frame(minHeight: 68)
                                .padding(4)
                                .background(SikiColor.paper)
                                .overlay(RoundedRectangle(cornerRadius: 8).stroke(SikiColor.vermilionHalo, lineWidth: 1))
                                .clipShape(RoundedRectangle(cornerRadius: 8))

                            HStack(spacing: 8) {
                                Button("고쳐서 기억시키기") {
                                    Task {
                                        await vm.saveTranscriptCalibration(
                                            client: manager.palaceClient,
                                            transcriptId: tr.transcriptId,
                                            correctedText: vm.editingTranscriptText,
                                            isSelfConfirmed: nil
                                        )
                                    }
                                }
                                .buttonStyle(.plain)
                                .font(.system(size: 11.5, weight: .semibold))
                                .foregroundStyle(Color.white)
                                .padding(.horizontal, 11)
                                .padding(.vertical, 5)
                                .background(SikiColor.vermilion)
                                .clipShape(Capsule())

                                Button("취소") {
                                    vm.editingTranscriptId = nil
                                }
                                .buttonStyle(.plain)
                                .font(.system(size: 11.5))
                                .foregroundStyle(SikiColor.inkMuted)
                            }
                        } else {
                            transcriptBodyView(tr)

                            HStack(spacing: 10) {
                                let isPlaying = vm.playingChunkId == tr.chunkId
                                let isLoadingAudio = vm.loadingAudioChunkId == tr.chunkId
                                Button {
                                    Task {
                                        await vm.togglePlayChunk(
                                            client: manager.palaceClient,
                                            chunkId: tr.chunkId
                                        )
                                    }
                                } label: {
                                    HStack(spacing: 4) {
                                        Image(
                                            systemName: isLoadingAudio
                                                ? "ellipsis"
                                                : (isPlaying ? "stop.fill" : "play.fill")
                                        )
                                        .font(.system(size: 9.5))
                                        Text(isLoadingAudio ? "불러오는 중" : (isPlaying ? "정지" : "녹음 듣기"))
                                            .font(.system(size: 11, weight: .semibold))
                                    }
                                    .foregroundStyle(isPlaying ? Color.white : SikiColor.vermilion)
                                    .padding(.horizontal, 9)
                                    .padding(.vertical, 4)
                                    .background(isPlaying ? SikiColor.vermilion : SikiColor.vermilionSoft)
                                    .clipShape(Capsule())
                                }
                                .buttonStyle(.plain)
                                .disabled(isLoadingAudio)

                                Button("고치기") {
                                    vm.editingTranscriptId = tr.transcriptId
                                    vm.editingTranscriptText = tr.fullText
                                }
                                .buttonStyle(.plain)
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(SikiColor.inkSecondary)

                                Button("다시 받아쓰기") {
                                    Task {
                                        await vm.retranscribe(
                                            client: manager.palaceClient,
                                            transcriptId: tr.transcriptId
                                        )
                                    }
                                }
                                .buttonStyle(.plain)
                                .font(.system(size: 11, weight: .medium))
                                .foregroundStyle(SikiColor.slate)

                                Button(tr.hasSelfSpeech ? "남의 목소리" : "내 목소리 맞음") {
                                    Task {
                                        await vm.saveTranscriptCalibration(
                                            client: manager.palaceClient,
                                            transcriptId: tr.transcriptId,
                                            correctedText: nil,
                                            isSelfConfirmed: !tr.hasSelfSpeech
                                        )
                                    }
                                }
                                .buttonStyle(.plain)
                                .font(.system(size: 11, weight: .medium))
                                .foregroundStyle(SikiColor.inkMuted)
                            }
                        }
                    }
                    .sikiCard(padding: 13)
                }
            }
            .padding(.horizontal, 20)
            .padding(.bottom, 14)
        }
    }
}
