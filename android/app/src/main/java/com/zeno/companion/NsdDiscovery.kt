package com.zeno.companion

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Build
import java.util.concurrent.Executors

/** Finds Zeno PCs advertising `_zeno._tcp` on the local network.
 *  Discovery only learns the address; pairing still needs the PC's QR code. */
class NsdDiscovery(context: Context, private val onFound: (String, Int) -> Unit) {
    private val nsd =
        context.applicationContext.getSystemService(Context.NSD_SERVICE) as NsdManager
    private var listener: NsdManager.DiscoveryListener? = null
    private val callbacks = mutableListOf<NsdManager.ServiceInfoCallback>()
    private val executor = Executors.newSingleThreadExecutor()

    fun start() {
        if (listener != null) return
        val discoveryListener = object : NsdManager.DiscoveryListener {
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) = stop()
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) = Unit
            override fun onDiscoveryStarted(serviceType: String) = Unit
            override fun onDiscoveryStopped(serviceType: String) = Unit
            override fun onServiceLost(serviceInfo: NsdServiceInfo) = Unit

            override fun onServiceFound(serviceInfo: NsdServiceInfo) {
                if (Build.VERSION.SDK_INT >= 34) {
                    try {
                        val callback = object : NsdManager.ServiceInfoCallback {
                            override fun onServiceUpdated(info: NsdServiceInfo) {
                                val host = info.host?.hostAddress
                                if (host != null) onFound(host, info.port)
                            }

                            override fun onServiceInfoCallbackRegistrationFailed(errorCode: Int) = Unit
                            override fun onServiceInfoCallbackUnregistered() = Unit
                            override fun onServiceLost() = Unit
                        }
                        nsd.registerServiceInfoCallback(serviceInfo, executor, callback)
                        synchronized(callbacks) { callbacks.add(callback) }
                    } catch (e: Exception) {
                        resolveLegacy(serviceInfo)
                    }
                } else {
                    resolveLegacy(serviceInfo)
                }
            }
        }
        listener = discoveryListener
        try {
            nsd.discoverServices("_zeno._tcp", NsdManager.PROTOCOL_DNS_SD, discoveryListener)
        } catch (e: Exception) {
            listener = null
        }
    }

    @Suppress("DEPRECATION")
    private fun resolveLegacy(serviceInfo: NsdServiceInfo) {
        try {
            nsd.resolveService(serviceInfo, object : NsdManager.ResolveListener {
                override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) = Unit
                override fun onServiceResolved(info: NsdServiceInfo) {
                    val host = info.host?.hostAddress
                    if (host != null) onFound(host, info.port)
                }
            })
        } catch (e: Exception) {
            Unit
        }
    }

    fun stop() {
        listener?.let {
            try {
                nsd.stopServiceDiscovery(it)
            } catch (e: Exception) {
                Unit
            }
        }
        listener = null
        synchronized(callbacks) {
            callbacks.forEach { runCatching { nsd.unregisterServiceInfoCallback(it) } }
            callbacks.clear()
        }
        executor.shutdownNow()
    }
}
