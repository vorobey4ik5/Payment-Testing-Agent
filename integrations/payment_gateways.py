# integrations/payment_gateways.py
import aiohttp
import asyncio
import json
import random
import logging
import requests as sync_requests
from typing import Dict, Any, Optional, List
from datetime import datetime
from dataclasses import dataclass, field
from tenacity import retry, stop_after_attempt, wait_exponential

# Для поддержки SOCKS5 прокси
try:
    from aiohttp_socks import ProxyConnector
    SOCKS_AVAILABLE = True
except ImportError:
    SOCKS_AVAILABLE = False

from config.settings import payment_api_config, valor_api_config, agent_config, main_api_config, soax_config
from config.user_profiles import UserProfile, get_user_profile, get_soax_proxy_for_profile
from models.payment_method import PaymentMethod

logger = logging.getLogger(__name__)


@dataclass
class PaymentResponse:
    """Ответ от платежного шлюза"""
    status_code: int
    body: Dict[str, Any]
    headers: Dict[str, str] = field(default_factory=dict)
    response_time_ms: float = 0.0
    error: Optional[str] = None
    is_mock: bool = False

    @property
    def is_success(self) -> bool:
        """Успешен ли запрос"""
        return 200 <= self.status_code < 300

    @property
    def transaction_id(self) -> Optional[str]:
        """ID транзакции из ответа"""
        return self.body.get("transaction_id") or self.body.get("id")

    @property
    def transaction_status(self) -> Optional[str]:
        """Статус транзакции из ответа"""
        return self.body.get("status")


class PaymentGatewayClient:
    """HTTP клиент для платежного API с Bearer авторизацией"""

    def __init__(
        self,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        timeout: int = 30,
        use_mock: Optional[bool] = None
    ):
        self.base_url = base_url or payment_api_config.base_url
        self.token = token or payment_api_config.token
        self.timeout = timeout or payment_api_config.timeout

        # Определяем режим работы
        if use_mock is not None:
            self.use_mock = use_mock
        else:
            self.use_mock = agent_config.use_mock_payments

        self.session: Optional[aiohttp.ClientSession] = None
        self._mock_success_rate = agent_config.mock_success_rate

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def connect(self) -> None:
        """Создание HTTP сессии"""
        if self.session is None or self.session.closed:
            timeout = aiohttp.ClientTimeout(total=self.timeout)
            self.session = aiohttp.ClientSession(
                timeout=timeout,
                headers=self._get_headers()
            )
            logger.info(f"PaymentGatewayClient: сессия создана (mock={self.use_mock})")

    async def close(self) -> None:
        """Закрытие HTTP сессии"""
        if self.session and not self.session.closed:
            await self.session.close()
            logger.info("PaymentGatewayClient: сессия закрыта")

    def _get_headers(self) -> Dict[str, str]:
        """Получение заголовков для запросов"""
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Request-ID": str(datetime.now().timestamp())
        }

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10)
    )
    async def create_transaction(
        self,
        payload: Dict[str, Any]
    ) -> PaymentResponse:
        """Создание платежной транзакции"""
        if self.use_mock:
            return await self._mock_create_transaction(payload)

        return await self._real_create_transaction(payload)

    async def _real_create_transaction(
        self,
        payload: Dict[str, Any]
    ) -> PaymentResponse:
        """Реальный запрос к API"""
        await self.connect()

        url = f"{self.base_url}{payment_api_config.create_transaction_endpoint}"
        start_time = datetime.now()

        try:
            async with self.session.post(url, json=payload) as response:
                response_time = (datetime.now() - start_time).total_seconds() * 1000
                body = await response.json()

                logger.info(
                    f"POST {url} -> {response.status} ({response_time:.0f}ms)"
                )

                return PaymentResponse(
                    status_code=response.status,
                    body=body,
                    headers=dict(response.headers),
                    response_time_ms=response_time,
                    is_mock=False
                )

        except aiohttp.ClientError as e:
            logger.error(f"HTTP ошибка: {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )
        except Exception as e:
            logger.error(f"Неожиданная ошибка: {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )

    async def _mock_create_transaction(
        self,
        payload: Dict[str, Any]
    ) -> PaymentResponse:
        """Mock создания транзакции для тестирования"""
        # Имитируем задержку сети
        await asyncio.sleep(random.uniform(0.1, 0.5))

        start_time = datetime.now()

        # Определяем результат на основе тестовых данных
        scenario_type = payload.get("metadata", {}).get("test_scenario", "")
        card_number = payload.get("card_data", {}).get("number", "")

        # Логика определения результата
        if "error" in scenario_type.lower() or "отклонен" in scenario_type.lower():
            success = False
            status = "declined"
        elif "insufficient" in scenario_type.lower() or "недостаточно" in scenario_type.lower():
            success = False
            status = "insufficient_funds"
        elif card_number == "4000000000000002":
            success = False
            status = "declined"
        elif card_number == "4000000000009995":
            success = False
            status = "insufficient_funds"
        else:
            # Случайный результат на основе mock_success_rate
            success = random.random() < self._mock_success_rate
            status = "success" if success else "failed"

        response_time = (datetime.now() - start_time).total_seconds() * 1000 + random.uniform(50, 200)

        if success:
            body = {
                "transaction_id": f"mock_tx_{datetime.now().strftime('%Y%m%d%H%M%S')}_{random.randint(1000, 9999)}",
                "status": "success",
                "amount": payload.get("amount"),
                "currency": payload.get("currency"),
                "payment_method": payload.get("payment_method_type"),
                "created_at": datetime.now().isoformat(),
                "message": "Transaction processed successfully"
            }
            status_code = 200
        else:
            body = {
                "error": {
                    "code": status.upper(),
                    "message": self._get_error_message(status)
                },
                "status": status,
                "transaction_id": f"mock_tx_failed_{random.randint(1000, 9999)}"
            }
            status_code = 400

        logger.info(f"MOCK transaction: {status_code} ({response_time:.0f}ms)")

        return PaymentResponse(
            status_code=status_code,
            body=body,
            headers={"X-Mock": "true"},
            response_time_ms=response_time,
            is_mock=True
        )

    def _get_error_message(self, status: str) -> str:
        """Получение сообщения об ошибке"""
        messages = {
            "declined": "Transaction was declined by the issuing bank",
            "insufficient_funds": "Insufficient funds on the account",
            "failed": "Transaction processing failed",
            "expired": "Card has expired",
            "invalid": "Invalid card data provided"
        }
        return messages.get(status, "Unknown error occurred")

    async def get_transaction_status(
        self,
        transaction_id: str
    ) -> PaymentResponse:
        """Получение статуса транзакции"""
        if self.use_mock:
            return await self._mock_get_status(transaction_id)

        await self.connect()

        url = f"{self.base_url}{payment_api_config.get_transaction_endpoint}".format(
            transaction_id=transaction_id
        )
        start_time = datetime.now()

        try:
            async with self.session.get(url) as response:
                response_time = (datetime.now() - start_time).total_seconds() * 1000
                body = await response.json()

                return PaymentResponse(
                    status_code=response.status,
                    body=body,
                    headers=dict(response.headers),
                    response_time_ms=response_time,
                    is_mock=False
                )

        except Exception as e:
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )

    async def _mock_get_status(self, transaction_id: str) -> PaymentResponse:
        """Mock получения статуса"""
        await asyncio.sleep(random.uniform(0.05, 0.15))

        return PaymentResponse(
            status_code=200,
            body={
                "transaction_id": transaction_id,
                "status": "success" if "failed" not in transaction_id else "failed",
                "updated_at": datetime.now().isoformat()
            },
            response_time_ms=random.uniform(30, 100),
            is_mock=True
        )

    async def health_check(self) -> bool:
        """Проверка доступности API"""
        if self.use_mock:
            return True

        await self.connect()

        try:
            url = f"{self.base_url}{payment_api_config.health_endpoint}"
            async with self.session.get(url) as response:
                return response.status == 200
        except Exception:
            return False


class ValorPaymentClient:
    """
    HTTP клиент для Valor.bet API для создания транзакций.

    Формирует запросы в формате Valor API на основе данных из БД фина.
    Поддерживает автоматический выбор пользователя по гео/валюте.
    Поддерживает SOAX прокси для гео-привязки запросов.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        user_id: Optional[str] = None,
        timeout: int = 30,
        use_profiles: bool = True  # Использовать профили пользователей
    ):
        self.base_url = base_url or valor_api_config.base_url
        self.default_token = token or valor_api_config.token
        self.default_user_id = user_id or valor_api_config.user_id
        self.timeout = timeout or valor_api_config.timeout
        self.use_profiles = use_profiles
        self.session: Optional[aiohttp.ClientSession] = None

        # Текущий активный профиль (устанавливается при создании транзакции)
        self.current_profile: Optional[UserProfile] = None

        # Session ID для SOAX sticky session (устанавливается перед тестом)
        self._session_id: Optional[str] = None

    def set_session_id(self, session_id: str) -> None:
        """
        Устанавливает session_id для SOAX sticky session.

        Должен вызываться перед началом теста, чтобы все запросы
        в рамках одного теста использовали один и тот же IP.

        Args:
            session_id: Уникальный ID сессии (обычно включает method_id и timestamp)
        """
        self._session_id = session_id
        logger.debug(f"SOAX session_id установлен: {session_id}")

    def get_session_id(self) -> Optional[str]:
        """Возвращает текущий session_id для SOAX"""
        return self._session_id

    def clear_session_id(self) -> None:
        """Очищает session_id после завершения теста"""
        self._session_id = None

    def _select_user_profile(self, method: PaymentMethod) -> UserProfile:
        """
        Выбор профиля пользователя на основе платежного метода.

        Args:
            method: PaymentMethod с данными о валюте и гео

        Returns:
            UserProfile для данного метода
        """
        if not self.use_profiles:
            # Возвращаем дефолтный профиль из env
            return UserProfile(
                user_id=self.default_user_id,
                token=self.default_token,
                geo="DEFAULT",
                currency=method.currency,
                description="Default profile (profiles disabled)"
            )

        profile = get_user_profile(
            currency=method.currency,
            geo=method.geo
        )

        if profile:
            logger.info(
                f"Выбран профиль: user_id={profile.user_id[:8]}..., "
                f"geo={profile.geo}, currency={profile.currency}"
            )
            return profile

        # Если профиль не найден, используем дефолтный
        logger.warning(
            f"Профиль не найден для currency={method.currency}, geo={method.geo}. "
            f"Используется дефолтный профиль."
        )
        return UserProfile(
            user_id=self.default_user_id,
            token=self.default_token,
            geo="DEFAULT",
            currency=method.currency,
            description="Fallback to default profile"
        )

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def connect(self) -> None:
        """Создание HTTP сессии"""
        if self.session is None or self.session.closed:
            timeout = aiohttp.ClientTimeout(total=self.timeout)
            # Не передаём headers в сессию - они будут передаваться в каждый запрос
            # так как токен может меняться в зависимости от профиля пользователя
            self.session = aiohttp.ClientSession(timeout=timeout)
            logger.info(f"ValorPaymentClient: сессия создана (use_profiles={self.use_profiles})")

    async def close(self) -> None:
        """Закрытие HTTP сессии"""
        if self.session and not self.session.closed:
            await self.session.close()
            logger.info("ValorPaymentClient: сессия закрыта")

    async def health_check(self) -> bool:
        """Проверка доступности Valor API"""
        await self.connect()

        try:
            url = f"{self.base_url}/m-api/v1/health"
            headers = self._get_headers()
            async with self.session.get(url, headers=headers) as response:
                # Любой ответ от сервера означает, что API доступен
                return response.status in (200, 401, 403, 404)
        except Exception as e:
            logger.warning(f"Health check failed: {e}")
            return False

    def _get_headers(self, profile: Optional[UserProfile] = None) -> Dict[str, str]:
        """
        Получение заголовков для запросов Valor API (формат как в браузере).

        Args:
            profile: Профиль пользователя для получения токена.
                     Если не указан, используется дефолтный токен.

        Returns:
            Словарь с заголовками для запроса
        """
        # Используем токен из профиля или дефолтный
        token = profile.token if profile else self.default_token
        origin = valor_api_config.default_origin

        return {
            "accept": "application/json, text/plain, */*",
            "accept-language": valor_api_config.default_language,
            "authorization": f"Bearer {token}",
            "cache-control": "no-cache",
            "content-type": "application/json",
            "origin": origin,
            "origin-referer": f"{origin}/profile/payments/deposit",
            "priority": "u=1, i",
            "referer": f"{origin}/",
            "sec-ch-ua": '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "cross-site",
            "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
            "x-device-time": datetime.now().strftime("%Y-%m-%dT%H:%M:%S+03:00"),
            "x-lang": valor_api_config.default_language,
            "x-screen-resolution": "2560x1440"
        }

    # Общий пароль для всех тестовых пользователей (из .env)
    LOGIN_PASSWORD = valor_api_config.login_password

    async def login(self, profile: UserProfile) -> Optional[str]:
        """
        Выполняет логин пользователя и возвращает новый токен.

        Args:
            profile: Профиль пользователя с username

        Returns:
            Новый токен если логин успешен, иначе None
        """
        if not profile.has_login_credentials:
            logger.warning(f"Профиль {profile.geo} не имеет username для логина")
            return None

        await self.connect()

        login_url = f"{self.base_url}/m-api/v1/login"
        origin = valor_api_config.default_origin

        headers = {
            "accept": "application/json, text/plain, */*",
            "accept-language": valor_api_config.default_language,
            "cache-control": "no-cache",
            "content-type": "application/json",
            "origin": origin,
            "origin-referer": f"{origin}/",
            "priority": "u=1, i",
            "referer": f"{origin}/",
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "cross-site",
            "user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1",
            "x-device-time": datetime.now().strftime("%Y-%m-%dT%H:%M:%S+03:00"),
            "x-lang": valor_api_config.default_language,
            "x-screen-resolution": "430x932"
        }

        payload = {
            "username": profile.username,
            "password": self.LOGIN_PASSWORD,
            "with": "wallets,currency,language,permissions,roles.permissions,createdDepositBonuses"
        }

        try:
            logger.info(f"Логин пользователя {profile.username} (гео: {profile.geo})...")

            async with self.session.post(login_url, json=payload, headers=headers) as response:
                body = await response.json()

                if response.status == 200 and "access_token" in body:
                    new_token = body["access_token"]
                    # Обновляем токен в профиле
                    profile.update_token(new_token)
                    logger.info(f"Логин успешен для {profile.geo}, токен обновлен")
                    return new_token
                else:
                    logger.error(f"Ошибка логина: {response.status} - {body}")
                    return None

        except Exception as e:
            logger.error(f"Ошибка при логине: {e}")
            return None

    async def _ensure_valid_token(self, profile: UserProfile) -> bool:
        """
        Проверяет валидность токена и обновляет его при необходимости.

        Вызывается автоматически при получении 404/401 от API.

        Args:
            profile: Профиль пользователя

        Returns:
            True если токен валиден или успешно обновлен
        """
        if not profile.has_login_credentials:
            logger.warning(f"Невозможно обновить токен - нет username для профиля {profile.geo}")
            return False

        new_token = await self.login(profile)
        return new_token is not None

    def build_transaction_payload(
        self,
        method: PaymentMethod,
        amount: float,
        currency: Optional[str] = None,
        is_mobile: bool = False,
        custom_payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Формирование payload для создания транзакции в формате Valor API.

        Использует данные из PaymentMethod (БД фина):
        - payment_method_id: method.id
        - merchant_id: method.merchant_id
        - fields: method.fields - используются для формирования payload

        Args:
            method: Объект PaymentMethod с данными из БД
            amount: Сумма транзакции
            currency: Валюта (если не указана - из метода)
            is_mobile: Мобильное устройство
            custom_payload: Дополнительные поля для payload

        Returns:
            Готовый payload для запроса к Valor API
        """
        # Валюта из параметра или из метода (limit_rules)
        currency = currency or method.currency
        # Генерируем return_url с timestamp
        timestamp = int(datetime.now().timestamp() * 1000)
        return_url = f"{valor_api_config.default_return_url}?d={timestamp}"

        # Формируем внутренний payload на основе fields из БД
        inner_payload = self._build_inner_payload(method, amount, custom_payload)

        # Формируем основной payload
        payload = {
            "amount": amount,
            "currency": currency or method.currency,
            "type": "payment",
            "is_mobile": is_mobile,
            "meta": {
                "return_url": return_url,
                "payment_method_id": method.id,
                "merchant_id": method.merchant_id,
                "payload": inner_payload
            }
        }

        return payload

    def _build_inner_payload(
        self,
        method: PaymentMethod,
        amount: float,
        custom_payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Формирование внутреннего payload на основе fields из merchant_payment_method.

        Анализирует fields и формирует payload с тестовыми данными.
        """
        inner_payload = {
            "amount": amount,
            "hosted": False
        }

        # Если есть fields в методе, обрабатываем их
        if method.fields:
            fields = method.fields

            # Если fields - это список полей
            if isinstance(fields, list):
                for field in fields:
                    if isinstance(field, dict):
                        # internal_name используется для API payload (например "phone"),
                        # name - UI-имя поля (например "ivory_coast_phone")
                        field_name = field.get('internal_name') or field.get('name') or field.get('key')
                        if field_name:
                            inner_payload[field_name] = self._get_test_value_for_field(field)

            # Если fields - это словарь
            elif isinstance(fields, dict):
                for field_name, field_config in fields.items():
                    if isinstance(field_config, dict):
                        inner_payload[field_name] = self._get_test_value_for_field(
                            {**field_config, 'name': field_name}
                        )
                    else:
                        # Если значение уже задано напрямую
                        inner_payload[field_name] = field_config

        # Если fields пустой, но метод требует phone (мобильные платежи) —
        # добавляем phone с форматом по гео из default_fields или метода
        if 'phone' not in inner_payload and method.geo:
            # Маппинг гео → формат телефона для fallback
            geo_phone_formats = {
                'CI': '+225',   # Кот-д'Ивуар (+225 + 10 цифр)
                'PH': '+63',    # Филиппины
                'IN': '+91',    # Индия
                'MY': '+60',    # Малайзия
                'SG': '+65',    # Сингапур
                'BR': '+55',    # Бразилия
                'BD': '+880',   # Бангладеш
                'CO': '+57',    # Колумбия
                'EG': '+20',    # Египет
            }
            prefix = geo_phone_formats.get(method.geo)
            if prefix:
                # Генерируем 10-значный номер с правильным префиксом
                phone_digits = ''.join([str(random.randint(0, 9)) for _ in range(10)])
                inner_payload['phone'] = f"{prefix}{phone_digits}"
                logger.debug(f"Добавлен fallback phone для гео {method.geo}: {inner_payload['phone']}")

        # Генерируем случайный otp_code только если метод имеет такое поле в fields
        if 'otp_code' not in inner_payload and method.fields:
            field_names = {
                (f.get('internal_name') or f.get('name') or f.get('key', '')).lower()
                for f in (method.fields if isinstance(method.fields, list) else
                          [{'name': k, **v} if isinstance(v, dict) else {'name': k}
                           for k, v in method.fields.items()] if isinstance(method.fields, dict) else [])
            }
            if 'otp_code' in field_names:
                otp_code = ''.join([str(random.randint(0, 9)) for _ in range(6)])
                inner_payload['otp_code'] = otp_code
                logger.debug(f"Добавлен случайный otp_code: {otp_code}")

        # Перезаписываем кастомными значениями если переданы
        if custom_payload:
            inner_payload.update(custom_payload)

        return inner_payload

    def _generate_phone_from_mask(self, mask: str) -> str:
        """
        Генерация телефонного номера на основе маски.

        Маска: "+225##########" → "+225" + 10 случайных цифр.
        Символ '#' заменяется на случайную цифру.
        """
        result = []
        for ch in mask:
            if ch == '#':
                result.append(str(random.randint(0, 9)))
            else:
                result.append(ch)
        return ''.join(result)

    def _get_test_value_for_field(self, field: Dict[str, Any]) -> Any:
        """
        Получение тестового значения для поля на основе его типа/имени.
        Если у поля есть mask (например для phone), генерирует значение по маске.
        """
        field_name = (field.get('internal_name') or field.get('name') or field.get('key', '')).lower()
        field_type = field.get('type', 'string').lower()
        field_mask = field.get('mask', '')

        # Если поле имеет маску и это телефон — генерируем по маске
        if field_mask and ('phone' in field_name or field_type == 'phone'):
            return self._generate_phone_from_mask(field_mask)

        # OTP код — случайные 6 цифр
        if 'otp' in field_name:
            return ''.join([str(random.randint(0, 9)) for _ in range(6)])

        # Тестовые значения по имени поля
        test_values = {
            'first_name': 'Test',
            'last_name': 'User',
            'phone': '+79001234567',
            'email': 'test@example.com',
            'card_number': '4111111111111111',
            'card_holder': 'TEST HOLDER',
            'expiry': '12/25',
            'expiry_month': '12',
            'expiry_year': '2025',
            'cvv': '123',
            'cvc': '123',
            'account': '40817810099910004312',
            'bik': '044525225',
            'inn': '7707083893',
            'wallet': '410011234567890',
            'address': 'Test Street 1',
            'city': 'Moscow',
            'country': 'RU',
            'zip': '101000',
            'postal_code': '101000'
        }

        # Ищем подходящее значение по имени поля
        for key, value in test_values.items():
            if key in field_name:
                return value

        # Тестовые значения по типу поля
        type_values = {
            'string': 'test',
            'number': 100,
            'integer': 100,
            'boolean': True,
            'phone': '+79001234567',
            'email': 'test@example.com'
        }

        return type_values.get(field_type, 'test')

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10)
    )
    async def create_transaction(
        self,
        method: PaymentMethod,
        amount: float,
        currency: Optional[str] = None,
        is_mobile: bool = False,
        custom_payload: Optional[Dict[str, Any]] = None
    ) -> PaymentResponse:
        """
        Создание транзакции через Valor API.

        Автоматически выбирает профиль пользователя на основе валюты
        и гео платежного метода.

        Args:
            method: PaymentMethod с данными из БД фина
            amount: Сумма транзакции
            currency: Валюта (по умолчанию из метода)
            is_mobile: Мобильное устройство
            custom_payload: Дополнительные поля для payload

        Returns:
            PaymentResponse с результатом
        """
        # Выбираем профиль пользователя на основе метода
        profile = self._select_user_profile(method)
        self.current_profile = profile

        payload = self.build_transaction_payload(
            method=method,
            amount=amount,
            currency=currency or method.currency,
            is_mobile=is_mobile,
            custom_payload=custom_payload
        )

        return await self._real_create_transaction(payload, profile)

    def _create_proxy_connector(self, proxy_url: str) -> Optional[Any]:
        """
        Создание коннектора для прокси.

        Args:
            proxy_url: URL прокси (socks5://user:pass@host:port или http://...)

        Returns:
            ProxyConnector или None
        """
        if not proxy_url:
            return None

        if proxy_url.startswith('socks'):
            if not SOCKS_AVAILABLE:
                logger.warning(
                    "aiohttp_socks не установлен. Установите: pip install aiohttp_socks"
                )
                return None
            return ProxyConnector.from_url(proxy_url)

        # Для HTTP прокси возвращаем None, будем использовать параметр proxy в запросе
        return None

    async def _real_create_transaction(
        self,
        payload: Dict[str, Any],
        profile: Optional[UserProfile] = None,
        _retry_after_login: bool = False
    ) -> PaymentResponse:
        """
        Реальный запрос к Valor API.

        При получении 404/401 автоматически выполняет логин и повторяет запрос.

        Args:
            payload: Данные для создания транзакции
            profile: Профиль пользователя (user_id и token)
            _retry_after_login: Внутренний флаг, указывающий что это повторная попытка после логина

        Returns:
            PaymentResponse с результатом
        """
        # Используем user_id из профиля или дефолтный
        user_id = profile.user_id if profile else self.default_user_id
        url = f"{self.base_url}/m-api/v1/userdatas/{user_id}/transactions"

        # Получаем заголовки с токеном из профиля
        headers = self._get_headers(profile)

        # Определяем прокси: SOAX (если включен) или статический из профиля
        proxy_url = None
        proxy_source = "No"

        if profile:
            # Генерируем session_id если не установлен
            session_id = self._session_id or f"auto{int(datetime.now().timestamp())}"

            # Пробуем получить SOAX прокси
            proxy_url = get_soax_proxy_for_profile(profile, session_id)

            if proxy_url:
                # Определяем источник прокси для логирования
                if soax_config.enabled and soax_config.is_configured() and profile.geo != "DEFAULT":
                    proxy_source = f"SOAX/{profile.geo}"
                else:
                    proxy_source = "Static"

        proxy_connector = self._create_proxy_connector(proxy_url) if proxy_url else None

        start_time = datetime.now()

        try:
            logger.info(
                f"POST {url} "
                f"(user_id={user_id[:8]}..., geo={profile.geo if profile else 'DEFAULT'}, "
                f"proxy={proxy_source})"
            )
            logger.info(f"Headers x-lang: {headers.get('x-lang')}, accept-language: {headers.get('accept-language')}")
            logger.debug(f"All headers: {headers}")
            logger.debug(f"Payload: {json.dumps(payload, ensure_ascii=False)}")

            # Создаём сессию с прокси если нужно
            timeout = aiohttp.ClientTimeout(total=self.timeout)

            response_obj = None

            if proxy_connector:
                # SOCKS5 прокси - используем специальный коннектор
                async with aiohttp.ClientSession(
                    connector=proxy_connector,
                    timeout=timeout
                ) as session:
                    async with session.post(url, json=payload, headers=headers) as response:
                        response_obj = await self._process_response(response, url, start_time)
            elif proxy_url and proxy_url.startswith('http'):
                # HTTP прокси - используем sync requests через asyncio.to_thread
                # aiohttp несовместим с SOAX HTTP прокси (таймаут при HTTPS tunneling)
                response_obj = await self._sync_post_via_proxy(
                    url, payload, headers, proxy_url, start_time
                )
            else:
                # Без прокси
                await self.connect()
                async with self.session.post(url, json=payload, headers=headers) as response:
                    response_obj = await self._process_response(response, url, start_time)

            # Проверяем нужен ли retry с логином (404 или 401)
            if response_obj.status_code in (404, 401) and not _retry_after_login and profile:
                logger.warning(
                    f"Получен {response_obj.status_code}, возможно токен истёк. "
                    f"Попытка логина для {profile.geo}..."
                )

                if await self._ensure_valid_token(profile):
                    logger.info("Токен обновлён, повторяем запрос...")
                    return await self._real_create_transaction(
                        payload, profile, _retry_after_login=True
                    )
                else:
                    logger.error("Не удалось обновить токен")

            return response_obj

        except aiohttp.ClientError as e:
            logger.error(f"HTTP ошибка: {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )
        except Exception as e:
            logger.error(f"Неожиданная ошибка: {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )

    async def _process_response(
        self,
        response: aiohttp.ClientResponse,
        url: str,
        start_time: datetime
    ) -> PaymentResponse:
        """Обработка ответа от API."""
        response_time = (datetime.now() - start_time).total_seconds() * 1000

        try:
            body = await response.json()
        except Exception:
            body = {"raw_response": await response.text()}

        logger.info(
            f"POST {url} -> {response.status} ({response_time:.0f}ms)"
        )
        logger.debug(f"Response: {json.dumps(body, ensure_ascii=False)}")

        return PaymentResponse(
            status_code=response.status,
            body=body,
            headers=dict(response.headers),
            response_time_ms=response_time,
            is_mock=False
        )

    async def _sync_post_via_proxy(
        self,
        url: str,
        payload: Dict[str, Any],
        headers: Dict[str, str],
        proxy_url: str,
        start_time: datetime
    ) -> PaymentResponse:
        """
        POST-запрос через HTTP прокси с использованием sync requests.

        aiohttp и httpx не поддерживают HTTPS tunneling через SOAX HTTP прокси
        (таймаут на Windows). Используем requests через asyncio.to_thread().

        Args:
            url: URL для запроса
            payload: JSON payload
            headers: HTTP заголовки
            proxy_url: URL HTTP прокси
            start_time: Время начала запроса (для расчёта response_time)

        Returns:
            PaymentResponse с результатом
        """
        proxies = {"http": proxy_url, "https": proxy_url}

        def _do_request():
            return sync_requests.post(
                url,
                json=payload,
                headers=headers,
                proxies=proxies,
                timeout=self.timeout
            )

        try:
            resp = await asyncio.to_thread(_do_request)
            response_time = (datetime.now() - start_time).total_seconds() * 1000

            try:
                body = resp.json()
            except Exception:
                body = {"raw_response": resp.text}

            logger.info(f"POST {url} -> {resp.status_code} ({response_time:.0f}ms)")
            logger.debug(f"Response: {json.dumps(body, ensure_ascii=False)}")

            return PaymentResponse(
                status_code=resp.status_code,
                body=body,
                headers=dict(resp.headers),
                response_time_ms=response_time,
                is_mock=False
            )
        except sync_requests.exceptions.RequestException as e:
            logger.error(f"HTTP ошибка (sync proxy): {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )

    async def create_transaction_raw(
        self,
        payload: Dict[str, Any],
        profile: Optional[UserProfile] = None
    ) -> PaymentResponse:
        """
        Создание транзакции с готовым payload (без автоматического формирования).

        Используется если payload уже сформирован вручную.

        Args:
            payload: Готовый payload для запроса
            profile: Опциональный профиль пользователя. Если не указан,
                     используется current_profile или дефолтный.

        Returns:
            PaymentResponse с результатом
        """
        # Используем переданный профиль, текущий или дефолтный
        use_profile = profile or self.current_profile
        return await self._real_create_transaction(payload, use_profile)

    # ==========================================
    # WITHDRAWAL METHODS
    # ==========================================

    async def create_withdrawal_request(
        self,
        amount: float,
        wallet_id: int,
        withdrawal_wallet_id: int,
        confirm: int = 0,
        profile: Optional[UserProfile] = None
    ) -> PaymentResponse:
        """
        Создание запроса на вывод средств через Valor API.

        Args:
            amount: Сумма вывода
            wallet_id: ID кошелька пользователя (user_wallets.id)
            withdrawal_wallet_id: ID withdrawal кошелька (withdrawal_wallets.id)
            confirm: Флаг подтверждения (0 - без подтверждения)
            profile: Профиль пользователя (user_id и token)

        Returns:
            PaymentResponse с результатом
        """
        payload = {
            "amount": amount,
            "wallet_id": wallet_id,
            "withdrawal_wallet_id": withdrawal_wallet_id,
            "confirm": confirm
        }

        return await self._real_create_withdrawal(payload, profile)

    async def _real_create_withdrawal(
        self,
        payload: Dict[str, Any],
        profile: Optional[UserProfile] = None
    ) -> PaymentResponse:
        """
        Реальный запрос на создание вывода к Valor API.

        Args:
            payload: Данные для создания вывода
            profile: Профиль пользователя (user_id и token)

        Returns:
            PaymentResponse с результатом
        """
        await self.connect()

        # Используем user_id из профиля или дефолтный
        user_id = profile.user_id if profile else self.default_user_id
        url = f"{self.base_url}/m-api/v1/userdatas/{user_id}/withdrawal-requests?append=success_create_message"

        # Получаем заголовки с токеном из профиля
        headers = self._get_withdrawal_headers(profile)

        start_time = datetime.now()

        try:
            logger.info(
                f"POST {url} "
                f"(user_id={user_id[:8]}..., geo={profile.geo if profile else 'DEFAULT'})"
            )
            logger.debug(f"Withdrawal Payload: {json.dumps(payload, ensure_ascii=False)}")

            async with self.session.post(url, json=payload, headers=headers) as response:
                response_time = (datetime.now() - start_time).total_seconds() * 1000

                try:
                    body = await response.json()
                except Exception:
                    body = {"raw_response": await response.text()}

                logger.info(
                    f"POST {url} -> {response.status} ({response_time:.0f}ms)"
                )
                logger.debug(f"Withdrawal Response: {json.dumps(body, ensure_ascii=False)}")

                return PaymentResponse(
                    status_code=response.status,
                    body=body,
                    headers=dict(response.headers),
                    response_time_ms=response_time,
                    is_mock=False
                )

        except aiohttp.ClientError as e:
            logger.error(f"HTTP ошибка при создании withdrawal: {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )
        except Exception as e:
            logger.error(f"Неожиданная ошибка при создании withdrawal: {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )

    async def update_transaction_status(
        self,
        user_id: str,
        transaction_id: int,
        new_status: str,
        profile: Optional[UserProfile] = None
    ) -> PaymentResponse:
        """
        Обновление статуса транзакции через PATCH /m-api/v1/userdatas/{uid}/transactions/{id}.

        Args:
            user_id: ID пользователя
            transaction_id: ID транзакции
            new_status: Новый статус (например 'declined')
            profile: Профиль пользователя для авторизации

        Returns:
            PaymentResponse с результатом
        """
        await self.connect()

        url = f"{self.base_url}/m-api/v1/userdatas/{user_id}/transactions/{transaction_id}"
        headers = self._get_withdrawal_headers(profile)
        payload = {"status": new_status}

        start_time = datetime.now()

        try:
            logger.info(
                f"PATCH {url} (status={new_status})"
            )
            logger.debug(f"Payload: {json.dumps(payload, ensure_ascii=False)}")

            async with self.session.patch(url, json=payload, headers=headers) as response:
                response_time = (datetime.now() - start_time).total_seconds() * 1000

                try:
                    body = await response.json()
                except Exception:
                    body = {"raw_response": await response.text()}

                logger.info(
                    f"PATCH {url} -> {response.status} ({response_time:.0f}ms)"
                )
                logger.debug(f"Response: {json.dumps(body, ensure_ascii=False)}")

                return PaymentResponse(
                    status_code=response.status,
                    body=body,
                    headers=dict(response.headers),
                    response_time_ms=response_time,
                    is_mock=False
                )

        except aiohttp.ClientError as e:
            logger.error(f"HTTP ошибка при обновлении транзакции {transaction_id}: {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )
        except Exception as e:
            logger.error(f"Неожиданная ошибка при обновлении транзакции {transaction_id}: {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )

    def _get_withdrawal_headers(self, profile: Optional[UserProfile] = None) -> Dict[str, str]:
        """
        Получение заголовков для withdrawal запросов Valor API.

        Args:
            profile: Профиль пользователя для получения токена.

        Returns:
            Словарь с заголовками для запроса
        """
        token = profile.token if profile else self.default_token
        origin = valor_api_config.default_origin

        return {
            "accept": "application/json, text/plain, */*",
            "accept-language": "ru",
            "authorization": f"Bearer {token}",
            "cache-control": "no-cache",
            "content-type": "application/json",
            "origin": origin,
            "origin-referer": f"{origin}/profile/payments/withdrawal",
            "priority": "u=1, i",
            "referer": f"{origin}/",
            "sec-ch-ua": '"Google Chrome";v="143", "Chromium";v="143", "Not A(Brand";v="24"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "cross-site",
            "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
            "x-device-time": datetime.now().strftime("%Y-%m-%dT%H:%M:%S+03:00"),
            "x-lang": valor_api_config.default_language,
            "x-screen-resolution": "2560x1440"
        }

    def build_withdrawal_payload(
        self,
        amount: float,
        wallet_id: int,
        withdrawal_wallet_id: int,
        confirm: int = 0
    ) -> Dict[str, Any]:
        """
        Формирование payload для создания вывода.

        Args:
            amount: Сумма вывода
            wallet_id: ID кошелька пользователя
            withdrawal_wallet_id: ID withdrawal кошелька
            confirm: Флаг подтверждения

        Returns:
            Готовый payload для запроса
        """
        return {
            "amount": amount,
            "wallet_id": wallet_id,
            "withdrawal_wallet_id": withdrawal_wallet_id,
            "confirm": confirm
        }

    # ==========================================
    # WITHDRAWAL WALLET METHODS
    # ==========================================

    async def create_withdrawal_wallet(
        self,
        name: str,
        merchant_id: int,
        method_id: int,
        fields_values: Dict[str, Any],
        status: str = "active",
        confirm: int = 0,
        profile: Optional[UserProfile] = None
    ) -> PaymentResponse:
        """
        Создание withdrawal wallet через Valor API.

        Этот метод создаёт кошелёк для вывода средств, который затем
        используется для создания заявки на вывод.

        Args:
            name: Название кошелька (например "PHP vibrapay_philippines Bank Transfer")
            merchant_id: ID мерчанта
            method_id: ID метода вывода (withdrawal_method_id)
            fields_values: Значения полей для вывода (реквизиты)
            status: Статус кошелька (по умолчанию "active")
            confirm: Флаг подтверждения (0 - без подтверждения)
            profile: Профиль пользователя (user_id и token)

        Returns:
            PaymentResponse с данными созданного withdrawal wallet,
            включая withdrawal_wallet_id в body['data']['id']
        """
        payload = {
            "name": name,
            "status": status,
            "merchant_id": merchant_id,
            "method_id": method_id,
            "fields_values": fields_values,
            "confirm": confirm
        }

        return await self._real_create_withdrawal_wallet(payload, profile)

    async def _real_create_withdrawal_wallet(
        self,
        payload: Dict[str, Any],
        profile: Optional[UserProfile] = None
    ) -> PaymentResponse:
        """
        Реальный запрос на создание withdrawal wallet к Valor API.

        Args:
            payload: Данные для создания withdrawal wallet
            profile: Профиль пользователя (user_id и token)

        Returns:
            PaymentResponse с результатом
        """
        await self.connect()

        # Используем user_id из профиля или дефолтный
        user_id = profile.user_id if profile else self.default_user_id
        url = f"{self.base_url}/m-api/v1/userdatas/{user_id}/withdrawal-wallets"

        # Получаем заголовки с токеном из профиля
        headers = self._get_withdrawal_headers(profile)

        start_time = datetime.now()

        try:
            logger.info(
                f"POST {url} "
                f"(user_id={user_id[:8]}..., merchant_id={payload.get('merchant_id')}, "
                f"method_id={payload.get('method_id')})"
            )
            logger.debug(f"Withdrawal Wallet Payload: {json.dumps(payload, ensure_ascii=False)}")

            async with self.session.post(url, json=payload, headers=headers) as response:
                response_time = (datetime.now() - start_time).total_seconds() * 1000

                try:
                    body = await response.json()
                except Exception:
                    body = {"raw_response": await response.text()}

                logger.info(
                    f"POST {url} -> {response.status} ({response_time:.0f}ms)"
                )
                logger.debug(f"Withdrawal Wallet Response: {json.dumps(body, ensure_ascii=False)}")

                return PaymentResponse(
                    status_code=response.status,
                    body=body,
                    headers=dict(response.headers),
                    response_time_ms=response_time,
                    is_mock=False
                )

        except aiohttp.ClientError as e:
            logger.error(f"HTTP ошибка при создании withdrawal wallet: {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )
        except Exception as e:
            logger.error(f"Неожиданная ошибка при создании withdrawal wallet: {e}")
            return PaymentResponse(
                status_code=0,
                body={},
                error=str(e),
                response_time_ms=(datetime.now() - start_time).total_seconds() * 1000,
                is_mock=False
            )

    def extract_withdrawal_wallet_id(self, response: PaymentResponse) -> Optional[int]:
        """
        Извлечение withdrawal_wallet_id из ответа create_withdrawal_wallet.

        Args:
            response: PaymentResponse от create_withdrawal_wallet

        Returns:
            withdrawal_wallet_id или None если не найден
        """
        if not response.is_success:
            return None

        body = response.body

        # Проверяем разные форматы ответа
        # Формат 1: {"data": {"id": 123, ...}}
        if 'data' in body and isinstance(body['data'], dict):
            return body['data'].get('id')

        # Формат 2: {"id": 123, ...}
        if 'id' in body:
            return body.get('id')

        # Формат 3: {"withdrawal_wallet_id": 123}
        if 'withdrawal_wallet_id' in body:
            return body.get('withdrawal_wallet_id')

        return None
