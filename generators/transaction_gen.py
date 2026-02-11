# generators/transaction_gen.py
from typing import Dict, Any, List, Optional
from datetime import datetime
from decimal import Decimal
import uuid
import random
import logging

from models.payment_method import PaymentMethod
from generators.template_manager import TemplateManager
from config.settings import valor_api_config

logger = logging.getLogger(__name__)


class TestScenario:
    """Тестовый сценарий"""
    def __init__(
        self,
        name: str,
        amount: float,
        currency: str,
        scenario_type: str,
        expected_status: str,
        description: str = "",
        extra_params: Optional[Dict[str, Any]] = None
    ):
        self.name = name
        self.amount = amount
        self.currency = currency
        self.scenario_type = scenario_type  # success, error, insufficient_funds, etc.
        self.expected_status = expected_status  # success, failed, pending
        self.description = description
        self.extra_params = extra_params or {}


class TransactionGenerator:
    """Генератор тел запросов для платежных транзакций"""

    # Стандартные тестовые суммы
    TEST_AMOUNTS = {
        "minimum": 1.0,
        "standard": 100.0,
        "medium": 1000.0,
        "large": 10000.0,
        "maximum": 100000.0
    }

    def __init__(self, template_manager: Optional[TemplateManager] = None):
        self.template_manager = template_manager or TemplateManager()

    def generate(
        self,
        method: PaymentMethod,
        scenario: TestScenario
    ) -> Dict[str, Any]:
        """Генерация тела запроса для одного сценария"""
        # Создаем базовый запрос из шаблона
        request = self.template_manager.create_request(
            method_type=method.type,
            amount=scenario.amount,
            currency=scenario.currency,
            scenario=scenario.scenario_type,
            extra_params=scenario.extra_params
        )

        if not request:
            # Fallback на базовый шаблон
            request = self._create_fallback_request(method, scenario)

        # Добавляем метаданные
        request["metadata"] = {
            **request.get("metadata", {}),
            "test_scenario": scenario.name,
            "payment_method_id": method.id,
            "generated_at": datetime.now().isoformat(),
            "request_id": str(uuid.uuid4())
        }

        # Добавляем конфигурацию метода если есть
        if method.configuration:
            if method.configuration.get("require_3ds"):
                request["require_3ds"] = True
            if method.configuration.get("capture_method"):
                request["capture_method"] = method.configuration["capture_method"]

        # Добавляем credentials если нужно
        test_credentials = method.get_test_credentials()
        if test_credentials:
            request["credentials"] = test_credentials

        return request

    def generate_batch(
        self,
        method: PaymentMethod,
        count: int = 5
    ) -> List[Dict[str, Any]]:
        """Генерация пакета запросов для разных сценариев"""
        scenarios = self.generate_standard_scenarios(method, count)
        return [self.generate(method, scenario) for scenario in scenarios]

    def generate_standard_scenarios(
        self,
        method: PaymentMethod,
        count: int = 2
    ) -> List[TestScenario]:
        """
        Генерация стандартных тестовых сценариев с учетом лимитов из БД.

        Генерирует 2 сценария:
        1. Транзакция по минимальному лимиту
        2. Транзакция по максимальному лимиту

        Использует amount_min и amount_max из limit_rules.
        """
        scenarios = []
        currency = method.currency

        # Определяем суммы на основе лимитов метода
        min_amount = float(method.amount_min) if method.amount_min else self.TEST_AMOUNTS["minimum"]
        max_amount = float(method.amount_max) if method.amount_max else self.TEST_AMOUNTS["maximum"]

        logger.info(f"Лимиты для генерации сценариев: min={min_amount}, max={max_amount}")

        # 1. Транзакция по минимальному лимиту
        scenarios.append(TestScenario(
            name="Тест минимального лимита",
            amount=min_amount,
            currency=currency,
            scenario_type="success",
            expected_status="success",
            description=f"Проверка транзакции по минимальному лимиту ({min_amount} {currency})"
        ))

        # 2. Транзакция по максимальному лимиту
        scenarios.append(TestScenario(
            name="Тест максимального лимита",
            amount=max_amount,
            currency=currency,
            scenario_type="success",
            expected_status="success",
            description=f"Проверка транзакции по максимальному лимиту ({max_amount} {currency})"
        ))

        # Ограничиваем количество сценариев
        return scenarios[:count]

    def generate_edge_case_scenarios(
        self,
        method: PaymentMethod
    ) -> List[TestScenario]:
        """Генерация граничных тестовых сценариев"""
        scenarios = []
        currency = method.currency

        # Граничные случаи для сумм
        scenarios.append(TestScenario(
            name="Сумма с копейками",
            amount=99.99,
            currency=currency,
            scenario_type="success",
            expected_status="success",
            description="Проверка округления"
        ))

        scenarios.append(TestScenario(
            name="Нулевая сумма",
            amount=0.0,
            currency=currency,
            scenario_type="error",
            expected_status="failed",
            description="Проверка валидации нулевой суммы"
        ))

        scenarios.append(TestScenario(
            name="Отрицательная сумма",
            amount=-100.0,
            currency=currency,
            scenario_type="error",
            expected_status="failed",
            description="Проверка валидации отрицательной суммы"
        ))

        return scenarios

    def _create_fallback_request(
        self,
        method: PaymentMethod,
        scenario: TestScenario
    ) -> Dict[str, Any]:
        """Создание базового запроса без шаблона"""
        return {
            "payment_method_type": method.type,
            "payment_method_id": method.id,
            "amount": scenario.amount,
            "currency": scenario.currency,
            "test_mode": method.test_mode,
            "customer": {
                "email": "test@example.com",
                "phone": "+79001234567"
            },
            "description": f"Test: {scenario.name}",
            "metadata": {}
        }

    def generate_from_db_config(
        self,
        method: PaymentMethod,
        scenario_type: str = "success"
    ) -> Dict[str, Any]:
        """
        Генерация запроса на основе лимитов из БД (таблица limit_rules)

        Использует amount_min и amount_max из модели PaymentMethod
        """
        # Получаем лимиты из модели (загружены из limit_rules)
        min_amount = float(method.amount_min) if method.amount_min else 1.0
        max_amount = float(method.amount_max) if method.amount_max else 100000.0

        # Выбираем сумму в зависимости от сценария
        if scenario_type == "minimum":
            amount = min_amount
        elif scenario_type == "maximum":
            amount = max_amount
        else:
            amount = random.uniform(min_amount, min(max_amount, 1000.0))

        scenario = TestScenario(
            name=f"DB Config: {scenario_type}",
            amount=round(amount, 2),
            currency=method.currency,
            scenario_type=scenario_type,
            expected_status="success" if scenario_type in ["success", "minimum", "maximum"] else "failed"
        )

        return self.generate(method, scenario)

    def generate_valor_payload(
        self,
        method: PaymentMethod,
        amount: Optional[float] = None,
        currency: Optional[str] = None,
        is_mobile: bool = False,
        custom_payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Генерация payload для Valor API на основе данных из БД фина.

        Формат соответствует требованиям Valor.bet:
        {
            "amount": 15,
            "currency": "EUR",
            "type": "payment",
            "is_mobile": false,
            "meta": {
                "return_url": "...",
                "payment_method_id": 506,
                "merchant_id": 235,
                "payload": {
                    "first_name": "test",
                    "last_name": "test",
                    "phone": "+...",
                    "amount": 15,
                    "hosted": false
                }
            }
        }

        Args:
            method: PaymentMethod с данными из БД (id, merchant_id, fields, limits)
            amount: Сумма транзакции (если не указана - берется из лимитов)
            currency: Валюта (если не указана - из метода)
            is_mobile: Мобильное устройство
            custom_payload: Дополнительные поля для внутреннего payload

        Returns:
            Готовый payload для запроса к Valor API
        """
        # Определяем сумму
        if amount is None:
            min_amount = float(method.amount_min) if method.amount_min else 10.0
            max_amount = float(method.amount_max) if method.amount_max else 1000.0
            amount = round(random.uniform(min_amount, min(max_amount, 100.0)), 2)

        # Генерируем return_url с timestamp
        timestamp = int(datetime.now().timestamp() * 1000)
        return_url = f"{valor_api_config.default_return_url}?d={timestamp}"

        # Формируем внутренний payload на основе fields
        inner_payload = self._build_valor_inner_payload(method, amount, custom_payload)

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

        logger.info(
            f"Сгенерирован Valor payload для метода {method.id} ({method.name}): "
            f"amount={amount}, currency={currency or method.currency}"
        )

        return payload

    def _build_valor_inner_payload(
        self,
        method: PaymentMethod,
        amount: float,
        custom_payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Формирование внутреннего payload для Valor API.

        Использует fields из merchant_payment_method для определения
        необходимых полей и генерирует тестовые значения.
        """
        inner_payload = {
            "amount": amount,
            "hosted": False
        }

        # Обрабатываем fields из метода
        if method.fields:
            fields = method.fields

            if isinstance(fields, list):
                for field in fields:
                    if isinstance(field, dict):
                        # internal_name используется для API payload (например "phone"),
                        # name - UI-имя поля (например "ivory_coast_phone")
                        field_name = field.get('internal_name') or field.get('name') or field.get('key')
                        if field_name:
                            inner_payload[field_name] = self._get_test_value(field_name, field)

            elif isinstance(fields, dict):
                for field_name, field_config in fields.items():
                    if isinstance(field_config, dict):
                        inner_payload[field_name] = self._get_test_value(field_name, field_config)
                    else:
                        inner_payload[field_name] = field_config

        # Добавляем стандартные поля если их нет
        default_fields = {
            'first_name': 'Test',
            'last_name': 'User'
        }
        for key, value in default_fields.items():
            if key not in inner_payload:
                inner_payload[key] = value

        # Применяем кастомные значения
        if custom_payload:
            inner_payload.update(custom_payload)

        return inner_payload

    def _get_test_value(self, field_name: str, field_config: Dict[str, Any]) -> Any:
        """
        Получение тестового значения для поля.

        Args:
            field_name: Имя поля
            field_config: Конфигурация поля (может содержать type, required и др.)

        Returns:
            Тестовое значение для поля
        """
        name_lower = field_name.lower()
        field_type = field_config.get('type', 'string').lower() if isinstance(field_config, dict) else 'string'

        # Словарь тестовых значений по имени поля
        test_values_by_name = {
            'first_name': 'Test',
            'last_name': 'User',
            'name': 'Test User',
            'phone': '+79001234567',
            'email': 'test@example.com',
            'card_number': '4111111111111111',
            'card': '4111111111111111',
            'holder': 'TEST HOLDER',
            'card_holder': 'TEST HOLDER',
            'expiry': '12/25',
            'expiry_month': '12',
            'expiry_year': '2025',
            'exp_month': '12',
            'exp_year': '2025',
            'cvv': '123',
            'cvc': '123',
            'cvv2': '123',
            'account': '40817810099910004312',
            'account_number': '40817810099910004312',
            'bik': '044525225',
            'bic': '044525225',
            'inn': '7707083893',
            'kpp': '770701001',
            'wallet': '410011234567890',
            'wallet_id': '410011234567890',
            'address': 'Test Street 1',
            'street': 'Test Street 1',
            'city': 'Moscow',
            'country': 'RU',
            'country_code': 'RU',
            'zip': '101000',
            'postal_code': '101000',
            'postcode': '101000',
            'birth_date': '1990-01-01',
            'date_of_birth': '1990-01-01',
            'document': '1234567890',
            'passport': '1234567890',
            'document_number': '1234567890'
        }

        # Ищем по полному совпадению
        if name_lower in test_values_by_name:
            return test_values_by_name[name_lower]

        # Ищем по частичному совпадению
        for key, value in test_values_by_name.items():
            if key in name_lower or name_lower in key:
                return value

        # Значения по типу поля
        type_values = {
            'string': 'test',
            'text': 'test text',
            'number': 100,
            'integer': 100,
            'int': 100,
            'float': 100.0,
            'decimal': 100.0,
            'boolean': True,
            'bool': True,
            'phone': '+79001234567',
            'tel': '+79001234567',
            'email': 'test@example.com',
            'date': '2025-01-01',
            'datetime': datetime.now().isoformat()
        }

        return type_values.get(field_type, 'test')

    def generate_valor_batch(
        self,
        method: PaymentMethod,
        count: int = 5,
        amount_range: Optional[tuple] = None
    ) -> List[Dict[str, Any]]:
        """
        Генерация пакета Valor payload для тестирования.

        Args:
            method: PaymentMethod с данными из БД
            count: Количество payload для генерации
            amount_range: Диапазон сумм (min, max), если не указан - из лимитов

        Returns:
            Список payload для запросов
        """
        payloads = []

        # Определяем диапазон сумм
        if amount_range:
            min_amount, max_amount = amount_range
        else:
            min_amount = float(method.amount_min) if method.amount_min else 10.0
            max_amount = float(method.amount_max) if method.amount_max else 1000.0

        for i in range(count):
            # Генерируем разные суммы
            if i == 0:
                amount = min_amount  # Минимальная сумма
            elif i == count - 1:
                amount = min(max_amount, 10000.0)  # Максимальная сумма
            else:
                amount = round(random.uniform(min_amount, min(max_amount, 500.0)), 2)

            payload = self.generate_valor_payload(
                method=method,
                amount=amount,
                currency=method.currency
            )
            payloads.append(payload)

        logger.info(f"Сгенерировано {len(payloads)} Valor payload для метода {method.id}")
        return payloads
