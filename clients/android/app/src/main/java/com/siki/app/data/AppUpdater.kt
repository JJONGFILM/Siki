package com.siki.app.data

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.core.content.FileProvider
import com.siki.app.BuildConfig
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

data class AppReleaseInfo(
    val versionCode: Int,
    val versionName: String,
    val sha256: String,
    val sizeBytes: Long,
    val releaseNotes: String,
    val downloadUrl: String,
) {
    val isNewerThanCurrent: Boolean
        get() = versionCode > BuildConfig.VERSION_CODE
}

/**
 * Self-hosted 1-tap OTA updater:
 * checks `/v1/app/android/latest`, downloads APK with live progress, verifies SHA-256,
 * and invokes Android's package installer via FileProvider.
 */
class AppUpdater(
    private val configStore: ServerConfigStore,
) {
    private val http = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(120, TimeUnit.SECONDS)
        .build()

    fun checkLatest(): Result<AppReleaseInfo?> = runCatching {
        val cfg = configStore.load()
        val req = Request.Builder()
            .url("${cfg.serverUrl}/v1/app/android/latest")
            .get()
            .build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("Update check HTTP ${resp.code}")
            val json = JSONObject(resp.body?.string() ?: "{}")
            if (!json.optBoolean("available", false)) return@runCatching null
            AppReleaseInfo(
                versionCode = json.optInt("version_code", 0),
                versionName = json.optString("version_name", ""),
                sha256 = json.optString("sha256", ""),
                sizeBytes = json.optLong("size_bytes", 0L),
                releaseNotes = json.optString("release_notes", ""),
                downloadUrl = json.optString("download_url", "/v1/app/android/latest.apk"),
            )
        }
    }

    fun downloadAndVerify(
        context: Context,
        release: AppReleaseInfo,
        onProgress: (percent: Int) -> Unit,
    ): Result<File> = runCatching {
        val cfg = configStore.load()
        val fullUrl = if (release.downloadUrl.startsWith("http")) {
            release.downloadUrl
        } else {
            "${cfg.serverUrl}${release.downloadUrl}"
        }

        val updatesDir = File(context.cacheDir, "updates").apply { mkdirs() }
        val targetApk = File(updatesDir, "siki-v${release.versionName}.apk")
        val tmpApk = File(updatesDir, ".siki-download.tmp")

        val req = Request.Builder().url(fullUrl).get().build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful) error("Download failed: HTTP ${resp.code}")
            val body = resp.body ?: error("Empty response body")
            val totalBytes = body.contentLength().takeIf { it > 0L } ?: release.sizeBytes

            val digest = MessageDigest.getInstance("SHA-256")
            var downloaded = 0L
            var lastPct = -1

            body.byteStream().use { input ->
                FileOutputStream(tmpApk).use { output ->
                    val buf = ByteArray(16 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        output.write(buf, 0, n)
                        digest.update(buf, 0, n)
                        downloaded += n
                        if (totalBytes > 0L) {
                            val pct = ((downloaded * 100L) / totalBytes).toInt().coerceIn(0, 100)
                            if (pct != lastPct) {
                                lastPct = pct
                                onProgress(pct)
                            }
                        }
                    }
                    output.flush()
                }
            }

            val actualSha = digest.digest().joinToString("") { "%02x".format(it) }
            if (release.sha256.isNotBlank() && !actualSha.equals(release.sha256, ignoreCase = true)) {
                tmpApk.delete()
                error("SHA-256 무결성 검증 실패 (다운로드가 손상됨)")
            }
        }

        if (targetApk.exists()) targetApk.delete()
        if (!tmpApk.renameTo(targetApk)) {
            tmpApk.copyTo(targetApk, overwrite = true)
            tmpApk.delete()
        }
        onProgress(100)
        targetApk
    }

    fun launchInstaller(context: Context, apkFile: File): Boolean {
        if (!context.packageManager.canRequestPackageInstalls()) {
            val permIntent = Intent(
                Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:${context.packageName}"),
            ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(permIntent)
            return false
        }

        val apkUri = FileProvider.getUriForFile(
            context,
            "${context.packageName}.fileprovider",
            apkFile,
        )
        val installIntent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(apkUri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        context.startActivity(installIntent)
        return true
    }
}
