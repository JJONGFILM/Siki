import SikiDesktopCore
import SwiftUI

private let glossaryCategories: [String] = ["가족", "반려동물", "친구", "직장", "장소", "용어", "기타"]

@MainActor
final class SikiGlossaryViewModel: ObservableObject {
    @Published var terms: [SpeechMemoryTermItem] = []
    @Published var totalCorrections: Int = 0
    @Published var selfVoiceSeconds: Double = 0
    @Published var isLoading: Bool = false
    @Published var isSaving: Bool = false
    @Published var errorMessage: String?
    @Published var toastMessage: String?

    @Published var searchQuery: String = ""
    @Published var filterCategory: String = "전체"

    @Published var editingOriginalTerm: String?
    @Published var termInput: String = ""
    @Published var categoryInput: String = "가족"
    @Published var descriptionInput: String = ""
    @Published var aliasesInput: String = ""
    @Published var confusedInput: String = ""

    var manualEntries: [SpeechMemoryTermItem] {
        filteredTerms.filter { item in
            item.source == "manual"
                || !(item.category ?? "").trimmingCharacters(in: .whitespaces).isEmpty
                || !(item.description ?? "").trimmingCharacters(in: .whitespaces).isEmpty
        }
    }

    var learnedEntries: [SpeechMemoryTermItem] {
        let manualIds = Set(manualEntries.map(\.term))
        return filteredTerms.filter { !manualIds.contains($0.term) }
    }

    private var filteredTerms: [SpeechMemoryTermItem] {
        let q = searchQuery.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return terms.filter { item in
            if filterCategory != "전체" {
                let cat = (item.category ?? "").trimmingCharacters(in: .whitespaces)
                if cat != filterCategory { return false }
            }
            if q.isEmpty { return true }
            let haystack = [
                item.term,
                item.category ?? "",
                item.description ?? "",
                (item.aliases ?? []).joined(separator: " "),
                item.confusedForms.joined(separator: " "),
            ]
            .joined(separator: " ")
            .lowercased()
            return haystack.contains(q)
        }
    }

