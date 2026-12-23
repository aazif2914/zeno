package com.zeno.companion

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import org.json.JSONObject

/** Forwards posted notifications to the paired PC (title/package/text only),
 *  where they land in Memory like the ADB relay's facts. Requires the user
 *  to grant notification access in Android Settings. */
class ZenoNotificationListener : NotificationListenerService() {
    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (sbn.packageName == packageName) return  // never forward our own FGS/status posts
        Log.i("ZenoNotif", "posted pkg=${sbn.packageName} id=${sbn.id}")
        val extras = sbn.notification.extras
        val payload = JSONObject()
            .put("kind", "notification")
            .put("package", sbn.packageName)
            .put("title", extras.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: "")
            .put("text", extras.getCharSequence(Notification.EXTRA_TEXT)?.toString() ?: "")
            .put("ts", sbn.postTime / 1000)
        ConnectManager.sendEvent(payload)
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification) {
        ConnectManager.sendEvent(JSONObject()
            .put("kind", "notification_removed")
            .put("package", sbn.packageName)
            .put("key", sbn.key))
    }
}
