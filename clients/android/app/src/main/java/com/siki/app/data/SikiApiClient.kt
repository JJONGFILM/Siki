package com.siki.app.data

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.TimeUnit

data class PendingHandoffItem(
    val handoffId: String,
    val targetAgent: String,
    val actionTier: String,
    val approvalState: String,
    val instruction: String,
    val sourceExcerpt: String,
    val deliveryStatus: String = "ready",
    val resultSummary: String = "",
)

data class TranscriptSegmentItem(
    val speakerId: String,
    val isSelf: Boolean,
    val text: String,
    val startMs: Int = 0,
    val endMs: Int = 0,
)

data class TranscriptCardItem(
    val transcriptId: String,
    val chunkId: String,
    val kind: String,
    val hasSelfSpeech: Boolean,
    val fullText: String,
    val summary: String,
    val scheduleTitles: List<String>,
    val taskTitles: List<String>,
    val createdAt: String,
    val segments: List<TranscriptSegmentItem> = emptyList(),
)

data class SpeechMemorySnapshot(
    val totalCorrections: Int,
    val groundTruthSamples: Int,
    val selfVoiceSeconds: Double,
    val terms: List<String>,
)

class SikiApiClient(
    private val configStore: ServerConfigStore,
) {
    private val http = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(100, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .build()

    fun checkHealth(): Result<JSONObject> = runCatching {
        val cfg = configStore.load()
        val req = Request.Builder()
            .url("${cfg.serverUrl}/health")
            .get()
            .build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("HTTP ${resp.code}")
            JSONObject(resp.body?.string() ?: "{}")
        }
    }

    fun enrollSelfVoice(wavBytes: ByteArray, label: String = "나 (Android)"): Result<JSONObject> = runCatching {
        val cfg = configStore.load()
        val body = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart("label", label)
            .addFormDataPart("is_self", "true")
            .addFormDataPart("device_type", "android_phone")
            .addFormDataPart(
                "audio",
                "self_enrollment.wav",
                wavBytes.toRequestBody("audio/wav".toMediaType()),
            )
            .build()

        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/voice-profile/enroll")
            .header("X-API-Key", cfg.apiKey)
            .post(body)
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("Enroll failed: HTTP ${resp.code} ${resp.body?.string().orEmpty()}")
            JSONObject(resp.body?.string() ?: "{}")
        }
    }

    fun uploadChunk(chunk: QueuedChunk): Result<JSONObject> = runCatching {
        val cfg = configStore.load()
        val body = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart("session_id", chunk.sessionId)
            .addFormDataPart("client_chunk_id", chunk.clientChunkId)
            .addFormDataPart("device_type", "android_phone")
            .addFormDataPart("started_at", chunk.startedAtIso)
            .addFormDataPart("ended_at", chunk.endedAtIso)
            .addFormDataPart("duration_seconds", chunk.durationSeconds.toString())
            .addFormDataPart(
                "audio",
                chunk.audioFile.name,
                chunk.audioFile.asRequestBody(chunk.mimeType.toMediaType()),
            )
            .build()

        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/chunks/upload")
            .header("X-API-Key", cfg.apiKey)
            .post(body)
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("Upload failed: HTTP ${resp.code}")
            JSONObject(resp.body?.string() ?: "{}")
        }
    }

    fun forgetRecent(minutes: Int = 5): Result<JSONObject> = runCatching {
        val cfg = configStore.load()
        val payload = JSONObject().put("minutes", minutes).toString()
        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/forget")
            .header("X-API-Key", cfg.apiKey)
            .post(payload.toRequestBody("application/json".toMediaType()))
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("Forget failed: HTTP ${resp.code}")
            JSONObject(resp.body?.string() ?: "{}")
        }
    }

    fun getSpeechMemory(limit: Int = 20): Result<SpeechMemorySnapshot> = runCatching {
        val cfg = configStore.load()
        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/memory/speech?limit=$limit")
            .header("X-API-Key", cfg.apiKey)
            .get()
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("Speech memory failed: HTTP ${resp.code}")
            val root = JSONObject(resp.body?.string() ?: "{}")
            val arr = root.optJSONArray("terms") ?: JSONArray()
            val terms = buildList {
                for (i in 0 until arr.length()) {
                    val obj = arr.getJSONObject(i)
                    val confused = obj.optJSONArray("confused_forms")
                    val prefix = if (confused != null && confused.length() > 0) {
                        val list = (0 until confused.length()).map { confused.getString(it) }
                        "${list.joinToString("/")} → "
                    } else {
                        ""
                    }
                    add("$prefix${obj.getString("term")}")
                }
            }
            SpeechMemorySnapshot(
                totalCorrections = root.optInt("total_corrections", 0),
                groundTruthSamples = root.optInt("ground_truth_samples", 0),
                selfVoiceSeconds = root.optDouble("self_voice_seconds", 0.0),
                terms = terms,
            )
        }
    }

    fun listRecentTranscripts(limit: Int = 10): Result<List<TranscriptCardItem>> = runCatching {
        val cfg = configStore.load()
        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/transcripts?limit=$limit")
            .header("X-API-Key", cfg.apiKey)
            .get()
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("List transcripts failed: HTTP ${resp.code}")
            val root = JSONObject(resp.body?.string() ?: "{}")
            val arr = root.optJSONArray("items") ?: JSONArray()
            buildList {
                for (i in 0 until arr.length()) {
                    val row = arr.getJSONObject(i)
                    val tr = row.getJSONObject("transcript")
                    val analysis = row.optJSONObject("analysis")
                    val schedules = buildList {
                        val sArr = analysis?.optJSONArray("schedule_items") ?: JSONArray()
                        for (j in 0 until sArr.length()) {
                            add(sArr.getJSONObject(j).optString("title", ""))
                        }
                    }.filter { it.isNotBlank() }
                    val tasks = buildList {
                        val tArr = analysis?.optJSONArray("task_items") ?: JSONArray()
                        for (j in 0 until tArr.length()) {
                            add(tArr.getJSONObject(j).optString("title", ""))
                        }
                    }.filter { it.isNotBlank() }

                    val segments = buildList {
                        val segArr = tr.optJSONArray("segments") ?: JSONArray()
                        for (j in 0 until segArr.length()) {
                            val s = segArr.optJSONObject(j) ?: continue
                            val txt = s.optString("text", "").trim()
                            if (txt.isBlank()) continue
                            add(
                                TranscriptSegmentItem(
                                    speakerId = s.optString("speaker_id", "speaker_0"),
                                    isSelf = s.optBoolean("is_self", false),
                                    text = txt,
                                    startMs = s.optInt("start_ms", 0),
                                    endMs = s.optInt("end_ms", 0),
                                ),
                            )
                        }
                    }

                    add(
                        TranscriptCardItem(
                            transcriptId = tr.getString("transcript_id"),
                            chunkId = tr.optString("chunk_id", ""),
                            kind = tr.optString("kind", "conversation"),
                            hasSelfSpeech = tr.optBoolean("has_self_speech", false),
                            fullText = tr.optString("full_text", ""),
                            summary = analysis?.optString("summary", "") ?: "",
                            scheduleTitles = schedules,
                            taskTitles = tasks,
                            createdAt = tr.optString("created_at", ""),
                            segments = segments,
                        ),
                    )
                }
            }
        }
    }

    fun calibrateTranscript(
        transcriptId: String,
        correctedText: String,
        isSelfConfirmed: Boolean?,
    ): Result<JSONObject> = runCatching {
        val cfg = configStore.load()
        val payload = JSONObject().apply {
            put("corrected_text", correctedText)
            if (isSelfConfirmed != null) {
                put("is_self_confirmed", isSelfConfirmed)
            }
        }
        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/transcripts/$transcriptId/calibrate")
            .header("X-API-Key", cfg.apiKey)
            .post(payload.toString().toRequestBody("application/json".toMediaType()))
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("Calibrate failed: HTTP ${resp.code}")
            JSONObject(resp.body?.string() ?: "{}")
        }
    }

    fun retranscribeTranscript(transcriptId: String): Result<JSONObject> = runCatching {
        val cfg = configStore.load()
        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/transcripts/$transcriptId/retranscribe")
            .header("X-API-Key", cfg.apiKey)
            .post("".toRequestBody("application/json".toMediaType()))
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("Retranscribe failed: HTTP ${resp.code}")
            JSONObject(resp.body?.string() ?: "{}")
        }
    }

    fun downloadChunkAudio(cacheDir: File, chunkId: String): Result<File> = runCatching {
        val dir = File(cacheDir, "audio_preview").apply { mkdirs() }
        val cached = File(dir, "$chunkId.audio")
        if (cached.exists() && cached.length() > 0L) {
            return@runCatching cached
        }
        val cfg = configStore.load()
        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/chunks/$chunkId/audio")
            .header("X-API-Key", cfg.apiKey)
            .get()
            .build()

        http.newCall(req).execute().use { resp ->
            if (resp.code == 404) error("보관 기간(7일)이 지나 원본 녹음이 삭제되었습니다.")
            if (!resp.isSuccessful) error("녹음 다운로드 실패: HTTP ${resp.code}")
            val body = resp.body ?: error("빈 오디오 응답")
            val tmp = File(dir, ".$chunkId.tmp")
            body.byteStream().use { input ->
                FileOutputStream(tmp).use { output ->
                    input.copyTo(output)
                }
            }
            if (!tmp.renameTo(cached)) {
                tmp.copyTo(cached, overwrite = true)
                tmp.delete()
            }
        }
        cached
    }

    fun listPendingApprovals(): Result<List<PendingHandoffItem>> =
        listHandoffsByQuery("action_tier=commit_action&approval_state=pending&limit=20")

    fun listProactiveBriefings(limit: Int = 8): Result<List<PendingHandoffItem>> =
        listHandoffsByQuery("action_tier=proactive_prep&limit=$limit")

    private fun listHandoffsByQuery(query: String): Result<List<PendingHandoffItem>> = runCatching {
        val cfg = configStore.load()
        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/handoffs?$query")
            .header("X-API-Key", cfg.apiKey)
            .get()
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("List handoffs failed: HTTP ${resp.code}")
            val root = JSONObject(resp.body?.string() ?: "{}")
            val arr = root.optJSONArray("items") ?: JSONArray()
            buildList {
                for (i in 0 until arr.length()) {
                    add(parseHandoffItem(arr.getJSONObject(i)))
                }
            }
        }
    }

    fun runProactivePrep(handoffId: String): Result<PendingHandoffItem> = runCatching {
        val cfg = configStore.load()
        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/handoffs/$handoffId/run-prep")
            .header("X-API-Key", cfg.apiKey)
            .post("".toRequestBody("application/json".toMediaType()))
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("조사 실행 실패: HTTP ${resp.code}")
            parseHandoffItem(JSONObject(resp.body?.string() ?: "{}"))
        }
    }

    private fun parseHandoffItem(obj: JSONObject): PendingHandoffItem =
        PendingHandoffItem(
            handoffId = obj.getString("handoff_id"),
            targetAgent = obj.optString("target_agent", "any"),
            actionTier = obj.optString("action_tier", "commit_action"),
            approvalState = obj.optString("approval_state", "pending"),
            instruction = obj.optString("instruction", ""),
            sourceExcerpt = obj.optString("source_excerpt", ""),
            deliveryStatus = obj.optString("delivery_status", "ready"),
            resultSummary = if (obj.isNull("result_summary")) "" else obj.optString("result_summary", ""),
        )

    fun decideHandoff(handoffId: String, approve: Boolean): Result<Unit> = runCatching {
        val cfg = configStore.load()
        val action = if (approve) "approve" else "reject"
        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/handoffs/$handoffId/$action")
            .header("X-API-Key", cfg.apiKey)
            .post("".toRequestBody("application/json".toMediaType()))
            .build()

        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("Decision failed: HTTP ${resp.code}")
        }
    }
}
