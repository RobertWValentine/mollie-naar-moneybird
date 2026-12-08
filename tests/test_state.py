import sqlite3

import pytest

from mollie_moneybird_sync import sync
from mollie_moneybird_sync.state import State


def test_onthoudt_verwerkte_mutaties(tmp_path):
    s = State(str(tmp_path / "state.db"))
    assert s.leeg()
    assert not s.gezien("baltr_a")

    s.markeer(["baltr_a", "baltr_b"], afschrift_id="123", datum="2026-08-10")
    assert s.gezien("baltr_a")
    assert s.gezien("baltr_b")
    assert not s.gezien("baltr_c")
    assert s.aantal() == 2


def test_dubbel_markeren_telt_niet_dubbel(tmp_path):
    """Dit beschermt tegen dubbel boeken als een ronde twee keer loopt."""
    s = State(str(tmp_path / "state.db"))
    s.markeer(["baltr_a"], "123")
    s.markeer(["baltr_a"], "456")
    assert s.aantal() == 1


def test_blijft_bestaan_na_herstart(tmp_path):
    pad = str(tmp_path / "state.db")
    s = State(pad)
    s.markeer(["baltr_a"], "123")
    s.sluit()

    opnieuw = State(pad)
    assert opnieuw.gezien("baltr_a")


def test_intentie_wordt_onthouden_en_gewist(tmp_path):
    """Sterft een run tussen het schrijven en het onthouden, dan moet de
    volgende run dat merken in plaats van alles opnieuw te boeken."""
    s = State(str(tmp_path / "state.db"))
    assert s.openstaande_intentie() is None

    s.zet_intentie("mollie-2026-08-12-900-abc123", 900)
    rij = s.openstaande_intentie()
    assert rij[0] == "mollie-2026-08-12-900-abc123"
    assert rij[1] == 900

    s.wis_intentie("mollie-2026-08-12-900-abc123")
    assert s.openstaande_intentie() is None


def test_state_onthoudt_open_records_tot_ze_geboekt_zijn(tmp_path):
    s = State(str(tmp_path / "s.db"))
    s.onthoud_open([("chb_verzonnenA", "melding A"), ("", "leeg")])
    assert s.open_niet_geboekt() == [("chb_verzonnenA", "melding A")]
    s.markeer(["chb_verzonnenA"], "handmatig", "2027-01-05")
    assert s.open_niet_geboekt() == []


def test_open_records_oudste_eerst_en_te_vergeten(tmp_path):
    s = State(str(tmp_path / "s.db"))
    s.onthoud_open([("chb_verzonnenB", "B"), ("re_verzonnenC", "C")])
    s.onthoud_open([("chb_verzonnenB", "B opnieuw")])
    assert s.open_niet_geboekt() == [("chb_verzonnenB", "B"), ("re_verzonnenC", "C")]
    s.vergeet_open(["chb_verzonnenB"])
    assert s.open_niet_geboekt() == [("re_verzonnenC", "C")]


def test_state_van_0_2_0_zonder_open_tabel_werkt(tmp_path):
    """Een bestaande state heeft de tabel nog niet: aanmaken bij gebruik, geen migratie."""
    pad = str(tmp_path / "s.db")
    s = State(pad)
    s.markeer(["chb_verzonnenA"], "123")
    s.db.execute("DROP TABLE IF EXISTS open_niet_te_boeken")
    s.sluit()
    opnieuw = State(pad)
    assert opnieuw.open_niet_geboekt() == []
    opnieuw.vergeet_open(["chb_verzonnenA"])
    assert opnieuw.gezien("chb_verzonnenA")


def test_melding_bij_open_intentie_wijst_de_veilige_weg(tmp_path):
    s = State(str(tmp_path / "s.db"))
    s.zet_intentie("mollie-2027-01-05-3-abc", 3)
    with pytest.raises(RuntimeError) as e:
        sync._controleer_intentie(s)
    tekst = str(e.value)
    assert "--verwijder-afschrift" in tekst and "--wis-intentie" in tekst
    assert "--aansluiten" not in tekst and "nooit" in tekst


