# generators/withdrawal_gen.py
from typing import Dict, Any, List, Optional
from datetime import datetime
from decimal import Decimal
import uuid
import random
import logging

from models.withdrawal_method import WithdrawalMethod

logger = logging.getLogger(__name__)


class WithdrawalTestScenario:
    """Тестовый сценарий для вывода средств"""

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


class WithdrawalGenerator:
    """Генератор тестовых сценариев для вывода средств"""

    # Стандартные тестовые суммы
    TEST_AMOUNTS = {
        "minimum": 1.0,
        "standard": 100.0,
        "medium": 1000.0,
        "large": 10000.0,
        "maximum": 100000.0
    }

    # Тестовые значения для полей по имени
    TEST_FIELD_VALUES = {
        # Банковские реквизиты
        'account_number': '1234567890',
        'account_holder': 'Test User',
        'bank': 'TEST_BANK',
        'bank_code': 'TESTBANK',
        'bank_name': 'Test Bank',
        'branch_code': '001',
        'swift': 'TESTSWFT',
        'iban': 'DE89370400440532013000',
        'routing_number': '021000021',

        # Филиппины
        'philippines_account_number': '1234567890',
        'philippines_account_holder': 'Test User PH',
        'philippines_vibrapay_bank': 'BDO',

        # Индия
        'india_account_number': '1234567890',
        'india_ifsc': 'SBIN0001234',
        'india_account_holder': 'Test User IN',

        # Бразилия
        'brazil_pix_key': 'test@example.com',
        'brazil_cpf': '12345678901',
        'brazil_account_holder': 'Test User BR',

        # Персональные данные
        'first_name': 'Test',
        'last_name': 'User',
        'full_name': 'Test User',
        'email': 'test@example.com',
        'phone': '+79001234567',
        'mobile': '+79001234567',

        # Адрес
        'address': 'Test Street 1',
        'city': 'Test City',
        'state': 'Test State',
        'country': 'PH',
        'zip': '12345',
        'postal_code': '12345',

        # Документы
        'document_number': '123456789',
        'id_number': '123456789',
        'passport': 'AB1234567',

        # Криптовалюта
        'wallet_address': '0x1234567890abcdef1234567890abcdef12345678',
        'crypto_address': 'bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh',

        # Карты
        'card_number': '4111111111111111',
        'card_holder': 'TEST HOLDER',
        'expiry': '12/25',
    }

    def __init__(self):
        pass

    def generate_fields_values(
        self,
        method: WithdrawalMethod,
        custom_values: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Генерация тестовых значений полей для создания withdrawal wallet.

        Анализирует поля метода вывода и генерирует тестовые значения
        на основе имен полей.

        Args:
            method: WithdrawalMethod с данными о полях
            custom_values: Пользовательские значения для переопределения

        Returns:
            Словарь с тестовыми значениями полей {field_name: value}
        """
        fields_values = {}

        if not method.fields:
            logger.warning(f"Метод {method.id} не имеет полей для генерации")
            return fields_values

        for field in method.fields:
            if not isinstance(field, dict):
                continue

            field_name = field.get('name') or field.get('key')
            if not field_name:
                continue

            # Генерируем значение для поля
            value = self._get_test_value_for_field(field_name, field)
            if value is not None:
                fields_values[field_name] = value

        # Перезаписываем кастомными значениями если переданы
        if custom_values:
            fields_values.update(custom_values)

        logger.info(f"Сгенерированы fields_values для метода {method.id}: {list(fields_values.keys())}")
        return fields_values

    def _get_test_value_for_field(
        self,
        field_name: str,
        field_config: Dict[str, Any]
    ) -> Any:
        """
        Получение тестового значения для конкретного поля.

        Args:
            field_name: Имя поля
            field_config: Конфигурация поля из БД

        Returns:
            Тестовое значение для поля
        """
        field_name_lower = field_name.lower()
        field_type = field_config.get('type', 'text').lower()

        # 1. Для select-полей — приоритетно выбираем из options
        if field_type == 'select':
            options = field_config.get('options') or field_config.get('values')
            if options and isinstance(options, list) and len(options) > 0:
                option = random.choice(options)
                if isinstance(option, dict):
                    value = option.get('value') or option.get('id') or option.get('code') or option.get('label')
                    logger.info(f"Поле '{field_name}' (select): выбрано значение '{value}' из {len(options)} опций")
                    return value
                logger.info(f"Поле '{field_name}' (select): выбрано значение '{option}' из {len(options)} опций")
                return option

        # 2. Точное совпадение по имени поля
        if field_name_lower in self.TEST_FIELD_VALUES:
            value = self.TEST_FIELD_VALUES[field_name_lower]
            return self._apply_length_rules(value, field_config)

        # 3. Частичное совпадение по имени поля
        for key, value in self.TEST_FIELD_VALUES.items():
            if key in field_name_lower or field_name_lower in key:
                return self._apply_length_rules(value, field_config)

        # 4. Если поле имеет options/values - выбираем случайное значение
        options = field_config.get('options') or field_config.get('values')
        if options and isinstance(options, list) and len(options) > 0:
            option = random.choice(options)
            if isinstance(option, dict):
                return option.get('value') or option.get('id') or option.get('code')
            return option

        # 5. По типу поля

        type_defaults = {
            'text': 'test',
            'string': 'test',
            'number': 1,
            'integer': 1,
            'email': 'test@example.com',
            'phone': '+79001234567',
            'select': 'default',
            'boolean': True,
        }

        return type_defaults.get(field_type, 'test')

    def _apply_length_rules(self, value: Any, field_config: Dict[str, Any]) -> Any:
        """
        Корректировка значения по правилам длины из rules/mask.

        Парсит rules (строка вида "min:10|max:13" или dict {"min": 10, "max": 13})
        и mask для определения требуемой длины. Дополняет или обрезает значение.

        Args:
            value: Исходное тестовое значение
            field_config: Конфигурация поля с rules/mask

        Returns:
            Значение, скорректированное по длине
        """
        if not isinstance(value, str):
            return value

        min_len = None
        max_len = None

        # Извлекаем ограничения из rules
        rules = field_config.get('rules')
        if rules:
            if isinstance(rules, str):
                # Формат "min:10|max:13" или "required|min:10|max:13"
                for part in rules.split('|'):
                    part = part.strip()
                    if part.startswith('min:'):
                        try:
                            min_len = int(part.split(':')[1])
                        except (ValueError, IndexError):
                            pass
                    elif part.startswith('max:'):
                        try:
                            max_len = int(part.split(':')[1])
                        except (ValueError, IndexError):
                            pass
            elif isinstance(rules, dict):
                min_len = rules.get('min')
                max_len = rules.get('max')
                if min_len is not None:
                    min_len = int(min_len)
                if max_len is not None:
                    max_len = int(max_len)

        # Извлекаем длину из mask (например "################" -> длина 16)
        if min_len is None and max_len is None:
            mask = field_config.get('mask')
            if mask and isinstance(mask, str):
                mask_len = sum(1 for c in mask if c == '#')
                if mask_len > 0:
                    min_len = mask_len
                    max_len = mask_len

        if min_len is None and max_len is None:
            return value

        # Корректируем длину значения
        # Базовый символ для дополнения — цифра (для account_number и подобных)
        pad_char = '0'

        if min_len and len(value) < min_len:
            value = value + pad_char * (min_len - len(value))
            logger.info(f"Значение дополнено до min длины {min_len}: '{value}'")

        if max_len and len(value) > max_len:
            value = value[:max_len]
            logger.info(f"Значение обрезано до max длины {max_len}: '{value}'")

        return value

    def build_withdrawal_wallet_name(self, method: WithdrawalMethod) -> str:
        """
        Формирование имени withdrawal wallet на основе метода.

        Args:
            method: WithdrawalMethod

        Returns:
            Название для withdrawal wallet
        """
        currency = method.currency or 'USD'
        method_name = method.name or f'Method {method.id}'

        # Формируем название по шаблону "{currency} {method_name}"
        return f"{currency} {method_name}"

    def generate_standard_scenarios(
        self,
        method: WithdrawalMethod,
    ) -> List[WithdrawalTestScenario]:
        """
        Генерация стандартных тестовых сценариев с учетом лимитов из БД.

        Генерирует 1 сценарий: вывод по минимальному лимиту.

        Использует amount_min из limit_rules.
        """
        scenarios = []
        currency = method.currency

        # Определяем суммы на основе лимитов метода
        min_amount = float(method.amount_min) if method.amount_min else self.TEST_AMOUNTS["minimum"]
        max_amount = float(method.amount_max) if method.amount_max else self.TEST_AMOUNTS["maximum"]

        logger.info(f"Лимиты для генерации withdrawal сценариев: min={min_amount}, max={max_amount}")

        # Вывод по минимальному лимиту
        scenarios.append(WithdrawalTestScenario(
            name="Тест минимального лимита вывода",
            amount=min_amount,
            currency=currency,
            scenario_type="success",
            expected_status="success",
            description=f"Проверка вывода по минимальному лимиту ({min_amount} {currency})"
        ))

        return scenarios

    def generate_edge_case_scenarios(
        self,
        method: WithdrawalMethod
    ) -> List[WithdrawalTestScenario]:
        """Генерация граничных тестовых сценариев для вывода"""
        scenarios = []
        currency = method.currency

        min_amount = float(method.amount_min) if method.amount_min else 1.0
        max_amount = float(method.amount_max) if method.amount_max else 100000.0

        # Сумма ниже минимума
        scenarios.append(WithdrawalTestScenario(
            name="Сумма ниже минимума",
            amount=max(0.01, min_amount - 1),
            currency=currency,
            scenario_type="error",
            expected_status="failed",
            description="Проверка валидации минимальной суммы"
        ))

        # Сумма выше максимума
        scenarios.append(WithdrawalTestScenario(
            name="Сумма выше максимума",
            amount=max_amount + 1000,
            currency=currency,
            scenario_type="error",
            expected_status="failed",
            description="Проверка валидации максимальной суммы"
        ))

        # Нулевая сумма
        scenarios.append(WithdrawalTestScenario(
            name="Нулевая сумма",
            amount=0.0,
            currency=currency,
            scenario_type="error",
            expected_status="failed",
            description="Проверка валидации нулевой суммы"
        ))

        # Отрицательная сумма
        scenarios.append(WithdrawalTestScenario(
            name="Отрицательная сумма",
            amount=-100.0,
            currency=currency,
            scenario_type="error",
            expected_status="failed",
            description="Проверка валидации отрицательной суммы"
        ))

        return scenarios

    def build_withdrawal_payload(
        self,
        amount: float,
        wallet_id: int,
        withdrawal_wallet_id: int,
        confirm: int = 0
    ) -> Dict[str, Any]:
        """
        Формирование payload для создания запроса на вывод.

        Args:
            amount: Сумма вывода
            wallet_id: ID кошелька пользователя (user_wallets.id)
            withdrawal_wallet_id: ID withdrawal кошелька (withdrawal_wallets.id)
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

    def generate_batch_payloads(
        self,
        method: WithdrawalMethod,
        wallet_id: int,
        withdrawal_wallet_id: int,
        count: int = 2
    ) -> List[Dict[str, Any]]:
        """
        Генерация пакета payload для тестирования вывода.

        Args:
            method: WithdrawalMethod с данными из БД
            wallet_id: ID кошелька пользователя
            withdrawal_wallet_id: ID withdrawal кошелька
            count: Количество payload для генерации

        Returns:
            Список payload для запросов
        """
        scenarios = self.generate_standard_scenarios(method)
        payloads = []

        for scenario in scenarios:
            payload = self.build_withdrawal_payload(
                amount=scenario.amount,
                wallet_id=wallet_id,
                withdrawal_wallet_id=withdrawal_wallet_id,
                confirm=0
            )
            payload['_scenario'] = {
                'name': scenario.name,
                'description': scenario.description,
                'expected_status': scenario.expected_status
            }
            payloads.append(payload)

        logger.info(f"Сгенерировано {len(payloads)} withdrawal payload для метода {method.id}")
        return payloads
