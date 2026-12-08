<#
Hardware Pulse — Fase 12.1: roteiro de validação nativa no Windows.

NÃO EXECUTADO pelo agente (sem Windows, dispositivo de áudio nem SoundFont no host
de desenvolvimento). Procedimento completo, pré-requisitos e critérios em
docs/consolidation-report.md, seção "Validação nativa no Windows".

Executar no Windows nativo (não WSL), na raiz do repositório, branch
fix/phase-12-1-consolidation. Nada aqui instala software, altera drivers ou usa
binários do repositório (libs/fluidsynth NÃO é usado: informe uma FluidSynth
de origem verificada com -FluidSynthDir).

Uso (PowerShell 7+):
  pwsh -File tools/windows/phase12_1_native.ps1 `
      -SoundFont 'D:\sf\GeneralUser-GS.sf2' -FluidSynthDir 'D:\fluidsynth-2.4.x\bin' -Step all

Retomada após interrupção: rode de novo com o MESMO -OutDir e -Resume; unidades
concluídas (marcadores done_*.json) são puladas, as demais refeitas do início.

Etapas: env | ab | sweep | genres | stability | probe | summary | all
  env        inventário (Git, Python, uv, hashes da SoundFont e das DLLs, dispositivos)
  ab         captura Lead 90 s; replay dos MESMOS eventos nos programas 28,0,24,73,40;
             testes A–J; render offline + análise PCM; 60 s com DSP em bypass (gravado)
  sweep      blocos 128/256/512/1024 × 44,1/48 kHz, 3 min cada, gravação do dispositivo
  genres     os 8 gêneros em modo manual, -GenreMinutes cada (3 min), gravado, com escuta
  stability  30 min gênero automático + 60 min integrado (longform), gravados
  probe      scheduler sem dispositivo, 3 × 10 min (mesma ferramenta do Linux)
  summary    consolida tudo em summary.json / summary.md com critérios objetivos
  all        todas, nesta ordem (≈ 3 h 35 min de relógio)
#>
param(
    [Parameter(Mandatory = $true)][string]$SoundFont,
    [string]$FluidSynthDir = '',          # pasta com libfluidsynth-3.dll verificada; vazio = PATH
    [string]$AudioDevice = '',            # nome ou índice PortAudio; vazio = padrão do sistema
    [ValidateSet('env', 'ab', 'sweep', 'genres', 'stability', 'probe', 'summary', 'all')][string]$Step = 'all',
    [string]$OutDir = '',
    [string]$Uv = 'uv',                   # caminho do uv 0.13.13 se não estiver no PATH
    [int]$Port = 8321,
    [int]$BlockSize = 256,                # bloco das etapas ab/stability (sweep usa a lista)
    [int]$SampleRate = 48000,
    [int[]]$BufferSizes = @(128, 256, 512, 1024),
    [int[]]$SampleRates = @(44100, 48000),
    [int]$SweepMinutes = 3,
    [int]$GenreMinutes = 3,
    [int]$StabilityMinutes = 30,
    [int]$IntegratedMinutes = 60,
    [int]$ProbeRuns = 3,
    [switch]$NoRecord,                    # não gravar o PCM entregue ao dispositivo
    [switch]$Resume                       # pula unidades com done_<tag>.json em -OutDir
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3
if ($PSVersionTable.PSVersion.Major -lt 7) { throw 'Use PowerShell 7+ (pwsh).' }
if (-not (Test-Path -LiteralPath (Join-Path (Get-Location) 'pyproject.toml') -PathType Leaf)) {
    throw 'Execute na raiz do repositório (pyproject.toml não encontrado).'
}
if ($Port -lt 1024 -or $Port -gt 65535) { throw "Porta inválida: $Port" }
# -LiteralPath: colchetes e curingas em caminhos não são interpretados.
if (-not (Test-Path -LiteralPath $SoundFont -PathType Leaf)) { throw "SoundFont não encontrada: $SoundFont" }
$SoundFont = (Resolve-Path -LiteralPath $SoundFont).Path
if ([IO.Path]::GetExtension($SoundFont) -notin @('.sf2', '.sf3')) { throw "SoundFont deve ser .sf2 ou .sf3: $SoundFont" }
if ($FluidSynthDir) {
    if (-not (Test-Path -LiteralPath $FluidSynthDir -PathType Container)) { throw "Pasta FluidSynth não encontrada: $FluidSynthDir" }
    $FluidSynthDir = (Resolve-Path -LiteralPath $FluidSynthDir).Path
    if (-not (Get-ChildItem -LiteralPath $FluidSynthDir -Filter 'libfluidsynth*.dll')) { throw "Nenhuma libfluidsynth*.dll em $FluidSynthDir" }
    $repoLibs = (Join-Path (Get-Location) 'libs')
    if ($FluidSynthDir.StartsWith($repoLibs, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'libs/ do repositório contém binários de origem não verificada; informe outra pasta.'
    }
}
if (-not $OutDir) { $OutDir = "phase12_1_native_$(Get-Date -Format yyyyMMdd_HHmmss)" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path
$Base = "http://127.0.0.1:$Port"
$Programs = @(28, 0, 24, 73, 40)   # zero-based GM (DIAGNOSTIC_PROGRAMS em audio/synthesizer.py)
$Transcript = Join-Path $OutDir 'transcript.txt'
Start-Transcript -LiteralPath $Transcript -Append | Out-Null
$sheet = Join-Path $OutDir 'listening_sheet.csv'
if (-not (Test-Path -LiteralPath $sheet)) {   # nunca sobrescreve anotações (retomada)
    Copy-Item -LiteralPath 'tools/windows/listening_sheet.csv' -Destination $sheet
}

function Test-Done([string]$Tag) { return ($Resume -and (Test-Path -LiteralPath (Join-Path $OutDir "done_$Tag.json"))) }
function Set-Done([string]$Tag) { Save-Json "done_$Tag" @{ tag = $Tag; finished = (Get-Date).ToString('o') } }

# Espaço em disco: PCM 16 bits estéreo gravado por etapa (+50 % de folga).
function Get-RequiredBytes {
    $perSecond = 2 * 2 * [double]($SampleRates + $SampleRate | Measure-Object -Maximum).Maximum
    $seconds = 0
    if ($Step -in @('ab', 'all')) { $seconds += 600 }
    if ($Step -in @('sweep', 'all')) { $seconds += 60 * $SweepMinutes * $SampleRates.Count * $BufferSizes.Count }
    if ($Step -in @('genres', 'all')) { $seconds += 60 * 8 * $GenreMinutes + 120 }
    if ($Step -in @('stability', 'all')) { $seconds += 60 * ($StabilityMinutes + $IntegratedMinutes) }
    if ($NoRecord) { $seconds = 600 }
    return [long](1.5 * $perSecond * $seconds + 200MB)
}
$required = Get-RequiredBytes
try { $free = ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($OutDir))).AvailableFreeSpace } catch { $free = $null }
if ($null -eq $free) {
    Write-Warning "Não foi possível medir o espaço livre de $OutDir; estimado necessário $([math]::Round($required / 1GB, 1)) GB."
} else {
    Write-Host ("Espaço livre {0:N1} GB; estimado necessário {1:N1} GB." -f ($free / 1GB), ($required / 1GB))
    if ($free -lt $required) { throw "Espaço insuficiente para $OutDir (use -NoRecord ou outro -OutDir)." }
}

function Save-Json([string]$Name, $Object) {
    $Object | ConvertTo-Json -Depth 40 | Set-Content -Encoding utf8 (Join-Path $OutDir "$Name.json")
}

function Invoke-Uv([string[]]$Arguments) {
    & $Uv @Arguments
    if ($LASTEXITCODE -ne 0) { throw "uv $($Arguments -join ' ') falhou ($LASTEXITCODE)" }
}

# Configuração efetiva comum (nomes conferidos em src/hardware_pulse/config.py).
function Get-BaseEnv {
    $envs = [ordered]@{
        PC_MUSIC_SOUNDFONT                = $SoundFont
        PC_MUSIC_PORT                     = "$Port"
        PC_MUSIC_AUDIO_BACKEND            = 'pcm'
        PC_MUSIC_AUDIO_DIAGNOSTICS_ENABLED = 'true'
        PC_MUSIC_PREFERENCES_FILE         = 'off'   # medições não herdam preferências do usuário
        PC_MUSIC_SAMPLE_RATE              = "$SampleRate"
        PC_MUSIC_BUFFER_SIZE              = "$BlockSize"
    }
    if ($FluidSynthDir) { $envs['PC_MUSIC_NATIVE_LIBRARY_DIR'] = $FluidSynthDir }
    if ($AudioDevice) { $envs['PC_MUSIC_AUDIO_DEVICE'] = $AudioDevice }
    return $envs
}

# Inicia a aplicação com um ambiente isolado: as variáveis valem só para o processo
# filho e são restauradas logo após o início (nenhuma etapa herda a anterior).
function Start-App([System.Collections.IDictionary]$Extra, [string]$Tag) {
    $envs = Get-BaseEnv
    foreach ($key in $Extra.Keys) { $envs[$key] = $Extra[$key] }
    if (-not $NoRecord) { $envs['PC_MUSIC_AUDIO_RECORD_PATH'] = (Join-Path $OutDir "device_$Tag.wav") }
    $seconds = [math]::Max(600, 60 * [math]::Max(8 * $GenreMinutes, [math]::Max($StabilityMinutes, $IntegratedMinutes)) + 600)
    $envs['PC_MUSIC_AUDIO_RECORD_MAX_SECONDS'] = "$([math]::Min(14400, $seconds))"
    # Porta precisa estar livre: senão o "pronto" abaixo mediria uma instância antiga.
    $stale = $false
    try { Invoke-RestMethod "$Base/api/state" -TimeoutSec 2 | Out-Null; $stale = $true } catch { }
    if ($stale) { throw "Já há um servidor respondendo em $Base; encerre-o antes ($Tag)." }
    $saved = @{}
    # Isolamento: remove PC_MUSIC_* herdadas do usuário/etapa anterior só para o filho.
    foreach ($item in Get-ChildItem Env: | Where-Object { $_.Name -like 'PC_MUSIC_*' }) {
        $saved[$item.Name] = $item.Value
        [Environment]::SetEnvironmentVariable($item.Name, $null, 'Process')
    }
    foreach ($key in $envs.Keys) {
        if (-not $saved.ContainsKey($key)) { $saved[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }
        [Environment]::SetEnvironmentVariable($key, [string]$envs[$key], 'Process')
    }
    $envs['git_head'] = (git rev-parse HEAD)
    Save-Json "config_$Tag" $envs
    $envs.Remove('git_head')
    $log = Join-Path $OutDir "app_$Tag.log"
    try {
        $proc = Start-Process -FilePath $Uv -ArgumentList @('run', '--locked', '--extra', 'audio', 'hardware-pulse') `
            -RedirectStandardOutput $log -RedirectStandardError "$log.err" -PassThru -NoNewWindow
    } finally {
        foreach ($key in $saved.Keys) { [Environment]::SetEnvironmentVariable($key, $saved[$key], 'Process') }
    }
    $deadline = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $deadline) {
        if ($proc.HasExited) { throw "Aplicação encerrou ao iniciar ($Tag). Ver $log.err" }
        try { Invoke-RestMethod "$Base/api/state" -TimeoutSec 2 | Out-Null; return $proc } catch { Start-Sleep -Milliseconds 500 }
    }
    Stop-Tree $proc.Id
    throw "Aplicação não respondeu em 90 s ($Tag). Ver $log.err"
}

