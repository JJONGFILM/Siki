import Foundation

public struct QueuedAudioChunk: Codable, Equatable, Sendable {
    public let clientChunkId: String
    public let sessionId: String
    public let fileName: String
    public let startedAtIso: String
    public let endedAtIso: String
    public let durationSeconds: Double
}

/// Offline-first durable WAL queue (AGENTS.md Capture Durability First invariant).
public final class OfflineUploadQueue {
    public let directory: URL
    private let indexURL: URL
    private let lock = NSLock()

    public init(directory: URL) throws {
        self.directory = directory
        self.indexURL = directory.appendingPathComponent("wal_index.json")
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    }

    @discardableResult
    public func enqueue(
        wavData: Data,
        sessionId: String,
        startedAt: Date,
        endedAt: Date,
        durationSeconds: Double
    ) throws -> QueuedAudioChunk {
        let chunkId = "ios_\(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(14))"
        let fileName = "\(chunkId).wav"
        let fileURL = directory.appendingPathComponent(fileName)
        try wavData.write(to: fileURL, options: .atomic)

        let iso = ISO8601DateFormatter()
        let entry = QueuedAudioChunk(
            clientChunkId: chunkId,
            sessionId: sessionId,
            fileName: fileName,
            startedAtIso: iso.string(from: startedAt),
            endedAtIso: iso.string(from: endedAt),
            durationSeconds: durationSeconds
        )

        lock.lock()
        defer { lock.unlock() }
        var items = readIndexUnlocked()
        items.append(entry)
        try writeIndexUnlocked(items)
        return entry
    }

    public func pendingItems() -> [QueuedAudioChunk] {
        lock.lock()
        defer { lock.unlock() }
        return readIndexUnlocked()
    }

    public func audioURL(for item: QueuedAudioChunk) -> URL {
        directory.appendingPathComponent(item.fileName)
    }

    public func markUploaded(clientChunkId: String) throws {
        lock.lock()
        defer { lock.unlock() }
        var items = readIndexUnlocked()
        if let idx = items.firstIndex(where: { $0.clientChunkId == clientChunkId }) {
            let removed = items.remove(at: idx)
            try? FileManager.default.removeItem(at: directory.appendingPathComponent(removed.fileName))
            try writeIndexUnlocked(items)
        }
    }

    private func readIndexUnlocked() -> [QueuedAudioChunk] {
        guard let data = try? Data(contentsOf: indexURL),
              let items = try? JSONDecoder().decode([QueuedAudioChunk].self, from: data) else {
            return []
        }
        return items
    }

    private func writeIndexUnlocked(_ items: [QueuedAudioChunk]) throws {
        let data = try JSONEncoder().encode(items)
        try data.write(to: indexURL, options: .atomic)
    }
}
