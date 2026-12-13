package com.siki.app.service

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.siki.app.SikiApp
import com.siki.app.data.PendingHandoffItem
import com.siki.app.data.ServerConfigStore
import com.siki.app.data.SikiApiClient
import com.siki.app.ui.MainActivity
import java.util.concurrent.TimeUnit

/**
 * Checks for pending Tier 3 commit_action handoffs and surfaces Android notifications
 * with one-tap Approve / Reject action buttons.
 */
class ApprovalPollingWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val api = SikiApiClient(ServerConfigStore(applicationContext))
        val pending = api.listPendingApprovals().getOrNull() ?: return Result.success()
        val prefs = applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val notified = prefs.getStringSet(KEY_NOTIFIED_IDS, emptySet())?.toMutableSet() ?: mutableSetOf()

        for (item in pending) {
            if (item.handoffId !in notified) {
                showApprovalNotification(item)
                notified.add(item.handoffId)
            }
        }
        prefs.edit().putStringSet(KEY_NOTIFIED_IDS, notified.toList().takeLast(100).toSet()).apply()
        return Result.success()
    }

    private fun showApprovalNotification(item: PendingHandoffItem) {
        val manager = applicationContext.getSystemService(NotificationManager::class.java) ?: return
        val notifId = 2000 + (item.handoffId.hashCode() and 0x0FFF)

        val openIntent = PendingIntent.getActivity(
            applicationContext,
            notifId,
            Intent(applicationContext, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE,
        )

        val approveIntent = PendingIntent.getBroadcast(
            applicationContext,
            notifId * 2,
            Intent(applicationContext, HandoffApprovalReceiver::class.java).apply {
                action = HandoffApprovalReceiver.ACTION_APPROVE
                putExtra(HandoffApprovalReceiver.EXTRA_HANDOFF_ID, item.handoffId)
                putExtra(HandoffApprovalReceiver.EXTRA_NOTIFICATION_ID, notifId)
            },
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

        val rejectIntent = PendingIntent.getBroadcast(
            applicationContext,
            notifId * 2 + 1,
            Intent(applicationContext, HandoffApprovalReceiver::class.java).apply {
                action = HandoffApprovalReceiver.ACTION_REJECT
                putExtra(HandoffApprovalReceiver.EXTRA_HANDOFF_ID, item.handoffId)
                putExtra(HandoffApprovalReceiver.EXTRA_NOTIFICATION_ID, notifId)
            },
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

        val notification = NotificationCompat.Builder(applicationContext, SikiApp.CHANNEL_APPROVAL)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Siki 실행 승인 요청 (${item.targetAgent})")
            .setContentText(item.instruction)
            .setStyle(NotificationCompat.BigTextStyle().bigText(item.instruction))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setContentIntent(openIntent)
            .setAutoCancel(true)
            .addAction(0, "✅ 승인", approveIntent)
            .addAction(0, "❌ 거절", rejectIntent)
            .build()

        manager.notify(notifId, notification)
    }

    companion object {
        private const val PREFS_NAME = "siki_approval_notifs"
        private const val KEY_NOTIFIED_IDS = "notified_ids"
        private const val PERIODIC_WORK = "siki_approval_poll_periodic"
        private const val IMMEDIATE_WORK = "siki_approval_poll_now"

        fun schedulePeriodic(context: Context) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val req = PeriodicWorkRequestBuilder<ApprovalPollingWorker>(15, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork(PERIODIC_WORK, ExistingPeriodicWorkPolicy.KEEP, req)
        }

        fun checkSoon(context: Context, delaySeconds: Long = 12L) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val req = OneTimeWorkRequestBuilder<ApprovalPollingWorker>()
                .setConstraints(constraints)
                .setInitialDelay(delaySeconds, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context)
                .enqueueUniqueWork(IMMEDIATE_WORK, ExistingWorkPolicy.REPLACE, req)
        }
    }
}
