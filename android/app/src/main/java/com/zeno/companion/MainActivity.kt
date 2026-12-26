package com.zeno.companion

import android.Manifest
import android.app.KeyguardManager
import android.app.AlertDialog
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import org.json.JSONObject
import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning

class MainActivity : Activity() {
    private lateinit var state: TextView
    private lateinit var log: TextView
    private lateinit var link: EditText
    private lateinit var message: EditText
    private lateinit var scanBtn: Button
    private lateinit var pairBtn: Button
    private lateinit var sendBtn: Button
    private lateinit var disconnectBtn: Button
    private lateinit var forgetBtn: Button
    private lateinit var findBtn: Button
    private lateinit var micBtn: Button
    private var discovery: NsdDiscovery? = null
    private var foundEndpoint = ""
    private var pairing = false
    private lateinit var reviews: LinearLayout
    private lateinit var call: Button
    private lateinit var decline: Button
    private var talking = false
    private var speaking: TextToSpeech? = null
    private var ttsReady = false
    private var capture: SpeechRecognizer? = null
    private var decision: JSONObject? = null
    private var active = false
    private var epoch = 0
    private var lastInbox = ""

    private val listener = object : ConnectManager.Listener {
        override fun onState(stateText: String, paired: Boolean) {
            if (!ConnectManager.connected) endCall()
            state.text = stateText
            pairedUi(paired)
            if (paired || stateText.contains("expired") ||
                stateText.contains("Pair this phone") || stateText.contains("fresh")) {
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
                    if (ttsReady && speaking?.speak(reply, TextToSpeech.QUEUE_FLUSH, null, epoch.toString()) == TextToSpeech.SUCCESS) {
                        state.text = "On call · Zeno speaking"
                    } else state.text = "Install an offline speech voice or tap Voice for the next turn."
                }
                "notice" -> {
                    state.text = payload.optString("text")
                    appendChat(false, state.text.toString())
                }
                "ring" -> {
                    state.text = "Incoming call from Zeno"
                    if (!talking) { call.text = "Answer Zeno"; decline.visibility = View.VISIBLE }
                }
                "inbox" -> renderInbox(payload)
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
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 7)
        }

