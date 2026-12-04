"""
Telecharge l'historique OHLCV journalier complet de l'univers spot OKX.

Pourquoi ce script existe : fetch_history() dans backtest.py s'arretait au
premier lot vide et ne rendait que ~470 bougies sur BTC alors que l'API en
expose 3341 (depuis octobre 2017). La strategie a donc ete "validee" sur
15 mois de marche haussier. Ici on pagine jusqu'a epuisement reel.

Biais connu et non corrigeable avec l'API publique : OKX ne liste que les
instruments vivants. Les tokens delistes sont absents, ce qui favorise les
resultats. Un resultat negatif malgre ce biais est donc solide ; un resultat
positif doit etre lu avec prudence.

Usage :
  python scripts/telecharger_historique.py            # tout l'univers USDT
  python scripts/telecharger_historique.py --bar 4H
"""

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import okx_client as okx  # noqa: E402

RACINE = Path(__file__).resolve().parent.parent
LOTS_MAX = 400          # garde-fou : 400 lots x 100 = 40 000 bougies
PAUSE = 0.12            # anti rate-limit OKX


def univers_usdt() -> list[str]:
    data = okx._get("/api/v5/public/instruments", {"instType": "SPOT"})
    return sorted(
        d["instId"] for d in data
        if d["instId"].endswith("-USDT") and d.get("state") == "live"
    )


def telecharger(inst_id: str, bar: str) -> pd.DataFrame:
    """Pagine /market/history-candles vers le passe jusqu'a epuisement."""
    rows: list[list] = []
    after = None
    for _ in range(LOTS_MAX):
        params = {"instId": inst_id, "bar": bar, "limit": "100"}
        if after:
            params["after"] = after
        lot = okx._get("/api/v5/market/history-candles", params)
        if not lot:
            break
        rows += lot
        after = lot[-1][0]
        time.sleep(PAUSE)

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(
        [
            {
                "timestamp": pd.to_datetime(int(c[0]), unit="ms"),
                "open": float(c[1]), "high": float(c[2]),
                "low": float(c[3]), "close": float(c[4]),
                "volume": float(c[5]), "volume_quote": float(c[7]),
            }
            for c in rows
        ]
    )
    df = df.drop_duplicates(subset="timestamp").set_index("timestamp").sort_index()
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bar", default="1D")
    ap.add_argument("--min-bougies", type=int, default=200,
                    help="ignore les paires trop jeunes")
    args = ap.parse_args()

    dossier = RACINE / "data" / "ohlcv" / args.bar
    dossier.mkdir(parents=True, exist_ok=True)

    paires = univers_usdt()
    print(f"{len(paires)} paires USDT live | bar={args.bar}", flush=True)

    gardees = ignorees = 0
    for i, inst in enumerate(paires, 1):
        ticker = inst.split("-")[0]
        cible = dossier / f"{ticker}.parquet"
        if cible.exists():
            gardees += 1
            continue
        try:
            df = telecharger(inst, args.bar)
        except Exception as e:
            print(f"[{i}/{len(paires)}] {inst} ERREUR {e}", flush=True)
            continue
        if len(df) < args.min_bougies:
            ignorees += 1
            print(f"[{i}/{len(paires)}] {inst} ignore ({len(df)} bougies)", flush=True)
            continue
        df.to_parquet(cible)
        gardees += 1
        print(f"[{i}/{len(paires)}] {inst} {len(df)} bougies "
              f"depuis {df.index.min().date()}", flush=True)

    print(f"\nTermine : {gardees} paires gardees, {ignorees} ignorees "
          f"(< {args.min_bougies} bougies)", flush=True)


if __name__ == "__main__":
    main()
