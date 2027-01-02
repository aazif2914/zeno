package com.zeno.companion

import org.junit.Assert.*
import org.junit.Test

class PocketTasksTest {
    @Test fun failedSaveRestoresSelection() {
        val tasks = mutableListOf(PocketTask("sample", true))
        assertFalse(PocketTasks.toggle(tasks,0,false) { false })
        assertTrue(tasks.first().done)
        assertFalse(PocketTasks.toggle(tasks,0,false) { error("storage failure") })
        assertTrue(tasks.first().done)
        assertTrue(PocketTasks.toggle(tasks,0,false) { true })
        assertFalse(tasks.first().done)
    }

    @Test fun reopenAndComplete() {
        val items = PocketTasks.add(emptyList(), "கடை\n  வேலை")
        assertEquals("கடை வேலை", items.first().title)
        val done = items.map { it.copy(done = true) }
        assertEquals(done, PocketTasks.decode(PocketTasks.encode(done)))
        assertTrue(PocketTasks.decode("").isEmpty())
        assertTrue(runCatching { PocketTasks.add(items, items.first().title) }.isFailure)
        assertTrue(runCatching { PocketTasks.add(List(40) { items.first() }, "new") }.isFailure)
        assertTrue(runCatching { PocketTasks.decode("broken") }.isFailure)
    }
}
