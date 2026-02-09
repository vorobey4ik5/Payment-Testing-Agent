# core/claude_integration.py
import anthropic
import json
from typing import Dict, Any, List, Optional
from dataclasses import asdict
import logging

from config.settings import claude_config

logger = logging.getLogger(__name__)


class ClaudeAIAssistant:
    """Класс-обертка для работы с Claude Code SDK"""

    def __init__(self):
        client_kwargs = {"api_key": claude_config.api_key}
        if claude_config.base_url:
            client_kwargs["base_url"] = claude_config.base_url
        self.client = anthropic.AsyncAnthropic(**client_kwargs)
        self.model = claude_config.model
        self.max_tokens = claude_config.max_tokens
        self.temperature = claude_config.temperature

    async def generate_test_scenarios(
            self,
            payment_method: Dict[str, Any],
            count: int = 5
    ) -> List[Dict[str, Any]]:
        """Генерация тестовых сценариев через Claude"""

        prompt = self._build_scenario_prompt(payment_method, count)

        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                temperature=self.temperature,
                messages=[{"role": "user", "content": prompt}]
            )

            scenarios = self._parse_scenarios_response(response.content[0].text)
            logger.info(f"Сгенерировано {len(scenarios)} сценариев для {payment_method['name']}")
            return scenarios

        except Exception as e:
            logger.error(f"Ошибка генерации сценариев: {e}")
            return self._get_fallback_scenarios(payment_method)

    def _build_scenario_prompt(self, method: Dict, count: int) -> str:
        """Построение промпта для генерации сценариев"""
        return f"""
Ты - специалист по тестированию платежных систем. 
Сгенерируй {count} тестовых сценариев для платежного метода.

Информация о платежном методе:
{json.dumps(method, indent=2, ensure_ascii=False)}

Требования к сценариям:
1. Разные суммы (минимальная, стандартная, максимальная)
2. Разные статусы транзакций (успех, ошибка, отказ)
3. Разные типы карт/кошельков
4. Разные валюты (если поддерживается)
5. Edge cases (граничные случаи)

Формат ответа - JSON массив, каждый элемент:
{{
    "name": "Название сценария",
    "amount": 100.00,
    "currency": "RUB",
    "payment_data": {{...}},
    "expected_result": "success|error|declined",
    "description": "Описание что тестируем"
}}

Генерируй только JSON, без дополнительного текста.
"""

    def _parse_scenarios_response(self, response_text: str) -> List[Dict]:
        """Парсинг ответа от Claude"""
        try:
            # Извлекаем JSON из ответа
            json_start = response_text.find('[')
            json_end = response_text.rfind(']') + 1

            if json_start == -1 or json_end == 0:
                raise ValueError("JSON не найден в ответе")

            json_str = response_text[json_start:json_end]
            return json.loads(json_str)

        except Exception as e:
            logger.error(f"Ошибка парсинга ответа: {e}")
            return []

    def _get_fallback_scenarios(self, method: Dict) -> List[Dict]:
        """Фолбэк сценарии на случай ошибки Claude"""
        return [
            {
                "name": "Стандартная транзакция",
                "amount": 100.0,
                "currency": method.get("currency", "RUB"),
                "expected_result": "success",
                "description": "Базовая успешная транзакция"
            }
        ]

    async def analyze_payment_response(
            self,
            request: Dict[str, Any],
            response: Dict[str, Any],
            method_info: Dict[str, Any],
            transaction_request_data: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Анализ ответа платежного шлюза через Claude

        Args:
            request: Тело запроса к Valor API
            response: Ответ от Valor API
            method_info: Информация о платежном методе
            transaction_request_data: Данные из transaction_requests (итоговый запрос к ПС)
        """
        # Формируем данные для анализа
        analysis_data = {
            "valor_request": request,
            "valor_response": response,
            "method_info": method_info
        }

        if transaction_request_data:
            analysis_data["payment_system_request"] = {
                "endpoint": transaction_request_data.get("endpoint"),
                "status_code": transaction_request_data.get("status_code"),
                "duration_ms": transaction_request_data.get("duration"),
                "response": transaction_request_data.get("response"),
                "transaction_status": transaction_request_data.get("transaction_status")
            }

        prompt = f"""
Проанализируй результат тестирования платежного метода и определи:
1. Успешность создания транзакции через Valor API
2. Успешность запроса к платежной системе (если есть данные)
3. Корректность ответов (валидный JSON, нужные поля)
4. Потенциальные проблемы или аномалии

Данные для анализа:
{json.dumps(analysis_data, indent=2, ensure_ascii=False, default=str)}

Верни JSON в формате:
{{
    "is_valid": true/false,
    "valor_api_ok": true/false,
    "payment_system_ok": true/false,
    "issues": ["список проблем если есть"],
    "warnings": ["предупреждения если есть"],
    "severity": "ok|warning|critical",
    "recommendations": ["рекомендации по исправлению если есть"]
}}
"""

        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=2000,
                temperature=0.1,
                messages=[{"role": "user", "content": prompt}]
            )

            text = response.content[0].text.strip()
            # Извлекаем JSON из ответа (Claude может обернуть в markdown)
            json_start = text.find('{')
            json_end = text.rfind('}') + 1
            if json_start == -1 or json_end == 0:
                raise ValueError(f"JSON не найден в ответе: {text[:100]}")
            return json.loads(text[json_start:json_end])

        except Exception as e:
            logger.error(f"Ошибка анализа ответа: {e}")
            return {
                "is_valid": False,
                "matches_expected": False,
                "issues": ["Ошибка анализа AI"],
                "severity": "high",
                "recommendations": ["Проверить вручную"]
            }