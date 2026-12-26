package com.zeno.companion

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat

object ConnectAlerts {
    fun post(ctx: Context, kind: String) {
        val manager = ctx.getSystemService(NotificationManager::class.java) ?: return
        if (!manager.areNotificationsEnabled()) return
        val incoming = kind == "ring"
        val channel = if (incoming) "zeno_invites" else "zeno_reviews"
        manager.createNotificationChannel(NotificationChannel(channel,
            if (incoming) "Voice invitations" else "Reminders and reviews",
            NotificationManager.IMPORTANCE_HIGH))
        val intent = Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val open = PendingIntent.getActivity(ctx, 0, intent, PendingIntent.FLAG_IMMUTABLE)
        val notification = NotificationCompat.Builder(ctx, channel)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(if (incoming) "Incoming Zeno call" else "Zeno Connect")
            .setContentText(if (incoming) "Open to answer or decline" else "Open your private inbox for an update")
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setContentIntent(open).setAutoCancel(true).setTimeoutAfter(if (incoming) 60000L else 3600000L)
            .build()
        manager.notify(if (incoming) 4202 else 4203, notification)
    }
}
