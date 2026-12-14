package com.siki.app.ui

import com.siki.app.data.TranscriptSegmentItem
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.ZoneId

class SikiUiFormattersTest {
    @Test
    fun mapsTranscriptKindToPlainKorean() {
        assertEquals("혼잣말", formatKindKorean("monologue"))
        assertEquals("대화", formatKindKorean("conversation"))
        assertEquals("주변 소리", formatKindKorean("background"))
        assertEquals("기록", formatKindKorean("unknown"))
    }

    @Test
    fun selectsNearestSensitivityPreset() {
        assertEquals(SensitivityPreset.QUIET, nearestSensitivityPreset(0.24f))
        assertEquals(SensitivityPreset.BALANCED, nearestSensitivityPreset(0.36f))
        assertEquals(SensitivityPreset.CLEAR, nearestSensitivityPreset(0.62f))
    }

    @Test
    fun filtersRecordsByAllSelfAndSchedule() {
        assertTrue(matchesRecordFilter(RecordFilter.ALL, hasSelfSpeech = false, hasSchedules = false))
        assertTrue(matchesRecordFilter(RecordFilter.SELF, hasSelfSpeech = true, hasSchedules = false))
        assertFalse(matchesRecordFilter(RecordFilter.SELF, hasSelfSpeech = false, hasSchedules = true))
        assertTrue(matchesRecordFilter(RecordFilter.SCHEDULE, hasSelfSpeech = false, hasSchedules = true))
        assertFalse(matchesRecordFilter(RecordFilter.SCHEDULE, hasSelfSpeech = true, hasSchedules = false))
    }

    @Test
    fun formatsRelativeAndKoreanClockTimestamps() {
        val seoul = ZoneId.of("Asia/Seoul")
        val now = Instant.parse("2026-12-13T09:00:00Z").toEpochMilli() // 18:00 KST

        assertEquals("방금 전", formatKoreanTimestamp("2026-12-13T08:59:30Z", now, seoul))
        assertEquals("15분 전", formatKoreanTimestamp("2026-12-13T08:45:00Z", now, seoul))
        assertEquals("오후 2:37", formatKoreanTimestamp("2026-12-13T05:37:00Z", now, seoul))
        assertEquals("어제 오후 9:15", formatKoreanTimestamp("2026-12-12T12:15:00Z", now, seoul))
    }

    @Test
    fun buildsSpeakerDividedDialogueLinesOnlyForMultiSpeakerClips() {
        val monologue = listOf(
            TranscriptSegmentItem(speakerId = "self", isSelf = true, text = "혼자 말하는 중"),
        )
        assertTrue(buildDialogueLines(monologue).isEmpty())

        val dialogue = listOf(
            TranscriptSegmentItem(speakerId = "self", isSelf = true, text = "오늘 저녁 뭐 먹을까?"),
            TranscriptSegmentItem(speakerId = "speaker_2", isSelf = false, text = "일식 어때?"),
            TranscriptSegmentItem(speakerId = "speaker_2", isSelf = false, text = "강남역 근처로."),
            TranscriptSegmentItem(speakerId = "self", isSelf = true, text = "좋아!"),
        )
        val lines = buildDialogueLines(dialogue)
        assertEquals(3, lines.size)
        assertEquals(DialogueLine("나", true, "오늘 저녁 뭐 먹을까?"), lines[0])
        assertEquals(DialogueLine("상대방", false, "일식 어때? 강남역 근처로."), lines[1])
        assertEquals(DialogueLine("나", true, "좋아!"), lines[2])
    }

    @Test
    fun parsesSikiDesktopQrPairingUri() {
        val uri = "siki://pair?v=1&server=http%3A%2F%2F100.64.10.5%3A8765&lan=http%3A%2F%2F192.168.0.12%3A8765&key=siki-key-99"
        val parsed = parseSikiPairingUri(uri)
        assertEquals(
            SikiPairingPayload(
                serverUrl = "http://100.64.10.5:8765",
                lanUrl = "http://192.168.0.12:8765",
                apiKey = "siki-key-99",
            ),
            parsed,
        )

        val plain = parseSikiPairingUri("https://siki.example.com/")
        assertEquals("https://siki.example.com", plain?.serverUrl)
        assertNull(parseSikiPairingUri("not-a-valid-pairing-link"))
    }
}
