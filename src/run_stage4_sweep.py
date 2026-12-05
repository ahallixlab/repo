"""Lance la campagne d'optimisation de l'étape 04 (reprenable) : python -m src.run_stage4_sweep"""
from pathlib import Path
from .models.optimization import run_sweep

if __name__ == "__main__":
    run_sweep(Path(__file__).resolve().parents[1], log=lambda m: print(m, flush=True))
