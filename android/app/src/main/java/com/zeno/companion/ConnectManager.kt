package com.zeno.companion

import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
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
        fun onLive(kind: String, payload: JSONObject) {}
    }

    private val listeners = CopyOnWriteArrayList<Listener>()
    private val executor = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private var store: SecureStore? = null
    @Volatile
    var away = false
        private set

    private fun choice(context: Context): HostChoice {
        val settings = context.applicationContext.getSharedPreferences("zeno-host", Context.MODE_PRIVATE)
        return HostChoice({ settings.getBoolean("away", false) },
            { settings.edit().putBoolean("away", it).commit() })
    }

    @Synchronized
    fun selectHost(context: Context, useAway: Boolean): Boolean {
        val next = choice(context).select(useAway) { SecureStore(context, it) } ?: return false
        disconnect(forget = false)
        away = useAway
        store = next
        return true
    }
    private var appCtx: Context? = null
    private var client: ConnectClient? = null

    @Volatile
    private var clientGeneration = 0
    @Volatile
    private var activeServiceToken = 0
    private var pendingPair: PairingLink? = null

    fun currentGeneration(): Int = clientGeneration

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
            val settings = context.applicationContext.getSharedPreferences("zeno-host", Context.MODE_PRIVATE)
            away = settings.getBoolean("away", false)
            val selected = choice(context).restore { SecureStore(context, it) } ?: return
            away = selected.first
            store = selected.second
        } else if (appCtx == null) {
            appCtx = context.applicationContext
        }
    }

    private val poll = object : Runnable {
        override fun run() {
            if (!connected) return
            live("inbox")
            main.postDelayed(this, 8000)
        }
    }
    fun live(kind: String, payload: JSONObject = JSONObject()): Boolean =
        connected && !away && sendEnvelope(kind, payload)
    private var seen = setOf<String>()
    var inbox = JSONObject()
        private set
    var ringing = false
    private fun liveUpdate(ctx: Context, kind: String, data: JSONObject) {
        val generation = clientGeneration
        main.post {
            if (!connected || generation != clientGeneration) return@post
            var alert = kind == "ring" || kind == "notice"
            if (kind == "inbox") {
                inbox = data
                val ids = mutableSetOf<String>()
                for (group in listOf("requests","reminders")) {
                    val rows = data.optJSONArray(group) ?: continue
                    for (i in 0 until rows.length()) ids.add(group + rows.getJSONObject(i).optString("id"))
                }
                alert = (ids - seen).isNotEmpty()
                seen = ids
                if (!data.optBoolean("enabled")) ringing = false
            }
            if (kind == "ring") ringing = true
            if (alert) ConnectAlerts.post(ctx, kind)
            listeners.forEach { it.onLive(kind, data) }
        }
    }

    fun prefs(): SecureStore? = store
    fun addListener(l: Listener) = listeners.add(l)
    fun removeListener(l: Listener) = listeners.remove(l)

    private fun notifyState(state: String, paired: Boolean) {
        val generation = clientGeneration
        main.post { if (generation == clientGeneration) listeners.forEach { it.onState(state, paired) } }
    }

    private fun notifyChat(mine: Boolean, text: String) {
        val generation = clientGeneration
        main.post { if (generation == clientGeneration) listeners.forEach { it.onChat(mine, text) } }
    }

    fun connectTo(context: Context, link: PairingLink) {
        init(context)
        val s = store ?: return
        main.removeCallbacks(reconnectRunnable)
        pendingPair = link
        shouldConnect = true
        reconnectAttempt = 0
        openClient(context, link.wsUrl, link.fingerprint)
        notifyState("Pairing…", false)
    }

    fun connectSaved(context: Context): Boolean {
        init(context)
        val s = store ?: return false
        if (!s.endpoint.startsWith("wss://") || s.fingerprint.length != 64 || s.token.isEmpty()) return false
        pendingPair = null
        shouldConnect = true
        openClient(context, s.endpoint, s.fingerprint)
        notifyState("Reconnecting…", true)
        return true
    }

    private fun openClient(context: Context, url: String, fingerprint: String) {
        main.removeCallbacks(reconnectRunnable)
        val generation = ++clientGeneration
        connected = false
        seen = emptySet()
        inbox = JSONObject()
        ringing = false
        client?.disconnect()
        client = ConnectClient(fingerprint, object : ConnectClient.Listener {
            override fun onHello() {
                main.post {
                    if (generation != clientGeneration) return@post
                    val link = pendingPair
                    val s = store
                    when {
                        link != null -> sendEnvelope("pair", JSONObject()
                            .put("code", link.code).put("name", "Zeno for Android"))
                        s != null && s.token.isNotEmpty() -> sendEnvelope("auth", JSONObject()
                            .put("token", s.token))
                        else -> notifyState("Open a fresh pairing QR from the selected host.", false)
                    }
                }
            }

            override fun onMessage(msg: JSONObject) {
                main.post { if (generation == clientGeneration) handleMessage(context, msg) }
            }

            override fun onClosed() {
                main.post { if (generation == clientGeneration) handleDrop(context) }
            }

            override fun onFailure(error: Exception) {
                main.post { if (generation == clientGeneration) handleDrop(context) }
            }
        }).also { it.connect(url) }
    }

    private fun handleMessage(context: Context, msg: JSONObject) {
        val type = msg.optString("type")
        if (away && type !in setOf("pair_ok", "auth_ok", "chat_reply", "notice", "error")) return
        val payload = msg.optJSONObject("payload") ?: JSONObject()
        when (type) {
            "pair_ok", "auth_ok" -> {
                connected = true
                reconnectAttempt = 0
                store?.let { s ->
                    pendingPair?.let { s.endpoint = it.wsUrl; s.fingerprint = it.fingerprint }
                    if (payload.has("token")) s.token = payload.optString("token")
                    s.deviceId = payload.optString("device_id", s.deviceId)
                    s.tier = payload.optString("tier", s.tier)
                }
                pendingPair = null
                main.removeCallbacks(poll)
                if (!away) main.post(poll)
                notifyState(
                    if (away) "Away · private chat only" else "Paired · ${payload.optString("tier", "")} · ${payload.optString("name", "")}",
                    true)
                if (!serviceStarted) {
                    serviceStarted = true
                    val token = ++activeServiceToken
                    ContextCompat.startForegroundService(
                        context,
                        Intent(context, ConnectService::class.java).putExtra("service_token", token),
                    )
                }
            }
            "inbox", "notice", "voice", "ring" -> liveUpdate(context.applicationContext, type, payload)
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
                if (!connected || away) return
                val epoch = clientGeneration
                val requestId = msg.optString("request_id")
                val action = payload.optString("action")
                val params = payload.optJSONObject("params") ?: JSONObject()
                val ctx = context.applicationContext
                executor.execute {
                    if (!connected || away || epoch != clientGeneration) return@execute
                    val result = CommandHandler.execute(ctx, action, params)
                    main.post {
                        if (connected && !away && epoch == clientGeneration) {
                            sendEnvelope("result", result, requestId)
                        }
                    }
                }
            }
        }
    }

    private fun handleDrop(context: Context) {
        connected = false
        ringing = false
        inbox = JSONObject()
        main.removeCallbacks(poll)
        if (!shouldConnect) return
        notifyState("Disconnected — reconnecting…", store?.token?.isNotEmpty() == true)
        val delay = minOf(30_000L, 1000L shl minOf(reconnectAttempt, 5))
        reconnectAttempt++
        main.removeCallbacks(reconnectRunnable)
        main.postDelayed(reconnectRunnable, delay)
    }

    fun sendChat(text: String): Boolean =
        connected && sendEnvelope("chat", JSONObject().put("text", text))

    /** Fire-and-forget device event (notifications etc.) to the PC. */
    fun sendEvent(payload: JSONObject) {
        val generation = clientGeneration
        main.post {
            if (generation == clientGeneration && connected && !away) sendEnvelope("event", payload)
        }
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
        ++clientGeneration
        main.removeCallbacks(poll)
        ringing = false
        inbox = JSONObject()
        if (forget) store?.clear()
        appCtx?.let { it.stopService(Intent(it, ConnectService::class.java)) }
        serviceStarted = false
        ++activeServiceToken
        client?.disconnect()
        client = null
        notifyState("Disconnected.", !forget && store?.token?.isNotEmpty() == true)
    }

    fun shutdown(token: Int = activeServiceToken) {
        if (token != activeServiceToken) return // Old service closing after a newer host connected
        if (!serviceStarted && shouldConnect) return // Old service closing during a host switch
        ++clientGeneration
        connected = false
        serviceStarted = false
        main.removeCallbacks(poll)
        shouldConnect = false
        main.removeCallbacks(reconnectRunnable)
        client?.disconnect()
        client = null
    }

    private fun sendEnvelope(type: String, payload: JSONObject, requestId: String = ""): Boolean {
        val env = JSONObject()
            .put("type", type)
            .put("request_id", requestId)
            .put("ts", System.currentTimeMillis() / 1000)
            .put("payload", payload)
        return client?.send(env) == true
    }
}
