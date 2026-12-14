package com.siki.app.ui

import com.siki.app.data.TranscriptSegmentItem
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.Locale
import kotlin.math.abs

data class DialogueLine(
    val speakerLabel: String,
    val isSelf: Boolean,
    val text: String,
)

/**
 * Returns structured speaker turns ONLY when a transcript contains 2+ distinct speakers;
 * returns emptyList() for single-speaker monologues so they render as clean paragraph text.
 */
fun buildDialogueLines(segments: List<TranscriptSegmentItem>): List<DialogueLine> {
    val nonBlank = segments.filter { it.text.isNotBlank() }
    if (nonBlank.size < 2) return emptyList()
    val distinctKeys = nonBlank.map { if (it.isSelf || it.speakerId == "self") "self" else it.speakerId }.toSet()
    if (distinctKeys.size < 2) return emptyList()

    val otherLabels = LinkedHashMap<String, String>()
    val result = mutableListOf<DialogueLine>()
    for (seg in nonBlank) {
        val isSelf = seg.isSelf || seg.speakerId == "self"
        val label = if (isSelf) {
            "나"
        } else {
            otherLabels.getOrPut(seg.speakerId) {
                val idx = otherLabels.size + 1
                if (idx == 1) "상대방" else "상대방 $idx"
            }
        }
        val prev = result.lastOrNull()
        if (prev != null && prev.speakerLabel == label && prev.isSelf == isSelf) {
            result[result.lastIndex] = prev.copy(text = "${prev.text} ${seg.text.trim()}")
        } else {
            result.add(DialogueLine(speakerLabel = label, isSelf = isSelf, text = seg.text.trim()))
        }
    }
    return result
}

enum class SensitivityPreset(
    val threshold: Float,
    val label: String,
    val caption: String,
) {
    QUIET(0.25f, "작은 목소리", "조용한 방에서 중얼거릴 때"),
    BALANCED(0.38f, "일상 대화", "일상 대화와 혼잣말 균형"),
    CLEAR(0.58f, "시끄러운 곳", "카페·거리처럼 소음이 있을 때"),
}

enum class RecordFilter(val label: String) {
    ALL("전체"),
    SELF("내 목소리"),
    SCHEDULE("일정·할 일"),
}

fun matchesRecordFilter(
    filter: RecordFilter,
    hasSelfSpeech: Boolean,
    hasSchedules: Boolean,
): Boolean = when (filter) {
    RecordFilter.ALL -> true
    RecordFilter.SELF -> hasSelfSpeech
    RecordFilter.SCHEDULE -> hasSchedules
}

fun nearestSensitivityPreset(threshold: Float): SensitivityPreset =
    SensitivityPreset.entries.minBy { abs(it.threshold - threshold) }

fun formatKindKorean(kind: String): String = when (kind.trim().lowercase(Locale.ROOT)) {
    "monologue" -> "혼잣말"
    "conversation" -> "대화"
    "background" -> "주변 소리"
    else -> "기록"
}

fun formatKoreanTimestamp(
    isoTimestamp: String,
    nowEpochMs: Long = System.currentTimeMillis(),
    zoneId: ZoneId = ZoneId.systemDefault(),
): String {
    if (isoTimestamp.isBlank()) return ""
    val instant = runCatching { Instant.parse(isoTimestamp) }
        .recoverCatching { ZonedDateTime.parse(isoTimestamp).toInstant() }
        .getOrNull() ?: return ""

    val diffSeconds = ((nowEpochMs - instant.toEpochMilli()) / 1000L).coerceAtLeast(0L)
    if (diffSeconds < 60L) return "방금 전"
    if (diffSeconds < 3600L) return "${diffSeconds / 60L}분 전"

    val target = instant.atZone(zoneId)
    val today: LocalDate = Instant.ofEpochMilli(nowEpochMs).atZone(zoneId).toLocalDate()
    val targetDate = target.toLocalDate()

    val period = if (target.hour < 12) "오전" else "오후"
    val hour12 = when (val h = target.hour % 12) {
        0 -> 12
        else -> h
    }
    val timeText = String.format(Locale.KOREA, "%s %d:%02d", period, hour12, target.minute)

    return when {
        targetDate == today -> timeText
        targetDate == today.minusDays(1) -> "어제 $timeText"
        else -> String.format(Locale.KOREA, "%d월 %d일 %s", target.monthValue, target.dayOfMonth, timeText)
    }
}