# uv run inicia um python filho: encerrar só o PID do uv deixaria o servidor órfão
# segurando a porta e o dispositivo de áudio. Encerra a árvore (filhos primeiro).
function Stop-Tree([int]$ProcessId) {
    foreach ($child in @(Get-CimInstance Win32_Process -Filter "ParentProcessId = $ProcessId" -ErrorAction SilentlyContinue)) {
        Stop-Tree ([int]$child.ProcessId)
    }
    Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
}

function Stop-App($Proc, [string]$Tag) {
    try {
        Invoke-RestMethod -Method Post "$Base/api/playback" -ContentType 'application/json' -Body '{"action":"stop"}' | Out-Null
        Start-Sleep -Seconds 3
        # Notas presas: após stop não deve haver nota ativa no scheduler nem no synth.
        Save-Json "after_stop_$Tag" (Snapshot)
    } catch { Write-Warning "Falha ao parar reprodução ($Tag): $($_.Exception.Message)" }
    # Stop-Process não é encerramento ordenado; o WAV de diagnóstico continua válido
    # (cabeçalho reescrito a cada escrita). O encerramento ordenado é testado à mão
    # (Ctrl+C) no procedimento do relatório.
    Stop-Tree $Proc.Id
    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline) {
        try { Invoke-RestMethod "$Base/api/state" -TimeoutSec 1 | Out-Null; Start-Sleep -Milliseconds 500 } catch { return }
    }
    throw "Servidor ainda responde após encerrar a árvore de processos ($Tag)."
}

