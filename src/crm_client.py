# Импорты
import hashlib
import json
import logging
import os

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)


def _setup_sync_logger(log_path: str) -> logging.Logger:
    sync_logger = logging.getLogger("crm_sync_file")
    sync_logger.setLevel(logging.INFO)
    for h in list(sync_logger.handlers):
        h.close()
        sync_logger.removeHandler(h)
    handler = logging.FileHandler(log_path, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    handler.setFormatter(formatter)
    sync_logger.addHandler(handler)
    return sync_logger


class MatrixCRMClient:
    def __init__(self, config_path: str = "config.json", log_path: str | None = None):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = json.load(f)
        except FileNotFoundError:
            raise FileNotFoundError(f"Конфиг не найден: {config_path}")
        except json.JSONDecodeError as e:
            raise ValueError(f"Некорректный JSON в конфиге {config_path}: {e}")

        # Читаем из секции crm (если был дополнен старый конфиг), либо из корня
        crm_cfg = config.get("crm", config)
        webhook_url = crm_cfg.get("webhook_url")
        if not webhook_url:
            raise KeyError(f"В конфиге {config_path} не указан параметр 'webhook_url'")

        self.base_url = webhook_url.rstrip("/")
        self.timeout = crm_cfg.get("timeout", 10)
        self.default_responsible = crm_cfg.get("responsible_id", 1)

        # Настройка файла логов обмена crm_sync.log (Пункт 15)
        if log_path is None:
            base_dir = os.path.dirname(os.path.abspath(config_path))
            log_path = os.path.join(base_dir, "crm_sync.log")
        self.sync_logger = _setup_sync_logger(log_path)

        # Сессия с ретраями на сеть. сбоях и ошибках 5хх
        self.session = requests.Session()
        retry = Retry(
            total=2,
            backoff_factor=0.5,
            status_forcelist=(500, 502, 503, 504),
            allowed_methods=("POST",),
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def _log_exchange(self, operation: str, status: str) -> None:
        self.sync_logger.info("Операция: %s | Статус: %s", operation, status)

    def _send_request(self, method: str, payload: dict) -> dict | None:
        url = f"{self.base_url}/{method}.json"
        try:
            response = self.session.post(url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            data = response.json()
        except requests.exceptions.RequestException as e:
            logger.error("[Ошибка CRM при вызове %s]: %s", method, e)
            self._log_exchange(method, f"NETWORK_ERROR ({type(e).__name__})")
            return None
        except ValueError as e:
            logger.error("[Некорректный JSON от CRM при вызове %s]: %s", method, e)
            self._log_exchange(method, "INVALID_JSON_RESPONSE")
            return None

        # Битрикс24 отдаёт ошибки с http 200 в теле отв.
        if "error" in data:
            err_code = data.get("error")
            logger.error(
                "[CRM вернула ошибку %s]: %s — %s",
                method,
                err_code,
                data.get("error_description"),
            )
            self._log_exchange(method, f"CRM_API_ERROR ({err_code})")
            return None

        self._log_exchange(method, "SUCCESS (HTTP 200)")
        return data

    @staticmethod
    def compute_matrix_hash(matrix: list[list[float]]) -> str:
        raw = json.dumps(matrix, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]

    # Проверка дубликатов перед созданием записи (Пункт 16)
    def find_existing_deal(self, matrix_hash: str) -> int | None:
        payload = {"filter": {"TITLE": f"[{matrix_hash}]"}, "select": ["ID", "TITLE"]}
        result = self._send_request("crm.deal.list", payload)
        if result and isinstance(result.get("result"), list) and len(result["result"]) > 0:
            existing_id = result["result"][0].get("ID")
            self._log_exchange("crm.deal.add", f"SKIPPED_DUPLICATE (ID={existing_id}, hash={matrix_hash})")
            return existing_id
        return None

    # Операция 1. Сохранение рез-та расчёта в формате сделки/заявки (с защитой от дублей)
    def register_calculation(
        self,
        size: int,
        stats: dict,
        matrix: list[list[float]] | None = None,
    ) -> int | None:
        if not isinstance(stats, dict):
            raise TypeError(f"stats должен быть dict, получено: {type(stats).__name__}")

        matrix_hash = self.compute_matrix_hash(matrix) if matrix is not None else None
        if matrix_hash:
            existing_id = self.find_existing_deal(matrix_hash)
            if existing_id is not None:
                return existing_id

        title_prefix = f"[{matrix_hash}] " if matrix_hash else ""
        report = (
            f"Размерность матрицы: {size}x{size}\n"
            f"Нулей выше главной диагонали: {stats.get('above_main', 0)}\n"
            f"Нулей ниже главной диагонали: {stats.get('below_main', 0)}\n"
            f"Нулей выше побочной диагонали: {stats.get('above_side', 0)}\n"
            f"Нулей ниже побочной диагонали: {stats.get('below_side', 0)}"
        )
        payload = {
            "fields": {
                "TITLE": f"{title_prefix}Расчёт матрицы {size}x{size}",
                "COMMENTS": report,
                "OPENED": "Y",
            }
        }
        result = self._send_request("crm.deal.add", payload)
        return result.get("result") if result else None

    # Операция 2. Создание задачи в crm на проверку нулевой (разреженной) матрицы
    def create_review_task(
        self,
        size: int,
        deal_id: int | None = None,
        responsible_id: int | None = None,
    ) -> dict | None:
        fields = {
            "TITLE": f"Проверить особый случай: нулевая или разреженная матрица {size}x{size}",
            "DESCRIPTION": "Автоуведомление от модуля анализа матриц",
            "RESPONSIBLE_ID": responsible_id if responsible_id is not None else self.default_responsible,
        }
        if deal_id is not None:
            fields["UF_CRM_TASK"] = [f"D_{deal_id}"]

        result = self._send_request("tasks.task.add", {"fields": fields})
        return result.get("result") if result else None
