package com.zeno.companion

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Bitmap
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.view.Display
import android.os.Bundle
import android.util.Base64
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Accessibility backbone for `ui_*` commands and screenshots.
 *  Password-field text is always redacted before anything leaves the phone. */
class ZenoAccessibilityService : AccessibilityService() {
    companion object {
        @Volatile
        private var instance: ZenoAccessibilityService? = null

        fun current(): ZenoAccessibilityService? = instance
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
    }

    override fun onUnbind(intent: android.content.Intent?): Boolean {
        if (instance === this) instance = null
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        if (instance === this) instance = null
        super.onDestroy()
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit
    override fun onInterrupt() = Unit

    fun dumpUi(): JSONObject {
        var root: AccessibilityNodeInfo? = null
        for (attempt in 0 until 10) {
            root = rootInActiveWindow
                ?: windows.firstOrNull {
                    it.type == android.view.accessibility.AccessibilityWindowInfo.TYPE_APPLICATION
                }?.root
            if (root != null) break
            Thread.sleep(500)
        }
        if (root == null) {
            return JSONObject().put("nodes", JSONArray())
                .put("root_class", "").put("password_present", false)
                .put("unavailable", true)
        }
        val nodes = JSONArray()
        var passwordPresent = false
        fun walk(node: AccessibilityNodeInfo, depth: Int) {
            if (nodes.length() >= 200 || depth > 12) return
            val rawText = node.text?.toString()
                ?: node.contentDescription?.toString() ?: ""
            val isPassword = node.isPassword
            if (isPassword) passwordPresent = true
            val rect = Rect()
            node.getBoundsInScreen(rect)
            if (rawText.isNotEmpty() || node.isClickable || node.isFocused || isPassword) {
                nodes.put(JSONObject()
                    .put("text", if (isPassword) "[redacted]" else rawText)
                    .put("visible", node.isVisibleToUser)
                    .put("enabled", node.isEnabled)
                    .put("class_name", node.className?.toString() ?: "")
                    .put("bounds", JSONArray().put(rect.left).put(rect.top)
                        .put(rect.right).put(rect.bottom))
                    .put("clickable", node.isClickable)
                    .put("focused", node.isFocused)
                    .put("password", isPassword))
            }
            for (i in 0 until node.childCount) {
                node.getChild(i)?.let { walk(it, depth + 1) }
            }
        }
        walk(root, 0)
        return JSONObject().put("nodes", nodes)
            .put("package", root.packageName?.toString() ?: "")
            .put("window_id", root.windowId)
            .put("root_class", root.className?.toString() ?: "")
            .put("password_present", passwordPresent)
    }

    // Resolve the reviewed node again on this device. Never fall back to a raw
    // gesture when the app, screen, label or position changed in transit.
    fun clickReviewed(params: JSONObject): Boolean {
        val root = rootInActiveWindow ?: return false
        val label = params.optString("label")
        val pkg = params.optString("package")
        val window = params.optInt("window_id", -1)
        if (label.isBlank() || pkg.isBlank() || root.packageName?.toString() != pkg ||
            window < 0 || root.windowId != window) return false
        var target: AccessibilityNodeInfo? = null
        var count = 0
        var reject = false
        fun match(node: AccessibilityNodeInfo): Boolean {
            val bounds = Rect()
            node.getBoundsInScreen(bounds)
            return node.isEnabled && node.isVisibleToUser && !node.isPassword && node.isClickable &&
                node.windowId == window && node.packageName?.toString() == pkg &&
                (node.text ?: node.contentDescription)?.toString() == label &&
                bounds.centerX() == params.optInt("x", -1) && bounds.centerY() == params.optInt("y", -1)
        }
        fun walk(node: AccessibilityNodeInfo, depth: Int) {
            if (reject) return
            if (++count > 1500 || depth > 32 || (node.isPassword && node.isVisibleToUser)) {
                reject = true
                return
            }
            if (match(node)) {
                if (target != null) reject = true
                target = node
            }
            for (i in 0 until node.childCount) node.getChild(i)?.let { walk(it, depth + 1) }
        }
        walk(root, 0)
        val current = target ?: return false
        return !reject && current.refresh() && match(current) &&
            current.performAction(AccessibilityNodeInfo.ACTION_CLICK)
    }

    private fun dispatch(description: GestureDescription): Boolean {
        val latch = CountDownLatch(1)
        var done = false
        val callback = object : GestureResultCallback() {
            override fun onCompleted(gestureDescription: GestureDescription?) {
                done = true
                latch.countDown()
            }

            override fun onCancelled(gestureDescription: GestureDescription?) {
                latch.countDown()
            }
        }
        dispatchGesture(description, callback, null)
        latch.await(3, TimeUnit.SECONDS)
        return done
    }

    fun tap(x: Int, y: Int): Boolean {
        val path = Path().apply { moveTo(x.toFloat(), y.toFloat()) }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, 100)).build()
        return dispatch(gesture)
    }

    fun swipe(x1: Int, y1: Int, x2: Int, y2: Int): Boolean {
        val path = Path().apply {
            moveTo(x1.toFloat(), y1.toFloat())
            lineTo(x2.toFloat(), y2.toFloat())
        }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, 300)).build()
        return dispatch(gesture)
    }

    fun typeText(text: String): Boolean {
        val focused = rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: return false
        val args = Bundle()
        args.putCharSequence(
            AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
        return focused.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
    }

    @Volatile
    var lastScreenshotError: Int = -1

    fun screenshotPngBase64(): String? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return null
        lastScreenshotError = -1
        val latch = CountDownLatch(1)
        var encoded: String? = null
        val executor = Executors.newSingleThreadExecutor()
        try {
            takeScreenshot(Display.DEFAULT_DISPLAY, executor, object : TakeScreenshotCallback {
                override fun onSuccess(result: ScreenshotResult) {
                    try {
                        val bitmap = Bitmap.wrapHardwareBuffer(result.hardwareBuffer, null)
                        if (bitmap != null) {
                            val copy = bitmap.copy(Bitmap.Config.ARGB_8888, true)
                            val out = ByteArrayOutputStream()
                            copy.compress(Bitmap.CompressFormat.PNG, 100, out)
                            encoded = Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
                        }
                    } catch (e: Exception) {
                        encoded = null
                    } finally {
                        latch.countDown()
                    }
                }

                override fun onFailure(errorCode: Int) {
                    lastScreenshotError = errorCode
                    latch.countDown()
                }
            })
            latch.await(10, TimeUnit.SECONDS)
        } catch (e: Exception) {
            return null
        } finally {
            executor.shutdown()
        }
        return encoded
    }
}