    func load(client: SikiMemoryPalaceClient) async {
        isLoading = true
        errorMessage = nil
        defer { isLoading = false }
        do {
            let overview = try await client.fetchSpeechMemory(limit: 150)
            terms = overview.terms
            totalCorrections = overview.totalCorrections
            selfVoiceSeconds = overview.selfVoiceSeconds
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func startEditing(_ item: SpeechMemoryTermItem) {
        editingOriginalTerm = item.term
        termInput = item.term
        let cat = (item.category ?? "").trimmingCharacters(in: .whitespaces)
        categoryInput = glossaryCategories.contains(cat) ? cat : "용어"
        descriptionInput = item.description ?? ""
        aliasesInput = (item.aliases ?? []).joined(separator: ", ")
        confusedInput = item.confusedForms.joined(separator: ", ")
    }

    func resetForm() {
        editingOriginalTerm = nil
        termInput = ""
        categoryInput = "가족"
        descriptionInput = ""
        aliasesInput = ""
        confusedInput = ""
    }

    func save(client: SikiMemoryPalaceClient) async {
        let cleanTerm = termInput.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanTerm.isEmpty else {
            errorMessage = "이름 또는 고유명사를 입력해 주세요."
            return
        }
        isSaving = true
        errorMessage = nil
        defer { isSaving = false }

        let aliases = parseCommaList(aliasesInput)
        let confused = parseCommaList(confusedInput)
        let desc = descriptionInput.trimmingCharacters(in: .whitespacesAndNewlines)

        do {
            if let old = editingOriginalTerm, old != cleanTerm {
                try? await client.deleteGlossaryTerm(term: old)
            }
            _ = try await client.upsertGlossaryTerm(
                term: cleanTerm,
                category: categoryInput,
                description: desc,
                aliases: aliases,
                confusedForms: confused
            )
            let wasEditing = editingOriginalTerm != nil
            resetForm()
            showToast(
                wasEditing
                    ? "'\(cleanTerm)' 정보를 수정했어요."
                    : "'\(cleanTerm)'을 등록했어요. 다음 전사와 문맥 다듬기부터 바로 반영됩니다."
            )
            await load(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func delete(client: SikiMemoryPalaceClient, term: String) async {
        errorMessage = nil
        do {
            try await client.deleteGlossaryTerm(term: term)
            if editingOriginalTerm == term {
                resetForm()
            }
            showToast("'\(term)' 항목을 삭제했어요.")
            await load(client: client)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func parseCommaList(_ raw: String) -> [String] {
        raw.split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
    }

    private func showToast(_ text: String) {
        toastMessage = text
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.8) { [weak self] in
            if self?.toastMessage == text { self?.toastMessage = nil }
        }
    }
}

struct SikiGlossaryView: View {
    @ObservedObject var manager: SikiServerManager
    @StateObject private var vm = SikiGlossaryViewModel()

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                // Header
                HStack(alignment: .top) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text("고유명사 · 인물 사전")
                            .font(.system(size: 16, weight: .bold))
                            .foregroundStyle(SikiColor.ink)
                        Text("가족·반려동물·친구·동료 이름과 관계를 등록해 두면 전사와 Claude 문맥 다듬기 정확도가 크게 올라갑니다.")
                            .font(.system(size: 11.5))
                            .foregroundStyle(SikiColor.inkMuted)
                    }
                    Spacer()
                    Button {
                        Task { await vm.load(client: manager.palaceClient) }
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "arrow.clockwise")
                                .font(.system(size: 10.5))
                            Text("새로고침")
                                .font(.system(size: 11, weight: .medium))
                        }
                        .foregroundStyle(SikiColor.inkSecondary)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(SikiColor.subtle)
                        .clipShape(Capsule())
                    }
                    .buttonStyle(.plain)
                }

                if let err = vm.errorMessage {
                    HStack(spacing: 6) {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .foregroundStyle(SikiColor.warning)
                        Text(err)
                            .font(.system(size: 11.5))
                            .foregroundStyle(SikiColor.ink)
                        Spacer()
                    }
                    .padding(10)
                    .background(SikiColor.warningBg)
                    .clipShape(RoundedRectangle(cornerRadius: 9))
                }

                if let toast = vm.toastMessage {
                    Text(toast)
                        .font(.system(size: 11.5, weight: .semibold))
                        .foregroundStyle(SikiColor.sage)
                }

                if !manager.health.online {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Siki 서버가 중지되어 있어요")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(SikiColor.ink)
                        Text("서버를 실행하면 등록된 고유명사 사전을 불러오고 수정할 수 있습니다.")
                            .font(.system(size: 11.5))
                            .foregroundStyle(SikiColor.inkMuted)
                    }
                    .sikiCard(padding: 14)
                } else {
                    editorCard
                    filterBar
                    manualListCard
                    learnedListCard
                }
            }
            .padding(20)
        }
        .task {
            if manager.health.online {
                await vm.load(client: manager.palaceClient)
            }
        }
        .onChange(of: manager.health.online) { _, isOnline in
            if isOnline {
                Task { await vm.load(client: manager.palaceClient) }
            }
        }
    }

    private var editorCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(vm.editingOriginalTerm == nil ? "새 고유명사 · 인물 등록" : "'\(vm.editingOriginalTerm ?? "")' 수정 중")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(vm.editingOriginalTerm == nil ? SikiColor.ink : SikiColor.vermilion)
                Spacer()
                if vm.editingOriginalTerm != nil {
                    Button("수정 취소") {
                        vm.resetForm()
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(SikiColor.inkMuted)
                }
            }

            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("분류")
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(SikiColor.inkSecondary)
                    Picker("분류", selection: $vm.categoryInput) {
                        ForEach(glossaryCategories, id: \.self) { cat in
                            Text(cat).tag(cat)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 105)
                }

                VStack(alignment: .leading, spacing: 3) {
                    Text("이름 / 고유명사")
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(SikiColor.inkSecondary)
                    TextField("예: 서빈이, 제법이, 박수지", text: $vm.termInput)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(size: 12.5))
                }

                VStack(alignment: .leading, spacing: 3) {
                    Text("관계 / 설명")
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(SikiColor.inkSecondary)
                    TextField("예: 우리집 아기, 우리집 강아지, 배우자", text: $vm.descriptionInput)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(size: 12.5))
                }
            }

            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("별명 · 호칭 (쉼표 구분)")
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(SikiColor.inkSecondary)
                    TextField("예: 서빈, 수지, 하용, 하용이", text: $vm.aliasesInput)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(size: 12))
                }

                VStack(alignment: .leading, spacing: 3) {
                    Text("자주 오인식되는 말 (선택, 쉼표 구분)")
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(SikiColor.inkSecondary)
                    TextField("예: 서민이, 재법이, 소지", text: $vm.confusedInput)
                        .textFieldStyle(.roundedBorder)
                        .font(.system(size: 12))
                }

                VStack(alignment: .leading, spacing: 3) {
                    Text(" ")
                        .font(.system(size: 10.5))
                    Button {
                        Task { await vm.save(client: manager.palaceClient) }
                    } label: {
                        Text(vm.isSaving ? "저장 중..." : (vm.editingOriginalTerm == nil ? "+ 등록" : "수정 저장"))
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(Color.white)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 6)
                            .background(SikiColor.vermilion)
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                    }
                    .buttonStyle(.plain)
                    .disabled(vm.isSaving || vm.termInput.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
        }
        .sikiCard(padding: 14)
    }

    private var filterBar: some View {
        HStack(spacing: 8) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 5) {
                    ForEach(["전체"] + glossaryCategories, id: \.self) { cat in
                        let selected = vm.filterCategory == cat
                        Button(cat) {
                            vm.filterCategory = cat
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11, weight: selected ? .semibold : .medium))
                        .foregroundStyle(selected ? Color.white : SikiColor.inkSecondary)
                        .padding(.horizontal, 9)
                        .padding(.vertical, 4)
                        .background(selected ? SikiColor.ink : SikiColor.subtle)
                        .clipShape(Capsule())
                    }
                }
            }

            HStack(spacing: 5) {
                Image(systemName: "magnifyingglass")
                    .font(.system(size: 11))
                    .foregroundStyle(SikiColor.inkMuted)
                TextField("이름·별명 검색", text: $vm.searchQuery)
                    .textFieldStyle(.plain)
                    .font(.system(size: 12))
                    .frame(width: 140)
                if !vm.searchQuery.isEmpty {
                    Button {
                        vm.searchQuery = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .font(.system(size: 11))
                            .foregroundStyle(SikiColor.inkMuted)
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.horizontal, 9)
            .padding(.vertical, 5)
            .background(SikiColor.paper)
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(SikiColor.border, lineWidth: 1))
            .clipShape(RoundedRectangle(cornerRadius: 8))
        }
    }

    private var manualListCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("등록된 인물 · 고유명사 (\(vm.manualEntries.count))")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(SikiColor.ink)
                Spacer()
                Text("전사 customVocabulary & Claude 5.5에 우선 주입")
                    .font(.system(size: 10.5))
                    .foregroundStyle(SikiColor.inkMuted)
            }

            if vm.manualEntries.isEmpty {
                Text("등록된 고유명사가 없습니다. 위 입력란에서 가족·강아지·친구·회사 이름을 추가해 보세요.")
                    .font(.system(size: 12))
                    .foregroundStyle(SikiColor.inkMuted)
                    .padding(.vertical, 8)
            } else {
                ForEach(vm.manualEntries) { item in
                    glossaryRow(item)
                }
            }
        }
        .sikiCard(padding: 14)
    }

    private var learnedListCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("대화 수정으로 자동 학습된 단어 (\(vm.learnedEntries.count))")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(SikiColor.ink)
                Spacer()
                Text("누적 교정 \(vm.totalCorrections)회 · 성문 \(Int(vm.selfVoiceSeconds))초")
                    .font(.system(size: 10.5))
                    .foregroundStyle(SikiColor.inkMuted)
            }

            if vm.learnedEntries.isEmpty {
                Text("전사나 기억 궁전 본문을 고쳐 저장하면 바뀐 단어쌍이 이곳에 자동으로 쌓입니다.")
                    .font(.system(size: 11.5))
                    .foregroundStyle(SikiColor.inkMuted)
                    .padding(.vertical, 6)
            } else {
                ForEach(vm.learnedEntries) { item in
                    glossaryRow(item)
                }
            }
        }
        .sikiCard(padding: 14)
    }

    private func glossaryRow(_ item: SpeechMemoryTermItem) -> some View {
        let cat = (item.category ?? "").trimmingCharacters(in: .whitespaces)
        let desc = (item.description ?? "").trimmingCharacters(in: .whitespaces)
        let aliases = (item.aliases ?? []).filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }
        let isEditing = vm.editingOriginalTerm == item.term

        return HStack(alignment: .center, spacing: 10) {
            if !cat.isEmpty {
                Text(cat)
                    .font(.system(size: 10, weight: .bold))
                    .foregroundStyle(SikiColor.vermilion)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2.5)
                    .background(SikiColor.vermilionSoft)
                    .clipShape(Capsule())
            } else {
                Text("자동학습")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(SikiColor.slate)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2.5)
                    .background(SikiColor.slateBg)
                    .clipShape(Capsule())
            }

            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(item.term)
                        .font(.system(size: 13, weight: .bold))
                        .foregroundStyle(SikiColor.ink)
                    if !desc.isEmpty {
                        Text(desc)
                            .font(.system(size: 12))
                            .foregroundStyle(SikiColor.inkSecondary)
                    }
                }

                let metaParts: [String] = [
                    aliases.isEmpty ? nil : "별명: \(aliases.joined(separator: ", "))",
                    item.confusedForms.isEmpty ? nil : "오인식 참고: \(item.confusedForms.joined(separator: ", "))",
                ].compactMap { $0 }

                if !metaParts.isEmpty {
                    Text(metaParts.joined(separator: "  ·  "))
                        .font(.system(size: 11))
                        .foregroundStyle(SikiColor.inkMuted)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            Button {
                vm.startEditing(item)
            } label: {
                HStack(spacing: 3) {
                    Image(systemName: "pencil")
                        .font(.system(size: 10))
                    Text("수정")
                        .font(.system(size: 11, weight: .semibold))
                }
                .foregroundStyle(SikiColor.slate)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(SikiColor.slateBg)
                .clipShape(Capsule())
            }
            .buttonStyle(.plain)

            Button {
                Task { await vm.delete(client: manager.palaceClient, term: item.term) }
            } label: {
                Image(systemName: "trash")
                    .font(.system(size: 11))
                    .foregroundStyle(SikiColor.inkMuted)
                    .padding(5)
            }
            .buttonStyle(.plain)
            .help("삭제")
        }
        .padding(10)
        .background(isEditing ? SikiColor.vermilionSoft.opacity(0.45) : SikiColor.paper)
        .overlay(
            RoundedRectangle(cornerRadius: 9)
                .stroke(isEditing ? SikiColor.vermilionHalo : SikiColor.border, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 9))
    }
}
