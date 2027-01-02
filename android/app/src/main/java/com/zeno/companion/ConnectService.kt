package com.zeno.companion

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat

/** Keeps the Connect websocket alive in the background. The activity is a
 *  thin UI over ConnectManager; this service owns the long-lived socket. */
class ConnectService : Service() {
    @Volatile
    private var lastNotifiedState = ""
    private var serviceToken = 0

    private val listener = object : ConnectManager.Listener {
        override fun onState(state: String, paired: Boolean) {
            if (state == lastNotifiedState) return
            lastNotifiedState = state
            getSystemService(NotificationManager::class.java)
                ?.notify(NOTIFICATION_ID, buildNotification(state))
        }

        override fun onChat(mine: Boolean, text: String) = Unit
    }

    override fun onCreate() {
        super.onCreate()
        ConnectManager.init(applicationContext)
        ConnectManager.addListener(listener)
        val channel = NotificationChannel(
            CHANNEL_ID, "Zeno Companion", NotificationManager.IMPORTANCE_LOW)
        getSystemService(NotificationManager::class.java)?.createNotificationChannel(channel)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        intent?.getIntExtra("service_token", 0)?.takeIf { it > 0 }?.let { serviceToken = it }
        val notification = buildNotification("Connected to Zeno")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIFICATION_ID, notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
        if (!ConnectManager.connected &&
            ConnectManager.prefs()?.token?.isNotEmpty() == true) {
            ConnectManager.connectSaved(applicationContext)
        }
        return START_STICKY
    }

    override fun onTimeout(startId: Int, fgsType: Int) {
        stopSelf()
    }

    override fun onDestroy() {
        ConnectManager.removeListener(listener)
        ConnectManager.shutdown(serviceToken)
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun buildNotification(text: String): Notification =
        NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Zeno Companion")
            .setContentText(text)
            .setOngoing(true)
            .build()

    companion object {
        private const val CHANNEL_ID = "zeno_connect"
        private const val NOTIFICATION_ID = 4201
    }
}

// No boot receiver: Android 15 forbids starting dataSync foreground
// services from BOOT_COMPLETED (verified crash on emulator). The service
// restarts when the user next opens the app, which reconnects saved pairings.
