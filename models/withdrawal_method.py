# models/withdrawal_method.py
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, List
from datetime import datetime
from decimal import Decimal
import json


@dataclass
class WithdrawalMethod:
    """
    Модель метода вывода средств из фин БД

    Содержит данные из нескольких таблиц:
    - withdrawal_methods: основные параметры (id, name, alias, enabled)
    - merchant_withdrawal_method: связь с мерчантом, fields, default_fields
    - field_merchant_withdrawal_method + fields: поля для формы вывода
    - limit_rules: лимиты (amount_min, amount_max)
    """

    id: int
    name: str
    alias: Optional[str] = None
    enabled: bool = True

    # Поля из merchant_withdrawal_method
    merchant_withdrawal_method_id: Optional[int] = None  # mwm_id
    merchant_id: Optional[int] = None
    merchant_name: Optional[str] = None
    fee: Optional[float] = None
    plus_amount: Optional[float] = None

    # Поля формы (из field_merchant_withdrawal_method + fields)
    fields: Optional[List[Dict[str, Any]]] = field(default_factory=list)
    default_fields: Optional[Dict[str, Any]] = field(default_factory=dict)

    # Поля из limit_rules
    amount_min: Optional[Decimal] = None
    amount_max: Optional[Decimal] = None
    currency: str = "USD"
    country_code: Optional[str] = None

    # Статистика
    stats: Optional[Dict[str, Any]] = None

    @classmethod
    def from_db_row(cls, row: Dict) -> 'WithdrawalMethod':
        """Создание объекта из строки БД (таблица withdrawal_methods)"""
        return cls(
            id=row['id'],
            name=row['name'],
            alias=row.get('alias'),
            enabled=row.get('enabled', True)
        )

    @classmethod
    def from_full_data(cls, data: Dict) -> 'WithdrawalMethod':
        """
        Создание объекта из полных данных (результат get_full_withdrawal_method_data)

        Args:
            data: Словарь с ключами: method, merchant_withdrawal_method, fields, limits, stats
        """
        method_data = data.get('method', {})
        mwm_data = data.get('merchant_withdrawal_method') or {}
        fields_data = data.get('fields') or []
        limits_data = data.get('limits') or {}
        stats_data = data.get('stats')

        # Обработка JSON полей если они строки
        if isinstance(fields_data, str):
            try:
                fields_data = json.loads(fields_data)
            except json.JSONDecodeError:
                fields_data = []

        # Валюта берется из limit_rules (currency_code)
        currency = limits_data.get('currency_code') if limits_data else None
        if not currency:
            # Пытаемся определить валюту из названия метода
            currency = cls._detect_currency_from_name(method_data.get('name', ''))

        return cls(
            id=method_data.get('id'),
            name=method_data.get('name', ''),
            alias=method_data.get('alias'),
            enabled=method_data.get('enabled', True),
            merchant_withdrawal_method_id=mwm_data.get('id'),
            merchant_id=mwm_data.get('merchant_id'),
            merchant_name=mwm_data.get('merchant_name'),
            fee=mwm_data.get('fee'),
            plus_amount=mwm_data.get('plus_amount'),
            fields=fields_data if isinstance(fields_data, list) else [],
            default_fields=mwm_data.get('default_fields') or {},
            amount_min=Decimal(str(limits_data.get('amount_min'))) if limits_data.get('amount_min') else None,
            amount_max=Decimal(str(limits_data.get('amount_max'))) if limits_data.get('amount_max') else None,
            currency=currency or 'USD',
            country_code=limits_data.get('country_code'),
            stats=stats_data
        )

    @staticmethod
    def _detect_currency_from_name(name: str) -> Optional[str]:
        """Попытка определить валюту из названия метода"""
        name_upper = name.upper()
        currencies = ['PHP', 'SGD', 'INR', 'MYR', 'ARS', 'KRW', 'JPY', 'VES', 'BRL', 'BDT', 'COP', 'USD', 'EUR', 'NGN', 'KES', 'TZS', 'ZMW', 'XOF']
        for curr in currencies:
            if curr in name_upper:
                return curr
        return None

    @property
    def is_active(self) -> bool:
        """Алиас для enabled"""
        return self.enabled

    @property
    def has_limits(self) -> bool:
        """Проверка наличия установленных лимитов"""
        return self.amount_min is not None or self.amount_max is not None

    @property
    def has_fields(self) -> bool:
        """Проверка наличия дополнительных полей для вывода"""
        return bool(self.fields)

    @property
    def geo(self) -> Optional[str]:
        """
        Определение гео по валюте или имени метода.
        """
        currency_to_geo = {
            'PHP': 'PH',
            'SGD': 'SG',
            'INR': 'IN',
            'MYR': 'MY',
            'ARS': 'AR',
            'KRW': 'KR',
            'JPY': 'JP',
            'VES': 'VE',
            'BRL': 'BR',
            'BDT': 'BD',
            'COP': 'CO',
            'USD': 'US',
            'EUR': 'EU',
            'NGN': 'NG',
            'KES': 'KE',
            'TZS': 'TZ',
            'ZMW': 'ZM',
            'XOF': 'CI',
        }
        return currency_to_geo.get(self.currency)

    def get_field_names(self) -> List[str]:
        """Получение списка имен полей для формы вывода"""
        if not self.fields:
            return []
        return [f.get('name', '') for f in self.fields if isinstance(f, dict)]

    def get_required_fields(self) -> List[Dict[str, Any]]:
        """Получение списка обязательных полей"""
        if not self.fields:
            return []

        required = []
        for f in self.fields:
            if isinstance(f, dict):
                rules = f.get('rules', {})
                if isinstance(rules, dict) and rules.get('required'):
                    required.append(f)
                elif isinstance(rules, str):
                    try:
                        rules_dict = json.loads(rules)
                        if rules_dict.get('required'):
                            required.append(f)
                    except (json.JSONDecodeError, ValueError):
                        pass
        return required

    def validate_amount(self, amount: Decimal) -> tuple[bool, Optional[str]]:
        """
        Валидация суммы вывода по лимитам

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
            'merchant_withdrawal_method_id': self.merchant_withdrawal_method_id,
            'merchant_id': self.merchant_id,
            'merchant_name': self.merchant_name,
            'fee': self.fee,
            'plus_amount': self.plus_amount,
            'fields': self.fields,
            'default_fields': self.default_fields,
            'amount_min': float(self.amount_min) if self.amount_min else None,
            'amount_max': float(self.amount_max) if self.amount_max else None,
            'currency': self.currency,
            'country_code': self.country_code,
            'geo': self.geo,
            'stats': self.stats
        }

    def is_ready_for_withdrawal(self) -> tuple[bool, List[str]]:
        """
        Проверка готовности метода для создания запроса на вывод.

        Returns:
            Tuple (is_ready, missing_fields)
        """
        missing = []

        if not self.id:
            missing.append('id (withdrawal_method_id)')

        if not self.merchant_withdrawal_method_id:
            missing.append('merchant_withdrawal_method_id')

        if not self.merchant_id:
            missing.append('merchant_id')

        return len(missing) == 0, missing

    def get_amount_for_test(self, scenario: str = 'standard') -> float:
        """
        Получение суммы для тестового сценария с учетом лимитов.

        Args:
            scenario: Тип сценария (minimum, standard, maximum)

        Returns:
            Сумма для вывода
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
        Валидация полей метода вывода.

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

        # Обязательные атрибуты для всех полей
        REQUIRED_ATTRIBUTES = {'label', 'placeholder', 'name', 'system_name'}

        # Поля, требующие rules и/или mask
        FIELDS_REQUIRING_RULES_OR_MASK = {'phone', 'account_number', 'ifsc'}

        if not self.fields:
            return {
                'is_valid': True,
                'total_fields': 0,
                'errors': [],
                'warnings': [{'field': None, 'missing': [], 'message': 'Поля не определены'}]
            }

        for field in self.fields:
            if not isinstance(field, dict):
                continue

            field_name = field.get('name') or 'unknown'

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

        return {
            'is_valid': len(errors) == 0,
            'total_fields': len(self.fields),
            'errors': errors,
            'warnings': warnings
        }


@dataclass
class WithdrawalWallet:
    """Модель кошелька пользователя для вывода средств"""

    id: int
    user_id: int
    merchant_withdrawal_method_id: int
    data: Dict[str, Any] = field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @classmethod
    def from_db_row(cls, row: Dict) -> 'WithdrawalWallet':
        """Создание объекта из строки БД"""
        data = row.get('data', {})
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except (json.JSONDecodeError, ValueError):
                data = {}

        return cls(
            id=row['id'],
            user_id=row['user_id'],
            merchant_withdrawal_method_id=row['merchant_withdrawal_method_id'],
            data=data,
            created_at=row.get('created_at'),
            updated_at=row.get('updated_at')
        )

    def to_dict(self) -> Dict[str, Any]:
        """Преобразование в словарь"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'merchant_withdrawal_method_id': self.merchant_withdrawal_method_id,
            'data': self.data,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }
