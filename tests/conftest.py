import pytest

from cryptopatrol import create_app
from cryptopatrol.data import seed
from cryptopatrol.extensions import db
from cryptopatrol.web import limiter


@pytest.fixture
def app():
    app = create_app("test")
    with app.app_context():
        db.create_all()
        seed.seed_demo()
        yield app
        db.session.remove()
        db.drop_all()
    limiter.reset()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def address():
    """A valid address whose demo profile includes listed counterparties."""
    return "0x742d35Cc6634C0532925a3b844Bc454e4438f44e"
