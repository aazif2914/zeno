package com.zeno.companion

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

/** Device credential storage: encrypted at rest, plain fallback only if the
 *  platform crypto is unavailable (still better than in-memory-only). */
class SecureStore(context: Context, away: Boolean = false, pocket: Boolean = false) {
    private val prefs: SharedPreferences = try {
        val masterKey = MasterKey.Builder(context.applicationContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        EncryptedSharedPreferences.create(
            context.applicationContext,
            if (pocket) "zeno-pocket" else if (away) "zeno-away" else "zeno-connect",
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    } catch (e: Exception) {
        if (away || pocket) throw e
        context.applicationContext.getSharedPreferences("zeno-connect-plain", Context.MODE_PRIVATE)
    }

    var token: String
        get() = prefs.getString("token", "") ?: ""
        set(value) = prefs.edit().putString("token", value).apply()

    var endpoint: String
        get() = prefs.getString("endpoint", "") ?: ""
        set(value) = prefs.edit().putString("endpoint", value).apply()

    var deviceId: String
        get() = prefs.getString("device_id", "") ?: ""
        set(value) = prefs.edit().putString("device_id", value).apply()

    var tier: String
        get() = prefs.getString("tier", "") ?: ""
        set(value) = prefs.edit().putString("tier", value).apply()

    var fingerprint: String
        get() = prefs.getString("fingerprint", "") ?: ""
        set(value) = prefs.edit().putString("fingerprint", value).apply()

    fun clear() = prefs.edit().clear().apply()

    internal fun tasks() = PocketTasks.decode(prefs.getString("tasks", "") ?: "")
    internal fun saveTasks(items: List<PocketTask>) =
        prefs.edit().putString("tasks", PocketTasks.encode(items)).commit()

    var wakeAddress: String
        get() = prefs.getString("wake_pc", "") ?: ""
        set(value) = prefs.edit().putString("wake_pc", value).apply()
}
