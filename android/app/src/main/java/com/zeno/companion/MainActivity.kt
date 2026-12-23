package com.zeno.companion

import android.Manifest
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

    private val listener = object : ConnectManager.Listener {
        override fun onState(stateText: String, paired: Boolean) {
            state.text = stateText
            pairedUi(paired)
            if (paired || stateText.contains("expired") ||
                stateText.contains("Pair this phone") || stateText.contains("fresh")) {
                pairing = false
                pairBtn.isEnabled = true
                scanBtn.isEnabled = true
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

        page.addView(text("Zeno Companion", 32))
        page.addView(text(
            "Use the same trusted Wi-Fi as your PC. Keep sensitive messages " +
                "out of this local connection.", 13))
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
                foundEndpoint = "ws://$host:$port/connect"
                runOnUiThread {
                    state.text = "Found Zeno PC at $host — scan its QR, or paste just the pairing code and tap Pair."
                }
            }
            state.text = "Searching Wi-Fi for Zeno PCs…"
            discovery?.start()
        }
        micBtn.setOnClickListener { startVoice() }

        val restored = ConnectManager.prefs()?.token?.isNotEmpty() == true &&
            ConnectManager.connectSaved(applicationContext)
        pairedUi(restored)
        if (!restored) state.text = "Scan a Connect QR from Zeno on the PC."
    }

    private fun pairedUi(active: Boolean) {
        val chatVis = if (active) View.VISIBLE else View.GONE
        val setupVis = if (active) View.GONE else View.VISIBLE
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
        var parsed = parsePairingLink(raw)
        if (parsed == null && foundEndpoint.isNotEmpty() &&
            Regex("^[A-Za-z0-9_-]{20,80}$").matches(raw)) {
            parsed = PairingLink(foundEndpoint, raw, "")
        }
        if (parsed == null) {
            state.text = "Use a fresh Zeno Connect QR from your PC."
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

    private fun startVoice() {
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
        val recognizer = SpeechRecognizer.createSpeechRecognizer(this)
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
                recognizer.destroy()
                if (text.isNotBlank()) {
                    message.setText(text)
                    sendChat()
                }
            }

            override fun onError(error: Int) {
                state.text = "Voice input failed ($error)."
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
            state.text = "Voice input unavailable on this phone."
            recognizer.destroy()
        }
    }

    override fun onDestroy() {
        discovery?.stop()
        ConnectManager.removeListener(listener)
        super.onDestroy()
    }
}
