import pytest


class _VerbindingDieNietWist:
    """Geeft alles door aan de echte verbinding, maar het wissen van de intentie gooit `fout`.

    `sqlite3.Connection.execute` is niet te vervangen, daarom een wrapper om `state.db`.
    """

    def __init__(self, echt, fout):
        self._echt = echt
        self._fout = fout

    def execute(self, sql, *args):
        if sql.lstrip().upper().startswith("DELETE FROM INTENTIE"):
            raise self._fout
        return self._echt.execute(sql, *args)

    def executemany(self, sql, *args):
        return self._echt.executemany(sql, *args)

    def commit(self):
        return self._echt.commit()

    def rollback(self):
        return self._echt.rollback()

    def close(self):
        return self._echt.close()

    @property
    def in_transaction(self):
        return self._echt.in_transaction

    def __enter__(self):
        self._echt.__enter__()
        return self

    def __exit__(self, *fout):
        return self._echt.__exit__(*fout)


@pytest.fixture
def verbinding_die_niet_wist():
    """Maakt een wrapper om een sqlite-verbinding: `verbinding_die_niet_wist(echt, fout)`."""
    return _VerbindingDieNietWist
