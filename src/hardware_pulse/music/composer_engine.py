import random

from hardware_pulse.config import MusicConfig


class ComposerEngine:
    def __init__(self, config: MusicConfig | None = None):
        # --- TEORIA MUSICAL AVANÇADA ---
        self.progressions = [
            ['Cmaj9', 'Am9', 'Dm11', 'G13'],
            ['Fmaj7', 'Bb13', 'Cmaj9', 'A7alt'],
            ['Dm9', 'G7b13', 'Cmaj9', 'Ebdim7'],
            ['Abmaj7', 'Dbmaj7', 'Gm7b5', 'C7alt']
        ]

        self.chord_notes = {
            'Cmaj9': [48, 60, 64, 67, 71, 74],
            'Am9':   [45, 57, 60, 64, 67, 71],
            'Dm11':  [50, 62, 65, 69, 72, 77],
            'G13':   [43, 55, 59, 64, 65, 71],
            'Fmaj7': [53, 65, 69, 72, 76],
            'Bb13':  [46, 58, 62, 65, 68, 70],
            'A7alt': [57, 69, 71, 73, 76],
            'G7b13': [43, 55, 59, 63, 65, 71],
            'Ebdim7':[51, 63, 66, 69, 72],
            'Abmaj7':[44, 56, 60, 63, 67, 70],
            'Dbmaj7':[49, 61, 65, 68, 72, 75],
            'Gm7b5': [55, 67, 70, 73, 77],
            'C7alt': [60, 72, 74, 76, 79]
        }

        # --- IA MELÓDICA E HARMÔNICA ---
        self.melody_history = [60, 64]
        self.last_notes = [60, 64, 67, 71] # Memória do último acorde para Voice Leading
        self.current_prog_index = 0
        self.current_chord_index = 0
        self.state = 'IDLE'
        self.bpm = (config or MusicConfig()).bpm
        self.tension = 0

        # --- GERENCIADOR DE ARRANJO ---
        self.measures_count = 0
        self.section = 'INTRO' # INTRO, GROOVE, PEAK, BREAK

        # --- SEQUENCIADOR DE BATERIA (LO-FI SWING) ---
        self.drum_patterns = {
            'kick':  [1, 0, 0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0],
            'snare': [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0],
            'hihat': [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]
        }

    def update_composition_state(self, metrics):
        # 1. Analisar Telemetria
        cpu = metrics['cpu']['total_percent']
        ram = metrics['memory']['virtual']['percent']
        gpu_metrics = metrics.get('gpu')
        gpu = gpu_metrics[0].get('utilization', {}).get('gpu', 0) if gpu_metrics else 0

        self.tension = (cpu * 0.4) + (ram * 0.3) + (gpu * 0.3)

        # 2. IA de Estado (Mood)
        if self.tension < 15:
            self.state = 'IDLE'
        elif self.tension < 50:
            self.state = 'ACTIVE'
        else:
            self.state = 'INTENSE'

        # 3. Gerenciador de Seção Musical (Arranjo Dinâmico)
        if self.measures_count < 2:
            self.section = 'INTRO'
        elif self.tension > 70:
            self.section = 'PEAK'
        elif self.tension < 10:
            self.section = 'BREAK'
        else:
            self.section = 'GROOVE'

        return self.state

    def get_next_step(self, step_index):
        if step_index == 0:
            self.current_chord_index = (self.current_chord_index + 1) % 4
            if self.current_chord_index == 0:
                self.measures_count += 1
                if random.random() < 0.2:  # Mudar progressão ocasionalmente
                    self.current_prog_index = random.randint(0, len(self.progressions)-1)

        chord_name = self.progressions[self.current_prog_index][self.current_chord_index]
        self.current_chord = chord_name
        notes = self.chord_notes[chord_name]

        events = []

        # --- LOGICA DE INSTRUMENTAÇÃO POR SEÇÃO ---

        # A. Bateria (Apenas se não for INTRO ou se for PEAK)
        if self.section != 'INTRO' or self.tension > 30:
            if self.drum_patterns['kick'][step_index]:
                events.append(('drums', 36, self._humanize(100)))
            if self.drum_patterns['snare'][step_index]:
                events.append(('drums', 38, self._humanize(90)))
            if self.drum_patterns['hihat'][step_index]:
                # Ghost notes no hi-hat
                vel = 65 if step_index % 2 == 0 else 35
                events.append(('drums', 42, self._humanize(vel)))

        # B. Baixo (Sempre presente, mas mais complexo no PEAK)
        if step_index % 8 == 0:
            events.append(('bass', notes[0] - 12, self._humanize(85)))

        # C. Harmonia (Rhodes - O coração do Lo-fi)
        if step_index == 0:
            # Aplica Voice Leading para fluidez
            fluid_notes = self._apply_voice_leading(notes[1:5])
            self.last_notes = fluid_notes

            # Acorde com Strumming (dedilhado)
            for i, n in enumerate(fluid_notes):
                # Pequeno atraso 'strum' é simulado no audio_engine, aqui enviamos vel variada
                events.append(('keys', n, self._humanize(65 - i*5)))
        elif step_index == 6 and self.section == 'GROOVE':
            # Nota de antecipação (swing) usando notas do acorde atual
            events.append(('keys', random.choice(self.last_notes), self._humanize(50)))

        # D. Ambiência (Pad)
        if step_index == 0:
            events.append(('pad', self.last_notes[2] + 12, self._humanize(40)))

        # E. IA Melódica (Markov Melodies + God-Mode Touches)
        if self.section in ['GROOVE', 'PEAK'] and step_index % 4 == 2:
            # 1. Grace Note (Toque intermediário rápido)
            if random.random() < 0.4:
                grace_note = self.melody_history[-1] + random.choice([-1, 1, 2])
                events.append(('lead', grace_note, self._humanize(40)))

            # 2. Nota Principal Inteligente
            next_note = self._generate_intelligent_note(notes)
            events.append(('lead', next_note, self._humanize(75)))

            # 3. Passing Tone (Nota de ligação para o próximo beat)
            if random.random() < 0.3:
                passing_note = (next_note + random.choice(notes)) // 2
                events.append(('lead', passing_note, self._humanize(50)))

        return events

    def _apply_voice_leading(self, target_notes):
        """
        Encontra a inversão do acorde alvo que está mais próxima das notas atuais.
        Adiciona lógica de SUSPENSÃO (algumas notas demoram a mudar).
        """
        new_chord = []
        for i, target in enumerate(target_notes):
            # Lógica de Suspensão: 20% de chance de manter a nota do acorde anterior por um tempo
            if random.random() < 0.2 and len(self.last_notes) > i:
                new_chord.append(self.last_notes[i])
                continue

            best_note = target
            min_dist = 100
            for octave in [-12, 0, 12]:
                test_note = target + octave
                avg_last = sum(self.last_notes) / len(self.last_notes)
                dist = abs(test_note - avg_last)
                if dist < min_dist:
                    min_dist = dist
                    best_note = test_note
            new_chord.append(best_note)

        return sorted(new_chord)

    def _humanize(self, velocity):
        """ Adiciona variação humana na força da nota """
        return max(1, min(127, velocity + random.randint(-10, 10)))

    def _generate_intelligent_note(self, scale_notes):
        """ IA Melódica: Escolhe a próxima nota baseada nas anteriores """
        # Tenta manter intervalos pequenos (mais melódico)
        last_note = self.melody_history[-1]

        # Possíveis notas próximas na escala
        candidates = [n + 12 for n in scale_notes] + [n + 24 for n in scale_notes]

        # Filtra notas que estão a menos de 5 semitons da última (intervalos suaves)
        melodic_candidates = [n for n in candidates if abs(n - last_note) <= 7]

        if not melodic_candidates:
            melodic_candidates = candidates

        next_note = random.choice(melodic_candidates)

        # Atualiza memória
        self.melody_history.append(next_note)
        if len(self.melody_history) > 4:
            self.melody_history.pop(0)

        return next_note
