"""Les stops appliques doivent rester dans la fourchette validee (03/12/2026).

Mesure sur octobre, 41 trades apparies a la distance de leur stop :
  stop plus pres que -4% : 24 trades, 16.7% de reussite, EV -2.72%
  stop a -4% et au-dela  : 17 trades, 41.2% de reussite, EV -1.08%
Ces tokens bougent de 5 a 8% par jour : un stop a -3% se declenche sur une
respiration normale, pas sur un retournement.
"""
import sys
sys.path.insert(0, ".")

import inspect

import alert_scanner as a
import execution as ex
import position_manager as pm


def _stop_applique(prix, stop_brut, score=2.2):
    """Reproduit le bornage de execute_signal."""
    if score > 0:
        s = min(stop_brut, prix * 0.96)
        return max(s, prix * 0.90)
    s = max(stop_brut, prix * 1.04)
    return min(s, prix * 1.10)


def test_stop_atr_large_survit():
    """Un stop ATR a -10% ne doit plus etre ramene a -4%."""
    assert _stop_applique(100.0, 90.0) == 90.0


def test_stop_trop_serre_elargi_au_plancher():
    """Un stop a -2% est elargi a -4%, jamais conserve."""
    assert _stop_applique(100.0, 98.0) == 96.0


def test_stop_trop_large_ramene_au_plafond():
    assert _stop_applique(100.0, 85.0) == 90.0


def test_fourchette_identique_a_position_manager():
    """execution.py et position_manager doivent utiliser les memes bornes."""
    src = inspect.getsource(ex.execute_signal)
    assert "STOP_MIN_PCT = 0.04" in src
    assert "STOP_MAX_PCT = 0.10" in src
    assert pm.ATR_STOP_MIN_PCT == 0.04
    assert pm.ATR_STOP_MAX_PCT == 0.10


def test_ancien_plafond_4pct_supprime():
    assert "MAX_STOP_DISTANCE_PCT" not in inspect.getsource(ex.execute_signal)


def test_chemin_scalp_desactive():
    """Jamais valide en backtest, pire performeur d octobre."""
    assert a.SCALP_ACTIF is False
    assert a.entry_scan_scalp() == []


def test_scalp_sort_avant_tout_traitement():
    """La garde doit preceder le corps. On ignore la docstring, qui cite
    get_active_pending_signals avant elle."""
    src = inspect.getsource(a.entry_scan_scalp)
    corps = src[src.index('"""', src.index('"""') + 3) + 3:]
    i_garde = corps.index("if not SCALP_ACTIF")
    i_travail = corps.index("get_active_pending_signals")
    assert i_garde < i_travail, "la garde doit preceder tout travail"
