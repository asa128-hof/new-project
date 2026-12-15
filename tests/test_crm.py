import json
import threading
from http.server import HTTPServer
from unittest.mock import MagicMock, patch
import pytest
import requests
from crm_client import MatrixCRMClient
from crm_mock_server import CRM_DB, MockCRMHandler


@pytest.fixture
def crm_config(tmp_path):
    # временный конфиг для тестов
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps({
            "crm": {
                "webhook_url": "http://127.0.0",
                "timeout": 5,
                "responsible_id": 1,
            }
        }),
        encoding="utf-8",
    )
    return str(cfg_file)


@pytest.fixture
def mock_crm_server():
    # чистим бд и поднимаем эмулятор в фоне на своб. порту
    CRM_DB["contacts"].clear()
    CRM_DB["deals"].clear()
    server = HTTPServer(("127.0.0.1", 0), MockCRMHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}/rest/1/test"
    server.shutdown()
    server.server_close()


def test_init_errors(tmp_path):
    # ош. инициализации: нет файла, кривой json, пустой url
    with pytest.raises(FileNotFoundError):
        MatrixCRMClient(str(tmp_path / "missing.json"))

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{invalid", encoding="utf-8")
    with pytest.raises(ValueError):
        MatrixCRMClient(str(bad_json))

    no_url = tmp_path / "no_url.json"
    no_url.write_text(json.dumps({"crm": {}}), encoding="utf-8")
    with pytest.raises(KeyError):
        MatrixCRMClient(str(no_url))


def test_register_calculation_and_task(crm_config):
    # созд. сделки с рез-том и задачи на проверку (через моки)
    client = MatrixCRMClient(crm_config)
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"result": 42}
    mock_resp.raise_for_status.return_value = None

    with patch.object(client.session, "post", return_value=mock_resp) as mock_post:
        stats = {"above_main": 2, "below_main": 1, "above_side": 2, "below_side": 1}
        deal_id = client.register_calculation(size=3, stats=stats)
        assert deal_id == 42

        task_res = client.create_review_task(size=3, deal_id=deal_id)
        assert task_res == 42
        assert mock_post.call_count == 2

    # неверный тип stats
    with pytest.raises(TypeError):
        client.register_calculation(size=3, stats="not_a_dict")


def test_crm_error_handling(crm_config):
    client = MatrixCRMClient(crm_config)

    # битрикс отдал ош. с HTTP 200 в теле ответа
    err_resp = MagicMock()
    err_resp.json.return_value = {"error": "INVALID_TOKEN", "error_description": "Bad webhook"}
    err_resp.raise_for_status.return_value = None
    with patch.object(client.session, "post", return_value=err_resp):
        assert client.register_calculation(2, {}) is None

    # битый JSON от сервера
    bad_json_resp = MagicMock()
    bad_json_resp.json.side_effect = ValueError("No JSON")
    bad_json_resp.raise_for_status.return_value = None
    with patch.object(client.session, "post", return_value=bad_json_resp):
        assert client.register_calculation(2, {}) is None

    # таймаут сети
    with patch.object(client.session, "post", side_effect=requests.exceptions.Timeout("timeout")):
        assert client.register_calculation(2, {}) is None


def test_mock_server_end_to_end(tmp_path, mock_crm_server):
    # проверка GET-статуса эмулятора
    status_resp = requests.get(f"{mock_crm_server}/", timeout=5)
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "CRM Mock Server is running"

    # созд. контакта напрямую
    contact_resp = requests.post(
        f"{mock_crm_server}/crm.contact.add.json",
        json={"fields": {"NAME": "Test"}},
        timeout=5,
    )
    assert contact_resp.json()["result"] == 1

    # полный прогон через клиент: сделка + задача
    cfg = tmp_path / "live_cfg.json"
    cfg.write_text(json.dumps({"crm": {"webhook_url": mock_crm_server}}), encoding="utf-8")
    client = MatrixCRMClient(str(cfg))

    deal_id = client.register_calculation(4, {"above_main": 3, "below_main": 2})
    assert deal_id == 1

    task_res = client.create_review_task(4, deal_id=deal_id)
    assert task_res == 1
