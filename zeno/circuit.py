"""Circuit advisor: pinouts, wiring guidance and starter firmware.

A small built-in knowledge table for the boards/sensors hobbyists actually
ask about. Matching is by component name/alias in the query; the answer
includes pin connections, voltage warnings, and a ready-to-flash Arduino
sketch. This is reference data, not a substitute for datasheets.
"""
from __future__ import annotations

# name -> (aliases, voltage, pins[(component pin, board pin, note)], warnings, sketch body)
_BOARDS = {
    "arduino uno": ("Operating voltage 5V (VIN 7-12V).", [("5V", "5V", "logic power"), ("GND", "GND", "ground"), ("A0-A5", "analog in", "ADC pins"), ("D2/D3", "interrupt capable", "external interrupts")]),
    "arduino pro mini": ("5V/16MHz or 3.3V/8MHz variants — match your board's VCC to the sensor voltage.", [("VCC", "VCC", "match variant voltage"), ("GND", "GND", ""), ("D2/D3", "interrupt capable", "")]),
    "esp32": ("3.3V logic only — never feed 5V into GPIO.", [("3V3", "3.3V rail", ""), ("GND", "GND", ""), ("GPIO21/GPIO22", "I2C SDA/SCL", "default I2C pins")]),
}
_COMPONENTS = {
    "dht11": ("Temperature/humidity sensor.", "3.3-5.5V", [("VCC", "5V (Uno) / 3V3 (ESP32)", ""), ("DATA", "D2 (Uno) / GPIO15 (ESP32)", "needs 4.7-10k pull-up on DATA"), ("NC", "leave unconnected", ""), ("GND", "GND", "")], ["Sample at most every 1s (DHT11 is slow).", "A 10uF cap across VCC/GND helps stability."]),
    "hc-sr04": ("Ultrasonic distance sensor.", "5V", [("VCC", "5V", ""), ("TRIG", "D9", "send 10us pulse"), ("ECHO", "D10 via voltage divider", "ECHO is 5V — divide to 3.3V on ESP32"), ("GND", "GND", "")], ["Range ~2cm-4m; soft/angled surfaces read poorly."]),
    "sg90": ("Micro servo (9g).", "4.8-6V (separate supply for >2 servos)", [("VCC (red)", "5V rail", "use external supply + common GND for multiple servos"), ("SIG (orange)", "D9 (PWM)", ""), ("GND (brown)", "GND", "")], ["Never power several servos from the Arduino 5V pin."]),
    "led": ("Light emitting diode.", "depends on colour (Vf ~2-3.3V)", [("ANODE (+, long leg)", "GPIO via 220 ohm resistor", "always series-limit"), ("CATHODE (-, flat leg)", "GND", "")], ["No resistor = blown LED/GPIO."]),
    "pir": ("Passive infrared motion sensor (HC-SR501).", "4.5-12V in, 3.3V out", [("VCC", "5V", ""), ("OUT", "D2", "3.3V logic output"), ("GND", "GND", "")], ["Needs ~30-60s warm-up after power-on."]),
}

_ALIASES = {
    "uno": "arduino uno", "pro mini": "arduino pro mini", "esp32": "esp32",
    "dht11": "dht11", "dht": "dht11", "hc-sr04": "hc-sr04", "ultrasonic": "hc-sr04",
    "servo": "sg90", "sg90": "sg90", "led": "led", "pir": "pir", "motion sensor": "pir",
}


def _sketch(board: str, comps: list[str]) -> str:
    lines = [f"// ZENO circuit sketch — board: {board}", "// Generated starter code: verify against your board variant."]
    if "dht11" in comps:
        lines += ["", "// DHT11 on D2 (Uno) / GPIO15 (ESP32). Needs the DHT library:",
                  "// Arduino IDE: Sketch > Include Library > Manage Libraries > \"DHT sensor library\" by Adafruit",
                  "#include <DHT.h>", "#define DHTPIN 2", "#define DHTTYPE DHT11", "DHT dht(DHTPIN, DHTTYPE);"]
    lines += ["", "void setup() {", "  Serial.begin(9600);"]
    if "dht11" in comps:
        lines.append("  dht.begin();")
    lines += ["}", "", "void loop() {"]
    if "dht11" in comps:
        lines += ["  float h = dht.readHumidity();", "  float t = dht.readTemperature();",
                  "  if (isnan(h) || isnan(t)) { Serial.println(\"read error\"); }",
                  "  else { Serial.print(t); Serial.print(\" C  \"); Serial.print(h); Serial.println(\" %\"); }",
                  "  delay(1000);"]
    else:
        lines.append("  // TODO: loop body for your components")
    lines.append("}")
    return "\n".join(lines)


