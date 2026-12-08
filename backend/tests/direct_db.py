"""Direct database access for tests.

Tests that set rows up, or inspect them across organizations, work with
row-level security lifted: the same view they had when tests connected as a
superuser. That keeps each service test about the service's own
organization filter. The database layer is proven separately in
``test_row_security.py``, and the HTTP sweep in ``test_tenant_isolation.py``
runs with it switched on.
"""
from app.db.row_security import system_session


def direct_session():
    return system_session("test setup and inspection")
