# generators/test_scenario_gen.py
from typing import Dict, List, Any
import random
from datetime import datetime

from core.claude_integration import ClaudeAIAssistant


class TestScenarioGenerator:
    """Генератор тестовых сценариев с использованием Claude"""

    def __init__(self, ai_assistant: ClaudeAIAssistant = None):
        self.claude = ai_assistant or ClaudeAIAssistant()
        self.scenario_cache = {}  # Кэш сгенерированных сценариев

    async def generate_for_method(
            self,
            payment_method: Dict[str, Any],
            use_ai: bool = True
    ) -> List[Dict[str, Any]]:
        """Генерация сценариев для платежного метода"""

        method_id = payment_method.get('id')

        # Проверка кэша
        if method_id in self.scenario_cache:
            return self.scenario_cache[method_id]

        if use_ai and self.claude:
            # Используем Claude для генерации
            scenarios = await self.claude.generate_test_scenarios(
                payment_method,
                count=5
            )
        else:
            # Базовые сценарии
            scenarios = self._generate_basic_scenarios(payment_method)

        # Обогащаем сценарии конкретными данными
        enriched_scenarios = []
        for scenario in scenarios:
            enriched = self._enrich_scenario(scenario, payment_method)
            enriched_scenarios.append(enriched)

        # Кэшируем результат
        self.scenario_cache[method_id] = enriched_scenarios

        return enriched_scenarios

    def _generate_basic_scenarios(self, method: Dict) -> List[Dict]:
        """Генерация базовых сценариев без AI"""
        currency = method.get("currency")  # Валюта из limit_rules (обязательна)
        scenarios = [
            {
                "name": "Минимальная сумма",
                "amount": self._get_min_amount(method),
                "currency": currency,
                "expected_result": "success",
                "description": "Проверка минимально допустимой суммы"
            },
            {
                "name": "Стандартная транзакция",
                "amount": self._get_typical_amount(method),
                "currency": currency,
                "expected_result": "success",
                "description": "Стандартная успешная транзакция"
            },
            {
                "name": "Ошибка валидации",
                "amount": -100.0,
                "currency": currency,
                "expected_result": "error",
                "description": "Проверка обработки невалидной суммы"
            }
        ]
        return scenarios

    def _enrich_scenario(self, scenario: Dict, method: Dict) -> Dict:
        """Обогащение сценария конкретными данными"""
        method_type = method.get("type", "bank_card")

        scenario["payment_data"] = self._generate_payment_data(
            method_type,
            scenario["expected_result"]
        )

        scenario["metadata"] = {
            "generated_at": datetime.now().isoformat(),
            "method_id": method.get("id"),
            "method_type": method_type,
            "test_id": f"test_{datetime.now().timestamp()}"
        }

        return scenario

    def _generate_payment_data(self, method_type: str, expected_result: str) -> Dict:
        """Генерация платежных данных по типу метода"""
        if method_type == "bank_card":
            return self._generate_card_data(expected_result)
        elif method_type == "ewallet":
            return self._generate_wallet_data(expected_result)
        else:
            return {"method_type": method_type}

    def _generate_card_data(self, expected_result: str) -> Dict:
        """Генерация данных тестовой карты"""
        # Тестовые номера карт для разных сценариев
        test_cards = {
            "success": "4111111111111111",
            "error": "4000000000000002",
            "declined": "4000000000009995"
        }

        card_number = test_cards.get(expected_result, test_cards["success"])

        return {
            "card_number": card_number,
            "expiry_month": "12",
            "expiry_year": "30",
            "cvv": "123",
            "cardholder": "TEST USER"
        }

    def _get_min_amount(self, method: Dict) -> float:
        """Получение минимальной суммы для метода"""
        # Используем лимиты из метода если есть, иначе дефолт
        if method.get("amount_min"):
            return float(method.get("amount_min"))
        return 100.0  # Дефолтный минимум

    def _get_typical_amount(self, method: Dict) -> float:
        """Получение типичной суммы для метода"""
        # 10% от максимума, но не меньше минимума
        min_amt = self._get_min_amount(method)
        max_amt = float(method.get("amount_max", 10000))
        typical = max(min_amt, min(max_amt * 0.1, 1000.0))
        return round(typical, 2)