"""Supply a signed-in researcher for suites that exercise the clinical API contract."""
import pytest
from flask.testing import FlaskClient

from api.accounts import CSRF_COOKIE, SESSION_COOKIE
from api.app import app
from tests.account_support import signed_in
from tests.account_postgres import temporary_accounts


@pytest.fixture(autouse=True)
def receipt_key(monkeypatch):
    import secrets
    monkeypatch.setenv("ECG_RECEIPT_SECRET",secrets.token_hex(32))


@pytest.fixture(scope="session")
def account_url():
    with temporary_accounts() as url:
        yield url


@pytest.fixture
def researcher_session(monkeypatch, account_url):
    monkeypatch.setitem(app.config,"ECG_SUPABASE_DB_URL",account_url)
    session = signed_in(app.test_client())
    cookies = {k:session.get_cookie(k).value for k in (CSRF_COOKIE,SESSION_COOKIE)}

    class ClinicalTestClient(FlaskClient):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.environ_base["HTTP_X_CSRF_TOKEN"] = cookies[CSRF_COOKIE]
            for name,value in cookies.items():
                self.set_cookie(name,value)

    monkeypatch.setattr(app,"test_client_class",ClinicalTestClient)
