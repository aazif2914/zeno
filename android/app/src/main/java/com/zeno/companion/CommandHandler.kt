package com.zeno.companion

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.media.RingtoneManager
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.view.KeyEvent
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** Executes PC-approved commands on this phone. Every result is honest:
 *  unsupported actions say so instead of pretending to succeed. */
object CommandHandler {

    private fun ok(data: JSONObject) = JSONObject()
        .put("success", true).put("data", data).put("error_code", "").put("error", "")

    private fun fail(code: String, message: String) = JSONObject()
        .put("success", false).put("data", JSONObject())
        .put("error_code", code).put("error", message)

    private fun normalize(s: String): String =
        s.lowercase().replace(Regex("[^a-z0-9]"), "")

    private fun batteryData(context: Context): JSONObject {
        val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = intent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = intent?.getIntExtra(BatteryManager.EXTRA_SCALE, -1) ?: -1
        val status = intent?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        val percent = if (level >= 0 && scale > 0) level * 100 / scale else -1
        val charging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
            status == BatteryManager.BATTERY_STATUS_FULL
        return JSONObject().put("level_percent", percent).put("charging", charging)
    }

    fun execute(context: Context, action: String, params: JSONObject): JSONObject {
        return try {
            when (action) {
                "get_battery" -> ok(batteryData(context))
                "get_device_info" -> ok(JSONObject()
                    .put("brand", Build.BRAND).put("model", Build.MODEL)
                    .put("device", Build.DEVICE).put("android", Build.VERSION.RELEASE)
                    .put("sdk", Build.VERSION.SDK_INT)
                    .put("battery", batteryData(context)))
                "launch_app" -> launchApp(context, params.optString("app_name"))
                "open_url" -> openUrl(context, params.optString("url"))
                "volume_get" -> volumeGet(context)
                "volume_set" -> volumeSet(context, params.optInt("level", -1))
                "flashlight_on" -> torch(context, true)
                "flashlight_off" -> torch(context, false)
                "ring_phone" -> ring(context)
                "clipboard_get" -> clipboardGet(context)
                "clipboard_set" -> clipboardSet(context, params.optString("text"))
                "media_control" -> mediaControl(context, params.optString("action"))
                "file_list" -> fileList(context, params.optString("path", ""))
                "file_read" -> fileRead(context, params.optString("path", ""))
                "file_write" -> fileWrite(context, params.optString("path", ""), params.optString("content", ""))
                "file_delete" -> fileDelete(context, params.optString("path", ""))
                "ui_dump" -> uiDump()
                "ui_tap" -> uiTap(params)
                "ui_swipe" -> uiSwipe(params)
                "ui_type" -> uiType(params)
                "capture_screen" -> captureScreen()
                "take_photo" -> fail("unsupported",
                    "Open Camera on your phone and take the photo there.")
                "close_app" -> fail("unsupported",
                    "Open Recents on your phone and swipe the app away. Zeno cannot force-stop it.")
                else -> fail("unknown_command", "unknown command: $action")
            }
        } catch (e: Exception) {
            fail("error", e.message ?: "command failed")
        }
    }

    private fun launchApp(context: Context, appName: String): JSONObject {
        val query = normalize(appName)
        if (query.isEmpty()) return fail("invalid_params", "app_name is required")
        val pm = context.packageManager
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val apps = pm.queryIntentActivities(intent, 0)
        var best: Pair<Int, String>? = null // score, package
        for (info in apps) {
            val label = normalize(info.loadLabel(pm).toString())
            val pkg = normalize(info.activityInfo.packageName)
            val score = when {
                pkg == query || label == query -> 100
                label.startsWith(query) || pkg.startsWith(query) -> 80
                label.contains(query) || pkg.contains(query) -> 50
                else -> 0
            }
            if (score > 0 && (best == null || score > best!!.first)) {
                best = score to info.activityInfo.packageName
            }
        }
        val target = best?.second ?: return fail("not_found", "no app matching '$appName'")
        val launch = pm.getLaunchIntentForPackage(target) ?: return fail("not_found", "app has no launcher")
        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(launch)
        return ok(JSONObject().put("package", target).put("query", appName))
    }

