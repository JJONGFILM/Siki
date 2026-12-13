package com.siki.app.audio

import android.media.AudioAttributes
import android.media.MediaPlayer
import java.io.File

/**
 * Lightweight audio clip player for replaying recorded Siki segments inside the app.
 */
class AudioClipPlayer {
    private var player: MediaPlayer? = null
    var currentChunkId: String? = null
        private set

    fun play(
        file: File,
        chunkId: String,
        onCompleted: () -> Unit,
        onError: (String) -> Unit,
    ) {
        stop()
        runCatching {
            val mp = MediaPlayer().apply {
                setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build(),
                )
                setDataSource(file.absolutePath)
                setOnCompletionListener {
                    stop()
                    onCompleted()
                }
                setOnErrorListener { _, what, extra ->
                    stop()
                    onError("재생 오류 ($what/$extra)")
                    true
                }
                prepare()
                start()
            }
            player = mp
            currentChunkId = chunkId
        }.onFailure { err ->
            stop()
            onError(err.message ?: "오디오 파일을 재생할 수 없습니다.")
        }
    }

    fun stop() {
        runCatching {
            player?.let { mp ->
                if (mp.isPlaying) {
                    mp.stop()
                }
                mp.release()
            }
        }
        player = null
        currentChunkId = null
    }
}
