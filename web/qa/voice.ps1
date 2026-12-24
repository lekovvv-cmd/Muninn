# Run from the repository root after web/qa/generate.mjs and docker build -t muninn15check-app .
$ErrorActionPreference='Stop'
if(!(Test-Path -LiteralPath .runtime/0.png)){throw 'Missing generated page'}
Add-Type -AssemblyName System.Speech
$voice=[System.Speech.Synthesis.SpeechSynthesizer]::new()
try{
 $voice.SelectVoice('Microsoft Irina Desktop')
 $voice.SetOutputToWaveFile((Join-Path $PWD '.runtime\voice.wav'))
 $voice.Speak('Сегодня готовим салат. Добавьте кукурузу, свежие огурцы и зелень.')
}finally{$voice.Dispose()}
docker run --rm --network none -v "${PWD}/.runtime:/cases" -v "${PWD}/web/qa:/qa:ro" muninn15check-app sh -c 'cp /cases/0.png /tmp/frame.png && python /qa/clip.py && cp /tmp/test.mp4 /cases/spoken.mp4'
if($LASTEXITCODE){throw 'Audio fixture failed'}