def test_state_onthoudt_het_begin_van_de_laatste_ronde(tmp_path):
    pad = str(tmp_path / "s.db")
    s = State(pad)
    assert s.laatste_ronde("mollie") is None
    s.zet_ronde("mollie", "2026-11-10T04:17:02+00:00")
    s.zet_ronde("mollie", "2026-11-10T05:17:02+00:00")
    s.sluit()
    opnieuw = State(pad)
    assert opnieuw.laatste_ronde("mollie") == "2026-11-10T05:17:02+00:00"
    assert opnieuw.laatste_ronde("paypal") is None
    opnieuw.sluit()


def test_state_van_v020_zonder_nieuwe_tabellen_werkt(tmp_path):
    pad = tmp_path / "oud.db"
    con = sqlite3.connect(pad)
    con.execute("CREATE TABLE verwerkt (id TEXT PRIMARY KEY, afschrift_id TEXT, datum TEXT,"
                " toegevoegd_op TEXT DEFAULT CURRENT_TIMESTAMP)")
    con.commit()
    con.close()
    s = State(str(pad))
    assert s.laatste_ronde("mollie") is None and s.open_niet_geboekt() == []
    s.sluit()


def test_markeer_en_wis_is_een_transactie(tmp_path, verbinding_die_niet_wist):
    """Mislukt het wissen van de intentie, dan liggen de regels ook niet vast."""
    pad = str(tmp_path / "s.db")
    state = State(pad)
    state.zet_intentie("ref", 1)
    state.db = verbinding_die_niet_wist(state.db,
                                        sqlite3.OperationalError("database is locked"))
    with pytest.raises(sqlite3.OperationalError):
        state.markeer_en_wis(["tr_verzonnenA"], "1", "2026-12-07", "ref")
    assert state.db.in_transaction is False

    opnieuw = State(pad)
    assert not opnieuw.gezien("tr_verzonnenA")
    assert opnieuw.openstaande_intentie()[0] == "ref"
    opnieuw.sluit()
    state.sluit()


def test_markeer_en_wis_rolt_terug_als_de_commit_mislukt(tmp_path):
    """Python 3.9 rolt een commit die in `with` mislukt niet terug: dat doet markeer_en_wis zelf."""
    pad = str(tmp_path / "s.db")
    state = State(pad)
    state.zet_intentie("ref", 1)
    state.sluit()
    state.db = sqlite3.connect(pad, timeout=0.2)
    lezer = sqlite3.connect(pad, isolation_level=None)
    lezer.execute("BEGIN")
    lezer.execute("SELECT COUNT(*) FROM verwerkt").fetchone()  # SHARED-lock: COMMIT faalt
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            state.markeer_en_wis(["tr_verzonnenA"], "1", "2026-12-07", "ref")
        assert state.db.in_transaction is False
    finally:
        lezer.execute("ROLLBACK")
        lezer.close()
    state.sluit()

    opnieuw = State(pad)
    assert not opnieuw.gezien("tr_verzonnenA")
    assert opnieuw.openstaande_intentie()[0] == "ref"
    opnieuw.sluit()


def test_markeer_en_wis_legt_vast_en_wist(tmp_path):
    pad = str(tmp_path / "s.db")
    state = State(pad)
    state.zet_intentie("ref", 1)
    state.markeer_en_wis(["tr_verzonnenA"], "1", "2026-12-07", "ref")
    state.sluit()

    opnieuw = State(pad)
    assert opnieuw.gezien("tr_verzonnenA")
    assert opnieuw.openstaande_intentie() is None
    opnieuw.sluit()


def _melding(state):
    with pytest.raises(RuntimeError) as e:
        sync._controleer_intentie(state)
    return str(e.value)


GEWONE_WEG = (
    "Zoek die referentie op in Moneybird. Staat het afschrift er, verwijder het dan met "
    "--verwijder-afschrift <id> en wis daarna de intentie met --wis-intentie; de volgende "
    "ronde boekt de regels opnieuw. Staat het er niet, wis dan alleen de intentie. Wis de "
    "intentie nooit terwijl het afschrift blijft staan: dan boekt de volgende ronde die "
    "regels dubbel."
)


