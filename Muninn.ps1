param([ValidateSet('start','stop','status','restart','pause','resume')][string]$Action='start',[switch]$TestProfile,[switch]$UseBuiltImage,[switch]$NightProfile)
$ErrorActionPreference='Stop'
if($NightProfile){
 if($Action -notin 'status','pause','resume'){throw 'NightProfile only manages the isolated worker'}
 $TestProfile=$true
}
$savedEnv=@{}
foreach($name in 'MUNINN_GUEST_PORT','COMPOSE_PROJECT_NAME','MUNINN_PORT','MUNINN_PROFILE','MUNINN_WEIGHTS','PATH'){
 $savedEnv[$name]=[Environment]::GetEnvironmentVariable($name,'Process')
}
$root=$PSScriptRoot
$dir=Join-Path $env:LOCALAPPDATA 'Muninn'
$env:COMPOSE_PROJECT_NAME=if($TestProfile){'muninn15check'}else{'muninn'}
$port=if($TestProfile){8185}else{8080}
$env:MUNINN_PORT="$port"
$env:MUNINN_GUEST_PORT="$(1+$port)"
$env:MUNINN_PROFILE='local_codex'
$env:MUNINN_WEIGHTS=Join-Path $dir 'weights'
[IO.Directory]::CreateDirectory($env:MUNINN_WEIGHTS)|Out-Null
$url="http://127.0.0.1:$port"
$pidFile="$dir\$port.pid"
$stop="$dir\$port.stop"
$keyFile=if($NightProfile){"$dir\night24.key"}elseif($TestProfile){"$dir\qa.key"}else{"$dir\worker.key"}
$python="$root\.venv\Scripts\python.exe"
$worker="$root\server\worker.py"
function Get-MuninnWorker {
 if(Test-Path -LiteralPath $pidFile){
   $n=[int][IO.File]::ReadAllText($pidFile)
   $p=Get-CimInstance Win32_Process -Filter "ProcessId=$n"
   if($p -and $p.CommandLine.Contains($worker) -and $p.CommandLine.Contains(' serve')){return $p}
 }
}
function Get-MuninnHealth {
 try { Invoke-RestMethod "$url/api/v1/health" -TimeoutSec 5 } catch {return $null}
}
function Wait-MuninnApi([switch]$WithWorker){
 for($i=0;$i -lt 100;$i++){
   $h=Get-MuninnHealth
   if($h.ok -and $h.profile -eq 'local_codex' -and (!$WithWorker -or $h.worker -ne 'offline')){return $h}
   Start-Sleep -Seconds 1
 }
 throw "Muninn startup timed out at $url"
}
function Get-MuninnWeights($name,$remote,$hash,[switch]$Speech){
 $dest=Join-Path $env:MUNINN_WEIGHTS $name
 if((Test-Path -LiteralPath $dest) -and (Get-FileHash -LiteralPath $dest).Hash -eq $hash){return}
 $source="https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/resolve/2c4055b12046f11709e9df2c122e59ffbdc2f900/$remote"
 if($Speech){$source="https://huggingface.co/Systran/faster-whisper-tiny/resolve/d90ca5fe260221311c53c58e660288d3deb8d356/$remote"}
 try{
   curl.exe --max-time 240 -fsSL $source -o "$dest.part"
   if($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath "$dest.part").Hash -ne $hash){throw 'Download failed'}
   Move-Item -LiteralPath "$dest.part" -Destination $dest -Force
 }catch{
   if($Speech){Write-Warning 'Offline transcription unavailable. Captions and video frames still work.';return}
   Write-Warning 'Embeddings unavailable. Using text and field search.'
   $env:MUNINN_WEIGHTS=Join-Path $dir 'offline'
   [IO.Directory]::CreateDirectory($env:MUNINN_WEIGHTS)|Out-Null
 }
}
Push-Location $root
$mutex=[Threading.Mutex]::new($false,"Local\Muninn$port")
$acquired=$false
$prior=$env:WORKER_SECRET
try {
 $acquired=$mutex.WaitOne(120000)
 if(!$acquired){throw 'Another startup is running'}
 $current=Get-MuninnWorker
 if($Action -eq 'status'){
    $state=Get-MuninnHealth
    [pscustomobject]@{URL=$url;PID=$current.ProcessId;API=[bool]$state.ok;Profile=$state.profile;Worker=$state.worker;Search=$state.vectors.state;LoadMs=$state.vectors.load_ms}
    return
 }
 if($Action -in 'stop','restart','pause'){
    if($current){
        [IO.File]::WriteAllText($stop,'stop')
        Wait-Process -Id $current.ProcessId -Timeout 145 -ErrorAction SilentlyContinue
        if(Get-MuninnWorker){throw 'Worker still processing'}
    }
    if($Action -eq 'stop'){docker compose stop; if($LASTEXITCODE){throw 'Compose stop failed'};return}
    if($Action -eq 'pause'){return}
 }
 if(!(Test-Path -LiteralPath $keyFile)){
   $bytes=New-Object byte[] 32
   [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
   [IO.File]::WriteAllText($keyFile,[Convert]::ToBase64String($bytes))
 }
 $env:WORKER_SECRET=[IO.File]::ReadAllText($keyFile).Trim()
 if($env:WORKER_SECRET.Length -lt 32){throw 'Invalid worker key'}
 if(!(Test-Path -LiteralPath $python)){py.exe -3 -m venv .venv}
 $stamp=Join-Path $root '.venv\worker.stamp'
 $hash=(Get-FileHash -LiteralPath worker.lock).Hash
 if(!(Test-Path -LiteralPath $stamp) -or [IO.File]::ReadAllText($stamp) -ne $hash){
   & $python -m pip install --disable-pip-version-check -q -r worker.lock
   if($LASTEXITCODE){throw 'Python dependencies unavailable'}
   [IO.File]::WriteAllText($stamp,$hash)
 }
 if($Action -ne 'resume'){
   Get-MuninnWeights 'tokenizer.json' 'tokenizer.json' 'B60B6B43406A48BF3638526314F3D232D97058BC93472FF2DE930D43686FA441'
   if($env:MUNINN_WEIGHTS.EndsWith('weights')){
     Get-MuninnWeights 'model_quantized.onnx' 'onnx/model_quantized.onnx' '66FC00F5F29AFCAFF34092E1BDD20008CA3918265A82FB9695A551E510CC4EBC'
   }
   if($env:MUNINN_WEIGHTS.EndsWith('weights')){
     [IO.Directory]::CreateDirectory((Join-Path $env:MUNINN_WEIGHTS 'whisper'))|Out-Null
     Get-MuninnWeights 'whisper/config.json' 'config.json' 'A73A28CDFE1C43CCC7202FA333D1F89C202477271407AE9A7F19AFA52039CAC8' -Speech
     Get-MuninnWeights 'whisper/vocabulary.txt' 'vocabulary.txt' '34CE3FE1C5041027B3F8D42912270993F986DBC4BB34CF27F951E34A1E453913' -Speech
     Get-MuninnWeights 'whisper/tokenizer.json' 'tokenizer.json' 'FB7B63191E9BB045082C79FD742A3106A12C99513AB30DF4A0D47FA6CB6FD0AB' -Speech
     Get-MuninnWeights 'whisper/model.bin' 'model.bin' 'DCB76C6586FC06CBDAC6DD21F14CFD129CC4CDD9DCE19BF4FFA62E59CBE6E6D1' -Speech
   }
   docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
   if($LASTEXITCODE){
     $desktop=Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
     if(!(Test-Path -LiteralPath $desktop)){throw 'Docker Desktop unavailable'}
     if(!(Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue)){Start-Process -WindowStyle Hidden -FilePath $desktop}
     for($attempt=0;$attempt -lt 50;$attempt++){
       Start-Sleep -Seconds 3
       docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
       if(!$LASTEXITCODE){break}
     }
     if($LASTEXITCODE){throw 'Docker Desktop startup timed out'}
   }
   if($UseBuiltImage){docker compose up -d --no-build}else{docker compose up -d --build}
   if($LASTEXITCODE){throw 'Compose failed'}
 }
 if($NightProfile){
    $actual=docker port muninnnight24-app-1 8080
    if($actual -ne '127.0.0.1:8185' -or !(Test-Path '.smoke/nightid')){throw 'Wrong test endpoint'}
    $identity=docker exec muninnnight24-db-1 psql -U muninn -d nightqa -At -c 'select system_identifier from pg_control_system()'
    if($identity -ne (Get-Content '.smoke/nightid')){throw 'Wrong test database'}
 }
 Wait-MuninnApi|Out-Null
 if(!(Get-MuninnWorker)){
   if(Test-Path -LiteralPath $stop){Remove-Item -LiteralPath $stop}
   if(!(Get-Command codex.exe -ErrorAction SilentlyContinue) -and (Get-Command Get-AppxPackage -ErrorAction SilentlyContinue)){
     $package=Get-AppxPackage -Name OpenAI.Codex | Select-Object -First 1
     if($package){$env:PATH="$($package.InstallLocation)\app\resources;$env:PATH"}
   }
   [IO.File]::WriteAllText("$dir\$port.stdin",'')
   $proc=Start-Process -FilePath $python -ArgumentList @('-u',('"' + $worker + '"'),'serve') -WindowStyle Hidden -WorkingDirectory $root -RedirectStandardInput "$dir\$port.stdin" -RedirectStandardOutput "$dir\$port.log" -RedirectStandardError "$dir\$port.err" -PassThru
   [IO.File]::WriteAllText($pidFile,"$($proc.Id)")
 }
 $state=Wait-MuninnApi -WithWorker
 if(!(Get-MuninnWorker)){throw 'Worker exited'}
 Write-Output "$url  worker=$($state.worker)  search=$($state.vectors.state)"
}finally{
 if($acquired){$mutex.ReleaseMutex()}
 $mutex.Dispose()
 Pop-Location
 $env:WORKER_SECRET=$prior
 foreach($name in $savedEnv.Keys){[Environment]::SetEnvironmentVariable($name,$savedEnv[$name],'Process')}
}
