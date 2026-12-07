import pytest
from boilerromm.emulators import releases


@pytest.fixture(autouse=True)
def fresh_github_cache():
    # The API layer is one per process, as in the plugin; each test starts with nothing kept.
    releases.api = releases.Api()
