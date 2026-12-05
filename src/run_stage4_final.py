"""Finalisation de l'étape 04 (après la campagne) : python -m src.run_stage4_final
1) candidats finaux par modèle = base, meilleur essai isolé, combinaison des facteurs utiles ; 3 graines chacun ;
2) sélection sur la MSE Validation moyenne (écrite dans final_selection.json AVANT tout accès au Test) ;
3) diagnostic des gradients (profil BPTT, normes par paramètre, démonstration d'explosion avec/sans clipping).
Le Test n'est jamais chargé ici."""
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from .models import MODELS
from .models.optimization import (SeqCache, bptt_gradient_profile, combine_best, load_cfg, run_config, summarize)
from .models.training import get_device, set_seed

ROOT = Path(__file__).resolve().parents[1]


def main():
    cfg = load_cfg(ROOT); out = ROOT / cfg["paths"]["outputs_dir"]; mdir = ROOT / cfg["paths"]["models_dir"]
    res = pd.read_csv(out / "sweep_results.csv"); summ = summarize(res); summ.to_csv(out / "sweep_summary.csv", index=False)
    cache, dev, budget = SeqCache(ROOT), get_device("cpu"), cfg["sweep_budget"]
    final_rows, selection = [], {"criterion": "mean validation MSE over final seeds", "test_consulted": False, "models": {}}
    for kind in ("lstm", "gru"):
        s = summ[summ.kind == kind]
        non_base = s[s.factor != "base"]
        single = non_base.loc[non_base["val_mse"].idxmin()]
        combined, chosen = combine_best(summ, cfg, kind)
        cands = {"base": cfg["base"], f"single:{single['factor']}/{single['level']}": json.loads(single["spec"]),
                 "combined": combined}
        uniq = {}
        for n, sp in cands.items():  # dédoublonne les spécifications identiques
            if sp not in uniq.values():
                uniq[n] = sp
        for name, spec in uniq.items():
            for seed in cfg["final_seeds"]:
                ck = mdir / kind / "candidates" / f"{name.replace(':', '_').replace('/', '_')}_seed{seed}.pt"
                _, r, h = run_config(kind, spec, seed, cache.get(spec["lookback"]), dev, budget, ckpt=ck)
                hp = out / "histories"; hp.mkdir(exist_ok=True)
                pd.DataFrame(h["epochs"]).to_csv(hp / f"{kind}_{name.replace(':', '_').replace('/', '_')}_seed{seed}.csv", index=False)
                final_rows.append({"kind": kind, "candidate": name, **r, "ckpt": str(ck.relative_to(ROOT)), "spec": json.dumps(spec)})
                print(kind, name, seed, f"{r['val_mse']:.6e}", flush=True)
        fr = pd.DataFrame([r for r in final_rows if r["kind"] == kind])
        agg = fr.groupby("candidate").val_mse.agg(["mean", "std"])
        win = agg["mean"].idxmin()
        wr = fr[fr.candidate == win].sort_values("val_mse").iloc[0]  # checkpoint principal = meilleure graine sur Validation
        (mdir / kind).mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / wr["ckpt"], mdir / kind / "best_model.pt")
        spec_w = json.loads(wr["spec"])
        selection["models"][kind] = {"winner": win, "spec": spec_w, "chosen_factors_combined": chosen,
                                     "val_mse_mean_std": {c: [float(a), float(b)] for c, (a, b) in agg.iterrows()},
                                     "primary_checkpoint_seed": int(wr["seed"]),
                                     "seed_checkpoints": {int(r.seed): r.ckpt for r in fr[fr.candidate == win].itertuples()}}
        (mdir / kind / "config.json").write_text(json.dumps(selection["models"][kind], indent=2))
    pd.DataFrame(final_rows).to_csv(out / "final_candidates.csv", index=False)
    (out / "final_selection.json").write_text(json.dumps(selection, indent=2, default=str))

    # ---------------- diagnostic des gradients ----------------
    sets, diag = cache.get(cfg["base"]["lookback"]), {}
    prof = []
    for kind in ("lstm", "gru"):
        set_seed(cfg["seeds"][0])
        init = MODELS[kind](n_features=sets["train"].X.shape[-1], hidden_size=32)
        ck = torch.load(ROOT / "models" / kind / "best_model.pt", weights_only=False)      # checkpoints de l'étape 3
        trained = MODELS[kind](**ck["model_config"]); trained.load_state_dict(ck["state_dict"])
        for label, m in (("init", init), ("etape3_entraine", trained)):
            p = bptt_gradient_profile(m, sets["train"].X, sets["train"].y, dev)
            prof += [{"kind": kind, "state": label, "t": t + 1, "grad_norm_h_t": float(v)} for t, v in enumerate(p)]
    pd.DataFrame(prof).to_csv(out / "bptt_gradient_profile.csv", index=False)
    pg = []
    for kind in ("lstm", "gru"):
        _, r, h = run_config(kind, cfg["base"], cfg["seeds"][0], sets, dev, budget, track=True)
        d = pd.DataFrame(h["epochs"]); d.insert(0, "kind", kind); pg.append(d)
    pd.concat(pg).to_csv(out / "param_grad_norms.csv", index=False)
    demo = []
    for kind in ("lstm", "gru"):
        for clip in (None, 1.0):
            spec = {**cfg["base"], "optimizer": "sgd", "lr": 5.0, "momentum": 0.9, "clip": clip}
            try:
                _, r, h = run_config(kind, spec, 42, sets, dev, {"max_epochs": 10, "patience": 10})
                demo.append({"kind": kind, "clip": clip, "diverged": False, "grad_norm_max": r["grad_norm_max"], "val_mse": r["val_mse"]})
            except FloatingPointError as e:
                demo.append({"kind": kind, "clip": clip, "diverged": True, "error": str(e)})
            print(demo[-1], flush=True)
    pd.DataFrame(demo).to_csv(out / "exploding_demo.csv", index=False)


if __name__ == "__main__":
    main()
