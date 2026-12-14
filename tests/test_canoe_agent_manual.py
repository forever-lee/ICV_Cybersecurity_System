"""The CANoe agent must attach to an operator-started measurement."""

import importlib.util
import sys
import types
from pathlib import Path

import pytest


@pytest.fixture
def agent(monkeypatch):
    client = types.ModuleType("win32com.client")
    package = types.ModuleType("win32com")
    package.client = client
    monkeypatch.setitem(sys.modules, "win32com", package)
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    script = Path(__file__).resolve().parents[1] / "canoe_gateway" / "canoe_attack_agent.py"
    spec = importlib.util.spec_from_file_location("test_canoe_attack_agent", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, client


def test_agent_rejects_missing_canoe_without_using_com(agent, monkeypatch, tmp_path):
    module, client = agent
    monkeypatch.setattr(module, "running_canoe_pids", lambda: set())
    client.GetActiveObject = lambda _name: pytest.fail("COM must not be used without CANoe")
    client.Dispatch = lambda _name: pytest.fail("CANoe must not be started")

    with pytest.raises(RuntimeError, match="CANoe 未打开"):
        module.attach_canoe(tmp_path / "canoe_attack.cfg")


@pytest.mark.parametrize("measurement_running,config_matches,error", [
    (False, True, "Measurement 未运行"),
    (True, False, "工程与 CANOE_CONFIG_PATH 不一致"),
])
def test_agent_requires_matching_running_measurement(
    agent, monkeypatch, tmp_path, measurement_running, config_matches, error
):
    module, client = agent
    expected_config = tmp_path / "canoe_attack.cfg"
    opened_config = expected_config if config_matches else tmp_path / "other.cfg"
    measurement = types.SimpleNamespace(Running=measurement_running)
    application = types.SimpleNamespace(
        Configuration=types.SimpleNamespace(FullName=str(opened_config)),
        Measurement=measurement,
    )
    monkeypatch.setattr(module, "running_canoe_pids", lambda: {1234})
    client.GetActiveObject = lambda _name: application
    client.Dispatch = lambda _name: pytest.fail("No new CANoe instance should be opened")

    with pytest.raises(RuntimeError, match=error):
        module.attach_canoe(expected_config)