    private fun openUrl(context: Context, url: String): JSONObject {
        val uri = Uri.parse(url)
        if (uri.scheme != "http" && uri.scheme != "https") {
            return fail("invalid_params", "only http/https URLs are allowed")
        }
        val intent = Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        context.startActivity(intent)
        return ok(JSONObject().put("url", url))
    }

    private fun volumeGet(context: Context): JSONObject {
        val am = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        val current = am.getStreamVolume(AudioManager.STREAM_MUSIC)
        val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        val percent = if (max > 0) current * 100 / max else -1
        return ok(JSONObject().put("level_percent", percent).put("index", current).put("max", max))
    }

    private fun volumeSet(context: Context, levelPercent: Int): JSONObject {
        if (levelPercent !in 0..100) return fail("invalid_params", "level must be 0-100")
        val am = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        val index = levelPercent * max / 100
        am.setStreamVolume(AudioManager.STREAM_MUSIC, index, 0)
        return ok(JSONObject().put("level_percent", levelPercent).put("index", index))
    }

    private fun torch(context: Context, on: Boolean): JSONObject {
        val cm = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
        val id = cm.cameraIdList.firstOrNull { camId ->
            cm.getCameraCharacteristics(camId)
                .get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
        } ?: return fail("unsupported", "no flash light available")
        cm.setTorchMode(id, on)
        return ok(JSONObject().put("on", on))
    }

