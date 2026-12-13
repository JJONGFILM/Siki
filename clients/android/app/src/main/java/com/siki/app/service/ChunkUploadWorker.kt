package com.siki.app.service

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.siki.app.data.ServerConfigStore
import com.siki.app.data.SikiApiClient
import com.siki.app.data.WalChunkQueue
import java.util.concurrent.TimeUnit

/**
 * Drains queued offline WAL chunks to the Siki server with exponential backoff.
 */
class ChunkUploadWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val queue = WalChunkQueue(applicationContext)
        val api = SikiApiClient(ServerConfigStore(applicationContext))

        var allSucceeded = true
        for (chunk in queue.listPending()) {
            val uploadResult = api.uploadChunk(chunk)
            if (uploadResult.isSuccess) {
                queue.markUploaded(chunk)
            } else {
                allSucceeded = false
            }
        }
        return if (allSucceeded) Result.success() else Result.retry()
    }

    companion object {
        private const val UNIQUE_WORK_NAME = "siki_wal_drain"

        fun schedule(context: Context) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val req = OneTimeWorkRequestBuilder<ChunkUploadWorker>()
                .setConstraints(constraints)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context)
                .enqueueUniqueWork(UNIQUE_WORK_NAME, ExistingWorkPolicy.REPLACE, req)
        }
    }
}
