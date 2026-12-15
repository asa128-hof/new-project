# Импорты
import json
import logging
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)


class MatrixCRMClient:
    def __init__(self, config_path: str = "config.json"):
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


    def _send_request(self, method: str, payload: dict) -> dict | None:
        url = f"{self.base_url}/{method}.json"
        try:
            response = self.session.post(url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            data = response.json()
        except requests.exceptions.RequestException as e:
            logger.error("[Ошибка CRM при вызове %s]: %s", method, e)
            return None
        except ValueError as e:
            logger.error("[Некорректный JSON от CRM при вызове %s]: %s", method, e)
            return None

        # Битрикс24 отдаёт ошибки с http 200 в теле отв.
        if "error" in data:
            logger.error(
                "[CRM вернула ошибку %s]: %s — %s",
                method,
                data.get("error"),
                data.get("error_description"),
            )
            return None

        return data


    # Операция 1. Сохранение рез-та расчёта в формате сделки/заявки
    def register_calculation(self, size: int, stats: dict) -> int | None:
        if not isinstance(stats, dict):
            raise TypeError(f"stats должен быть dict, получено: {type(stats).__name__}")

        report = (
            f"Размерность матрицы: {size}x{size}\n"
            f"Нулей выше главной диагонали: {stats.get('above_main', 0)}\n"
            f"Нулей ниже главной диагонали: {stats.get('below_main', 0)}\n"
            f"Нулей выше побочной диагонали: {stats.get('above_side', 0)}\n"
            f"Нулей ниже побочной диагонали: {stats.get('below_side', 0)}"
        )
        payload = {
            "fields": {
                "TITLE": f"Расчёт матрицы {size}x{size}",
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
