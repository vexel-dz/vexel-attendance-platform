import os

# Tests must NEVER touch the production database: force SQLite even when the
# container environment provides a real DATABASE_URL (e.g. via `make test`).
# Set VEXEL_TEST_ALLOW_PROD_DB=1 only if you really mean to run against it.
if os.environ.get("VEXEL_TEST_ALLOW_PROD_DB") != "1":
    os.environ["DATABASE_URL"] = "sqlite:///./test_ci.db"
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("VEXEL_ALLOW_INSECURE_SECRET", "1")

import pytest  # noqa: E402

from database import engine  # noqa: E402
from models import Base  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema():
    # The app starts from migrations now; tests build the schema from the models.
    Base.metadata.create_all(bind=engine)
    from auth import hash_password
    from database import SessionLocal
    from models import User

    with SessionLocal() as db:
        if db.query(User).filter_by(role="postmaster").first() is None:
            db.add(
                User(
                    email="pm@test.local",
                    password_hash=hash_password("test1234"),
                    role="postmaster",
                    locale="fr",
                    is_active=True,
                )
            )
            db.commit()
    yield
