import datetime as dt
from types import SimpleNamespace

import pytest

from mollie_moneybird_sync import moneybird_client, sync
from mollie_moneybird_sync.aansluiten import kenmerken_van, splits
from mollie_moneybird_sync.state import State

# Mutaties zoals een eerdere koppeling ze in Moneybird zette.
BESTAAND = [
    {"date": "2026-08-11", "amount": "8.0",
     "message": "Mollie Payment - J. Jansen - Bestelling 10639 - tr_SBvrjn9Wvgfygw2wMqZcU"},
    {"date": "2026-08-11", "amount": "-2.5",
     "message": "Mollie Chargeback - AC06 - Account blocked for Direct Debit"
                " - chb_z46PDjqipVJIqVLB5Lzxo - tr_OhbVrpoiVgRV5IfLBcbfn"},
    {"date": "2026-08-11", "amount": "-2545.58",
     "message": "Mollie Settlement - stl_RBMeyy"},
    {"date": "2026-08-11", "amount": "-2.71",
     "message": "Mollie Cost - iDEAL - MOL-NL-R2026.0001234567"},
]


def _regel(sleutel, datum, bedrag, bericht):
    return {"sleutel": sleutel, "date": datum, "amount": bedrag, "message": bericht}


def _sleutels(stapel):
    return [r["sleutel"] for r in stapel]


def test_kenmerken_uit_omschrijving():
    assert kenmerken_van(
        "Mollie Payment - J. Jansen - Bestelling 10639 - tr_SBvrjn9Wvgfygw2wMqZcU"
    ) == {"tr_SBvrjn9Wvgfygw2wMqZcU"}


def test_factuurnummer_telt_als_kenmerk():
    assert kenmerken_van("Mollie Cost - iDEAL - MOL-NL-R2026.0001234567") == {
        "MOL-NL-R2026.0001234567"
    }


def test_al_geboekte_regels_worden_herkend():
    regels = [
        _regel("tr_SBvrjn9Wvgfygw2wMqZcU", "2026-08-11", "8.00",
               "Mollie Payment - J. Jansen - Bestelling 10639 - tr_SBvrjn9Wvgfygw2wMqZcU"),
        _regel("stl_RBMeyy", "2026-08-11", "-2545.58", "Mollie Settlement - stl_RBMeyy"),
        _regel("stl_RBMeyy:2026-08:iDEAL", "2026-08-11", "-2.71",
               "Mollie Cost - iDEAL - MOL-NL-R2026.0001234567"),
    ]
    geboekt, ontbreekt = splits(regels, BESTAAND)
    assert len(geboekt) == 3 and not ontbreekt


def test_nieuwe_regel_wordt_niet_herkend():
    regels = [_regel("tr_nieuw", "2026-08-12", "5.00",
                     "Mollie Payment - A. Nieuw - Bestelling 11000 - tr_nieuw")]
    geboekt, ontbreekt = splits(regels, BESTAAND)
    assert not geboekt and _sleutels(ontbreekt) == ["tr_nieuw"]


def test_twee_kostensoorten_met_hetzelfde_bedrag_gaan_niet_mis():
    """Beide dragen hetzelfde factuurnummer en hetzelfde bedrag.

    Zonder tellen zou de tweede ten onrechte als geboekt gelden en
    stilzwijgend uit de boeken verdwijnen.
    """
    bestaand = [
        {"date": "2026-08-11", "amount": "-0.39",
         "message": "Mollie Cost - Pay By Bank - MOL-NL-R2026.0001234567"},
        {"date": "2026-08-11", "amount": "-0.39",
         "message": "Mollie Cost - Credit card - MOL-NL-R2026.0001234567"},
    ]
    regels = [
        _regel("stl_x:2026-08:Pay By Bank", "2026-08-11", "-0.39",
               "Mollie Cost - Pay By Bank - MOL-NL-R2026.0001234567"),
        _regel("stl_x:2026-08:Credit card", "2026-08-11", "-0.39",
               "Mollie Cost - Credit card - MOL-NL-R2026.0001234567"),
        _regel("stl_x:2026-08:iDEAL", "2026-08-11", "-0.39",
               "Mollie Cost - iDEAL - MOL-NL-R2026.0001234567"),
    ]
    geboekt, ontbreekt = splits(regels, bestaand)
    assert len(geboekt) == 2, "twee bestaande regels dekken twee nieuwe"
    assert len(ontbreekt) == 1, "de derde hoort te ontbreken"


