package com.zeno.companion

/** Phone-only checklist. Entries are never converted into remote commands. */
internal data class PocketTask(val title: String, val done: Boolean = false)

internal object PocketTasks {
    fun toggle(items: MutableList<PocketTask>, index: Int, checked: Boolean,
               save: (List<PocketTask>) -> Boolean): Boolean {
        val updated = items[index].copy(done = checked)
        val candidate = items.toMutableList().apply { this[index] = updated }
        if (!runCatching { save(candidate) }.getOrDefault(false)) return false
        items[index] = updated
        return true
    }

    fun add(items: List<PocketTask>, value: String): List<PocketTask> {
        val title = value.trim().replace(Regex("\\s+"), " ")
        require(title.length in 1..180 && items.size < 40)
        require(items.none { !it.done && it.title.equals(title, ignoreCase = true) })
        return items + PocketTask(title)
    }

    fun encode(items: List<PocketTask>) = items.joinToString("\n") {
        (if (it.done) "1" else "0") + it.title
    }

    fun decode(saved: String): List<PocketTask> {
        if (saved.isEmpty()) return emptyList()
        val rows = saved.split('\n')
        require(rows.size <= 40)
        return rows.map {
            require(it.length in 2..181 && it.first() in "01")
            PocketTask(it.drop(1), it.first() == '1')
        }
    }
}
