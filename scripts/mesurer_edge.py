"""
Mesure si le score technique du bot porte de l'information sur les rendements
futurs, frais compris.

Protocole, volontairement sans aucune optimisation de parametre :
  1. Pour chaque paire et chaque date echantillonnee, le score est calcule sur
     la fenetre des 400 bougies precedentes uniquement. Aucune fuite du futur.
     (Verifie : fenetre 400 vs serie complete, ecart max 0.000 sur SOL.)
  2. On enregistre le rendement net a +1, +3, +7 et +14 jours, frais de
     0.25% aller-retour deduits (0.10%/cote taker OKX + 0.05% slippage).
  3. On compare l'esperance par tranche de score a la BASE INCONDITIONNELLE
     (acheter n'importe quoi n'importe quand). C'est la seule comparaison qui
     vaut : si l'univers a derive de +3% par semaine, une tranche a +3% ne
     prouve rien.
  4. Les observations se chevauchent et les cryptos bougent ensemble, donc la
     significativite est testee en regroupant par DATE (une observation par
     jour, moyenne transversale), avec un bootstrap sur les dates.
  5. Decoupage chronologique : decouverte (50% le plus ancien), validation
     (25%), holdout (25% le plus recent). Le holdout ne doit etre lu qu'une
     seule fois, a la fin.

Biais residuel assume : OKX ne liste que les paires vivantes, donc les tokens
delistes manquent. Ce biais FAVORISE le resultat. Un resultat negatif est donc
une conclusion solide.

Usage :
  python scripts/mesurer_edge.py --pas 2 --workers 14
"""

import argparse
import json
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

FENETRE = 400               # bougies visibles pour le score
HORIZONS = (1, 3, 7, 14)    # jours de detention testes
COUT_AR = 0.0025            # frais aller-retour
TRANCHES = [(-9, -2), (-2, -1), (-1, 0), (0, 1), (1, 1.5),
            (1.5, 2.0), (2.0, 2.5), (2.5, 9)]


def _scorer_paire(args: tuple) -> pd.DataFrame | None:
    """Execute dans un worker : score + rendements futurs pour une paire."""
    chemin, pas = args
    import technical_signals as ts  # import dans le worker

    df = pd.read_parquet(chemin)
    if len(df) < FENETRE + max(HORIZONS) + 10:
        return None

    close = df["close"].to_numpy(dtype=float)
    lignes = []
    for i in range(FENETRE, len(df) - max(HORIZONS), pas):
        fenetre = df.iloc[i - FENETRE:i + 1]
        try:
            score = ts.compute_signal_score(fenetre)["score"]
        except Exception:
            continue
        entree = close[i]
        if not np.isfinite(entree) or entree <= 0:
            continue
        ligne = {
            "ticker": chemin.stem,
            "date": df.index[i],
            "score": float(score),
        }
        for h in HORIZONS:
            ligne[f"r{h}"] = close[i + h] / entree - 1.0 - COUT_AR
        lignes.append(ligne)

    return pd.DataFrame(lignes) if lignes else None


def _bootstrap_par_date(serie_par_date: pd.Series, n: int = 5000) -> tuple:
    """IC 95% sur la moyenne, en re-echantillonnant les DATES (pas les trades)."""
    vals = serie_par_date.dropna().to_numpy()
    if len(vals) < 20:
        return (np.nan, np.nan)
    rng = np.random.default_rng(42)
    tirages = rng.choice(vals, size=(n, len(vals)), replace=True).mean(axis=1)
    return (float(np.percentile(tirages, 2.5)), float(np.percentile(tirages, 97.5)))


