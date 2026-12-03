"""Le stop stocke doit appartenir a la position en cours (03/12/2026).

get_entry_stop rendait le dernier stop enregistre pour le ticker sans verifier
a quelle entree il appartenait. Sur un rachat a un autre prix, ce stop etranger
etait applique tel quel : sur ANIME il donnait +0.4%, donc un stop AU-DESSUS du
prix d'entree et une vente immediate. D'ou la cascade d'octobre, 41 trades
perdants sur 56, avec des sorties a -1% a -3% alors que le plancher ATR est -4%.
"""
import sys
sys.path.insert(0, ".")

import json
from pathlib import Path
from unittest.mock import patch

import pytest

import ruflo_memory as rm


@pytest.fixture
def memoire(tmp_path):
    f = tmp_path / "trade_memory.json"
    f.write_text(json.dumps({
        "outcomes": [],
        "entries": [
            {"ticker": "ANIME", "prix": 0.003215, "stop": 0.002990},   # -7.0%
            {"ticker": "ANIME", "prix": 0.003112, "stop": 0.002894},   # -7.0%
        ],
    }), encoding="utf-8")
    with patch.object(rm, "MEMORY_FILE", Path(f)):
        yield f


def test_stop_apparie_a_la_bonne_entree(memoire):
    assert rm.get_entry_stop("ANIME", 0.003215) == pytest.approx(0.002990)
    assert rm.get_entry_stop("ANIME", 0.003112) == pytest.approx(0.002894)


def test_prix_inconnu_force_le_recalcul(memoire):
    """Un rachat a un prix sans entree correspondante ne doit herite d'aucun stop."""
    assert rm.get_entry_stop("ANIME", 0.00250) is None


def test_stop_hors_fourchette_refuse(memoire, tmp_path):
    """Meme apparie, un stop hors [-10%, -4%] est rejete."""
    f = tmp_path / "m2.json"
    f.write_text(json.dumps({
        "outcomes": [],
        "entries": [{"ticker": "X", "prix": 100.0, "stop": 97.0}],   # -3%, trop serre
    }), encoding="utf-8")
    with patch.object(rm, "MEMORY_FILE", Path(f)):
        assert rm.get_entry_stop("X", 100.0) is None


def test_stop_au_dessus_du_prix_refuse(tmp_path):
    """Le cas qui vendait instantanement : stop superieur au prix d'entree."""
    f = tmp_path / "m3.json"
    f.write_text(json.dumps({
        "outcomes": [],
        "entries": [{"ticker": "X", "prix": 100.0, "stop": 102.0}],
    }), encoding="utf-8")
    with patch.object(rm, "MEMORY_FILE", Path(f)):
        assert rm.get_entry_stop("X", 100.0) is None


def test_tolerance_sur_les_arrondis(memoire):
    """Le prix des fills differe un peu de celui enregistre : 1.5% de tolerance."""
    assert rm.get_entry_stop("ANIME", 0.003215 * 1.01) is not None


def test_appelant_passe_le_prix_reel():
    import inspect
    import alert_scanner
    src = inspect.getsource(alert_scanner.emergency_stop_check)
    assert "get_entry_stop(ticker, entree)" in src, "le prix d'entree n'est pas transmis"