    private fun ring(context: Context): JSONObject {
        val vibrator: Vibrator? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            (context.getSystemService(Context.VIBRATOR_MANAGER_SERVICE) as? VibratorManager)?.defaultVibrator
        } else {
            @Suppress("DEPRECATION")
            context.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
        }
        vibrator?.vibrate(VibrationEffect.createWaveform(
            longArrayOf(0, 250, 150, 250, 150, 400), -1))
        val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
        val ringtone = RingtoneManager.getRingtone(context, uri)
        ringtone?.play()
        Handler(Looper.getMainLooper()).postDelayed({ runCatching { ringtone?.stop() } }, 4000)
        return ok(JSONObject().put("ringing", true))
    }

    private fun clipboardGet(context: Context): JSONObject {
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val text = cm.primaryClip?.takeIf { it.itemCount > 0 }
            ?.getItemAt(0)?.coerceToText(context)?.toString() ?: ""
        return ok(JSONObject().put("text", text))
    }

    private fun clipboardSet(context: Context, text: String): JSONObject {
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("Zeno", text))
        return ok(JSONObject().put("length", text.length))
    }

    private fun mediaControl(context: Context, action: String): JSONObject {
        val code = when (action.lowercase()) {
            "play", "pause", "play_pause", "toggle" -> KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
            "next" -> KeyEvent.KEYCODE_MEDIA_NEXT
            "previous", "prev" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS
            else -> return fail("invalid_params", "action must be play/pause/next/previous")
        }
        val am = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code))
        am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
        return ok(JSONObject().put("action", action))
    }

    private fun accessibilityMissing() = fail(
        "accessibility_disabled",
        "Enable the Zeno Accessibility Service in Android Settings > Accessibility")

    private fun uiDump(): JSONObject {
        val service = ZenoAccessibilityService.current() ?: return accessibilityMissing()
        return ok(service.dumpUi())
    }

    private fun uiTap(params: JSONObject): JSONObject {
        val service = ZenoAccessibilityService.current() ?: return accessibilityMissing()
        val x = params.optInt("x", -1)
        val y = params.optInt("y", -1)
        if (x < 0 || y < 0) return fail("invalid_params", "x and y are required")
        if (params.has("label")) {
            return if (service.clickReviewed(params)) ok(JSONObject().put("reviewed", true))
            else fail("target_changed", "Reviewed control is unavailable. Check the phone screen.")
        }
        return if (service.tap(x, y)) ok(JSONObject().put("x", x).put("y", y))
        else fail("error", "tap dispatch failed")
    }

    private fun uiSwipe(params: JSONObject): JSONObject {
        val service = ZenoAccessibilityService.current() ?: return accessibilityMissing()
        val x = params.optInt("x1", params.optInt("x", -1))
        val y = params.optInt("y1", params.optInt("y", -1))
        val x2 = params.optInt("x2", -1); val y2 = params.optInt("y2", -1)
        if (listOf(x, y, x2, y2).any { it < 0 }) {
            return fail("invalid_params", "x, y, x2, y2 are required")
        }
        return if (service.swipe(x, y, x2, y2)) ok(JSONObject()
            .put("x", x).put("y", y).put("x2", x2).put("y2", y2))
        else fail("error", "swipe dispatch failed")
    }

    private fun uiType(params: JSONObject): JSONObject {
        val service = ZenoAccessibilityService.current() ?: return accessibilityMissing()
        if (service.dumpUi().optBoolean("password_present")) {
            return fail("refused_password",
                "Refusing to type while a password field is visible")
        }
        val text = params.optString("text", "")
        return if (service.typeText(text)) ok(JSONObject().put("length", text.length))
        else fail("error", "type dispatch failed (no focused field?)")
    }

    private fun captureScreen(): JSONObject {
        val service = ZenoAccessibilityService.current() ?: return accessibilityMissing()
        val b64 = service.screenshotPngBase64()
            ?: return fail("error", "screenshot failed (code ${service.lastScreenshotError}; needs API 30+)")
        return ok(JSONObject().put("format", "png").put("png_base64", b64))
    }

    // File operations are confined to the app-specific external folder:
    // no storage permission needed, no access outside the sandbox.
    private fun sandboxRoot(context: Context): File =
        (context.getExternalFilesDir(null) ?: context.filesDir).canonicalFile

    private fun sandboxed(context: Context, path: String): File? {
        val root = sandboxRoot(context)
        val target = File(root, path).canonicalFile
        return if (target.path == root.path ||
            target.path.startsWith(root.path + File.separator)) target else null
    }

    private fun fileList(context: Context, path: String): JSONObject {
        val dir = sandboxed(context, path) ?: return fail("forbidden", "path is outside the app folder")
        if (!dir.isDirectory) return fail("not_found", "folder not found: $path")
        val entries = JSONArray()
        dir.listFiles()?.sortedBy { it.name }?.forEach { f ->
            entries.put(JSONObject().put("name", f.name).put("size", f.length())
                .put("is_dir", f.isDirectory))
        }
        return ok(JSONObject().put("path", path).put("entries", entries))
    }

    private fun fileRead(context: Context, path: String): JSONObject {
        val file = sandboxed(context, path) ?: return fail("forbidden", "path is outside the app folder")
        if (!file.isFile) return fail("not_found", "file not found: $path")
        val bytes = file.readBytes()
        val cap = 200_000
        val text = bytes.take(cap).toByteArray().toString(Charsets.UTF_8)
        return ok(JSONObject().put("path", path).put("text", text)
            .put("truncated", bytes.size > cap).put("size", bytes.size))
    }

    private fun fileWrite(context: Context, path: String, content: String): JSONObject {
        if (content.length > 900_000) return fail("invalid_params", "content too large")
        val file = sandboxed(context, path) ?: return fail("forbidden", "path is outside the app folder")
        file.parentFile?.mkdirs()
        file.writeText(content, Charsets.UTF_8)
        return ok(JSONObject().put("path", path).put("size", file.length()))
    }

    private fun fileDelete(context: Context, path: String): JSONObject {
        val file = sandboxed(context, path) ?: return fail("forbidden", "path is outside the app folder")
        if (!file.exists()) return fail("not_found", "not found: $path")
        if (file.isDirectory && (file.listFiles()?.isNotEmpty() == true)) {
            return fail("not_empty", "folder is not empty; delete is one level at a time")
        }
        return if (file.delete()) ok(JSONObject().put("path", path))
        else fail("error", "could not delete: $path")
    }
}
