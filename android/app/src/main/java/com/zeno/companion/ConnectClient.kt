package com.zeno.companion

import android.util.Base64
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.net.URI
import java.util.concurrent.TimeUnit

data class PairingLink(val wsUrl: String, val code: String, val fingerprint: String)

private val PAIR_CODE = Regex("pair=([A-Za-z0-9_-]{20,80})")

fun isLanHost(host: String?): Boolean {
    if (host.isNullOrEmpty()) return false
    val parts = host.split(".")
    if (parts.size != 4) return false
    val octets = parts.map { it.toIntOrNull() ?: return false }
    if (octets.any { it !in 0..255 }) return false
    if (parts.any { it.length > 1 && it.startsWith("0") }) return false
    return octets[0] == 10 || (octets[0] == 192 && octets[1] == 168) ||
        (octets[0] == 172 && octets[1] in 16..31)
}

/** Strict pairing-link validation (mirrors the Java predecessor's rules):
 *  ws/wss scheme, port 8767, LAN host, /connect path, no userinfo/query. */
fun parsePairingLink(raw: String): PairingLink? {
    val uri = try {
        URI(raw.trim())
    } catch (e: Exception) {
        return null
    }
    val scheme = uri.scheme?.lowercase() ?: return null
    if (scheme != "ws" && scheme != "wss") return null
    if (uri.port != 8767 || !isLanHost(uri.host)) return null
    if (uri.userInfo != null || uri.rawQuery != null) return null
    if (uri.path != "/connect") return null
    val fragment = uri.rawFragment ?: return null
    val code = PAIR_CODE.find(fragment)?.groupValues?.get(1) ?: return null
    val fp = Regex("fp=([0-9a-fA-F]{64})").find(fragment)?.groupValues?.get(1) ?: ""
    val wsUrl = "$scheme://${uri.host}:8767/connect"
    return PairingLink(wsUrl, code, fp.lowercase())
}

class ConnectClient(
    private val fingerprintHex: String,
    private val listener: Listener,
) {
    interface Listener {
        fun onHello()
        fun onMessage(msg: JSONObject)
        fun onClosed()
        fun onFailure(error: Exception)
    }

    private var socket: WebSocket? = null

    private fun pinningBuilder(): OkHttpClient.Builder {
        val builder = OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(0, TimeUnit.MILLISECONDS) // long-lived socket; ping keepalive is server-driven
            .pingInterval(30, TimeUnit.SECONDS)
        if (fingerprintHex.length == 64) {
            val raw = ByteArray(32) { fingerprintHex.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
            builder.certificatePinner(okhttp3.CertificatePinner.Builder()
                .add("**", "sha256/" + Base64.encodeToString(raw, Base64.NO_WRAP))
                .build())
        }
        return builder
    }

    fun connect(url: String) {
        disconnect()
        val request = Request.Builder().url(url).build()
        socket = pinningBuilder().build().newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                listener.onHello()
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                val msg = try {
                    JSONObject(text)
                } catch (e: Exception) {
                    return
                }
                listener.onMessage(msg)
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                listener.onClosed()
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                listener.onFailure(t as? Exception ?: Exception(t.message ?: "socket failure"))
            }
        })
    }

    fun send(msg: JSONObject): Boolean = socket?.send(msg.toString()) == true

    fun disconnect() {
        socket?.close(1000, "client closing")
        socket = null
    }
}
