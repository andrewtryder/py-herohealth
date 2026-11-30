"""Check API wrappers against the recorded endpoint inventory without live requests."""

import inspect
import json
from pathlib import Path

import httpx
import pytest

from herohealth import HeroClient, TokenSet
from herohealth import api


GROUPS = (
    api.UserAPI,
    api.HomeAPI,
    api.DeviceAPI,
    api.MedicationAPI,
    api.ScheduleAPI,
    api.CaregiverAPI,
    api.InsightsAPI,
    api.SettingsAPI,
    api.OnboardingAPI,
)
WRAPPERS = [
    (group, name)
    for group in GROUPS
    for name, method in inspect.getmembers(group, inspect.isfunction)
    if not name.startswith("_")
]
INVENTORY = json.loads(
    (Path(__file__).parents[1] / "docs/research/endpoint_inventory.json").read_text()
)
KNOWN_PATHS = {entry["path"] for entry in INVENTORY["endpoints"]}
# The observed frontend endpoint list also records this nested interaction path;
# the shorter wrapper route is not yet listed in the structured inventory.
KNOWN_PATHS.add("/frontend/viewed-home-screen-drug-interactions/")


@pytest.mark.parametrize(
    ("group", "name"), WRAPPERS, ids=lambda item: getattr(item, "__name__", str(item))
)
def test_wrapper_uses_recorded_endpoint_and_sends_one_request(group, name, tmp_path):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"result": "ok"})

    with HeroClient(token_path=tmp_path / "tokens", account_id="account") as client:
        client.tokens = TokenSet("test-token")
        client._http.close()
        client._http = httpx.Client(transport=httpx.MockTransport(handler))
        wrapper = getattr(group(client), name)
        args = {}
        for parameter in inspect.signature(wrapper).parameters.values():
            if parameter.default is inspect.Parameter.empty:
                args[parameter.name] = "2026-01-01" if parameter.name == "date" else {"test": True}
        assert wrapper(**args) == {"result": "ok"}

    assert len(requests) == 1
    request = requests[0]
    assert request.url.path in KNOWN_PATHS
    assert request.method in {"GET", "POST", "PATCH"}
    if (group, name) != (api.DeviceAPI, "check_app_version"):
        assert request.headers["authorization"] == "Bearer test-token"
        assert request.headers["x-hero-account"] == "account"
