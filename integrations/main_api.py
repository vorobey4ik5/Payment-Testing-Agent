# integrations/main_api.py
"""
Клиент для работы с Main API (main.dev.valor.bet)
для обработки withdrawal requests.
"""
import aiohttp
import asyncio
import json
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime
from dataclasses import dataclass
from tenacity import retry, stop_after_attempt, wait_exponential

from config.settings import main_api_config

logger = logging.getLogger(__name__)


@dataclass
class MainAPIResponse:
    """Ответ от Main API"""
    status_code: int
    body: Dict[str, Any]
    headers: Dict[str, str]
    response_time_ms: float = 0.0
    error: Optional[str] = None

    @property
    def is_success(self) -> bool:
        """Успешен ли запрос"""
        return 200 <= self.status_code < 300


class MainAPIClient:
    """
    HTTP клиент для Main API (main.dev.valor.bet).

    Используется для обработки withdrawal requests (изменение статуса).
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        csrf_token: Optional[str] = None,
        timeout: int = 30
    ):
        self.base_url = base_url or main_api_config.base_url
        self.token = token or main_api_config.token
        self.csrf_token = csrf_token or main_api_config.csrf_token
        self.timeout = timeout or main_api_config.timeout
        self.session: Optional[aiohttp.ClientSession] = None

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def connect(self) -> None:
        """Создание HTTP сессии"""
        if self.session is None or self.session.closed:
            timeout = aiohttp.ClientTimeout(total=self.timeout)
            self.session = aiohttp.ClientSession(timeout=timeout)
            logger.info(f"MainAPIClient: сессия создана")

    async def close(self) -> None:
        """Закрытие HTTP сессии"""
        if self.session and not self.session.closed:
            await self.session.close()
            logger.info("MainAPIClient: сессия закрыта")

    def _get_headers(self) -> Dict[str, str]:
        """Получение заголовков для запросов"""
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "*/*"
        }
        if self.csrf_token:
            headers["X-CSRF-TOKEN"] = self.csrf_token
        return headers

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10)
    )
    async def process_withdrawal_requests(
        self,
        request_ids: List[int]
    ) -> MainAPIResponse:
        """
        Обработка withdrawal requests (изменение статуса с pending на in_progress).

        Args:
            request_ids: Список ID withdrawal requests для обработки

        Returns:
            MainAPIResponse с результатом операции
        """
        await self.connect()

        url = main_api_config.get_process_withdrawal_url()
        headers = self._get_headers()
        payload = {"ids": request_ids}

        start_time = datetime.now()

        try:
            logger.info(
                f"POST {url} "
                f"(processing {len(request_ids)} withdrawal requests: {request_ids})"
            )
            logger.debug(f"Payload: {json.dumps(payload, ensure_ascii=False)}")

            async with self.session.post(url, json=payload, headers=headers) as response:
                response_time = (datetime.now() - start_time).total_seconds() * 1000

                try:
                    body = await response.json()
                except Exception:
                    body = {"raw_response": await response.text()}

                logger.info(
                    f"POST {url} -> {response.status} ({response_time:.0f}ms)"
                )
                logger.debug(f"Response: {json.dumps(body, ensure_ascii=False)}")

                return MainAPIResponse(
                    status_code=response.status,
                    body=body,
                    headers=dict(response.headers),
                    response_time_ms=response_time
                )

        except aiohttp.ClientError as e:
            logger.error(f"HTTP ошибка при обработке withdrawal requests: {e}")
            return MainAPIResponse(
                status_code=0,
                body={},
                headers={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000
            )
        except Exception as e:
            logger.error(f"Неожиданная ошибка при обработке withdrawal requests: {e}")
            return MainAPIResponse(
                status_code=0,
                body={},
                headers={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000
            )

    async def process_single_withdrawal_request(
        self,
        request_id: int
    ) -> MainAPIResponse:
        """
        Обработка одного withdrawal request.

        Args:
            request_id: ID withdrawal request для обработки

        Returns:
            MainAPIResponse с результатом операции
        """
        return await self.process_withdrawal_requests([request_id])

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10)
    )
    async def decline_withdrawal_requests(
        self,
        request_ids: List[int]
    ) -> MainAPIResponse:
        """
        Отклонение withdrawal requests через API (статус → declined, возврат средств).

        Args:
            request_ids: Список ID withdrawal requests для отклонения

        Returns:
            MainAPIResponse с результатом операции
        """
        await self.connect()

        url = main_api_config.get_decline_withdrawal_url()
        headers = self._get_headers()
        payload = {"ids": request_ids}

        start_time = datetime.now()

        try:
            logger.info(
                f"POST {url} "
                f"(declining {len(request_ids)} withdrawal requests: {request_ids})"
            )
            logger.debug(f"Payload: {json.dumps(payload, ensure_ascii=False)}")

            async with self.session.post(url, json=payload, headers=headers) as response:
                response_time = (datetime.now() - start_time).total_seconds() * 1000

                try:
                    body = await response.json()
                except Exception:
                    body = {"raw_response": await response.text()}

                logger.info(
                    f"POST {url} -> {response.status} ({response_time:.0f}ms)"
                )
                logger.debug(f"Response: {json.dumps(body, ensure_ascii=False)}")

                return MainAPIResponse(
                    status_code=response.status,
                    body=body,
                    headers=dict(response.headers),
                    response_time_ms=response_time
                )

        except aiohttp.ClientError as e:
            logger.error(f"HTTP ошибка при отклонении withdrawal requests: {e}")
            return MainAPIResponse(
                status_code=0,
                body={},
                headers={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000
            )
        except Exception as e:
            logger.error(f"Неожиданная ошибка при отклонении withdrawal requests: {e}")
            return MainAPIResponse(
                status_code=0,
                body={},
                headers={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000
            )

    async def decline_single_withdrawal_request(
        self,
        request_id: int
    ) -> MainAPIResponse:
        """
        Отклонение одного withdrawal request.

        Args:
            request_id: ID withdrawal request для отклонения

        Returns:
            MainAPIResponse с результатом операции
        """
        return await self.decline_withdrawal_requests([request_id])

    async def health_check(self) -> bool:
        """Проверка доступности Main API"""
        await self.connect()

        try:
            url = f"{self.base_url}/api/v1/health"
            headers = self._get_headers()
            async with self.session.get(url, headers=headers) as response:
                return response.status in (200, 401, 403, 404)
        except Exception as e:
            logger.warning(f"Main API health check failed: {e}")
            return False
