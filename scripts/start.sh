#!/usr/bin/env sh
# Start Hardware Pulse with the Composition Studio defaults (genre engines and
# long-form composition). Values already exported in the shell take precedence.
#
#   scripts/start.sh               # audio: requires PC_MUSIC_SOUNDFONT
#   scripts/start.sh --headless    # no audio device (composition, API, dashboard)
set -eu
cd "$(dirname "$0")/.."

: "${PC_MUSIC_COMPOSER_MODE:=autonomous}"
: "${PC_MUSIC_GENRES_ENABLED:=true}"
: "${PC_MUSIC_LONGFORM_ENABLED:=true}"
: "${PC_MUSIC_GENRE_MODE:=manual}"
export PC_MUSIC_COMPOSER_MODE PC_MUSIC_GENRES_ENABLED PC_MUSIC_LONGFORM_ENABLED PC_MUSIC_GENRE_MODE

if [ "${1:-}" = "--headless" ]; then
    export PC_MUSIC_AUDIO_BACKEND=disabled
elif [ -z "${PC_MUSIC_SOUNDFONT:-}" ]; then
    echo "PC_MUSIC_SOUNDFONT is not set. Point it to a General MIDI SoundFont (.sf2)," >&2
    echo "or run 'scripts/start.sh --headless' to start without audio." >&2
    exit 2
fi

echo "Hardware Pulse: http://127.0.0.1:${PC_MUSIC_PORT:-8321}/  (Ctrl+C to stop)"
exec uv run hardware-pulse