function Snapshot {
    $result = [ordered]@{ t = (Get-Date).ToString('o') }
    foreach ($route in @('api/audio/engine', 'api/performance', 'api/audio/diagnostics', 'api/mixer')) {
        try { $result[$route] = Invoke-RestMethod "$Base/$route" -TimeoutSec 5 } catch { $result[$route] = "ERRO: $($_.Exception.Message)" }
    }
    return $result
}

function Watch-Session([double]$Minutes, [string]$Tag) {
    $samples = New-Object System.Collections.ArrayList
    $end = (Get-Date).AddMinutes($Minutes)
    while ((Get-Date) -lt $end) {
        [void]$samples.Add((Snapshot))
        Save-Json "session_$Tag" $samples   # incremental: sobrevive a interrupção
        Start-Sleep -Seconds 10
    }
    [void]$samples.Add((Snapshot))
    Save-Json "session_$Tag" $samples
}

function Wait-DiagnosticJob([int]$TimeoutSeconds = 900) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $session = Invoke-RestMethod "$Base/api/audio/diagnostics/session"
        if ($session.job.state -notin @('running', 'starting')) { return $session }
        Start-Sleep -Seconds 2
    }
    Invoke-RestMethod -Method Put "$Base/api/audio/diagnostics/job/stop" | Out-Null
    throw 'Job diagnóstico excedeu o tempo.'
}

