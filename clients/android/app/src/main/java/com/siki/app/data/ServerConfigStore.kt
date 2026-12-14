package com.siki.app.data

import android.content.Context
import com.siki.app.BuildConfig

data class ServerConfig(
    val serverUrl: String,
    val lanUrl: String,
    val apiKey: String,
    val vadThreshold: Float,
    val selfVoiceEnrolled: Boolean,
    val micDirectional: Boolean = true,
)

class ServerConfigStore(context: Context) {
    private val prefs = context.getSharedPreferences("siki_prefs", Context.MODE_PRIVATE)

    fun load(): ServerConfig {
        val rawThreshold = prefs.getFloat(KEY_VAD_THRESHOLD, DEFAULT_VAD_THRESHOLD)
        // Auto-migrate legacy v0.1.1 RMS threshold (<0.15) to Silero AI speech probability (0.35)
        val migratedThreshold = if (rawThreshold < 0.15f) DEFAULT_VAD_THRESHOLD else rawThreshold
        return ServerConfig(
            serverUrl = prefs.getString(KEY_SERVER_URL, DEFAULT_SERVER_URL) ?: DEFAULT_SERVER_URL,
            lanUrl = prefs.getString(KEY_LAN_URL, LAN_SERVER_URL) ?: LAN_SERVER_URL,
            apiKey = prefs.getString(KEY_API_KEY, DEFAULT_API_KEY) ?: DEFAULT_API_KEY,
            vadThreshold = migratedThreshold.coerceIn(0.15f, 0.90f),
            selfVoiceEnrolled = prefs.getBoolean(KEY_VOICE_ENROLLED, false),
            micDirectional = prefs.getBoolean(KEY_MIC_DIRECTIONAL, true),
        )
    }

    fun saveConnection(serverUrl: String, apiKey: String, lanUrl: String? = null) {
        val editor = prefs.edit()
            .putString(KEY_SERVER_URL, serverUrl.trim().trimEnd('/'))
            .putString(KEY_API_KEY, apiKey.trim())
        if (!lanUrl.isNullOrBlank()) {
            editor.putString(KEY_LAN_URL, lanUrl.trim().trimEnd('/'))
        }
        editor.apply()
    }

    fun setVoiceEnrolled(enrolled: Boolean) {
        prefs.edit().putBoolean(KEY_VOICE_ENROLLED, enrolled).apply()
    }

    fun setVadThreshold(threshold: Float) {
        prefs.edit().putFloat(KEY_VAD_THRESHOLD, threshold.coerceIn(0.15f, 0.90f)).apply()
    }

    fun setMicDirectional(directional: Boolean) {
        prefs.edit().putBoolean(KEY_MIC_DIRECTIONAL, directional).apply()
    }

    companion object {
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_LAN_URL = "lan_url"
        private const val KEY_API_KEY = "api_key"
        private const val KEY_VAD_THRESHOLD = "vad_threshold"
        private const val KEY_VOICE_ENROLLED = "voice_enrolled"
        private const val KEY_MIC_DIRECTIONAL = "mic_directional"

        val DEFAULT_SERVER_URL: String = BuildConfig.DEFAULT_SERVER_URL
        val LAN_SERVER_URL: String = BuildConfig.LAN_SERVER_URL
        val DEFAULT_API_KEY: String = BuildConfig.DEFAULT_API_KEY
        const val DEFAULT_VAD_THRESHOLD = 0.35f
    }
}