def analyser(obs: pd.DataFrame, horizon: int, libelle: str) -> list[dict]:
    col = f"r{horizon}"
    base_dates = obs.groupby("date")[col].mean()
    base = float(base_dates.mean())
    base_ic = _bootstrap_par_date(base_dates)

    resultats = [{
        "periode": libelle, "horizon": horizon, "tranche": "BASE (tout)",
        "n": int(len(obs)), "n_dates": int(obs["date"].nunique()),
        "ev": base, "exces": 0.0, "ic_exces": (0.0, 0.0),
    }]

    for lo, hi in TRANCHES:
        sel = obs[(obs["score"] >= lo) & (obs["score"] < hi)]
        if len(sel) < 100:
            continue
        # exces = rendement de la tranche moins la base, DATE PAR DATE
        par_date = sel.groupby("date")[col].mean()
        exces_par_date = (par_date - base_dates).dropna()
        resultats.append({
            "periode": libelle, "horizon": horizon,
            "tranche": f"[{lo}, {hi})",
            "n": int(len(sel)), "n_dates": int(len(par_date)),
            "ev": float(par_date.mean()),
            "exces": float(exces_par_date.mean()),
            "ic_exces": _bootstrap_par_date(exces_par_date),
        })
    return resultats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pas", type=int, default=2, help="1 date sur N")
    ap.add_argument("--workers", type=int, default=14)
    ap.add_argument("--bar", default="1D")
    ap.add_argument("--limite", type=int, default=0, help="n paires max (test)")
    args = ap.parse_args()

    dossier = RACINE / "data" / "ohlcv" / args.bar
    fichiers = sorted(dossier.glob("*.parquet"))
    if args.limite:
        fichiers = fichiers[:args.limite]
    if not fichiers:
        sys.exit(f"Aucune donnee dans {dossier}")

    print(f"{len(fichiers)} paires | pas={args.pas} | {args.workers} workers",
          flush=True)

    morceaux = []
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futurs = {ex.submit(_scorer_paire, (f, args.pas)): f for f in fichiers}
        for k, fut in enumerate(as_completed(futurs), 1):
            res = fut.result()
            if res is not None:
                morceaux.append(res)
            if k % 25 == 0:
                print(f"  {k}/{len(fichiers)} paires traitees", flush=True)

    obs = pd.concat(morceaux, ignore_index=True).sort_values("date")
    print(f"\n{len(obs):,} observations | "
          f"{obs['date'].min().date()} -> {obs['date'].max().date()} | "
          f"{obs['ticker'].nunique()} paires", flush=True)

    # Decoupage chronologique sur les DATES
    dates = np.sort(obs["date"].unique())
    c1, c2 = dates[int(len(dates) * 0.50)], dates[int(len(dates) * 0.75)]
    periodes = {
        "decouverte": obs[obs["date"] < c1],
        "validation": obs[(obs["date"] >= c1) & (obs["date"] < c2)],
        "holdout": obs[obs["date"] >= c2],
    }
    print(f"coupures : decouverte < {pd.Timestamp(c1).date()} "
          f"<= validation < {pd.Timestamp(c2).date()} <= holdout", flush=True)

    tout = []
    for libelle, sous in periodes.items():
        for h in HORIZONS:
            tout += analyser(sous, h, libelle)

    res = pd.DataFrame(tout)
    sortie = RACINE / "rapports" / f"edge_{args.bar}.json"
    sortie.parent.mkdir(exist_ok=True)
    res.to_json(sortie, orient="records", indent=2, date_format="iso")
    obs.to_parquet(RACINE / "data" / f"observations_{args.bar}.parquet")

    # Affichage
    for h in HORIZONS:
        print(f"\n{'='*78}\nHORIZON {h} JOUR(S) — rendement net, frais deduits")
        print(f"{'periode':<12}{'tranche':<14}{'n':>8}{'EV':>9}"
              f"{'exces':>9}{'IC95 exces':>22}")
        for _, r in res[res["horizon"] == h].iterrows():
            lo, hi = r["ic_exces"]
            ic = f"[{lo*100:+.2f}%, {hi*100:+.2f}%]" if np.isfinite(lo) else ""
            print(f"{r['periode']:<12}{r['tranche']:<14}{r['n']:>8,}"
                  f"{r['ev']*100:>8.2f}%{r['exces']*100:>8.2f}%{ic:>22}")

    print(f"\nRapport : {sortie}")


if __name__ == "__main__":
    main()
