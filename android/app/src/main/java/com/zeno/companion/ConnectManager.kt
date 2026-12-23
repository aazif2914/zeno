package com.zeno.companion

import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.core.content.ContextCompat
import org.json.JSONObject
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors

/** Owns the Connect websocket lifecycle: pair/auth, chat, phone commands,
 *  reconnect backoff, and credential persistence. The foreground service
 *  hosts this object so the connection survives the activity. */
object ConnectManager {
    interface Listener {
        fun onState(state: String, paired: Boolean)
        fun onChat(mine: Boolean, text: String)
    }

    private val listeners = CopyOnWriteArrayList<Listener>()
    private val executor = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private var store: SecureStore? = null
    private var appCtx: Context? = null
    private var client: ConnectClient? = null

    @Volatile
    private var clientGeneration = 0
    private var pendingPair: PairingLink? = null

    @Volatile
    var shouldConnect = false

    @Volatile
    var connected = false
        private set

    @Volatile
    private var serviceStarted = false

    private var reconnectAttempt = 0
    private val reconnectRunnable = Runnable {
        val ctx = appCtx ?: return@Runnable
        val s = store ?: return@Runnable
        if (shouldConnect && s.endpoint.isNotEmpty()) {
            openClient(ctx, s.endpoint, s.fingerprint)
        }
    }

    @Synchronized
    fun init(context: Context) {
        if (store == null) {
            appCtx = context.applicationContext
            store = SecureStore(context)
        } else if (appCtx == null) {
            appCtx = context.applicationContext
        }
    }

    fun prefs(): SecureStore? = store
    fun addListener(l: Listener) = listeners.add(l)
    fun removeListener(l: Listener) = listeners.remove(l)

    private fun notifyState(state: String, paired: Boolean) {
        main.post { listeners.forEach { it.onState(state, paired) } }
    }

    private fun notifyChat(mine: Boolean, text: String) {
        main.post { listeners.forEach { it.onChat(mine, text) } }
    }

    fun connectTo(context: Context, link: PairingLink) {
        init(context)
        val s = store ?: return
        s.endpoint = link.wsUrl
        s.fingerprint = link.fingerprint
        pendingPair = link
        shouldConnect = true
        reconnectAttempt = 0
        openClient(context, link.wsUrl, link.fingerprint)
        notifyState("Pairing…", false)
    }

    fun connectSaved(context: Context): Boolean {
        init(context)
        val s = store ?: return false
        if (s.endpoint.isEmpty() || s.token.isEmpty()) return false
        pendingPair = null
        shouldConnect = true
        openClient(context, s.endpoint, s.fingerprint)
        notifyState("Reconnecting…", true)
        return true
    }

    private fun openClient(context: Context, url: String, fingerprint: String) {
        client?.disconnect()
        val generation = ++clientGeneration
        client = ConnectClient(fingerprint, object : ConnectClient.Listener {
            override fun onHello() {
                if (generation != clientGeneration) return
                val link = pendingPair
                val s = store
                when {
                    link != null -> sendEnvelope("pair", JSONObject()
                        .put("code", link.code).put("name", "Zeno for Android"))
                    s != null && s.token.isNotEmpty() -> sendEnvelope("auth", JSONObject()
                        .put("token", s.token))
                    else -> notifyState("Open a fresh pairing QR from the PC.", false)
                }
            }

            override fun onMessage(msg: JSONObject) {
                if (generation == clientGeneration) handleMessage(context, msg)
            }

            override fun onClosed() {
                if (generation == clientGeneration) handleDrop(context)
            }

            override fun onFailure(error: Exception) {
                if (generation == clientGeneration) handleDrop(context)
            }
        }).also { it.connect(url) }
    }

    private fun handleMessage(context: Context, msg: JSONObject) {
        val type = msg.optString("type")
        val payload = msg.optJSONObject("payload") ?: JSONObject()
        when (type) {
            "pair_ok", "auth_ok" -> {
                connected = true
                reconnectAttempt = 0
                store?.let { s ->
                    if (payload.has("token")) s.token = payload.optString("token")
                    s.deviceId = payload.optString("device_id", s.deviceId)
                    s.tier = payload.optString("tier", s.tier)
                }
                pendingPair = null
                notifyState(
                    "Paired · ${payload.optString("tier", "")} · ${payload.optString("name", "")}",
                    true)
                if (!serviceStarted) {
                    serviceStarted = true
                    ContextCompat.startForegroundService(
                        context, Intent(context, ConnectService::class.java))
                }
            }
            "chat_reply" -> notifyChat(false, payload.optString("text"))
            "error" -> {
                val text = payload.optString("error", "Zeno error")
                if (text.contains("Pair this phone again")) {
                    store?.token = ""
                    shouldConnect = false
                    pendingPair = null
                }
                notifyState(text, false)
            }
            "execute" -> {
                val action = payload.optString("action")
                val params = payload.optJSONObject("params") ?: JSONObject()
                val ctx = context.applicationContext
                executor.execute {
                    val result = CommandHandler.execute(ctx, action, params)
                    sendEnvelope("result", result, msg.optString("request_id"))
                }
            }
        }
    }

    private fun handleDrop(context: Context) {
        connected = false
        if (!shouldConnect) return
        notifyState("Disconnected — reconnecting…", store?.token?.isNotEmpty() == true)
        val delay = minOf(30_000L, 1000L shl minOf(reconnectAttempt, 5))
        reconnectAttempt++
        main.removeCallbacks(reconnectRunnable)
        main.postDelayed(reconnectRunnable, delay)
    }

    fun sendChat(text: String) {
        sendEnvelope("chat", JSONObject().put("text", text))
    }

    /** Fire-and-forget device event (notifications etc.) to the PC. */
    fun sendEvent(payload: JSONObject) {
        val c = client
        if (c == null) {
            Log.w("ZenoConnect", "sendEvent dropped: no client")
            return
        }
        sendEnvelope("event", payload)
    }

    /** forget=true asks the PC to revoke this device and clears local state. */
    fun disconnect(forget: Boolean) {
        if (forget) {
            sendEnvelope("disconnect", JSONObject())
        }
        shouldConnect = false
        connected = false
        pendingPair = null
        main.removeCallbacks(reconnectRunnable)
        if (forget) store?.clear()
        client?.disconnect()
        client = null
        notifyState("Disconnected.", false)
    }

    fun shutdown() {
        shouldConnect = false
        main.removeCallbacks(reconnectRunnable)
        client?.disconnect()
        client = null
    }

    private fun sendEnvelope(type: String, payload: JSONObject, requestId: String = "") {
        val env = JSONObject()
            .put("type", type)
            .put("request_id", requestId)
            .put("ts", System.currentTimeMillis() / 1000)
            .put("payload", payload)
        client?.send(env)
    }
}
