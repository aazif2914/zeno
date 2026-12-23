<# ZENO offline SAPI synth helper (Windows built-in voices, free, no install).
   Params: -TextFile (UTF-8) -OutFile (wav) -VoiceName -Rate (-10..10, default -1) #>
param(
  [Parameter(Mandatory=$true)][string]$TextFile,
  [Parameter(Mandatory=$true)][string]$OutFile,
  [string]$VoiceName = "",
  [string]$Culture = "",
  [int]$Rate = -1,
  [ValidateSet("normal","lower","higher")][string]$Pitch = "normal"
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($Culture) {
  $requested = [System.Globalization.CultureInfo]::GetCultureInfo($Culture)
  $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::NotSet, [System.Speech.Synthesis.VoiceAge]::NotSet, 0, $requested)
  if ($s.Voice.Culture.Name -ne $requested.Name) { throw "No requested speech voice" }
} elseif ($VoiceName) {
  $s.SelectVoice($VoiceName)
}
$s.Rate = $Rate
$s.Volume = 100
$text = Get-Content -Raw -Encoding UTF8 $TextFile
$s.SetOutputToWaveFile($OutFile)
if ($Pitch -eq "normal") {
  $s.Speak($text)
} else {
  $pitchValue = if ($Pitch -eq "lower") { "-1st" } else { "+2st" }
  $escaped = [System.Security.SecurityElement]::Escape($text)
  $culture = $s.Voice.Culture.Name
  $ssml = '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="{0}"><prosody pitch="{1}">{2}</prosody></speak>' -f $culture, $pitchValue, $escaped
  try { $s.SpeakSsml($ssml) } catch { $s.Speak($text) }
}
$s.Dispose()
Write-Output "OK $OutFile"
