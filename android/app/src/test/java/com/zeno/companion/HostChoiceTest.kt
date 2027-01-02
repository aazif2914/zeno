package com.zeno.companion

import org.junit.Assert.*
import org.junit.Test

class HostChoiceTest {
    @Test fun freshRestartAndReturn() {
        var saved = false
        fun open() = HostChoice({saved}, { saved=it; true })
        val store = { away: Boolean -> if (away) "away" else "desktop" }
        assertEquals(false to "desktop", open().restore(store))
        assertEquals("away", open().select(true, store))
        assertEquals(true to "away", open().restore(store))
        assertEquals("desktop", open().select(false, store))
        assertEquals(false to "desktop", open().restore(store))
    }

    @Test fun failureCannotSilentlySwitchHosts() {
        var saved = true
        val choice = HostChoice({saved}, { saved=it; true })
        assertNull(choice.select<String>(false) { error("locked") })
        assertTrue(saved)
        val opened = mutableListOf<Boolean>()
        assertNull(choice.restore<String> { opened.add(it); error("locked") })
        assertEquals(listOf(true),opened)
        assertNull(HostChoice({true}, {false}).select(false) { "desktop" })
    }
}