function Invoke-PcmCheck([string]$Tag, [string[]]$Wavs, [int]$Block) {
    $existing = @($Wavs | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
    if (-not $existing) { Write-Warning "Sem WAV para análise ($Tag)."; return }
    & $Uv run --locked --extra audio python tools/phase12_1_pcm_check.py @existing --block-size $Block --out (Join-Path $OutDir "pcm_$Tag.json")
    # código 1 = algum arquivo reprovado; registrado no JSON, não interrompe o roteiro
}

try {
if ($Step -in @('env', 'all')) {
    $dlls = @()
    if ($FluidSynthDir) {
        $dlls = Get-ChildItem -LiteralPath $FluidSynthDir -Filter *.dll | ForEach-Object {
            [ordered]@{ name = $_.Name; sha256 = (Get-FileHash -Algorithm SHA256 $_.FullName).Hash; version = $_.VersionInfo.FileVersion }
        }
    }
    $info = [ordered]@{
        git_head          = (git rev-parse HEAD)
        git_branch        = (git rev-parse --abbrev-ref HEAD)
        git_status        = @(git status --short)
        uv_version        = (& $Uv --version)
        python            = (& $Uv run --locked --extra audio python -c "import sys; print(sys.version)")
        packages          = (& $Uv run --locked --extra audio python -c "import importlib.metadata as m, json; print(json.dumps({d.metadata['Name']: d.version for d in m.distributions()}))")
        soundfont         = $SoundFont
        soundfont_sha256  = (Get-FileHash -Algorithm SHA256 $SoundFont).Hash
        soundfont_bytes   = (Get-Item $SoundFont).Length
        fluidsynth_dir    = $FluidSynthDir
        fluidsynth_dlls   = $dlls
        os                = [System.Environment]::OSVersion.VersionString
        cpu               = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name
        ram_gb            = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
        power_plan        = (powercfg /getactivescheme)
        audio_devices     = (& $Uv run --locked --extra audio python -c "import sounddevice as sd, json; print(json.dumps([dict(d) for d in sd.query_devices()], default=str))")
        host_apis         = (& $Uv run --locked --extra audio python -c "import sounddevice as sd, json; print(json.dumps([dict(h) for h in sd.query_hostapis()], default=str))")
        default_device    = (& $Uv run --locked --extra audio python -c "import sounddevice as sd; print(sd.default.device)")
        requested_device  = $AudioDevice
    }
    Save-Json 'environment' $info
    Invoke-Uv @('lock', '--check')
}

if ($Step -in @('ab', 'all') -and -not (Test-Done 'ab')) {
    # A/B com eventos idênticos: modo legado (o Lead da F8.1 existe nesse modo).
    $proc = Start-App @{ PC_MUSIC_COMPOSER_MODE = 'legacy' } 'ab'
    try {
        Start-Sleep -Seconds 10
        Invoke-RestMethod -Method Post "$Base/api/audio/diagnostics/capture" -ContentType 'application/json' -Body '{"duration_seconds": 90}' | Out-Null
        Start-Sleep -Seconds 95
        Invoke-RestMethod -Method Put "$Base/api/audio/diagnostics/capture/stop" | Out-Null
        Start-Sleep -Seconds 5
        Save-Json 'capture_report' (Invoke-RestMethod "$Base/api/audio/diagnostics/capture/report")
        $renders = @()
        foreach ($program in $Programs) {
            $body = @{ program_index_0_based = $program } | ConvertTo-Json
            Write-Host "`n>>> Replay programa $program — OUÇA com fones, volume fixo, e anote em $OutDir\listening_sheet.csv: estalos (horário), ataques, releases, notas presas." -ForegroundColor Yellow
            Invoke-RestMethod -Method Post "$Base/api/audio/diagnostics/replay" -ContentType 'application/json' -Body $body | Out-Null
            Save-Json "replay_$program" (Wait-DiagnosticJob)
            Write-Host ">>> Testes A–J programa $program."
            Invoke-RestMethod -Method Post "$Base/api/audio/diagnostics/synth-tests" -ContentType 'application/json' -Body $body | Out-Null
            Save-Json "synth_tests_$program" (Wait-DiagnosticJob)
            Invoke-RestMethod -Method Post "$Base/api/audio/diagnostics/offline-render" -ContentType 'application/json' -Body $body | Out-Null
            Save-Json "offline_$program" (Wait-DiagnosticJob)
            $wav = Join-Path $OutDir "offline_$program.wav"
            Invoke-WebRequest "$Base/api/audio/diagnostics/offline-render.wav" -OutFile $wav
            $renders += $wav
        }
        Invoke-RestMethod -Method Post "$Base/api/audio/diagnostics/restore" | Out-Null
        Write-Host "`n>>> DSP em BYPASS por 60 s — OUÇA (compare com a cadeia normal a seguir)." -ForegroundColor Yellow
        Invoke-RestMethod -Method Put "$Base/api/audio/diagnostics/effects" -ContentType 'application/json' -Body '{"effects": []}' | Out-Null
        Watch-Session 1 'ab_dsp_bypass'
        Invoke-RestMethod -Method Post "$Base/api/audio/diagnostics/restore" | Out-Null
        Write-Host ">>> Cadeia DSP normal por 60 s — OUÇA." -ForegroundColor Yellow
        Watch-Session 1 'ab_dsp_chain'
    } finally { Stop-App $proc 'ab' }
    Invoke-PcmCheck 'offline' $renders $BlockSize
    Invoke-PcmCheck 'device_ab' @((Join-Path $OutDir 'device_ab.wav')) $BlockSize
    Set-Done 'ab'
}

if ($Step -in @('sweep', 'all')) {
    foreach ($rate in $SampleRates) {
        foreach ($block in $BufferSizes) {
            $tag = "sweep_${rate}_$block"
            if (Test-Done $tag) { continue }
            try {
                $proc = Start-App ([ordered]@{
                        PC_MUSIC_SAMPLE_RATE = "$rate"; PC_MUSIC_BUFFER_SIZE = "$block"
                        PC_MUSIC_COMPOSER_MODE = 'autonomous'; PC_MUSIC_COMPOSER_SEED = '7'
                    }) $tag
            } catch { Save-Json $tag @{ error = $_.Exception.Message }; continue }
            try { Watch-Session $SweepMinutes $tag } finally { Stop-App $proc $tag }
            Invoke-PcmCheck $tag @((Join-Path $OutDir "device_$tag.wav")) $block
            Set-Done $tag
        }
    }
}

if ($Step -in @('genres', 'all') -and -not (Test-Done 'genres')) {
    $proc = Start-App ([ordered]@{
            PC_MUSIC_COMPOSER_MODE = 'autonomous'; PC_MUSIC_GENRES_ENABLED = 'true'; PC_MUSIC_GENRE_MODE = 'manual'
        }) 'genres'
    try {
        foreach ($genre in @('lofi', 'jazz', 'ambient', 'rock', 'metal', 'electronic', 'classical', 'orchestral')) {
            $body = @{ mode = 'manual'; genre = $genre } | ConvertTo-Json
            Save-Json "genre_select_$genre" (Invoke-RestMethod -Method Put "$Base/api/genre" -ContentType 'application/json' -Body $body)
            Write-Host "`n>>> Gênero $genre por $GenreMinutes min ($(Get-Date -Format HH:mm:ss)) — OUÇA e preencha a linha 'genres;$genre' da folha (timbre, equilíbrio, dinâmica, estalos, transição)." -ForegroundColor Yellow
            Watch-Session $GenreMinutes "genre_$genre"
        }
    } finally { Stop-App $proc 'genres' }
    Invoke-PcmCheck 'genres' @((Join-Path $OutDir 'device_genres.wav')) $BlockSize
    Set-Done 'genres'
}

if ($Step -in @('stability', 'all')) {
  if (-not (Test-Done 'stability_genre')) {
    $proc = Start-App ([ordered]@{
            PC_MUSIC_COMPOSER_MODE = 'autonomous'; PC_MUSIC_GENRES_ENABLED = 'true'; PC_MUSIC_GENRE_MODE = 'auto'
        }) 'stability_genre'
    try { Watch-Session $StabilityMinutes 'stability_genre' } finally { Stop-App $proc 'stability_genre' }
    Invoke-PcmCheck 'stability_genre' @((Join-Path $OutDir 'device_stability_genre.wav')) $BlockSize
    Set-Done 'stability_genre'
  }
  if (-not (Test-Done 'integrated')) {

    Write-Host "`n>>> Sessão integrada: abra http://127.0.0.1:$Port no navegador e mantenha aberto. Use o PC normalmente (compilar, baixar, jogar) e anote horários na folha." -ForegroundColor Yellow
    $proc = Start-App ([ordered]@{
            PC_MUSIC_COMPOSER_MODE = 'autonomous'; PC_MUSIC_GENRES_ENABLED = 'true'; PC_MUSIC_GENRE_MODE = 'auto'
            PC_MUSIC_LONGFORM_ENABLED = 'true'
        }) 'integrated'
    try { Watch-Session $IntegratedMinutes 'integrated' } finally { Stop-App $proc 'integrated' }
    Invoke-PcmCheck 'integrated' @((Join-Path $OutDir 'device_integrated.wav')) $BlockSize
    Set-Done 'integrated'
  }
}

if ($Step -in @('probe', 'all')) {
    foreach ($i in 1..$ProbeRuns) {
        if (Test-Done "probe_$i") { continue }
        Invoke-Uv @('run', '--locked', '--extra', 'audio', 'python', 'tools/phase12_1_scheduler_probe.py', '--minutes', '10',
            '--telemetry', 'real', '--mode', 'auto', '--lookahead-ms', '60', '--out', (Join-Path $OutDir "probe_10m_$i.json"))
        Set-Done "probe_$i"
    }
}

if ($Step -in @('summary', 'all')) {
    Invoke-Uv @('run', '--locked', '--extra', 'audio', 'python', 'tools/phase12_1_native_summary.py', $OutDir)
}
} finally {
    Stop-Transcript | Out-Null
}
Write-Host "Concluído. Compacte a pasta $OutDir (sem os WAV grandes, se preferir) e envie com a folha de escuta."
