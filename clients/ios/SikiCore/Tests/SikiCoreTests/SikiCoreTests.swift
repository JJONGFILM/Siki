import Foundation
import SikiCore

private func assertEqual<T: Equatable>(_ actual: T, _ expected: T, _ label: String) {
    if actual != expected {
        fputs("FAIL [\(label)]: expected \(expected), got \(actual)\n", stderr)
        exit(1)
    }
}

private func assertTrue(_ cond: Bool, _ label: String) {
    if !cond {
        fputs("FAIL [\(label)]: expected true\n", stderr)
        exit(1)
    }
}

@main
struct SikiCoreSelfTestMain {
    static func main() throws {
        // 1. Pairing URI parsing
        let uri = "siki://pair?v=1&server=http%3A%2F%2F100.64.10.5%3A8765&lan=http%3A%2F%2F192.168.0.12%3A8765&key=ios-key-1"
        let parsed = SikiPairingPayload.parse(uri)
        assertEqual(parsed?.serverUrl, "http://100.64.10.5:8765", "ios_pair_server")
        assertEqual(parsed?.lanUrl, "http://192.168.0.12:8765", "ios_pair_lan")
        assertEqual(parsed?.apiKey, "ios-key-1", "ios_pair_key")
        assertTrue(SikiPairingPayload.parse("bad-uri") == nil, "ios_pair_reject_bad")

        // 2. Multi-speaker dialogue formatting
        let mono = [TranscriptSegmentItem(speakerId: "self", isSelf: true, text: "혼자 중얼거림")]
        assertTrue(SikiFormatters.buildDialogueLines(mono).isEmpty, "monologue_no_dialogue_lines")

        let dialogue = [
            TranscriptSegmentItem(speakerId: "self", isSelf: true, text: "도쿄 갈까?"),
            TranscriptSegmentItem(speakerId: "speaker_2", isSelf: false, text: "언제?"),
            TranscriptSegmentItem(speakerId: "speaker_2", isSelf: false, text: "다음 주?"),
            TranscriptSegmentItem(speakerId: "self", isSelf: true, text: "응 금요일!"),
        ]
        let lines = SikiFormatters.buildDialogueLines(dialogue)
        assertEqual(lines.count, 3, "dialogue_line_count")
        assertEqual(lines[0].speakerLabel, "나", "dialogue_self_label")
        assertEqual(lines[1].speakerLabel, "상대방", "dialogue_other_label")
        assertEqual(lines[1].text, "언제? 다음 주?", "dialogue_merged_other")
        assertEqual(lines[2].speakerLabel, "나", "dialogue_third_self")

        // 3. SpeechSegmenter + WAV encoding
        let seg = SpeechSegmenter(sampleRate: 16000, threshold: 0.35, minSegmentSeconds: 0.5, hangoverSeconds: 0.3)
        let tone = (0..<16000).map { Float(0.35 * sin(2.0 * Double.pi * 220.0 * Double($0) / 16000.0)) }
        let silence = [Float](repeating: 0.0, count: 8000)
        let r1 = seg.process(floatSamples: tone)
        assertTrue(r1.isSpeaking, "segmenter_detects_speech")
        let r2 = seg.process(floatSamples: silence)
        assertTrue(r2.completed != nil, "segmenter_emits_chunk_after_hangover")
        let wav = r2.completed!.encodeWav()
        assertEqual(String(data: wav.prefix(4), encoding: .ascii), "RIFF", "wav_header_riff")
        assertTrue(wav.count > 44, "wav_has_pcm_payload")

        // 4. Offline WAL Upload Queue durability
        let tmp = FileManager.default.temporaryDirectory
            .appendingPathComponent("siki-ios-wal-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: tmp) }
        let queue = try OfflineUploadQueue(directory: tmp)
        let queued = try queue.enqueue(
            wavData: wav,
            sessionId: "sess_ios_1",
            startedAt: Date().addingTimeInterval(-1.5),
            endedAt: Date(),
            durationSeconds: 1.5
        )
        assertEqual(queue.pendingItems().count, 1, "wal_persisted_1")
        assertTrue(FileManager.default.fileExists(atPath: queue.audioURL(for: queued).path), "wal_file_exists")
        try queue.markUploaded(clientChunkId: queued.clientChunkId)
        assertEqual(queue.pendingItems().count, 0, "wal_cleared_after_upload")

        // 5. Korean timestamp formatting
        let seoul = TimeZone(identifier: "Asia/Seoul")!
        let iso = ISO8601DateFormatter()
        let now = iso.date(from: "2026-12-13T09:00:00Z")!
        assertEqual(SikiFormatters.formatKoreanTimestamp("2026-12-13T08:59:30Z", now: now, timeZone: seoul), "방금 전", "ts_just_now")
        assertEqual(SikiFormatters.formatKoreanTimestamp("2026-12-13T08:45:00Z", now: now, timeZone: seoul), "15분 전", "ts_15m_ago")
        assertEqual(SikiFormatters.formatKoreanTimestamp("2026-12-13T05:37:00Z", now: now, timeZone: seoul), "오후 2:37", "ts_today_clock")

        print("PASS: All SikiCore (iOS) self-tests passed (5/5 groups).")
    }
}