def _svg_diagram(board: str, wiring: list[dict], board_note: str = "") -> str:
    """Animated wiring HUD: component pins left, board pins right, numbered
    bubbles, flowing pulse dots (SMIL, no JS needed), voltage callout."""
    from xml.sax.saxutils import escape

    height = 120 + max(1, len(wiring)) * 34
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 {height}" font-family="monospace">',
             f'<rect width="640" height="{height}" fill="#0b1118"/>',
             f'<text x="20" y="28" fill="#d8e5ed" font-size="16">ZENO circuit — {escape(board)}</text>']
    if board_note:
        parts.append('<rect x="392" y="8" width="232" height="42" rx="6" fill="#2a1c07" stroke="#d9ad76"/>')
        words, line, lines = board_note.split(), "", []
        for word in words:
            if len(line) + len(word) + 1 > 34 and line:
                lines.append(line)
                line = word
            else:
                line = f"{line} {word}".strip()
        if line:
            lines.append(line)
        for j, text_line in enumerate(lines[:2]):
            parts.append(f'<text x="402" y="{24 + j * 13}" fill="#f0c98a" font-size="9">{escape(text_line)}</text>')
    for i, w in enumerate(wiring):
        y = 82 + i * 34
        wy = y - 4
        path_d = f"M210 {wy} C 282 {wy - 10}, 358 {wy + 10}, 430 {wy}"
        dur = f"{2.2 + (i % 4) * 0.45:.2f}s"
        parts.append(f'<path d="{path_d}" fill="none" stroke="#d9ad76" stroke-width="2"/>')
        parts.append(
            f'<circle r="3.2" fill="#ffffff">'
            f'<animateMotion dur="{dur}" repeatCount="indefinite" path="{path_d}"/>'
            f'<animate attributeName="opacity" values="1;0.35;1" dur="1.1s" repeatCount="indefinite"/>'
            f'</circle>')
        parts.append(f'<circle cx="210" cy="{wy}" r="4" fill="#d9ad76"/>')
        parts.append(f'<circle cx="430" cy="{wy}" r="4" fill="#88b8c2"/>')
        parts.append(f'<circle cx="196" cy="{wy}" r="9" fill="#12202c" stroke="#d9ad76"/>')
        parts.append(f'<text x="196" y="{wy + 3}" fill="#f0c98a" font-size="10" text-anchor="middle">{i + 1}</text>')
        pin_label = w["component"] + "." + w["from"]
        parts.append(f'<text x="20" y="{y}" fill="#c9dae5" font-size="12">{escape(pin_label)[:30]}</text>')
        parts.append(f'<text x="445" y="{y}" fill="#88b8c2" font-size="11">{escape(w["to"])[:30]}</text>')
        if w.get("note"):
            parts.append(f'<text x="445" y="{y + 13}" fill="#8fa4b4" font-size="9">{escape(w["note"])[:36]}</text>')
    parts.append("</svg>")
    return "".join(parts)


def advise(query: str) -> dict:
    low = (query or "").lower()
    if "esp32" in low:
        board = "esp32"
    elif "pro mini" in low:
        board = "arduino pro mini"
    else:
        board = "arduino uno"
    comps = []
    for alias, comp in _ALIASES.items():
        if alias in low and comp not in comps and comp in _COMPONENTS:
            comps.append(comp)
    if not comps:
        return {"ok": False, "detail": "no recognised components — try e.g. 'DHT11 to Arduino Uno', "
                                       "'HC-SR04 with ESP32', 'SG90 servo on Uno'.",
                "known_components": sorted(_COMPONENTS)}
    bvolts, bpins = _BOARDS.get(board, _BOARDS["arduino uno"])
    wiring, warnings = [], list(_BOARDS.get(board, ("", []))[0:0])
    for comp in comps:
        _desc, volts, pins, warns = _COMPONENTS[comp]
        warnings += list(warns)
        for cpin, bpin, note in pins:
            wiring.append({"component": comp, "from": cpin, "to": bpin, "note": note})
    sketch = _sketch(board, comps)
    flash = ("Flash with Arduino IDE (Upload button) or arduino-cli: "
             "`arduino-cli compile --upload -p <PORT> sketch.ino` (Uno/ESP32 with its core installed).")
    return {"ok": True, "board": board, "board_note": bvolts, "components": comps,
            "wiring": wiring, "warnings": warnings, "sketch": sketch,
            "diagram_svg": _svg_diagram(board, wiring, bvolts), "flash": flash}