def test_mislukte_incasso_en_herhaling_op_hetzelfde_kenmerk():
    bestaand = [{"date": "2026-08-11", "amount": "-2.5",
                 "message": "Mollie Payment - J. Thomas - tr_zelfde"}]
    regels = [
        _regel("tr_zelfde-mislukt", "2026-08-11", "-2.50",
               "Mollie Payment - J. Thomas - tr_zelfde"),
        _regel("tr_zelfde", "2026-08-11", "2.50",
               "Mollie Payment - J. Thomas - tr_zelfde"),
    ]
    geboekt, ontbreekt = splits(regels, bestaand)
    assert _sleutels(geboekt) == ["tr_zelfde-mislukt"]
    assert _sleutels(ontbreekt) == ["tr_zelfde"]


def test_regel_met_kenmerk_valt_nooit_terug_op_datum_en_bedrag():
    """Anders zou een donatie van 2,50 elke andere donatie van 2,50 afdekken."""
    bestaand = [{"date": "2026-08-11", "amount": "2.5",
                 "message": "Handmatige regel zonder kenmerk"}]
    regels = [_regel("tr_iets", "2026-08-11", "2.50",
                     "Mollie Payment - X - tr_iets")]
    _, ontbreekt = splits(regels, bestaand)
    assert _sleutels(ontbreekt) == ["tr_iets"]


def test_lege_rekening_levert_alles_als_ontbrekend():
    """Gedrag van splits zelf. sync.aansluiten weigert dit zonder --forceer-leeg."""
    regels = [_regel("tr_x", "2026-08-11", "8.00", "Mollie Payment - X - tr_x")]
    geboekt, ontbreekt = splits(regels, [])
    assert not geboekt and len(ontbreekt) == 1


def test_aansluitperiodes_zijn_minstens_vorig_jaar_en_dit_jaar_tot_morgen():
    assert sync._aansluitperiodes(dt.date(2026, 11, 23), 30) == ["20250101..20251231", "20260101..20261124"]
    assert sync._aansluitperiodes(dt.date(2027, 1, 3), 3) == ["20260101..20261231", "20270101..20270104"]
    # Op oudejaarsdag valt morgen in het volgende jaar: een eigen periode, nooit over de jaargrens.
    assert sync._aansluitperiodes(dt.date(2026, 12, 31), 3) == [
        "20250101..20251231", "20260101..20261231", "20270101..20270101"]


def test_aansluitperiodes_dekken_een_venster_van_voor_vorig_jaar():
    # 23 nov 2026 min 700 dagen min een week = 16 dec 2024: twee jaargrenzen over.
    assert sync._aansluitperiodes(dt.date(2026, 11, 23), 700) == [
        "20241216..20241231", "20250101..20251231", "20260101..20261124"]
    # Vroeg in januari reikt een venster van 3 dagen plus een week niet voor vorig jaar.
    assert sync._aansluitperiodes(dt.date(2027, 1, 3), 3)[0] == "20260101..20261231"


LAATSTE = "2026-11-10T04:17:02+00:00"
NU = dt.datetime(2026, 11, 10, 4, 20, tzinfo=dt.timezone.utc)


def test_regel_die_de_state_niet_kent_wacht_na_een_verse_ronde():
    regel = {"sleutel": "tr_verzonnenN", "tijd": "2026-11-09T12:00:00+00:00"}
    assert sync._wacht_op_ronde([regel], lambda s: False, LAATSTE, NU, 3, 14) == ([regel], [])


def test_regel_die_de_state_kent_en_ontbreekt_is_een_echt_gat():
    regel = {"sleutel": "tr_verzonnenG", "tijd": "2026-11-10T04:19:00+00:00"}
    assert sync._wacht_op_ronde([regel], lambda s: True, LAATSTE, NU, 3, 14) == ([], [regel])


