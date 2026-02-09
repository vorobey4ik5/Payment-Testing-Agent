# generators/template_manager.py
from typing import Dict, Any, Optional, List
from copy import deepcopy
import json
import logging

logger = logging.getLogger(__name__)


class TemplateManager:
    """Менеджер JSON-шаблонов для платежных запросов"""

    # Базовые шаблоны для разных типов платежных методов
    TEMPLATES = {
        "bank_card": {
            "payment_method_type": "bank_card",
            "amount": 0,
            "currency": "RUB",
            "card_data": {
                "number": "",
                "expiry_month": "",
                "expiry_year": "",
                "cvv": "",
                "holder_name": ""
            },
            "customer": {
                "email": "test@example.com",
                "phone": "+79001234567"
            },
            "metadata": {},
            "return_url": "https://example.com/return",
            "description": "Test payment"
        },
        "ewallet": {
            "payment_method_type": "ewallet",
            "amount": 0,
            "currency": "RUB",
            "wallet_data": {
                "wallet_id": "",
                "phone": "",
                "account_type": "personal"
            },
            "customer": {
                "email": "test@example.com",
                "phone": "+79001234567"
            },
            "metadata": {},
            "return_url": "https://example.com/return",
            "description": "Test payment"
        },
        "crypto": {
            "payment_method_type": "crypto",
            "amount": 0,
            "currency": "USDT",
            "crypto_data": {
                "network": "TRC20",
                "address": ""
            },
            "customer": {
                "email": "test@example.com"
            },
            "metadata": {},
            "return_url": "https://example.com/return",
            "description": "Test crypto payment"
        },
        "bank_transfer": {
            "payment_method_type": "bank_transfer",
            "amount": 0,
            "currency": "RUB",
            "bank_data": {
                "account_number": "",
                "bik": "",
                "inn": "",
                "recipient_name": ""
            },
            "customer": {
                "email": "test@example.com",
                "phone": "+79001234567"
            },
            "metadata": {},
            "description": "Test bank transfer"
        },
        "sbp": {
            "payment_method_type": "sbp",
            "amount": 0,
            "currency": "RUB",
            "sbp_data": {
                "phone": "",
                "bank_id": ""
            },
            "customer": {
                "email": "test@example.com",
                "phone": "+79001234567"
            },
            "metadata": {},
            "return_url": "https://example.com/return",
            "description": "Test SBP payment"
        }
    }

    # Тестовые данные для разных типов
    TEST_DATA = {
        "bank_card": {
            "success": {
                "number": "4111111111111111",
                "expiry_month": "12",
                "expiry_year": "2025",
                "cvv": "123",
                "holder_name": "TEST CARD HOLDER"
            },
            "error": {
                "number": "4000000000000002",
                "expiry_month": "12",
                "expiry_year": "2025",
                "cvv": "123",
                "holder_name": "TEST DECLINE"
            },
            "insufficient_funds": {
                "number": "4000000000009995",
                "expiry_month": "12",
                "expiry_year": "2025",
                "cvv": "123",
                "holder_name": "TEST NO FUNDS"
            },
            "expired": {
                "number": "4000000000000069",
                "expiry_month": "01",
                "expiry_year": "2020",
                "cvv": "123",
                "holder_name": "TEST EXPIRED"
            }
        },
        "ewallet": {
            "success": {
                "wallet_id": "410011234567890",
                "phone": "+79001234567",
                "account_type": "personal"
            },
            "error": {
                "wallet_id": "410000000000001",
                "phone": "+79000000000",
                "account_type": "personal"
            }
        },
        "crypto": {
            "success": {
                "network": "TRC20",
                "address": "TJYeasypLqD2jBPBbXMsD4RSTrKqvQz7Eb"
            },
            "error": {
                "network": "TRC20",
                "address": "invalid_address"
            }
        },
        "sbp": {
            "success": {
                "phone": "+79001234567",
                "bank_id": "100000000001"
            },
            "error": {
                "phone": "+79000000000",
                "bank_id": "invalid_bank"
            }
        }
    }

    def __init__(self, custom_templates: Optional[Dict[str, Dict]] = None):
        """Инициализация с возможностью кастомных шаблонов"""
        self.templates = deepcopy(self.TEMPLATES)
        if custom_templates:
            self.templates.update(custom_templates)

    def get_template(self, method_type: str) -> Optional[Dict[str, Any]]:
        """Получение шаблона по типу платежного метода"""
        template = self.templates.get(method_type)
        if template:
            return deepcopy(template)
        logger.warning(f"Шаблон для типа '{method_type}' не найден")
        return None

    def get_test_data(self, method_type: str, scenario: str = "success") -> Optional[Dict[str, Any]]:
        """Получение тестовых данных для типа метода и сценария"""
        type_data = self.TEST_DATA.get(method_type, {})
        return deepcopy(type_data.get(scenario, type_data.get("success")))

    def fill_template(
        self,
        template: Dict[str, Any],
        params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Заполнение шаблона параметрами"""
        result = deepcopy(template)
        self._deep_update(result, params)
        return result

    def _deep_update(self, base: Dict, updates: Dict) -> None:
        """Рекурсивное обновление словаря"""
        for key, value in updates.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._deep_update(base[key], value)
            else:
                base[key] = value

    def create_request(
        self,
        method_type: str,
        amount: float,
        currency: str = "RUB",
        scenario: str = "success",
        extra_params: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        """Создание готового запроса для платежного API"""
        template = self.get_template(method_type)
        if not template:
            return None

        # Базовые параметры
        params = {
            "amount": amount,
            "currency": currency
        }

        # Добавляем тестовые данные в зависимости от типа
        test_data = self.get_test_data(method_type, scenario)
        if test_data:
            data_key = self._get_data_key(method_type)
            if data_key:
                params[data_key] = test_data

        # Добавляем дополнительные параметры
        if extra_params:
            params.update(extra_params)

        return self.fill_template(template, params)

    def _get_data_key(self, method_type: str) -> Optional[str]:
        """Получение ключа для данных платежа по типу метода"""
        key_mapping = {
            "bank_card": "card_data",
            "ewallet": "wallet_data",
            "crypto": "crypto_data",
            "bank_transfer": "bank_data",
            "sbp": "sbp_data"
        }
        return key_mapping.get(method_type)

    def validate_template(
        self,
        template: Dict[str, Any],
        schema: Optional[Dict[str, Any]] = None
    ) -> tuple[bool, List[str]]:
        """Валидация шаблона"""
        errors = []

        # Обязательные поля для всех шаблонов
        required_fields = ["payment_method_type", "amount", "currency"]
        for field in required_fields:
            if field not in template:
                errors.append(f"Отсутствует обязательное поле: {field}")

        if template.get("amount", 0) < 0:
            errors.append("Сумма не может быть отрицательной")

        return len(errors) == 0, errors

    def list_available_types(self) -> List[str]:
        """Список доступных типов платежных методов"""
        return list(self.templates.keys())

    def list_available_scenarios(self, method_type: str) -> List[str]:
        """Список доступных сценариев для типа метода"""
        return list(self.TEST_DATA.get(method_type, {}).keys())
