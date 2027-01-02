package com.zeno.companion

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress

/** One explicit Wake-on-LAN request to the owner's Ethernet adapter. */
internal object WakePc {
    fun packet(address: String): ByteArray {
        val raw = address.trim().replace(":", "").replace("-", "")
        require(raw.matches(Regex("[A-Fa-f0-9]{12}")) && raw != "000000000000")
        val bytes = raw.chunked(2).map { it.toInt(16).toByte() }
        require((bytes.first().toInt() and 1) == 0)
        return ByteArray(102) { if (it < 6) 0xff.toByte() else bytes[it % 6] }
    }

    fun send(context: Context, address: String) {
        val manager = context.getSystemService(ConnectivityManager::class.java)
        val network = manager.activeNetwork ?: error("offline")
        require(manager.getNetworkCapabilities(network)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true)
        val data = packet(address)
        DatagramSocket().use { socket ->
            network.bindSocket(socket)
            socket.broadcast = true
            socket.send(DatagramPacket(data, data.size, InetAddress.getByName("255.255.255.255"), 9))
        }
    }
}
