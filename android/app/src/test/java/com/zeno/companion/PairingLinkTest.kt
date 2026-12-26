package com.zeno.companion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingLinkTest {
    private val code = "aBcD1234aBcD1234aBcD1234"

    @Test
    fun validWsLinkParses() {
        val link = parsePairingLink("ws://192.168.1.20:8767/connect#pair=$code")
        assertNotNull(link)
        assertEquals("ws://192.168.1.20:8767/connect", link!!.wsUrl)
        assertEquals(code, link.code)
        assertEquals("", link.fingerprint)
    }

    @Test
    fun wssFingerprintCapturedLowercase() {
        val fp = "AB".repeat(32)
        val link = parsePairingLink("wss://10.0.0.5:8767/connect#pair=$code&fp=$fp")
        assertNotNull(link)
        assertEquals(fp.lowercase(), link!!.fingerprint)
    }

    @Test
    fun rejectsWrongPortSchemeHostAndQuery() {
        assertNull(parsePairingLink("ws://192.168.1.20:8766/connect#pair=$code"))
        assertNull(parsePairingLink("http://192.168.1.20:8767/connect#pair=$code"))
        assertNull(parsePairingLink("ws://8.8.8.8:8767/connect#pair=$code"))
        assertNull(parsePairingLink("ws://192.168.1.20:8767/connect?x=1#pair=$code"))
        assertNull(parsePairingLink("ws://user@192.168.1.20:8767/connect#pair=$code"))
        assertNull(parsePairingLink("not a url"))
    }

    @Test
    fun secureOverlayRequiresFingerprint() {
        val url = "wss://100.77.4.2:8767/connect#pair=$code"
        assertNull(parsePairingLink(url))
        assertNotNull(parsePairingLink(url + "&fp=" + "ad".repeat(32)))
        assertNull(parsePairingLink(url.replace("100.77","100.128") + "&fp=" + "ad".repeat(32)))
    }

    @Test
    fun lanBoundaries() {
        assertTrue(isLanHost("172.16.0.1"))
        assertTrue(isLanHost("172.31.255.254"))
        assertTrue(isLanHost("10.1.2.3"))
        assertTrue(!isLanHost("172.15.0.1"))
        assertTrue(!isLanHost("172.32.0.1"))
        assertTrue(!isLanHost("192.168.1"))
        assertTrue(!isLanHost("192.168.01.1"))
    }
}
