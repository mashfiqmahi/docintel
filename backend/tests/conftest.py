import os
import pytest

os.environ.setdefault("LLM_PROVIDER", "openai")
os.environ.setdefault("LLM_API_KEY", "test")
os.environ.setdefault("LLM_MODEL", "test")

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


@pytest.fixture
def fx():
    def path(name):
        p = os.path.join(FIX, name)
        if not os.path.exists(p):
            pytest.skip(f"fixture {name} missing, run tests/make_fixtures.py")
        return p
    return path


@pytest.fixture(autouse=True)
def eager_celery(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.CELERY_TASK_EAGER_PROPAGATES = False
