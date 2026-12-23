<# ZENO persistent SAPI synth worker (Windows built-in voices).
   One hidden PowerShell process serves every request over stdin/stdout:
   each request is one JSON line {voice, rate, pitch, text, out}; the
   worker replies "OK" (or "ERR") per line. Avoids paying PowerShell +
   System.Speech startup on every spoken reply. #>
$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.Volume = 100
while ($line = [Console]::In.ReadLine()) {
  if (-not $line) { break }
  try {
    $p = $line | ConvertFrom-Json
    if ($p.culture) {
      $culture = [System.Globalization.CultureInfo]::GetCultureInfo([string]$p.culture)
      $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::NotSet, [System.Speech.Synthesis.VoiceAge]::NotSet, 0, $culture)
      if ($s.Voice.Culture.Name -ne $culture.Name) { throw "No requested speech voice" }
    } elseif ($p.voice) {
      $s.SelectVoice([string]$p.voice)
    }
    $s.Rate = [int]$p.rate
    $text = [string]$p.text
    $s.SetOutputToWaveFile([string]$p.out)
    if ($p.pitch -eq "lower" -or $p.pitch -eq "higher") {
      $pitchValue = if ($p.pitch -eq "lower") { "-1st" } else { "+2st" }
      $escaped = [System.Security.SecurityElement]::Escape($text)
      $culture = $s.Voice.Culture.Name
      $ssml = '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="{0}"><prosody pitch="{1}">{2}</prosody></speak>' -f $culture, $pitchValue, $escaped
      try { $s.SpeakSsml($ssml) } catch { $s.Speak($text) }
    } else {
      $s.Speak($text)
    }
    $s.SetOutputToNull()
    [Console]::Out.WriteLine("OK")
  } catch {
    try { $s.SetOutputToNull() } catch { }
    [Console]::Out.WriteLine("ERR")
  }
  [Console]::Out.Flush()
}
$s.Dispose()
