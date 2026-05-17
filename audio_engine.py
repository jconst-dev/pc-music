import os
import fluidsynth
import time
import random
from pedalboard import Pedalboard, Reverb, Chorus, Distortion, LowpassFilter, HighpassFilter, Compressor, Gain, Bitcrush

# Configuração de DLLs para o FluidSynth no Windows
FLUIDSYNTH_PATH = os.path.abspath("libs/fluidsynth/bin")
if os.name == 'nt' and os.path.exists(FLUIDSYNTH_PATH):
    try:
        os.add_dll_directory(FLUIDSYNTH_PATH)
    except Exception:
        pass

class AudioEngine:
    def __init__(self, soundfont_path=None):
        self.fs = fluidsynth.Synth()
        
        # Drivers Windows
        drivers = ["dsound", "winout", "waveout"]
        for d in drivers:
            if self.fs.start(driver=d) != -1: break
        
        if not soundfont_path:
            import scamp
            soundfont_path = os.path.join(os.path.dirname(scamp.__file__), "soundfonts", "Merlin.sf2")
            
        self.sfid = self.fs.sfload(soundfont_path)
        
        # --- Configuração da Orquestra Profissional ---
        self.instruments = {
            'keys': 0, 'pad': 1, 'bass': 2, 'lead': 3, 'drums': 9
        }
        
        # Rhodes (4), Warm Pad (89), Fretless Bass (35), Muted Guitar/Lead (28)
        self.fs.program_select(0, self.sfid, 0, 4)
        self.fs.program_select(1, self.sfid, 0, 89)
        self.fs.program_select(2, self.sfid, 0, 35)
        self.fs.program_select(3, self.sfid, 0, 28)
        
        # --- Corrente de Efeitos "God-Mode" ---
        self.board = Pedalboard([
            Compressor(threshold_db=-18, ratio=4),
            Bitcrush(bit_depth=16), # Começa limpo (16-bit)
            Distortion(drive_db=3),
            LowpassFilter(cutoff_frequency_hz=2000),
            Reverb(room_size=0.75, wet_level=0.35),
            Gain(gain_db=4)
        ])
        
        print("Audio Engine: Orquestra God-Mode Pronta.")

    def play_note(self, inst_name, note, velocity):
        # Micro-timing Humanizer (Atraso aleatório de 1-15ms)
        time.sleep(random.uniform(0.001, 0.010))
        
        # Strumming para o piano (dedilhado)
        if inst_name == 'keys':
            # Pequeno atraso incremental baseado na nota (mais grave primeiro)
            time.sleep(0.02) # Delay de strum
            
        channel = self.instruments.get(inst_name, 0)
        self.fs.noteon(channel, note, velocity)

    def stop_note(self, inst_name, note):
        channel = self.instruments.get(inst_name, 0)
        self.fs.noteoff(channel, note)

    def update_effects(self, tension, state):
        # 1. Filtro Lowpass (Som abre quando o PC trabalha)
        cutoff = 1000 + (tension * 150)
        self.board[3].cutoff_frequency_hz = min(18000, cutoff)
        
        # 2. Bitcrush (Degradação em carga Crítica)
        if state == 'INTENSE' or tension > 80:
            self.board[1].bit_depth = 8 # Som fica "Crunchy" 8-bit
        else:
            self.board[1].bit_depth = 16 # Som limpo
            
        # 3. Reverb Dinâmico
        self.board[4].room_size = min(0.98, 0.4 + (tension / 150))
        self.board[4].wet_level = min(0.6, 0.15 + (tension / 250))

    def shutdown(self):
        self.fs.delete()
