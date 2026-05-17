import time
import threading
from system_monitor import get_detailed_stats
from composer_engine import ComposerEngine
from audio_engine import AudioEngine
import server # Nosso servidor FastAPI

def music_loop(engine, composer):
    step = 0
    while True:
        try:
            # 1. Coletar Métricas
            metrics = get_detailed_stats()
            
            # 2. Atualizar Maestro
            state = composer.update_composition_state(metrics)
            engine.update_effects(composer.tension, state)
            
            # 3. Pegar notas para o passo atual
            notes = composer.get_next_step(step)
            
            # 4. Tocar Notas
            for inst, note, vel in notes:
                engine.play_note(inst, note, vel)
                
            # Avançar o relógio
            step = (step + 1) % 16
            
            # Calcular tempo entre batidas (BPM)
            # 60 / BPM / 4 (para semicorcheias em um compasso 4/4)
            sleep_time = 60 / composer.bpm / 4
            time.sleep(sleep_time)
            
            # Parar notas anteriores (simplificado)
            if step % 4 == 0:
                for n in range(128):
                    engine.stop_note('keys', n)
                    engine.stop_note('lead', n)
                    
        except Exception as e:
            print(f"Erro no loop de música: {e}")
            time.sleep(1)

if __name__ == "__main__":
    print("--- INICIANDO PC LO-FI ORCHESTRA ---")
    
    # Inicializar Componentes
    try:
        composer = ComposerEngine()
        audio = AudioEngine()
        
        # Iniciar Servidor API (Dashboard) em Thread separada
        server_thread = threading.Thread(
            target=server.run_server, 
            args=(audio, composer), # Passamos refs para controle via web
            daemon=True
        )
        server_thread.start()
        
        print(f"Composição iniciada. Estado: {composer.state}")
        print("Acesse o Dashboard em http://localhost:8321")
        
        # Loop Principal de Música (Thread Principal)
        music_loop(audio, composer)
        
    except KeyboardInterrupt:
        print("\nFinalizando...")
    except Exception as e:
        print(f"Falha crítica na inicialização: {e}")