def test_melding_noemt_regels_die_al_vastliggen(tmp_path):
    """Een state van vóór 0.3.1 kan de regels vastleggen en daarna sterven voor het wissen.

    Dan mag het vervolg van de melding het afschrift met die regels niet laten verwijderen:
    de regels liggen vast, dus de volgende ronde zou ze niet opnieuw boeken.
    """
    state = State(str(tmp_path / "s.db"))
    state.zet_intentie("mollie-2027-01-05-1-abc", 1)
    state.markeer(["tr_verzonnenB"], "42", "2026-12-07")
    tekst = _melding(state)
    assert tekst.startswith(
        "Sinds het begin van die schrijfactie staat 1 regel vast onder afschrift 42. Is dat "
        "het afschrift met referentie 'mollie-2027-01-05-1-abc', verwijder het dan niet: die "
        "regel ligt al vast. Wis alleen de intentie met --wis-intentie. ")
    assert "en 1 regel in Moneybird" in tekst
    assert GEWONE_WEG not in tekst
    assert "Staat het afschrift er, verwijder het" not in tekst
    assert "Wis de intentie nooit terwijl het afschrift blijft staan" not in tekst
    assert ("Draagt een ander afschrift dan 42 die referentie, verwijder dat dan met "
            "--verwijder-afschrift <id>") in tekst
    assert "Staat er geen afschrift met die referentie, wis dan alleen de intentie." in tekst


def test_melding_met_meer_regels_onder_een_afschrift(tmp_path):
    state = State(str(tmp_path / "s.db"))
    state.zet_intentie("mollie-2027-01-05-2-abc", 2)
    state.markeer(["tr_verzonnenH", "tr_verzonnenI"], "42", "2026-12-07")
    tekst = _melding(state)
    assert tekst.startswith(
        "Sinds het begin van die schrijfactie staan 2 regels vast onder afschrift 42. Is dat "
        "het afschrift met referentie 'mollie-2027-01-05-2-abc', verwijder het dan niet: die "
        "regels liggen al vast. Wis alleen de intentie met --wis-intentie. ")
    assert "en 2 regels in Moneybird" in tekst
    assert "Draagt een ander afschrift dan 42 die referentie" in tekst


def test_melding_met_twee_afschriften(tmp_path):
    state = State(str(tmp_path / "s.db"))
    state.zet_intentie("mollie-2027-01-05-3-abc", 3)
    state.markeer(["tr_verzonnenE", "tr_verzonnenF"], "42", "2026-12-07")
    state.markeer(["tr_verzonnenG"], "43", "2026-12-07")
    tekst = _melding(state)
    assert tekst.startswith(
        "Sinds het begin van die schrijfactie staan 2 regels vast onder afschrift 42 en 1 "
        "regel vast onder afschrift 43. Draagt een van die afschriften de referentie "
        "'mollie-2027-01-05-3-abc', verwijder dat dan niet: wat eronder staat, ligt al vast. "
        "Wis alleen de intentie met --wis-intentie. ")
    assert "Is dat het afschrift" not in tekst and "verwijder het dan niet" not in tekst
    assert "en 3 regels in Moneybird" in tekst
    assert "Draagt een ander afschrift dan 42 of 43 die referentie" in tekst


def test_bestond_al_en_handmatig_tellen_niet_als_al_vastliggen(tmp_path):
    state = State(str(tmp_path / "s.db"))
    state.zet_intentie("mollie-2027-01-05-1-abc", 1)
    state.markeer(["tr_verzonnenC"], "bestond-al", "2026-12-07")
    state.markeer(["chb_verzonnenD"], "handmatig", "2026-12-07")
    tekst = _melding(state)
    assert "verwijder het dan niet" not in tekst
    assert tekst.startswith("Een vorige run is afgebroken tijdens het schrijven")
    assert tekst.endswith(GEWONE_WEG)


def test_vergeet_geboekte_open(tmp_path):
    s = State(str(tmp_path / "state.db"))
    s.onthoud_open([("chb_verzonnenA", "A"), ("re_verzonnenB", "B")])
    s.markeer(["chb_verzonnenA"], "afschrift_verzonnen1")
    assert s.vergeet_geboekte_open() == 1
    assert [rij[0] for rij in s.db.execute("SELECT id FROM open_niet_te_boeken")] == ["re_verzonnenB"]
    s.sluit()
