package com.siki.app.data

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.time.Instant
import java.util.UUID

data class QueuedChunk(
    val clientChunkId: String,
    val sessionId: String,
    val startedAtIso: String,
    val endedAtIso: String,
    val createdAtMs: Long,
    val durationSeconds: Float,
    val mimeType: String,
    val audioFile: File,
    val metaFile: File,
)

/**
 * Offline-first Write-Ahead Log (WAL) disk queue inspired by Omi `wals/`.
 * Every detected speech segment (compressed M4A or WAV) is atomically committed to local disk
 * BEFORE any network upload attempt, guaranteeing zero audio loss when offline.
 */
class WalChunkQueue(context: Context) {
    private val walDir = File(context.filesDir, "siki_wal").apply { mkdirs() }

    @Synchronized
    fun enqueue(
        sessionId: String,
        startedAtMs: Long,
        endedAtMs: Long,
        durationSeconds: Float,
        audioBytes: ByteArray,
        extension: String = ".m4a",
        mimeType: String = "audio/mp4",
    ): QueuedChunk {
        val id = "wal_${UUID.randomUUID().toString().replace("-", "").take(16)}"
        val ext = if (extension.startsWith(".")) extension else ".$extension"
        val fileName = "$id$ext"
        val audioFile = File(walDir, fileName)
        val tmpAudio = File(walDir, ".$fileName.tmp")
        tmpAudio.writeBytes(audioBytes)
        if (!tmpAudio.renameTo(audioFile)) {
            audioFile.writeBytes(audioBytes)
            tmpAudio.delete()
        }

        val nowMs = System.currentTimeMillis()
        val startedIso = Instant.ofEpochMilli(startedAtMs).toString()
        val endedIso = Instant.ofEpochMilli(endedAtMs).toString()

        val metaJson = JSONObject().apply {
            put("client_chunk_id", id)
            put("session_id", sessionId)
            put("started_at", startedIso)
            put("ended_at", endedIso)
            put("created_at_ms", nowMs)
            put("duration_seconds", durationSeconds.toDouble())
            put("file_name", fileName)
            put("mime_type", mimeType)
        }
        val metaFile = File(walDir, "$id.json")
        metaFile.writeText(metaJson.toString())

        return QueuedChunk(
            clientChunkId = id,
            sessionId = sessionId,
            startedAtIso = startedIso,
            endedAtIso = endedIso,
            createdAtMs = nowMs,
            durationSeconds = durationSeconds,
            mimeType = mimeType,
            audioFile = audioFile,
            metaFile = metaFile,
        )
    }

    @Synchronized
    fun listPending(): List<QueuedChunk> {
        val metaFiles = walDir.listFiles { _, name -> name.endsWith(".json") } ?: return emptyList()
        return metaFiles.mapNotNull { metaFile ->
            runCatching {
                val json = JSONObject(metaFile.readText())
                val id = json.getString("client_chunk_id")
                val fileName = json.optString("file_name", "$id.wav")
                val mimeType = json.optString("mime_type", "audio/wav")
                val audioFile = File(walDir, fileName)
                if (!audioFile.exists()) return@mapNotNull null
                QueuedChunk(
                    clientChunkId = id,
                    sessionId = json.getString("session_id"),
                    startedAtIso = json.getString("started_at"),
                    endedAtIso = json.getString("ended_at"),
                    createdAtMs = json.optLong("created_at_ms", metaFile.lastModified()),
                    durationSeconds = json.optDouble("duration_seconds", 0.0).toFloat(),
                    mimeType = mimeType,
                    audioFile = audioFile,
                    metaFile = metaFile,
                )
            }.getOrNull()
        }.sortedBy { it.createdAtMs }
    }

    @Synchronized
    fun markUploaded(chunk: QueuedChunk) {
        chunk.audioFile.delete()
        chunk.metaFile.delete()
    }

    @Synchronized
    fun forgetRecentLocal(minutes: Int): Int {
        val cutoffMs = System.currentTimeMillis() - minutes * 60_000L
        var removed = 0
        for (chunk in listPending()) {
            if (chunk.createdAtMs >= cutoffMs) {
                markUploaded(chunk)
                removed += 1
            }
        }
        return removed
    }
}
