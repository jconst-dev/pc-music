from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
import uvicorn
from system_monitor import get_detailed_stats

app = FastAPI()
engine_ref = None
composer_ref = None

# Servir arquivos estáticos do frontend
app.mount("/static", StaticFiles(directory="frontend"), name="static")

@app.get("/")
async def read_index():
    import os
    if not os.path.exists("frontend/index.html"):
        return {"error": "Arquivo frontend/index.html não encontrado."}
    with open("frontend/index.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

@app.get("/api/stats")
async def get_stats():
    try:
        stats = get_detailed_stats()
        # Adicionar info do composer se disponível
        if composer_ref:
            stats['music'] = {
                'state': composer_ref.state,
                'chord': composer_ref.current_chord,
                'tension': composer_ref.tension,
                'bpm': composer_ref.bpm
            }
        return stats
    except Exception as e:
        return {"error": str(e)}

def run_server(engine, composer):
    global engine_ref, composer_ref
    engine_ref = engine
    composer_ref = composer
    uvicorn.run(app, host="0.0.0.0", port=8321, log_level="error")
