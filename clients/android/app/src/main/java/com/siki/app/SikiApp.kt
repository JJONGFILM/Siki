package com.siki.app

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager

class SikiApp : Application() {
    override fun onCreate() {
        super.onCreate()
        createNotificationChannels()
    }

    private fun createNotificationChannels() {
        val manager = getSystemService(NotificationManager::class.java) ?: return

        val captureChannel = NotificationChannel(
            CHANNEL_CAPTURE,
            "Siki 상시 녹음 상태",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "음성 감지 녹음 상태 표시 및 원탭 일시정지·삭제 컨트롤"
        }

        val approvalChannel = NotificationChannel(
            CHANNEL_APPROVAL,
            "Siki 실행 승인 요청",
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = "예약·결제·발송 등 실세계 실행 작업 원탭 승인 알림"
        }

        manager.createNotificationChannel(captureChannel)
        manager.createNotificationChannel(approvalChannel)
    }

    companion object {
        const val CHANNEL_CAPTURE = "siki_capture"
        const val CHANNEL_APPROVAL = "siki_approval"
    }
}
