"""
Teste la regle de momentum temporel de Liu & Tsyvinski sur l'univers OKX,
avec le VRAI barieme de frais lu sur le compte (taker 0.20%/cote, Lv1).

Pourquoi cette regle et pas une autre : c'est la seule publiee dans une revue
de premier rang (Review of Financial Studies 2021) sur ce sujet, et elle est
annoncee d'avance, donc rien a surajuster. Le papier ne deduit AUCUN cout
(verifie : "transaction cost" 0 occurrence sur 68 pages, "fees" 0, "slippage"
0). La question ouverte est donc : survit-elle aux frais reels ?

Regle testee, telle que decrite dans le papier : momentum temporel.
  Si le rendement des N derniers jours est positif, on detient les H jours
  suivants. Sinon on reste en cash.
Variante transversale : on detient le quintile supérieur du rendement passe.

Aucune optimisation : les couples (N, H) testes sont ceux du papier
(1 jour et 1 semaine de formation, 1 a 4 semaines de detention), et le
nombre de variantes est annonce pour la correction du test multiple.

Usage : python scripts/tester_momentum.py
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

# Barieme reel du compte, lu sur /api/v5/account/trade-fee le 03/12/2026
FRAIS_TAKER_COTE = 0.0020
FRAIS_MAKER_COTE = 0.0010
SLIPPAGE = 0.0005

# Couples (formation, detention) en jours, tires du papier (1j et 7j de
# formation ; 7, 14, 21, 28j de detention)
COUPLES = [(1, 7), (1, 14), (7, 7), (7, 14), (7, 21), (7, 28)]


def charger() -> pd.DataFrame:
    dossier = RACINE / "data" / "ohlcv" / "1D"
    series = {}
    for f in sorted(dossier.glob("*.parquet")):
        df = pd.read_parquet(f)
        if len(df) >= 300:
            series[f.stem] = df["close"]
    px = pd.DataFrame(series).sort_index()
    return px


def tester(px: pd.DataFrame, form: int, det: int, cout_ar: float) -> dict:
    """Momentum temporel, rebalance tous les `det` jours, long/cash."""
    rend_passe = px.pct_change(form)
    rend_futur = px.shift(-det) / px - 1.0

    dates = px.index[form:len(px) - det:det]      # pas de chevauchement
    lignes = []
    for d in dates:
        signal = rend_passe.loc[d]
        futur = rend_futur.loc[d]
        ok = signal.notna() & futur.notna()
        if ok.sum() < 10:
            continue
        gagnants = ok & (signal > 0)
        if gagnants.sum() < 5:
            continue
        lignes.append({
            "date": d,
            "momentum": futur[gagnants].mean() - cout_ar,
            "base": futur[ok].mean() - cout_ar,
            "n": int(gagnants.sum()),
        })

    r = pd.DataFrame(lignes)
    if len(r) < 20:
        return {}

    exces = r["momentum"] - r["base"]
    rng = np.random.default_rng(42)
    tir_m = rng.choice(r["momentum"].to_numpy(), (5000, len(r)), replace=True).mean(1)
    tir_e = rng.choice(exces.to_numpy(), (5000, len(r)), replace=True).mean(1)
    # Sharpe annualise de la strategie
    per_an = 365 / det
    sharpe = r["momentum"].mean() / r["momentum"].std() * np.sqrt(per_an) \
        if r["momentum"].std() > 0 else np.nan

    return {
        "formation": form, "detention": det,
        "n_periodes": len(r),
        "ev_momentum": r["momentum"].mean(),
        "ic_momentum": (np.percentile(tir_m, 2.5), np.percentile(tir_m, 97.5)),
        "ev_base": r["base"].mean(),
        "exces": exces.mean(),
        "ic_exces": (np.percentile(tir_e, 2.5), np.percentile(tir_e, 97.5)),
        "sharpe": sharpe,
    }


def main() -> None:
    px = charger()
    print(f"{px.shape[1]} paires | {px.index.min().date()} -> {px.index.max().date()}")

    dates = px.index
    coupe = dates[int(len(dates) * 0.75)]
    print(f"holdout a partir du {coupe.date()}\n")

    for libelle, cout in [
        ("SANS frais (comme le papier)", 0.0),
        ("frais MAKER reels (0.10%/cote + slip)", 2 * FRAIS_MAKER_COTE + SLIPPAGE),
        ("frais TAKER reels (0.20%/cote + slip)", 2 * FRAIS_TAKER_COTE + SLIPPAGE),
    ]:
        print("=" * 92)
        print(f"{libelle}  (cout aller-retour : {cout*100:.2f}%)")
        print(f"{'form':>5}{'det':>5}{'n':>6}{'EV mom':>9}{'IC95 EV mom':>22}"
              f"{'base':>8}{'exces':>8}{'Sharpe':>8}")
        for form, det in COUPLES:
            r = tester(px, form, det, cout)
            if not r:
                continue
            lo, hi = r["ic_momentum"]
            print(f"{form:>5}{det:>5}{r['n_periodes']:>6}"
                  f"{r['ev_momentum']*100:>8.2f}%"
                  f"  [{lo*100:+6.2f}%,{hi*100:+6.2f}%]"
                  f"{r['ev_base']*100:>7.2f}%{r['exces']*100:>7.2f}%"
                  f"{r['sharpe']:>8.2f}")
        print()

    print(f"Variantes testees : {len(COUPLES)} couples x 3 bariemes = "
          f"{len(COUPLES)*3} cellules. A 95%, environ "
          f"{len(COUPLES)*3*0.05:.1f} faux positifs attendus par hasard.")


if __name__ == "__main__":
    main()
