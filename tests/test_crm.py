import json
import threading
from http.server import HTTPServer
from unittest.mock import MagicMock, patch

import pytest
import requests

from app import app, db
from crm_client import MatrixCRMClient
from crm_mock_server import CRM_DB, MockCRMHandler
from models import AnalysisResult, Matrix


@pytest.fixture
def crm_config(tmp_path):
    # временный конфиг и путь к логу для тестов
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


def test_mock_server_end_to_end_and_dedup(tmp_path, mock_crm_server):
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

    # полный прогон через клиент: сделка + задача + защита от дублей
    cfg = tmp_path / "live_cfg.json"
    log_file = tmp_path / "crm_sync.log"
    cfg.write_text(json.dumps({"crm": {"webhook_url": mock_crm_server}}), encoding="utf-8")
    client = MatrixCRMClient(str(cfg), log_path=str(log_file))

    matrix = [[0, 1], [0, 0]]
    stats = {"above_main": 0, "below_main": 1, "above_side": 1, "below_side": 1}

    deal_id_1 = client.register_calculation(2, stats, matrix=matrix)
    assert deal_id_1 == 1

    # повторная отправка той же матрицы должна вернуть старый ID без дубля
    deal_id_2 = client.register_calculation(2, stats, matrix=matrix)
    assert deal_id_2 == 1
    assert len(CRM_DB["deals"]) == 1

    task_res = client.create_review_task(2, deal_id=deal_id_1)
    assert task_res == 1

    # проверяем запись в лог-файл crm_sync.log
    log_text = log_file.read_text(encoding="utf-8")
    assert "SKIPPED_DUPLICATE" in log_text


def test_flask_sync_and_incoming_webhook(tmp_path, mock_crm_server):
    # проверка /api/crm/sync и /api/crm/webhook в app.py
    cfg = tmp_path / "flask_cfg.json"
    log_file = tmp_path / "flask_sync.log"
    cfg.write_text(json.dumps({"crm": {"webhook_url": mock_crm_server}}), encoding="utf-8")
    test_client = MatrixCRMClient(str(cfg), log_path=str(log_file))

    app.config["TESTING"] = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

    with app.app_context():
        db.create_all()
        m = Matrix(size_n=2, matrix_json=json.dumps([[1, 0], [0, 1]]), description="Тест")
        db.session.add(m)
        db.session.flush()
        db.session.add(AnalysisResult(matrix_id=m.id, above_main=1, below_main=1, above_side=0, below_side=0))
        db.session.commit()
        m_id = m.id

    with patch("app.crm_client", test_client):
        web = app.test_client()

        # синхронизация из БД
        sync_resp = web.post("/api/crm/sync")
        assert sync_resp.status_code == 200
        assert sync_resp.get_json()["total_in_db"] >= 1

        # входящий вебхук без поля event -> 400
        bad_wh = web.post("/api/crm/webhook", json={"data": {}})
        assert bad_wh.status_code == 400

        # валидный входящий вебхук -> 200
        ok_wh = web.post(
            "/api/crm/webhook",
            json={"event": "ONTASKUPDATE", "data": {"matrix_id": m_id, "status": "ПРОВЕРЕНО"}},
        )
        assert ok_wh.status_code == 200
