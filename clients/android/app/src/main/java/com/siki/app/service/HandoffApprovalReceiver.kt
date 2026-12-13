package com.siki.app.service

import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.siki.app.data.ServerConfigStore
import com.siki.app.data.SikiApiClient
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/**
 * Handles one-tap Approve / Reject actions directly from Android Tier 3 notifications.
 */
class HandoffApprovalReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val handoffId = intent.getStringExtra(EXTRA_HANDOFF_ID) ?: return
        val notifId = intent.getIntExtra(EXTRA_NOTIFICATION_ID, 0)
        val approve = when (intent.action) {
            ACTION_APPROVE -> true
            ACTION_REJECT -> false
            else -> return
        }

        val pendingResult = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val api = SikiApiClient(ServerConfigStore(context.applicationContext))
                api.decideHandoff(handoffId, approve = approve)
                val manager = context.getSystemService(NotificationManager::class.java)
                if (notifId != 0) {
                    manager?.cancel(notifId)
                }
            } finally {
                pendingResult.finish()
            }
        }
    }

    companion object {
        const val ACTION_APPROVE = "com.siki.app.ACTION_APPROVE_HANDOFF"
        const val ACTION_REJECT = "com.siki.app.ACTION_REJECT_HANDOFF"
        const val EXTRA_HANDOFF_ID = "handoff_id"
        const val EXTRA_NOTIFICATION_ID = "notification_id"
    }
}
