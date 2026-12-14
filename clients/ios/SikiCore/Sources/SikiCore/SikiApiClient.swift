import Foundation

public enum SikiApiError: Error, LocalizedError {
    case invalidUrl
    case httpError(Int, String)
    case invalidPayload

    public var errorDescription: String? {
        switch self {
        case .invalidUrl: return "서버 주소가 올바르지 않아요."
        case .httpError(let code, let body): return "서버 오류 (HTTP \(code)): \(body.prefix(120))"
        case .invalidPayload: return "서버 응답을 해석할 수 없어요."
        }
    }
}

public final class SikiApiClient {
    private let configProvider: () -> SikiClientConfig
    private let session: URLSession

    public init(
        configProvider: @escaping () -> SikiClientConfig,
        session: URLSession = .shared
    ) {
        self.configProvider = configProvider
        self.session = session
    }

    public func checkHealth() async throws -> Bool {
        let cfg = configProvider()
        guard let url = URL(string: "\(cfg.serverUrl)/health") else { throw SikiApiError.invalidUrl }
        var req = URLRequest(url: url, timeoutInterval: 6)
        req.httpMethod = "GET"
        let (_, resp) = try await session.data(for: req)
        return (resp as? HTTPURLResponse)?.statusCode == 200
    }

    public func uploadChunk(item: QueuedAudioChunk, audioData: Data) async throws {
        let cfg = configProvider()
        guard let url = URL(string: "\(cfg.serverUrl)/v1/chunks/upload") else { throw SikiApiError.invalidUrl }
        let boundary = "SikiBoundary-\(UUID().uuidString)"
        var body = Data()

        appendFormField(&body, boundary: boundary, name: "session_id", value: item.sessionId)
        appendFormField(&body, boundary: boundary, name: "client_chunk_id", value: item.clientChunkId)
        appendFormField(&body, boundary: boundary, name: "device_type", value: "ios_phone")
        appendFormField(&body, boundary: boundary, name: "started_at", value: item.startedAtIso)
        appendFormField(&body, boundary: boundary, name: "ended_at", value: item.endedAtIso)
        appendFormField(&body, boundary: boundary, name: "duration_seconds", value: String(format: "%.2f", item.durationSeconds))
        appendFormFile(&body, boundary: boundary, name: "audio", filename: item.fileName, mimeType: "audio/wav", fileData: audioData)
        body.append("--\(boundary)--\r\n".data(using: .utf8)!)

        var req = URLRequest(url: url, timeoutInterval: 45)
        req.httpMethod = "POST"
        req.setValue(cfg.apiKey, forHTTPHeaderField: "X-API-Key")
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body

        let (data, resp) = try await session.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200...299).contains(code) else {
            throw SikiApiError.httpError(code, String(data: data, encoding: .utf8) ?? "")
        }
    }

    public func enrollSelfVoice(wavData: Data, label: String = "나 (iPhone)") async throws {
        let cfg = configProvider()
        guard let url = URL(string: "\(cfg.serverUrl)/v1/voice-profile/enroll") else { throw SikiApiError.invalidUrl }
        let boundary = "SikiBoundary-\(UUID().uuidString)"
        var body = Data()

        appendFormField(&body, boundary: boundary, name: "label", value: label)
        appendFormField(&body, boundary: boundary, name: "is_self", value: "true")
        appendFormField(&body, boundary: boundary, name: "device_type", value: "ios_phone")
        appendFormFile(&body, boundary: boundary, name: "audio", filename: "self_enrollment.wav", mimeType: "audio/wav", fileData: wavData)
        body.append("--\(boundary)--\r\n".data(using: .utf8)!)

        var req = URLRequest(url: url, timeoutInterval: 60)
        req.httpMethod = "POST"
        req.setValue(cfg.apiKey, forHTTPHeaderField: "X-API-Key")
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body

        let (data, resp) = try await session.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200...299).contains(code) else {
            throw SikiApiError.httpError(code, String(data: data, encoding: .utf8) ?? "")
        }
    }

    public func fetchRecentTranscripts(limit: Int = 25) async throws -> [TranscriptCardItem] {
        let cfg = configProvider()
        guard let url = URL(string: "\(cfg.serverUrl)/v1/transcripts?limit=\(limit)") else { throw SikiApiError.invalidUrl }
        var req = URLRequest(url: url, timeoutInterval: 15)
        req.setValue(cfg.apiKey, forHTTPHeaderField: "X-API-Key")

        let (data, resp) = try await session.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200 else {
            throw SikiApiError.httpError(code, String(data: data, encoding: .utf8) ?? "")
        }
        guard let root = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let rawItems = root["items"] as? [[String: Any]] else {
            throw SikiApiError.invalidPayload
        }

        return rawItems.compactMap { entry in
            guard let tr = entry["transcript"] as? [String: Any],
                  let tid = tr["transcript_id"] as? String else { return nil }
            let analysis = entry["analysis"] as? [String: Any]
            let schedules = (analysis?["schedule_items"] as? [[String: Any]] ?? [])
                .compactMap { $0["title"] as? String }
                .filter { !$0.isEmpty }
            let tasks = (analysis?["task_items"] as? [[String: Any]] ?? [])
                .compactMap { $0["title"] as? String }
                .filter { !$0.isEmpty }

            let rawSegs = tr["segments"] as? [[String: Any]] ?? []
            let segments: [TranscriptSegmentItem] = rawSegs.enumerated().compactMap { idx, seg in
                let txt = ((seg["text"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                guard !txt.isEmpty else { return nil }
                return TranscriptSegmentItem(
                    id: "\(tid)_\(idx)",
                    speakerId: (seg["speaker_id"] as? String) ?? "speaker_0",
                    isSelf: (seg["is_self"] as? Bool) ?? false,
                    text: txt,
                    startMs: (seg["start_ms"] as? Int) ?? 0,
                    endMs: (seg["end_ms"] as? Int) ?? 0
                )
            }

            return TranscriptCardItem(
                transcriptId: tid,
                chunkId: (tr["chunk_id"] as? String) ?? "",
                kind: (tr["kind"] as? String) ?? "conversation",
                hasSelfSpeech: (tr["has_self_speech"] as? Bool) ?? false,
                fullText: (tr["full_text"] as? String) ?? "",
                summary: (analysis?["summary"] as? String) ?? "",
                scheduleTitles: schedules,
                taskTitles: tasks,
                createdAt: (tr["created_at"] as? String) ?? "",
                segments: segments
            )
        }
    }

    public func fetchSpeechMemory(limit: Int = 20) async throws -> SpeechMemorySnapshot {
        let cfg = configProvider()
        guard let url = URL(string: "\(cfg.serverUrl)/v1/memory/speech?limit=\(limit)") else { throw SikiApiError.invalidUrl }
        var req = URLRequest(url: url, timeoutInterval: 10)
        req.setValue(cfg.apiKey, forHTTPHeaderField: "X-API-Key")

        let (data, resp) = try await session.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200 else {
            throw SikiApiError.httpError(code, String(data: data, encoding: .utf8) ?? "")
        }
        guard let root = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw SikiApiError.invalidPayload
        }

        let rawTerms = root["terms"] as? [[String: Any]] ?? []
        let terms = rawTerms.compactMap { entry -> String? in
            guard let term = entry["term"] as? String, !term.isEmpty else { return nil }
            let confused = (entry["confused_forms"] as? [String])?.first
            return confused.map { "\($0) → \(term)" } ?? term
        }

        return SpeechMemorySnapshot(
            totalCorrections: (root["total_corrections"] as? Int) ?? 0,
            groundTruthSamples: (root["ground_truth_samples"] as? Int) ?? 0,
            selfVoiceSeconds: (root["self_voice_seconds"] as? Double) ?? 0,
            selfVoiceEnrolled: (root["self_voice_enrolled"] as? Bool) ?? false,
            terms: terms
        )
    }

    public func calibrateTranscript(
        transcriptId: String,
        correctedText: String,
        isSelfConfirmed: Bool?
    ) async throws {
        let cfg = configProvider()
        guard let url = URL(string: "\(cfg.serverUrl)/v1/transcripts/\(transcriptId)/calibrate") else {
            throw SikiApiError.invalidUrl
        }
        var payload: [String: Any] = ["corrected_text": correctedText]
        if let confirmed = isSelfConfirmed {
            payload["is_self_confirmed"] = confirmed
        }

        var req = URLRequest(url: url, timeoutInterval: 20)
        req.httpMethod = "POST"
        req.setValue(cfg.apiKey, forHTTPHeaderField: "X-API-Key")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: payload)

        let (data, resp) = try await session.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200...299).contains(code) else {
            throw SikiApiError.httpError(code, String(data: data, encoding: .utf8) ?? "")
        }
    }

    public func retranscribeTranscript(transcriptId: String) async throws {
        let cfg = configProvider()
        guard let url = URL(string: "\(cfg.serverUrl)/v1/transcripts/\(transcriptId)/retranscribe") else {
            throw SikiApiError.invalidUrl
        }
        var req = URLRequest(url: url, timeoutInterval: 60)
        req.httpMethod = "POST"
        req.setValue(cfg.apiKey, forHTTPHeaderField: "X-API-Key")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")

        let (data, resp) = try await session.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200...299).contains(code) else {
            throw SikiApiError.httpError(code, String(data: data, encoding: .utf8) ?? "")
        }
    }

    public func downloadChunkAudio(chunkId: String) async throws -> Data {
        let cfg = configProvider()
        guard let url = URL(string: "\(cfg.serverUrl)/v1/chunks/\(chunkId)/audio") else {
            throw SikiApiError.invalidUrl
        }
        var req = URLRequest(url: url, timeoutInterval: 20)
        req.setValue(cfg.apiKey, forHTTPHeaderField: "X-API-Key")

        let (data, resp) = try await session.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200 else {
            throw SikiApiError.httpError(code, String(data: data, encoding: .utf8) ?? "")
        }
        return data
    }

    private func appendFormField(_ body: inout Data, boundary: String, name: String, value: String) {
        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append("Content-Disposition: form-data; name=\"\(name)\"\r\n\r\n".data(using: .utf8)!)
        body.append("\(value)\r\n".data(using: .utf8)!)
    }

    private func appendFormFile(
        _ body: inout Data,
        boundary: String,
        name: String,
        filename: String,
        mimeType: String,
        fileData: Data
    ) {
        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append("Content-Disposition: form-data; name=\"\(name)\"; filename=\"\(filename)\"\r\n".data(using: .utf8)!)
        body.append("Content-Type: \(mimeType)\r\n\r\n".data(using: .utf8)!)
        body.append(fileData)
        body.append("\r\n".data(using: .utf8)!)
    }
}