        val scroll = ScrollView(this)
        val page = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(22), dp(28), dp(22), dp(22))
            setBackgroundColor(Color.rgb(8, 16, 26))
        }
        scroll.addView(page)
        setContentView(scroll)

        page.addView(text("Zeno Connect", 32))
        page.addView(text(
            "Pair on Wi-Fi or your private VPN. Use Voice & Keys → Devices on your PC. Calls use local speech and Qwen.", 13))
        state = text("Scan a Connect QR from Zeno on the PC.", 15)
        page.addView(state)

        scanBtn = button("Scan pairing QR", page)
        findBtn = button("Find PC on Wi-Fi", page)
        link = EditText(this).apply {
            setSingleLine(true)
            hint = "Or paste the Connect link from your PC"
        }
        page.addView(link)
        pairBtn = button("Pair with PC", page)

        call = button("Call Zeno", page)
        decline = button("Decline call", page)
        decline.visibility = View.GONE
        decline.setOnClickListener { endCall() }
        call.setOnClickListener {
            if (talking) endCall()
            else if (!ConnectManager.connected) state.text = "Reconnect first."
            else if (!ConnectManager.inbox.optBoolean("enabled")) state.text = "Select Allow reviews & calls on the PC first."
            else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
                requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 8)
                state.text = "Allow the microphone and tap again."
            } else {
                ConnectManager.ringing = false
                decline.visibility = View.GONE
                talking = true
                epoch++
                call.text = "End call"
                state.text = "Starting private call…"
                ConnectManager.live("call")
            }
        }
        reviews = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        page.addView(reviews)
        speaking = TextToSpeech(this) { result ->
            if (result == TextToSpeech.SUCCESS && !isDestroyed) {
                val engine = speaking ?: return@TextToSpeech
                val voice = engine.voices?.firstOrNull { !it.isNetworkConnectionRequired && it.locale.language == "en" &&
                    !it.features.contains("notInstalled") }
                ttsReady = voice != null && engine.setVoice(voice) == TextToSpeech.SUCCESS
                engine.setOnUtteranceProgressListener(object: UtteranceProgressListener() {
                    override fun onStart(id: String?) {}
                    override fun onDone(id: String?) { runOnUiThread {
                        if (active && talking && epoch.toString() == id) startVoice()
                    } }
                    override fun onError(id: String?) { runOnUiThread { state.text = "Speech playback failed. Check offline voices." } }
                })
            }
        }
        log = text("", 16).apply { setTextIsSelectable(true) }
        page.addView(log)
        message = EditText(this).apply {
            hint = "Message Zeno"
            setSingleLine(false)
        }
        page.addView(message)
        micBtn = button("🎤 Voice", page)
        sendBtn = button("Send", page)
        disconnectBtn = button("Disconnect (keep pairing)", page)
        forgetBtn = button("Forget this PC", page)

        scanBtn.setOnClickListener {
            GmsBarcodeScanning.getClient(this).startScan()
                .addOnSuccessListener { code ->
                    link.setText(code.rawValue)
                    pairFromLink()
                }
                .addOnFailureListener {
                    state.text = "Scanner unavailable. Paste the link from your PC."
                }
        }
        pairBtn.setOnClickListener { pairFromLink() }
        sendBtn.setOnClickListener { sendChat() }
        disconnectBtn.setOnClickListener {
            ConnectManager.disconnect(forget = false)
            pairedUi(false)
            state.text = "Disconnected. Reopen Zeno to reconnect (pairing kept)."
        }
        forgetBtn.setOnClickListener {
            ConnectManager.disconnect(forget = true)
            log.text = ""
            pairedUi(false)
            state.text = "Forgotten. Scan a fresh QR code to connect again."
        }
        findBtn.setOnClickListener {
            discovery?.stop()
            discovery = NsdDiscovery(this) { host, port ->
                foundEndpoint = "wss://$host:$port/connect"
                runOnUiThread {
                    state.text = "Found Zeno PC at $host — scan its secure QR or paste its full link."
                }
            }
            state.text = "Searching Wi-Fi for Zeno PCs…"
            discovery?.start()
        }
        micBtn.setOnClickListener { startVoice() }

        val restored = ConnectManager.connected || ConnectManager.prefs()?.token?.isNotEmpty() == true &&
            ConnectManager.connectSaved(applicationContext)
        pairedUi(restored)
        if (!restored) state.text = "Scan a Connect QR from Zeno on the PC."
    }

    private fun pairedUi(active: Boolean) {
        val chatVis = if (active) View.VISIBLE else View.GONE
        val setupVis = if (active) View.GONE else View.VISIBLE
        call.visibility = chatVis
        reviews.visibility = chatVis
        if (!active) { reviews.removeAllViews(); lastInbox = "" }
        message.visibility = chatVis
        log.visibility = chatVis
        micBtn.visibility = chatVis
        sendBtn.visibility = chatVis
        disconnectBtn.visibility = chatVis
        forgetBtn.visibility = chatVis
        scanBtn.visibility = setupVis
        findBtn.visibility = setupVis
        pairBtn.visibility = setupVis
        link.visibility = setupVis
    }

    private fun pairFromLink() {
        val raw = link.text.toString().trim()
        val parsed = parsePairingLink(raw)
        if (parsed == null || !parsed.wsUrl.startsWith("wss://") || parsed.fingerprint.length != 64) {
            state.text = "Scan a fresh secure Connect QR or paste its full wss link."
            return
        }
        pairing = true
        pairBtn.isEnabled = false
        scanBtn.isEnabled = false
        state.text = "Pairing…"
        ConnectManager.connectTo(this, parsed)
    }

    private fun sendChat() {
        val question = message.text.toString().trim()
        if (question.isEmpty() || question.length > 1500) {
            state.text = "Enter 1–1500 characters."
            return
        }
        if (talking) {
            capture?.destroy()
            capture = null
            appendChat(true,question)
            ConnectManager.live("voice",JSONObject().put("text",question))
            message.text.clear()
            return
        }
        appendChat(true, question)
        ConnectManager.sendChat(question)
        if (message.text.toString().trim() == question) message.text.clear()
    }

    private fun appendChat(mine: Boolean, text: String) {
        var prior = log.text.toString()
        if (prior.length > 14000) prior = prior.substring(prior.length - 10000)
        log.text = prior + "\n" + (if (mine) "You" else "Zeno") + " · " + text + "\n"
    }

    private fun text(value: String, size: Int): TextView = TextView(this).apply {
        text = value
        setTextColor(0xffddf5f8.toInt())
        textSize = size.toFloat()
        setPadding(0, dp(8), 0, dp(8))
    }

    private fun button(label: String, page: LinearLayout): Button = Button(this).apply {
        text = label
        page.addView(this)
    }

    private fun renderInbox(data: JSONObject) {
        if (lastInbox == data.toString()) return
        lastInbox = data.toString()
        reviews.removeAllViews()
        if (!data.optBoolean("enabled")) {
            if (talking) endCall()
            reviews.addView(text("To enable alerts, select Allow reviews & calls on your PC.",14))
            return
        }
        reviews.addView(text("Private inbox · connected", 17))
        for (key in listOf("reminders","requests")) {
            val items = data.optJSONArray(key) ?: continue
            for (i in 0 until items.length()) {
                val row = items.getJSONObject(i)
                val title = if (key == "requests") "Review #" + row.getString("id") + " · " + row.getString("kind") else "Reminder"
                val body = row.getString("text")
                reviews.addView(text(title, 15).apply { setTextColor(Color.rgb(72,244,178)) })
                reviews.addView(text(body,15))
                if (key != "requests") continue
                if (row.optString("ticket").isEmpty()) {
                    reviews.addView(text("Review on your PC.",14))
                    continue
                }
                button("Review request",reviews).setOnClickListener {
                    AlertDialog.Builder(this).setTitle(title).setMessage(body)
                        .setPositiveButton("Approve") { _,_ -> verify(row,true) }
                        .setNegativeButton("Deny") { _,_ -> verify(row,false) }
                        .setNeutralButton("Later",null).show()
                }
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun verify(row: JSONObject, approve: Boolean) {
        val gate = getSystemService(KeyguardManager::class.java)
            ?.createConfirmDeviceCredentialIntent("Zeno Connect", "Confirm this decision on your phone")
        if (gate == null) { state.text = "Set up a screen lock to make decisions."; return }
        decision = JSONObject().put("id",row.getString("id")).put("ticket",row.getString("ticket")).put("approve",approve)
        startActivityForResult(gate,91)
    }
    @Deprecated("Android activity result")
    override fun onActivityResult(requestCode:Int, resultCode:Int, data:Intent?) {
        super.onActivityResult(requestCode,resultCode,data)
        if (requestCode == 91) {
            val pending = decision
            decision = null
            if (resultCode == RESULT_OK && pending != null && ConnectManager.connected) ConnectManager.live("decision",pending)
            else state.text = "No decision sent."
        }
    }

    private fun endCall() {
        epoch++
        if (talking) ConnectManager.live("hangup")
        talking = false
        ConnectManager.ringing = false
        capture?.destroy()
        capture = null
        speaking?.stop()
        call.text = "Call Zeno"
        decline.visibility = View.GONE
        state.text = "Call ended."
    }

    override fun onResume() {
        super.onResume()
        active = true
        if (ConnectManager.connected) {
            renderInbox(ConnectManager.inbox)
            if (ConnectManager.ringing) listener.onLive("ring",JSONObject())
        }
    }
    override fun onPause() {
        active = false
        if (talking || capture != null) endCall()
        super.onPause()
    }

    private fun startVoice() {
        if (capture != null || speaking?.isSpeaking == true || !active) return
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) !=
            android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 8)
            state.text = "Allow microphone access, then tap Voice again."
            return
        }
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            state.text = "Voice recognition is not available on this phone."
            return
        }
        if (talking && (Build.VERSION.SDK_INT < 31 || !SpeechRecognizer.isOnDeviceRecognitionAvailable(this))) {
            state.text = "Offline calls need Android 12+ and an installed on-device speech recognizer. You can type instead."
            return
        }
        val recognizer = if (talking && Build.VERSION.SDK_INT >= 31)
            SpeechRecognizer.createOnDeviceSpeechRecognizer(this) else SpeechRecognizer.createSpeechRecognizer(this)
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
                    if (text.lowercase() in listOf("hang up","end call","goodbye zeno")) { endCall(); return }
                    appendChat(true,text)
                    state.text = "On call · thinking locally…"
                    ConnectManager.live("voice",JSONObject().put("text",text))
                } else if (text.isNotBlank()) {
                    message.setText(text)
                    sendChat()
                }
            }

            override fun onError(error: Int) {
                if (capture !== recognizer) return
                capture = null
                state.text = "No speech received ($error). Tap Voice to retry."
                recognizer.destroy()
            }
        })
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
        try {
            state.text = "Listening…"
            recognizer.startListening(intent)
        } catch (e: Exception) {
            capture = null
            state.text = "Voice input unavailable on this phone."
            recognizer.destroy()
        }
    }

    override fun onDestroy() {
        speaking?.shutdown()
        discovery?.stop()
        ConnectManager.removeListener(listener)
        super.onDestroy()
    }
}
