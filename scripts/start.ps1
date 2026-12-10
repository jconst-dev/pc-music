# Start Hardware Pulse with the Composition Studio defaults (genre engines and
# long-form composition). Variables already set in the session take precedence.
#
#   .\scripts\start.ps1              # audio: requires PC_MUSIC_SOUNDFONT
#   .\scripts\start.ps1 -Headless    # no audio device (composition, API, dashboard)
param([switch]$Headless)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')

$defaults = @{
    PC_MUSIC_COMPOSER_MODE    = 'autonomous'
    PC_MUSIC_GENRES_ENABLED   = 'true'
    PC_MUSIC_LONGFORM_ENABLED = 'true'
    PC_MUSIC_GENRE_MODE       = 'manual'
    # Windows audio: a larger device buffer and PCM queue avoid the gaps measured
    # with PortAudio's low-latency default under WASAPI (see docs/platform-support.md).
    PC_MUSIC_AUDIO_LATENCY          = '0.1'
    PC_MUSIC_AUDIO_QUEUE_BLOCKS     = '16'
    PC_MUSIC_AUDIO_PREBUFFER_BLOCKS = '12'
}
foreach ($name in $defaults.Keys) {
    if (-not [Environment]::GetEnvironmentVariable($name)) {
        Set-Item -Path "Env:$name" -Value $defaults[$name]
    }
}

if ($Headless) {
    $env:PC_MUSIC_AUDIO_BACKEND = 'disabled'
} elseif (-not $env:PC_MUSIC_SOUNDFONT) {
    Write-Error ("PC_MUSIC_SOUNDFONT is not set. Point it to a General MIDI SoundFont (.sf2), " +
        "or run '.\scripts\start.ps1 -Headless' to start without audio.")
    exit 2
}

$port = if ($env:PC_MUSIC_PORT) { $env:PC_MUSIC_PORT } else { '8321' }
Write-Host "Hardware Pulse: http://127.0.0.1:$port/  (Ctrl+C to stop)"
uv run hardware-pulse
exit $LASTEXITCODE