def test_refund_aangemaakt_voor_de_ronde_en_later_afgerond_wacht():
    refund = {"sleutel": "re_verzonnenL", "tijd": "2026-11-10T01:17:00+00:00"}  # createdAt 3 uur ervoor
    assert sync._wacht_op_ronde([refund], lambda s: False, LAATSTE, NU, 3, 14) == ([refund], [])


def test_oude_ronde_laat_niets_wachten():
    regel = {"sleutel": "tr_verzonnenS", "tijd": "2026-11-10T04:18:30+00:00"}
    later = NU + dt.timedelta(hours=3)
    assert sync._wacht_op_ronde([regel], lambda s: False, LAATSTE, later, 3, 14) == ([], [regel])


def test_groter_venster_dan_de_ronde_laat_niets_wachten():
    regel = {"sleutel": "tr_verzonnenW", "tijd": "2026-10-20T10:00:00+00:00"}
    assert sync._wacht_op_ronde([regel], lambda s: False, LAATSTE, NU, 30, 14) == ([], [regel])


def test_zonder_laatste_ronde_wacht_niets():
    regel = {"sleutel": "tr_verzonnenZ", "tijd": "2026-11-10T04:18:30+00:00"}
    assert sync._wacht_op_ronde([regel], lambda s: False, None, NU, 3, 14) == ([], [regel])
    assert sync._wacht_op_ronde([regel], lambda s: False, "onleesbaar", NU, 3, 14) == ([], [regel])


def test_wachten_mag_tot_en_met_de_maximale_leeftijd():
    regel = {"sleutel": "tr_verzonnenR", "tijd": ""}
    grens = sync.utc(LAATSTE) + sync.RONDE_MAX_LEEFTIJD
    assert sync._wacht_op_ronde([regel], lambda s: False, LAATSTE, grens, 14, 14) == ([regel], [])
    voorbij = grens + dt.timedelta(seconds=1)
    assert sync._wacht_op_ronde([regel], lambda s: False, LAATSTE, voorbij, 14, 14) == ([], [regel])


@pytest.mark.parametrize("fout", [{}, ""], ids=["leeg-object", "lege-tekst"])
def test_schrijvende_aansluiten_met_een_fout_antwoord_schrijft_niets(monkeypatch, tmp_path, fout):
    """Een fout antwoord van de synchronisatie-API leek een lege rekening: alles werd dubbel geboekt."""
    vandaag = dt.date.today().isoformat()
    terugboeking = {"id": "chb_verzonnenAansluit", "amount": {"value": "2.50", "currency": "EUR"},
                    "createdAt": f"{vandaag}T12:00:00+00:00",
                    "reason": {"code": "AC06", "description": "verzonnen"},
                    "paymentId": "tr_verzonnenAansluit"}
    mollie = SimpleNamespace(betalingen=lambda grens: [], chargebacks=lambda grens: [terugboeking],
                             refunds=lambda grens: [], afrekeningen=lambda: [])
    monkeypatch.setattr(sync, "MollieClient", lambda token: mollie)
    monkeypatch.setenv("MONEYBIRD_PAUZE", "0")
    afschriften = []

    def verzoek(url, token, methode="GET", payload=None, **k):
        if "financial_statements" in url:
            afschriften.append(payload)
            return {"id": "9", "financial_mutations": [{}]}
        if "synchronization" in url:
            return [{"id": "1"}] if methode == "GET" else fout
        raise AssertionError(f"onverwacht verzoek: {methode} {url}")

    monkeypatch.setattr(moneybird_client, "verzoek", verzoek)
    config = SimpleNamespace(mollie_token="m", moneybird_token="mb", administratie_id="1",
                             rekening_id="2", state_pad=str(tmp_path / "state.db"),
                             max_terugkijk_dagen=14)
    with pytest.raises(RuntimeError, match="Onverwacht antwoord"):
        sync.aansluiten(config, dagen=3)
    assert afschriften == []
    state = State(config.state_pad)
    assert state.aantal() == 0
    assert state.openstaande_intentie() is None
