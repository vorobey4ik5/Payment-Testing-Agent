# models/payment_method.py
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, List
from datetime import datetime
from decimal import Decimal
import json


@dataclass
class PaymentMethod:
    """
    Модель платежного метода из фина БД

    Содержит данные из нескольких таблиц:
    - payment_methods: основные параметры (id, name, alias, enabled)
    - merchant_payment_method: fields для создания транзакции
    - limit_rules: лимиты (amount_min, amount_max)
    """

    id: int
    name: str
    alias: Optional[str] = None
    enabled: bool = True

    # Поля из merchant_payment_method
    fields: Optional[Dict[str, Any]] = field(default_factory=dict)
    default_fields: Optional[Dict[str, Any]] = field(default_factory=dict)
    merchant_id: Optional[int] = None

    # Поля из limit_rules
    amount_min: Optional[Decimal] = None
    amount_max: Optional[Decimal] = None
    currency: str = "USD"  # Дефолт для legacy, реальная валюта определяется из названия

    # Дополнительные поля для совместимости
    type: Optional[str] = None
    provider: Optional[str] = None
    test_mode: bool = True
    configuration: Dict[str, Any] = field(default_factory=dict)
    credentials: Dict[str, Any] = field(default_factory=dict)

    # Статистика из transaction_requests
    stats: Optional[Dict[str, Any]] = None

    @classmethod
    def from_db_row(cls, row: Dict) -> 'PaymentMethod':
        """Создание объекта из строки БД (таблица payment_methods)"""
        return cls(
            id=row['id'],
            name=row['name'],
            alias=row.get('alias'),
            enabled=row.get('enabled', True)
        )

    @classmethod
    def from_full_data(cls, data: Dict) -> 'PaymentMethod':
        """
        Создание объекта из полных данных (результат get_full_payment_method_data)

        Args:
            data: Словарь с ключами: method, fields, limits, stats
        """
        method_data = data.get('method', {})
        limits_data = data.get('limits') or {}
        fields_data = data.get('fields')
        default_fields_data = data.get('default_fields')
        merchant_pm = data.get('merchant_payment_method') or {}
        stats_data = data.get('stats')

        # Обработка JSON полей если они строки
        if fields_data and isinstance(fields_data, str):
            try:
                fields_data = json.loads(fields_data)
            except json.JSONDecodeError:
                fields_data = {}

        # Обработка default_fields
        if default_fields_data and isinstance(default_fields_data, str):
            try:
                default_fields_data = json.loads(default_fields_data)
            except json.JSONDecodeError:
                default_fields_data = {}

        name = method_data.get('name', '')

        # Валюта берется из limit_rules (currency_code)
        currency = limits_data.get('currency') if limits_data else None
        if not currency:
            raise ValueError(f"Currency not found in limit_rules for method {method_data.get('id')}")

        return cls(
            id=method_data.get('id'),
            name=name,
            alias=method_data.get('alias'),
            enabled=method_data.get('enabled', True),
            fields=fields_data or {},
            default_fields=default_fields_data or {},
            merchant_id=merchant_pm.get('merchant_id'),
            amount_min=Decimal(str(limits_data.get('amount_min'))) if limits_data.get('amount_min') else None,
            amount_max=Decimal(str(limits_data.get('amount_max'))) if limits_data.get('amount_max') else None,
            currency=currency,
            stats=stats_data
        )

    @property
    def is_active(self) -> bool:
        """Алиас для enabled для обратной совместимости"""
        return self.enabled

    @property
    def has_limits(self) -> bool:
        """Проверка наличия установленных лимитов"""
        return self.amount_min is not None or self.amount_max is not None

    @property
    def has_fields(self) -> bool:
        """Проверка наличия дополнительных полей для транзакции"""
        return bool(self.fields)

    @property
    def supported_currencies(self) -> List[str]:
        """Получение списка поддерживаемых валют"""
        config_currencies = self.configuration.get('supported_currencies', [])
        if config_currencies:
            return config_currencies
        return [self.currency]

    @property
    def has_card_data(self) -> bool:
        """Требует ли метод данные карты"""
        if self.type:
            return self.type in ['bank_card', 'credit_card', 'debit_card']
        # Проверяем по alias если type не задан
        if self.alias:
            return any(t in self.alias.lower() for t in ['card', 'visa', 'mastercard', 'mir'])
        return False

    @property
    def requires_3ds(self) -> bool:
        """Требует ли метод 3DS аутентификацию"""
        return self.configuration.get('require_3ds', False)

    @property
    def response_type(self) -> Optional[str]:
        """
        Тип ответа платежной системы (redirect, json, iframe и др.)

        Берётся из default_fields.responseType
        """
        if self.default_fields and isinstance(self.default_fields, dict):
            return self.default_fields.get('responseType')
        return None

    @property
    def geo(self) -> Optional[str]:
        """
        Определение гео по валюте или имени метода.

        Поддерживаемые гео:
        - PH (Филиппины) - PHP
        - SG (Сингапур) - SGD
        - IN (Индия) - INR
        - MY (Малайзия) - MYR
        - AR (Аргентина) - ARS
        - KR (Южная Корея) - KRW
        - JP (Япония) - JPY
        - VE (Венесуэла) - VES
        - BR (Бразилия) - BRL
        - BD (Бангладеш) - BDT
        - CO (Колумбия) - COP

        Returns:
            Код гео (PH, SG, IN, etc.) или None
        """
        # Маппинг валюты на гео (валюта берется из limit_rules)
        currency_to_geo = {
            'PHP': 'PH',  # Филиппины
            'SGD': 'SG',  # Сингапур
            'INR': 'IN',  # Индия
            'MYR': 'MY',  # Малайзия
            'ARS': 'AR',  # Аргентина
            'KRW': 'KR',  # Южная Корея
            'JPY': 'JP',  # Япония
            'VES': 'VE',  # Венесуэла
            'BRL': 'BR',  # Бразилия
            'BDT': 'BD',  # Бангладеш
            'COP': 'CO',  # Колумбия
            'XOF': 'CI',  # Кот-д'Ивуар (Франк КФА, Западная Африка)
            'EGP': 'EG',  # Египет
            'USD': 'US',  # США
            'EUR': 'EU',  # Европа
        }

        # Гео определяется по валюте из limit_rules
        return currency_to_geo.get(self.currency)

    def get_test_credentials(self) -> Dict[str, Any]:
        """Получение тестовых учетных данных"""
        test_creds = self.credentials.get('test', {})
        if not test_creds:
            test_creds = self.credentials.get('production', {})
        return test_creds

    def get_field_names(self) -> List[str]:
        """Получение списка имен полей для транзакции"""
        if not self.fields:
            return []
        if isinstance(self.fields, dict):
            return list(self.fields.keys())
        if isinstance(self.fields, list):
            return [f.get('name', f.get('key', '')) for f in self.fields if isinstance(f, dict)]
        return []

    def get_required_fields(self) -> List[Dict[str, Any]]:
        """Получение списка обязательных полей для транзакции"""
        if not self.fields:
            return []

        required = []
        if isinstance(self.fields, dict):
            for key, value in self.fields.items():
                if isinstance(value, dict) and value.get('required', False):
                    required.append({'name': key, **value})
        elif isinstance(self.fields, list):
            for f in self.fields:
                if isinstance(f, dict) and f.get('required', False):
                    required.append(f)
        return required

    def validate_amount(self, amount: Decimal) -> tuple[bool, Optional[str]]:
        """
        Валидация суммы транзакции по лимитам

        Returns:
            Tuple (is_valid, error_message)
        """
        if self.amount_min is not None and amount < self.amount_min:
            return False, f"Сумма {amount} меньше минимальной {self.amount_min}"
        if self.amount_max is not None and amount > self.amount_max:
            return False, f"Сумма {amount} больше максимальной {self.amount_max}"
        return True, None

    def to_dict(self) -> Dict[str, Any]:
        """Преобразование в словарь"""
        return {
            'id': self.id,
            'name': self.name,
            'alias': self.alias,
            'enabled': self.enabled,
            'fields': self.fields,
            'default_fields': self.default_fields,
            'merchant_id': self.merchant_id,
            'amount_min': float(self.amount_min) if self.amount_min else None,
            'amount_max': float(self.amount_max) if self.amount_max else None,
            'currency': self.currency,
            'type': self.type,
            'provider': self.provider,
            'test_mode': self.test_mode,
            'stats': self.stats
        }

    def is_ready_for_transaction(self) -> tuple[bool, List[str]]:
        """
        Проверка готовности метода для создания транзакции в Valor API.

        Returns:
            Tuple (is_ready, missing_fields)
        """
        missing = []

        if not self.id:
            missing.append('id (payment_method_id)')

        if not self.merchant_id:
            missing.append('merchant_id')

        return len(missing) == 0, missing

    def get_valor_meta(self) -> Dict[str, Any]:
        """
        Получение метаданных для Valor API payload.

        Returns:
            Словарь с payment_method_id и merchant_id
        """
        return {
            'payment_method_id': self.id,
            'merchant_id': self.merchant_id
        }

    def get_amount_for_test(self, scenario: str = 'standard') -> float:
        """
        Получение суммы для тестового сценария с учетом лимитов.

        Args:
            scenario: Тип сценария (minimum, standard, maximum)

        Returns:
            Сумма для транзакции
        """
        min_amt = float(self.amount_min) if self.amount_min else 10.0
        max_amt = float(self.amount_max) if self.amount_max else 10000.0

        if scenario == 'minimum':
            return min_amt
        elif scenario == 'maximum':
            return max_amt
        else:
            # Стандартная сумма - 10% от максимума, но не меньше минимума
            standard = max(min_amt, min(max_amt * 0.1, 100.0))
            return round(standard, 2)

    def validate_fields(self) -> Dict[str, Any]:
        """
        Валидация полей платежного метода.

        Проверяет:
        1. Для ВСЕХ полей - наличие label, placeholder, name, system_name
        2. Для полей phone, account_number, ifsc - наличие rules и/или mask

        Returns:
            Dict с результатами валидации:
            {
                'is_valid': bool,
                'total_fields': int,
                'errors': [{'field': str, 'missing': [str], 'message': str}],
                'warnings': [{'field': str, 'missing': [str], 'message': str}]
            }
        """
        errors = []
        warnings = []

        # Поля, требующие rules и/или mask
        FIELDS_REQUIRING_RULES_OR_MASK = {'phone', 'account_number', 'ifsc'}

        # Обязательные атрибуты для всех полей
        REQUIRED_ATTRIBUTES = {'label', 'placeholder', 'name', 'system_name'}

        if not self.fields:
            return {
                'is_valid': True,
                'total_fields': 0,
                'errors': [],
                'warnings': [{'field': None, 'missing': [], 'message': 'Поля не определены'}]
            }

        # Нормализуем fields в список
        fields_list = []
        if isinstance(self.fields, dict):
            for key, value in self.fields.items():
                if isinstance(value, dict):
                    field_data = {'name': key, **value}
                else:
                    field_data = {'name': key, 'value': value}
                fields_list.append(field_data)
        elif isinstance(self.fields, list):
            fields_list = self.fields
        else:
            return {
                'is_valid': False,
                'total_fields': 0,
                'errors': [{'field': None, 'missing': [], 'message': f'Неверный формат fields: {type(self.fields)}'}],
                'warnings': []
            }

        for field in fields_list:
            if not isinstance(field, dict):
                continue

            field_name = field.get('name') or field.get('key') or 'unknown'

            # 1. Проверка обязательных атрибутов для всех полей
            missing_required = []
            for attr in REQUIRED_ATTRIBUTES:
                if attr not in field or not field.get(attr):
                    missing_required.append(attr)

            if missing_required:
                errors.append({
                    'field': field_name,
                    'missing': missing_required,
                    'message': f"Поле '{field_name}' не содержит обязательные атрибуты: {', '.join(missing_required)}"
                })

            # 2. Проверка rules/mask для специальных полей
            if field_name in FIELDS_REQUIRING_RULES_OR_MASK:
                has_rules = 'rules' in field and field.get('rules')
                has_mask = 'mask' in field and field.get('mask')

                if not has_rules and not has_mask:
                    errors.append({
                        'field': field_name,
                        'missing': ['rules', 'mask'],
                        'message': f"Поле '{field_name}' должно иметь rules и/или mask"
                    })

        is_valid = len(errors) == 0

        return {
            'is_valid': is_valid,
            'total_fields': len(fields_list),
            'errors': errors,
            'warnings': warnings
        }