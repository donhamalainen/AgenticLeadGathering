import os

import pytest

from tests import mock_lehmus_server, mock_web_server

os.environ.setdefault("LEHMUS_API_KEY", "test")


@pytest.fixture(scope="session")
def servers():
    llm, web = mock_lehmus_server.start(port=8797), mock_web_server.start(port=8798)
    os.environ.update({
        "LEHMUS_BASE_URL": "http://127.0.0.1:8797/v1", "LEHMUS_API_KEY": "test", "LEHMUS_API_MODE": "responses",
        "LEADS_ALLOW_LOCAL_URLS": "1", "LEADS_TEST_WEB_BASE": "http://127.0.0.1:8798",
        "PRH_BASE_URL": "http://127.0.0.1:8798/opendata-ytj-api/v3",
        "TAX_DATA_URL": "http://127.0.0.1:8798/avoindata",
    })
    yield
    llm.shutdown()
    web.shutdown()
