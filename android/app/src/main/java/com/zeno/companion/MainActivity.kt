package com.zeno.companion

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.app.KeyguardManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class MainActivity : Activity() {
    private lateinit var rootScroll: ScrollView
    private lateinit var statusDot: View
    private lateinit var state: TextView
    private lateinit var callTimerView: TextView
    private lateinit var metaLine: TextView
    private lateinit var ringBanner: LinearLayout
    private lateinit var setupCard: LinearLayout
    private lateinit var quickCard: LinearLayout
    private lateinit var inboxCard: LinearLayout
    private lateinit var chatCard: LinearLayout
    private lateinit var deviceCard: LinearLayout
    private lateinit var chatList: LinearLayout
    private lateinit var reviews: LinearLayout
    private lateinit var link: EditText
    private lateinit var message: EditText
    private lateinit var scanBtn: Button
    private lateinit var findBtn: Button
    private lateinit var pairBtn: Button
    private lateinit var callBtn: Button
    private lateinit var micBtn: Button
    private lateinit var torchBtn: Button
    private lateinit var pingBtn: Button
    private lateinit var clearBtn: Button
    private lateinit var sendBtn: Button
    private lateinit var reconnectBtn: Button
    private lateinit var disconnectBtn: Button
    private lateinit var forgetBtn: Button
    private lateinit var answerBtn: Button
    private lateinit var declineBtn: Button

    private var discovery: NsdDiscovery? = null
    private var foundEndpoint = ""
    private var pairing = false
    private var talking = false
    private var torchOn = false
    private var speaking: TextToSpeech? = null
    private var ttsReady = false
    private var capture: SpeechRecognizer? = null
    private var decision: JSONObject? = null
    private var decisionGeneration = -1
    private var decisionAway = false
    private var active = false
    private var epoch = 0
    private var lastInbox = ""
    private var callStartedAt = 0L

    private val uiHandler = Handler(Looper.getMainLooper())
    private val timerTick = object : Runnable {
        override fun run() {
            if (!talking) return
            val secs = ((System.currentTimeMillis() - callStartedAt) / 1000L).coerceAtLeast(0L)
            callTimerView.text = String.format(Locale.US, "%02d:%02d", secs / 60, secs % 60)
            uiHandler.postDelayed(this, 1000L)
        }
    }

    private val timeFmt = SimpleDateFormat("HH:mm", Locale.getDefault())
    private val tierLabel: String by lazy { getString(R.string.zeno_tier_label) }
    private val isPowerFlavor: Boolean by lazy { tierLabel.equals("POWER", ignoreCase = true) }

    private val listener = object : ConnectManager.Listener {
        override fun onState(stateText: String, paired: Boolean) {
            if (!ConnectManager.connected) endCall()
            setStatus(stateText, ConnectManager.connected, pairing)
            pairedUi(paired)
            updateMetaLine()
            if (paired || stateText.contains("expired") ||
                stateText.contains("Pair this phone") || stateText.contains("fresh")
            ) {
                pairing = false
                pairBtn.isEnabled = true
                scanBtn.isEnabled = true
            }
        }

        override fun onLive(kind: String, payload: JSONObject) {
            when (kind) {
                "voice" -> if (talking) {
                    val reply = payload.optString("text")
                    appendChat(false, reply)
                    if (ttsReady && speaking?.speak(
                            reply, TextToSpeech.QUEUE_FLUSH, null, epoch.toString()
                        ) == TextToSpeech.SUCCESS
                    ) {
                        setStatus("On call · Zeno speaking", true, false)
                    } else {
                        setStatus("Install an offline speech voice or tap Voice for next turn.", true, false)
                    }
                }
                "notice" -> {
                    val msg = payload.optString("text")
                    setStatus(msg, ConnectManager.connected, false)
                    appendChat(false, msg)
                }
                "ring" -> {
                    setStatus("Incoming call from Zeno", true, false)
                    if (!talking) ringBanner.visibility = View.VISIBLE
                }
                "inbox" -> {
                    renderInbox(payload)
                    updateMetaLine()
                }
            }
        }

        override fun onChat(mine: Boolean, text: String) = appendChat(mine, text)
    }

    private fun dp(n: Int) = Math.round(n * resources.displayMetrics.density).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ConnectManager.init(applicationContext)
        ConnectManager.addListener(listener)
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 7)
        }

        rootScroll = ScrollView(this).apply {
            setBackgroundColor(getColor(R.color.zeno_bg))
            isFillViewport = true
        }
        val page = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(22), dp(16), dp(28))
        }
        rootScroll.addView(page)
        setContentView(rootScroll)

        // ── 1. HUD Header Card ──────────────────────────────────────────
        val headerCard = card(accent = true).apply {
            setPadding(dp(16), dp(16), dp(16), dp(14))
        }
        val topRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val logo = ImageView(this).apply {
            setImageResource(R.drawable.ic_zeno_mark)
            contentDescription = "Zeno Connect logo"
            layoutParams = LinearLayout.LayoutParams(dp(42), dp(42)).apply {
                marginEnd = dp(12)
            }
        }
        val titleCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        val titleRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        titleRow.addView(TextView(this).apply {
            text = "ZENO CONNECT"
            textSize = 19f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            letterSpacing = 0.08f
            setTextColor(getColor(R.color.zeno_ink))
        })
        titleRow.addView(chip(tierLabel, if (isPowerFlavor) R.color.zeno_warn else R.color.zeno_cyan).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { marginStart = dp(8) }
        })
        titleCol.addView(titleRow)
        titleCol.addView(TextView(this).apply {
            text = "Command companion · v1.1.0"
            textSize = 11.5f
            setTextColor(getColor(R.color.zeno_muted))
            setPadding(0, dp(2), 0, 0)
        })
        callTimerView = TextView(this).apply {
            text = "00:00"
            textSize = 12.5f
            typeface = Typeface.MONOSPACE
            setTextColor(getColor(R.color.zeno_accent))
            visibility = View.GONE
            setPadding(dp(10), dp(4), dp(10), dp(4))
            setBackgroundResource(R.drawable.bg_chip)
        }
        topRow.addView(logo)
        topRow.addView(titleCol)
        topRow.addView(callTimerView)
        headerCard.addView(topRow)

        val statusRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(12), 0, 0)
        }
        statusDot = View(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(9), dp(9)).apply { marginEnd = dp(8) }
            background = dotDrawable(getColor(R.color.zeno_muted))
        }
        state = TextView(this).apply {
            text = "Scan a Connect QR from Zeno on your PC."
            textSize = 13.5f
            setTextColor(getColor(R.color.zeno_ink))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        statusRow.addView(statusDot)
        statusRow.addView(state)
        headerCard.addView(statusRow)
        metaLine = TextView(this).apply {
            textSize = 11f
            typeface = Typeface.MONOSPACE
            setTextColor(getColor(R.color.zeno_muted))
            setPadding(dp(17), dp(4), 0, 0)
            visibility = View.GONE
        }
        headerCard.addView(metaLine)
        page.addView(headerCard, cardParams())

        // ── 2. Incoming Call Banner ─────────────────────────────────────
        ringBanner = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundResource(R.drawable.bg_ring_banner)
            setPadding(dp(16), dp(14), dp(16), dp(14))
            visibility = View.GONE
        }
        ringBanner.addView(TextView(this).apply {
            text = "INCOMING CALL · ZENO"
            textSize = 12f
            typeface = Typeface.MONOSPACE
            letterSpacing = 0.1f
            setTextColor(getColor(R.color.zeno_accent))
        })
        ringBanner.addView(TextView(this).apply {
            text = "Zeno wants your permission or a quick check-in."
            textSize = 14f
            setTextColor(getColor(R.color.zeno_ink))
            setPadding(0, dp(4), 0, dp(10))
        })
        val ringBtns = row()
        answerBtn = styledBtn("Answer Zeno", primary = true).apply {
            layoutParams = weightParams(endMargin = 8)
            setOnClickListener { startCallFlow() }
        }
        declineBtn = styledBtn("Decline", danger = true).apply {
            layoutParams = weightParams()
            setOnClickListener { endCall() }
        }
        ringBtns.addView(answerBtn)
        ringBtns.addView(declineBtn)
        ringBanner.addView(ringBtns)
        page.addView(ringBanner, cardParams())

        val hostSwitch = styledBtn(if (ConnectManager.away) "Return to PC" else "Away chat · separate host")
        hostSwitch.setOnClickListener {
            val useAway = !ConnectManager.away
            AlertDialog.Builder(this)
                .setTitle(if (useAway) "Switch to Away chat?" else "Return to PC?")
                .setMessage(if (useAway) "Requires a separate Zeno host on your private VPN. Chat and notes stay on that host. PC actions and approvals are unavailable." else "Switch to your saved desktop connection.")
                .setPositiveButton("Switch") { _, _ ->
                    if (!ConnectManager.selectHost(applicationContext, useAway)) {
                        setStatus("Secure storage unavailable. Kept the current connection.", ConnectManager.connected, false)
                    } else {
                        decision = null
                        decisionGeneration = -1
                        endCall()
                        message.text.clear()
                        link.text.clear()
                        chatList.removeAllViews()
                        recreate()
                    }
                }.setNegativeButton("Cancel", null).show()
        }
        page.addView(hostSwitch, cardParams())
        page.addView(styledBtn("Offline tasks · this phone").apply {
            setOnClickListener { pocketTasks() }
        }, cardParams())
        if (!ConnectManager.away && ConnectManager.prefs()?.token?.isNotEmpty() == true) {
            page.addView(styledBtn("Wake my PC over Wi-Fi").apply {
                setOnClickListener { wakePc() }
            }, cardParams())
        }
        // ── 3. Setup / Pairing Card ─────────────────────────────────────
        setupCard = card()
        setupCard.addView(sectionTitle(if (ConnectManager.away) "PAIR WITH AWAY HOST" else "PAIR WITH YOUR PC"))
        setupCard.addView(muted(
            if (ConnectManager.away) "Paste the private pairing link from your always-on Zeno Away host. No PC data is copied."
            else "Open Zeno Connect on your PC (same Wi-Fi or private VPN), then scan the one-time QR code."
        ))
        val setupBtns = row().apply { setPadding(0, dp(10), 0, dp(10)) }
        scanBtn = styledBtn("Scan QR", primary = true).apply {
            layoutParams = weightParams(endMargin = 8)
        }
        findBtn = styledBtn("Find PC").apply {
            layoutParams = weightParams()
        }
        setupBtns.addView(scanBtn)
        setupBtns.addView(findBtn)
        setupCard.addView(setupBtns)
        link = EditText(this).apply {
            setSingleLine(true)
            hint = "Or paste wss:// pairing link from PC"
            setHintTextColor(getColor(R.color.zeno_muted))
            setTextColor(getColor(R.color.zeno_ink))
            textSize = 13.5f
            setBackgroundResource(R.drawable.bg_hud_input)
            setPadding(dp(12), dp(11), dp(12), dp(11))
        }
        setupCard.addView(link, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(10) })
        pairBtn = styledBtn(if (ConnectManager.away) "Pair with Away host" else "Pair with PC").apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(44)
            )
        }
        setupCard.addView(pairBtn)
        page.addView(setupCard, cardParams())

        // ── 4. Quick Actions & Prompts HUD (Paired) ─────────────────────
        quickCard = card()
        quickCard.addView(sectionTitle("QUICK HUD ACTIONS"))
        val qRow1 = row().apply { setPadding(0, dp(8), 0, dp(6)) }
        callBtn = styledBtn("Call Zeno", primary = true).apply {
            layoutParams = weightParams(endMargin = 8)
            setOnClickListener { if (talking) endCall() else startCallFlow() }
        }
        micBtn = styledBtn("Voice").apply {
            layoutParams = weightParams()
            setOnClickListener { startVoice() }
        }
        qRow1.addView(callBtn)
        qRow1.addView(micBtn)
        quickCard.addView(qRow1)

        val qRow2 = row().apply { setPadding(0, 0, 0, dp(10)) }
        torchBtn = styledBtn("Torch").apply {
            layoutParams = weightParams(endMargin = 6)
            setOnClickListener { toggleTorch() }
        }
        pingBtn = styledBtn("Sync Inbox").apply {
            layoutParams = weightParams(endMargin = 6)
            setOnClickListener {
                if (ConnectManager.connected) {
                    ConnectManager.live("inbox")
                    setStatus("Syncing inbox from PC…", true, false)
                } else {
                    setStatus("Not connected to PC.", false, false)
                }
            }
        }
        clearBtn = styledBtn("Clear Chat").apply {
            layoutParams = weightParams()
            setOnClickListener {
                chatList.removeAllViews()
                Toast.makeText(this@MainActivity, "Chat cleared", Toast.LENGTH_SHORT).show()
            }
        }
        qRow2.addView(torchBtn)
        qRow2.addView(pingBtn)
        qRow2.addView(clearBtn)
        quickCard.addView(qRow2)

        val promptScroll = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
        val promptRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for ((label, prompt) in listOf(
            "Briefing" to "Give me my morning briefing",
            "Approvals" to "What approvals are waiting?",
            "Reminders" to "What reminders are due today?",
            "Store status" to "Check store status",
        )) {
            val c = chip(label, R.color.zeno_ink).apply {
                setPadding(dp(12), dp(7), dp(12), dp(7))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { marginEnd = dp(8) }
                setOnClickListener {
                    if (!ConnectManager.connected) {
                        setStatus("Reconnect to your PC first.", false, false)
                        return@setOnClickListener
                    }
                    message.setText(prompt)
                    sendChat()
                }
            }
            promptRow.addView(c)
        }
        promptScroll.addView(promptRow)
        quickCard.addView(promptScroll)
        page.addView(quickCard, cardParams())

        // ── 5. Private Inbox & Approvals Card ───────────────────────────
        inboxCard = card()
        inboxCard.addView(sectionTitle("INBOX & APPROVALS"))
        reviews = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        inboxCard.addView(reviews)
        page.addView(inboxCard, cardParams())

        // ── 6. Live Chat HUD Card ───────────────────────────────────────
        chatCard = card()
        chatCard.addView(sectionTitle("LIVE CONVERSATION"))
        chatList = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, dp(6), 0, dp(10))
        }
        chatCard.addView(chatList)
        val composeRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.BOTTOM
        }
        message = EditText(this).apply {
            hint = "Message Zeno…"
            setHintTextColor(getColor(R.color.zeno_muted))
            setTextColor(getColor(R.color.zeno_ink))
            textSize = 14f
            maxLines = 4
            setBackgroundResource(R.drawable.bg_hud_input)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginEnd = dp(8)
            }
        }
        sendBtn = styledBtn("Send", primary = true).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(42))
            setPadding(dp(16), 0, dp(16), 0)
        }
        composeRow.addView(message)
        composeRow.addView(sendBtn)
        chatCard.addView(composeRow)
        page.addView(chatCard, cardParams())

        // ── 7. Device, Diagnostics & Permissions Card ───────────────────
        deviceCard = card()
        deviceCard.addView(sectionTitle("DEVICE & CONNECTION"))
        if (isPowerFlavor) {
            deviceCard.addView(muted("Power tier enabled · manage optional system permissions below."))
            val pRow = row().apply { setPadding(0, dp(8), 0, dp(8)) }
            pRow.addView(styledBtn("Accessibility").apply {
                layoutParams = weightParams(endMargin = 8)
                setOnClickListener { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
            })
            pRow.addView(styledBtn("Notifications").apply {
                layoutParams = weightParams()
                setOnClickListener { startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) }
            })
            deviceCard.addView(pRow)
        } else {
            deviceCard.addView(muted("Standard tier · No Accessibility or Notification Listener permissions."))
        }
        val dRow = row().apply { setPadding(0, dp(8), 0, dp(6)) }
        reconnectBtn = styledBtn("Reconnect").apply {
            layoutParams = weightParams(endMargin = 8)
            setOnClickListener {
                if (ConnectManager.connectSaved(applicationContext)) {
                    setStatus("Reconnecting to the selected host…", false, true)
                } else {
                    setStatus("No saved pairing found. Scan a fresh QR.", false, false)
                }
            }
        }
        disconnectBtn = styledBtn("Disconnect").apply {
            layoutParams = weightParams()
            setOnClickListener {
                ConnectManager.disconnect(forget = false)
                pairedUi(ConnectManager.prefs()?.token?.isNotEmpty() == true)
                setStatus("Disconnected. Use Reconnect to resume.", false, false)
            }
        }
        dRow.addView(reconnectBtn)
        dRow.addView(disconnectBtn)
        deviceCard.addView(dRow)
        forgetBtn = styledBtn("Forget this host", danger = true).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(40)
            ).apply { topMargin = dp(4) }
            setOnClickListener {
                AlertDialog.Builder(this@MainActivity)
                    .setTitle("Forget this host?")
                    .setMessage("This removes your saved pairing and chat log on this phone.")
                    .setPositiveButton("Forget") { _, _ ->
                        ConnectManager.disconnect(forget = true)
                        chatList.removeAllViews()
                        pairedUi(false)
                        setStatus("Forgotten. Scan a fresh QR code to connect again.", false, false)
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            }
        }
        deviceCard.addView(forgetBtn)
        page.addView(deviceCard, cardParams())

        // ── TTS Setup ───────────────────────────────────────────────────
        speaking = TextToSpeech(this) { result ->
            if (result == TextToSpeech.SUCCESS && !isDestroyed) {
                val engine = speaking ?: return@TextToSpeech
                val voice = engine.voices?.firstOrNull {
                    !it.isNetworkConnectionRequired && it.locale.language == "en" &&
                        !it.features.contains("notInstalled")
                }
                ttsReady = voice != null && engine.setVoice(voice) == TextToSpeech.SUCCESS
                engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(id: String?) {}
                    override fun onDone(id: String?) {
                        runOnUiThread {
                            if (active && talking && epoch.toString() == id) startVoice()
                        }
                    }
                    override fun onError(id: String?) {
                        runOnUiThread {
                            setStatus("Speech playback failed. Check offline voices.", ConnectManager.connected, false)
                        }
                    }
                })
            }
        }

        // ── Wire Setup Actions ──────────────────────────────────────────
        scanBtn.setOnClickListener {
            GmsBarcodeScanning.getClient(this).startScan()
                .addOnSuccessListener { code ->
                    link.setText(code.rawValue)
                    pairFromLink()
                }
                .addOnFailureListener {
                    setStatus("Scanner unavailable. Paste the link from your PC.", false, false)
                }
        }
        pairBtn.setOnClickListener { pairFromLink() }
        sendBtn.setOnClickListener { sendChat() }
        findBtn.setOnClickListener {
            discovery?.stop()
            discovery = NsdDiscovery(this) { host, port ->
                foundEndpoint = "wss://$host:$port/connect"
                runOnUiThread {
                    setStatus("Found Zeno PC at $host — scan its QR or paste link.", false, false)
                }
            }
            setStatus("Searching Wi-Fi for Zeno PCs…", false, true)
            discovery?.start()
        }

        val restored = ConnectManager.connected ||
            (ConnectManager.prefs()?.token?.isNotEmpty() == true &&
                ConnectManager.connectSaved(applicationContext))
        pairedUi(restored)
        updateMetaLine()
        if (!restored) setStatus(if (ConnectManager.away) "Pair your Away host." else "Scan a Connect QR from Zeno on your PC.", false, false)
    }

    private fun startCallFlow() {
        if (!ConnectManager.connected) {
            setStatus("Reconnect first.", false, false)
            return
        }
        if (!ConnectManager.inbox.optBoolean("enabled")) {
            setStatus("Select Allow reviews & calls on your PC first.", true, false)
            return
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 8)
            setStatus("Allow the microphone and tap Call again.", true, false)
            return
        }
        ConnectManager.ringing = false
        ringBanner.visibility = View.GONE
        talking = true
        callStartedAt = System.currentTimeMillis()
        epoch++
        callBtn.text = "End Call"
        callBtn.setBackgroundResource(R.drawable.bg_btn_danger)
        callBtn.setTextColor(getColor(R.color.zeno_bad))
        callTimerView.visibility = View.VISIBLE
        uiHandler.removeCallbacks(timerTick)
        uiHandler.post(timerTick)
        setStatus("Starting private call…", true, false)
        ConnectManager.live("call")
    }

    private fun toggleTorch() {
        try {
            val cm = getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val camId = cm.cameraIdList.firstOrNull { id ->
                cm.getCameraCharacteristics(id).get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            } ?: run {
                setStatus("No flashlight available on this device.", ConnectManager.connected, false)
                return
            }
            torchOn = !torchOn
            cm.setTorchMode(camId, torchOn)
            torchBtn.text = if (torchOn) "Torch ON" else "Torch"
        } catch (_: Exception) {
            torchOn = false
            setStatus("Could not toggle flashlight.", ConnectManager.connected, false)
        }
    }

    private fun batterySummary(): String {
        return try {
            val bm = getSystemService(Context.BATTERY_SERVICE) as BatteryManager
            val pct = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
            val chg = if (bm.isCharging) " charging" else ""
            if (pct in 0..100) "bat $pct%$chg" else ""
        } catch (_: Exception) {
            ""
        }
    }

    private fun updateMetaLine() {
        val parts = mutableListOf<String>()
        val s = ConnectManager.prefs()
        if (!s?.tier.isNullOrBlank()) parts.add("pc:${s?.tier}")
        val bat = batterySummary()
        if (bat.isNotEmpty()) parts.add(bat)
        if (foundEndpoint.isNotEmpty() && !ConnectManager.connected) parts.add("lan:ready")
        metaLine.text = parts.joinToString("  ·  ")
        metaLine.visibility = if (parts.isEmpty()) View.GONE else View.VISIBLE
    }

    private fun setStatus(text: String, online: Boolean, busy: Boolean) {
        val host = if (ConnectManager.away) "Away host" else "Desktop"
        val mode = when {
            online -> "$host online"
            !ConnectManager.prefs()?.token.isNullOrEmpty() -> "Phone only · $host paired, offline"
            else -> "Phone only · offline tasks available"
        }
        state.text = "$mode\n$text"
        val color = when {
            online -> getColor(R.color.zeno_accent)
            busy -> getColor(R.color.zeno_cyan)
            text.contains("error", true) || text.contains("expired", true) || text.contains("fail", true) ->
                getColor(R.color.zeno_bad)
            else -> getColor(R.color.zeno_muted)
        }
        statusDot.background = dotDrawable(color)
    }

    private fun pairedUi(paired: Boolean) {
        setupCard.visibility = if (paired) View.GONE else View.VISIBLE
        val vis = if (paired) View.VISIBLE else View.GONE
        val desktop = paired && ConnectManager.connected && !ConnectManager.away
        quickCard.visibility = if (desktop) View.VISIBLE else View.GONE
        inboxCard.visibility = quickCard.visibility
        sendBtn.isEnabled = paired && ConnectManager.connected
        chatCard.visibility = vis
        deviceCard.visibility = vis
        if (!desktop) {
            reviews.removeAllViews()
            lastInbox = ""
            ringBanner.visibility = View.GONE
        }
    }

    private fun wakePc() {
        val store = ConnectManager.prefs() ?: return
        val field = EditText(this).apply {
            hint = "Ethernet MAC, e.g. 02:11:22:33:44:55"
            setText(store.wakeAddress)
        }
        AlertDialog.Builder(this).setTitle("Wake my PC")
            .setMessage("Use your home Wi-Fi. Enable Wake-on-LAN on your wired PC first. In Windows, run getmac /v and enter the Ethernet physical address.")
            .setView(field).setNegativeButton("Cancel", null)
            .setPositiveButton("Send wake signal") { _, _ ->
                val address = field.text.toString().trim()
                Thread {
                    val answer = try {
                        WakePc.send(applicationContext, address)
                        store.wakeAddress = address
                        "Wake signal sent. Reconnect to check the PC."
                    } catch (_: Exception) {
                        "Check the Ethernet MAC and connect to home Wi-Fi."
                    }
                    runOnUiThread { android.widget.Toast.makeText(this, answer, android.widget.Toast.LENGTH_LONG).show() }
                }.start()
            }.show()
    }

    private fun pairFromLink() {
        if (ConnectManager.prefs() == null) {
            setStatus("Secure storage unavailable. Unlock your phone and reopen Zeno.", false, false)
            return
        }
        val raw = link.text.toString().trim()
        val parsed = parsePairingLink(raw)
        if (parsed == null || !parsed.wsUrl.startsWith("wss://") || parsed.fingerprint.length != 64) {
            setStatus("Scan a fresh secure Connect QR or paste its full wss link.", false, false)
            return
        }
        pairing = true
        pairBtn.isEnabled = false
        scanBtn.isEnabled = false
        setStatus(if (ConnectManager.away) "Pairing with Away host…" else "Pairing with PC…", false, true)
        ConnectManager.connectTo(this, parsed)
    }

    private fun pocketTasks() {
        fun fail() = Toast.makeText(this, "Could not access secure phone storage.", Toast.LENGTH_LONG).show()
        try {
            val store = SecureStore(applicationContext, pocket = true)
            val items = store.tasks().toMutableList()
            val dialog = AlertDialog.Builder(this)
                .setTitle("Phone only · no sync or PC actions")
                .setMultiChoiceItems(items.map { it.title }.toTypedArray(),
                    BooleanArray(items.size) { items[it].done }) { view, i, checked ->
                    if (!PocketTasks.toggle(items, i, checked, store::saveTasks)) {
                        (view as AlertDialog).listView.setItemChecked(i, items[i].done)
                        fail()
                    }
                }
                .setPositiveButton("Close", null)
                .setNegativeButton("Clear done") { _, _ ->
                    if (!runCatching { store.saveTasks(items.filterNot { it.done }) }.getOrDefault(false)) fail()
                    else pocketTasks()
                }
                .setNeutralButton("Add") { _, _ ->
                    val field = EditText(this).apply { hint = "New task · 180 characters" }
                    AlertDialog.Builder(this).setView(field).setTitle("Save on this phone")
                        .setPositiveButton("Save") { _, _ ->
                            try {
                                val next = PocketTasks.add(items, field.text.toString())
                                if (store.saveTasks(next)) pocketTasks() else fail()
                            } catch (_: IllegalArgumentException) {
                                Toast.makeText(this, "Use a unique task, up to 180 characters and 40 tasks.", Toast.LENGTH_LONG).show()
                            } catch (_: Exception) { fail() }
                        }.setNegativeButton("Cancel", null).show()
                }.create()
            dialog.show()
        } catch (_: Exception) { fail() }
    }

    private fun sendChat() {
        val question = message.text.toString().trim()
        if (question.isEmpty() || question.length > 1500) {
            setStatus("Enter 1–1500 characters.", ConnectManager.connected, false)
            return
        }
        val sent = if (talking) ConnectManager.live("voice", JSONObject().put("text", question))
                   else ConnectManager.sendChat(question)
        if (!sent) {
            setStatus("Message not sent. Reconnect or use Offline tasks.", ConnectManager.connected, false)
            return
        }
        if (talking) {
            capture?.destroy()
            capture = null
        }
        appendChat(true, question)
        if (message.text.toString().trim() == question) message.text.clear()
    }

    private fun appendChat(mine: Boolean, body: String) {
        if (body.isBlank()) return
        if (chatList.childCount >= 80) chatList.removeViewAt(0)
        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = if (mine) Gravity.END else Gravity.START
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(8) }
        }
        val bubble = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundResource(if (mine) R.drawable.bg_bubble_mine else R.drawable.bg_bubble_zeno)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                if (mine) marginStart = dp(44) else marginEnd = dp(44)
            }
            setOnLongClickListener {
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                cm.setPrimaryClip(ClipData.newPlainText("Zeno", body))
                Toast.makeText(this@MainActivity, "Copied message", Toast.LENGTH_SHORT).show()
                true
            }
        }
        bubble.addView(TextView(this).apply {
            text = (if (mine) "YOU" else "ZENO") + " · " + timeFmt.format(Date())
            textSize = 9.5f
            typeface = Typeface.MONOSPACE
            letterSpacing = 0.06f
            setTextColor(getColor(if (mine) R.color.zeno_accent else R.color.zeno_cyan))
        })
        bubble.addView(TextView(this).apply {
            text = body
            textSize = 14f
            setTextColor(getColor(R.color.zeno_ink))
            setPadding(0, dp(3), 0, 0)
            setTextIsSelectable(true)
        })
        wrap.addView(bubble)
        chatList.addView(wrap)
        rootScroll.post { rootScroll.fullScroll(View.FOCUS_DOWN) }
    }

    private fun renderInbox(data: JSONObject) {
        if (lastInbox == data.toString()) return
        lastInbox = data.toString()
        reviews.removeAllViews()
        if (!data.optBoolean("enabled")) {
            if (talking) endCall()
            reviews.addView(muted("To enable live alerts and calls, turn on Allow reviews & calls on your PC."))
            return
        }
        var total = 0
        for (key in listOf("reminders", "requests")) {
            val items = data.optJSONArray(key) ?: continue
            for (i in 0 until items.length()) {
                total++
                val row = items.getJSONObject(i)
                val title = if (key == "requests") {
                    "REVIEW #${row.getString("id")} · ${row.getString("kind").uppercase(Locale.US)}"
                } else "REMINDER"
                val body = row.getString("text")
                val box = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    setBackgroundResource(R.drawable.bg_hud_input)
                    setPadding(dp(12), dp(10), dp(12), dp(10))
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
                    ).apply { topMargin = dp(8) }
                }
                box.addView(TextView(this).apply {
                    text = title
                    textSize = 10.5f
                    typeface = Typeface.MONOSPACE
                    letterSpacing = 0.08f
                    setTextColor(getColor(if (key == "requests") R.color.zeno_warn else R.color.zeno_accent))
                })
                box.addView(TextView(this).apply {
                    text = body
                    textSize = 13.5f
                    setTextColor(getColor(R.color.zeno_ink))
                    setPadding(0, dp(4), 0, dp(6))
                })
                if (key == "requests") {
                    if (row.optString("ticket").isEmpty()) {
                        box.addView(muted("Review on your PC."))
                    } else {
                        box.addView(styledBtn("Review Request", primary = true).apply {
                            setOnClickListener {
                                AlertDialog.Builder(this@MainActivity)
                                    .setTitle(title)
                                    .setMessage(body)
                                    .setPositiveButton("Approve") { _, _ -> verify(row, true) }
                                    .setNegativeButton("Deny") { _, _ -> verify(row, false) }
                                    .setNeutralButton("Later", null)
                                    .show()
                            }
                        })
                    }
                }
                reviews.addView(box)
            }
        }
        if (total == 0) {
            reviews.addView(muted("All clear — no pending approvals or reminders right now."))
        }
    }

    @Suppress("DEPRECATION")
    private fun verify(row: JSONObject, approve: Boolean) {
        val gate = getSystemService(KeyguardManager::class.java)
            ?.createConfirmDeviceCredentialIntent("Zeno Connect", "Confirm this decision on your phone")
        if (gate == null) {
            setStatus("Set up a screen lock to make decisions.", ConnectManager.connected, false)
            return
        }
        decision = JSONObject()
            .put("id", row.getString("id"))
            .put("ticket", row.getString("ticket"))
            .put("approve", approve)
        decisionGeneration = ConnectManager.currentGeneration()
        decisionAway = ConnectManager.away
        startActivityForResult(gate, 91)
    }

    private fun inboxHasTicket(id: String, ticket: String): Boolean {
        val rows = ConnectManager.inbox.optJSONArray("requests") ?: return false
        for (i in 0 until rows.length()) {
            val row = rows.optJSONObject(i) ?: continue
            if (row.optString("id") == id && row.optString("ticket") == ticket) return true
        }
        return false
    }

    @Deprecated("Android activity result")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == 91) {
            val pending = decision
            val gen = decisionGeneration
            val wasAway = decisionAway
            decision = null
            decisionGeneration = -1
            if (resultCode == RESULT_OK && pending != null
                && ConnectManager.connected && !ConnectManager.away
                && ConnectManager.away == wasAway
                && ConnectManager.currentGeneration() == gen
                && inboxHasTicket(pending.optString("id"), pending.optString("ticket"))) {
                if (!ConnectManager.live("decision", pending)) {
                    setStatus("Decision not sent. Reconnect and review the inbox again.", ConnectManager.connected, false)
                }
            } else {
                setStatus("No decision sent.", ConnectManager.connected, false)
            }
        }
    }

    private fun endCall() {
        epoch++
        uiHandler.removeCallbacks(timerTick)
        callTimerView.visibility = View.GONE
        if (talking) ConnectManager.live("hangup")
        talking = false
        ConnectManager.ringing = false
        capture?.destroy()
        capture = null
        speaking?.stop()
        ringBanner.visibility = View.GONE
        callBtn.text = "Call Zeno"
        callBtn.setBackgroundResource(R.drawable.bg_btn_primary)
        callBtn.setTextColor(getColor(R.color.zeno_accent_dark))
        setStatus(if (ConnectManager.connected) "Call ended." else "Disconnected.", ConnectManager.connected, false)
    }

    override fun onResume() {
        super.onResume()
        active = true
        updateMetaLine()
        if (ConnectManager.connected) {
            renderInbox(ConnectManager.inbox)
            if (ConnectManager.ringing) listener.onLive("ring", JSONObject())
        }
    }

    override fun onPause() {
        active = false
        if (talking || capture != null) endCall()
        super.onPause()
    }

    private fun startVoice() {
        if (capture != null || speaking?.isSpeaking == true || !active) return
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 8)
            setStatus("Allow microphone access, then tap Voice again.", ConnectManager.connected, false)
            return
        }
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            setStatus("Voice recognition is not available on this phone.", ConnectManager.connected, false)
            return
        }
        if (talking && (Build.VERSION.SDK_INT < 31 || !SpeechRecognizer.isOnDeviceRecognitionAvailable(this))) {
            setStatus("Offline calls need Android 12+ and an on-device speech recognizer. Type instead.", true, false)
            return
        }
        val recognizer = if (talking && Build.VERSION.SDK_INT >= 31) {
            SpeechRecognizer.createOnDeviceSpeechRecognizer(this)
        } else {
            SpeechRecognizer.createSpeechRecognizer(this)
        }
        capture = recognizer
        recognizer.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) = Unit
            override fun onBeginningOfSpeech() = Unit
            override fun onRmsChanged(rmsdB: Float) = Unit
            override fun onBufferReceived(buffer: ByteArray?) = Unit
            override fun onEndOfSpeech() = Unit
            override fun onPartialResults(partialResults: Bundle?) = Unit
            override fun onEvent(eventType: Int, params: Bundle?) = Unit

            override fun onResults(results: Bundle?) {
                val text = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull().orEmpty()
                if (capture !== recognizer) return
                capture = null
                recognizer.destroy()
                if (talking && text.isNotBlank()) {
                    if (text.lowercase(Locale.US) in listOf("hang up", "end call", "goodbye zeno")) {
                        endCall()
                        return
                    }
                    appendChat(true, text)
                    setStatus("On call · thinking locally…", true, true)
                    ConnectManager.live("voice", JSONObject().put("text", text))
                } else if (text.isNotBlank()) {
                    message.setText(text)
                    sendChat()
                }
            }

            override fun onError(error: Int) {
                if (capture !== recognizer) return
                capture = null
                setStatus("No speech received ($error). Tap Voice to retry.", ConnectManager.connected, false)
                recognizer.destroy()
            }
        })
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
        try {
            setStatus("Listening…", ConnectManager.connected, true)
            recognizer.startListening(intent)
        } catch (_: Exception) {
            capture = null
            setStatus("Voice input unavailable on this phone.", ConnectManager.connected, false)
            recognizer.destroy()
        }
    }

    override fun onDestroy() {
        uiHandler.removeCallbacks(timerTick)
        speaking?.shutdown()
        discovery?.stop()
        ConnectManager.removeListener(listener)
        super.onDestroy()
    }

    // ── Small HUD UI Helpers ────────────────────────────────────────────
    private fun card(accent: Boolean = false) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setBackgroundResource(if (accent) R.drawable.bg_hud_card_accent else R.drawable.bg_hud_card)
        setPadding(dp(15), dp(14), dp(15), dp(14))
    }

    private fun cardParams() = LinearLayout.LayoutParams(
        LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
    ).apply { bottomMargin = dp(12) }

    private fun row() = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
    }

    private fun weightParams(endMargin: Int = 0) = LinearLayout.LayoutParams(
        0, dp(42), 1f
    ).apply { marginEnd = dp(endMargin) }

    private fun sectionTitle(label: String) = TextView(this).apply {
        text = label
        textSize = 10.5f
        typeface = Typeface.MONOSPACE
        letterSpacing = 0.12f
        setTextColor(getColor(R.color.zeno_muted))
        setPadding(0, 0, 0, dp(6))
    }

    private fun muted(value: String) = TextView(this).apply {
        text = value
        textSize = 12.5f
        setTextColor(getColor(R.color.zeno_muted))
        setPadding(0, dp(2), 0, dp(2))
    }

    private fun chip(label: String, colorRes: Int) = TextView(this).apply {
        text = label
        textSize = 10f
        typeface = Typeface.MONOSPACE
        letterSpacing = 0.08f
        setTextColor(getColor(colorRes))
        setBackgroundResource(R.drawable.bg_chip)
        setPadding(dp(8), dp(4), dp(8), dp(4))
    }

    private fun styledBtn(label: String, primary: Boolean = false, danger: Boolean = false) = Button(this).apply {
        text = label
        isAllCaps = false
        textSize = 13f
        typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        minHeight = dp(40)
        setPadding(dp(12), 0, dp(12), 0)
        setBackgroundResource(
            when {
                primary -> R.drawable.bg_btn_primary
                danger -> R.drawable.bg_btn_danger
                else -> R.drawable.bg_btn_secondary
            }
        )
        setTextColor(
            getColor(
                when {
                    primary -> R.color.zeno_accent_dark
                    danger -> R.color.zeno_bad
                    else -> R.color.zeno_ink
                }
            )
        )
    }

    private fun dotDrawable(color: Int) = GradientDrawable().apply {
        shape = GradientDrawable.OVAL
        setColor(color)
    }
}
