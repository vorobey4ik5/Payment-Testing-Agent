# core/payment_analyzer.py
import json
import logging
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
from datetime import datetime

from core.claude_integration import ClaudeAIAssistant
from models.test_result import TestResult, TestReport
from integrations.payment_gateways import PaymentResponse

logger = logging.getLogger(__name__)


@dataclass
class AnalysisResult:
    """Результат анализа одного ответа"""
    is_valid: bool
    issues: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    severity: str = "ok"  # ok, warning, critical
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass
class BatchAnalysis:
    """Анализ пакета результатов"""
    overall_status: str  # ok, warning, critical
    success_rate: float
    avg_response_time: float
    error_patterns: List[str]
    performance_issues: List[str]
    recommendations: List[str]
    summary: str


class PaymentAnalyzer:
    """AI-анализатор результатов тестов платежных интеграций"""

    # Пороговые значения для времени отклика (мс)
    RESPONSE_TIME_OK = 3000
    RESPONSE_TIME_WARNING = 5000

    def __init__(self, ai_assistant: Optional[ClaudeAIAssistant] = None):
        self.ai_assistant = ai_assistant

    async def analyze_response(
        self,
        request: Dict[str, Any],
        response: PaymentResponse,
        method_info: Optional[Dict[str, Any]] = None,
        transaction_request_data: Optional[Dict[str, Any]] = None
    ) -> AnalysisResult:
        """
        Анализ ответа платежного шлюза с данными из transaction_requests

        Args:
            request: Тело запроса
            response: Ответ от Valor API
            method_info: Информация о платежном методе
            transaction_request_data: Данные из таблицы transaction_requests (итоговый запрос к ПС)
        """
        issues = []
        warnings = []
        details = {}

        # 1. Базовые проверки Valor API response
        if response.error:
            issues.append(f"HTTP ошибка Valor API: {response.error}")
            return AnalysisResult(
                is_valid=False,
                issues=issues,
                severity="critical"
            )

        # 2. Проверка ответа Valor API
        if response.status_code >= 500:
            issues.append(f"Серверная ошибка Valor API: HTTP {response.status_code}")
        elif response.status_code >= 400:
            error_msg = response.body.get("error", {})
            if isinstance(error_msg, dict):
                error_msg = error_msg.get("message", str(error_msg))
            issues.append(f"Ошибка Valor API: {error_msg}")

        # 3. Анализ данных из transaction_requests (итоговый запрос к платежной системе)
        if transaction_request_data:
            details['transaction_request'] = {
                'endpoint': transaction_request_data.get('endpoint'),
                'status_code': transaction_request_data.get('status_code'),
                'duration_ms': transaction_request_data.get('duration'),
                'transaction_status': transaction_request_data.get('transaction_status')
            }

            ps_status_code = transaction_request_data.get('status_code', 0)
            ps_duration = transaction_request_data.get('duration', 0)
            ps_response = transaction_request_data.get('response')
            ps_endpoint = transaction_request_data.get('endpoint', '')

            # Анализ статус кода от платежной системы
            if ps_status_code >= 500:
                issues.append(f"Серверная ошибка ПС ({ps_endpoint}): HTTP {ps_status_code}")
            elif ps_status_code >= 400:
                # Парсим ответ от ПС
                ps_error = "Неизвестная ошибка"
                if ps_response:
                    try:
                        if isinstance(ps_response, str):
                            ps_response = json.loads(ps_response)
                        ps_error = ps_response.get('message') or ps_response.get('error') or str(ps_response)
                    except (ValueError, AttributeError, TypeError):
                        ps_error = str(ps_response)[:200]
                issues.append(f"Ошибка ПС ({ps_endpoint}): {ps_error}")
            elif ps_status_code == 0:
                warnings.append("Ответ от платежной системы не получен или не записан")

            # Проверка времени отклика ПС
            if ps_duration and ps_duration > self.RESPONSE_TIME_WARNING:
                issues.append(f"Критически долгий ответ ПС: {ps_duration:.0f}ms")
            elif ps_duration and ps_duration > self.RESPONSE_TIME_OK:
                warnings.append(f"Медленный ответ ПС: {ps_duration:.0f}ms")

            # Статус транзакции в БД
            tx_status = transaction_request_data.get('transaction_status')
            if tx_status:
                details['transaction_status'] = tx_status
                if tx_status in ['failed', 'error', 'declined']:
                    issues.append(f"Транзакция завершилась со статусом: {tx_status}")
                elif tx_status in ['pending', 'processing']:
                    warnings.append(f"Транзакция в статусе: {tx_status}")

        else:
            warnings.append("Данные из transaction_requests не получены")

        # 4. Проверка времени отклика Valor API
        if response.response_time_ms > self.RESPONSE_TIME_WARNING:
            warnings.append(f"Долгий ответ Valor API: {response.response_time_ms:.0f}ms")

        # 5. AI анализ (если доступен)
        if self.ai_assistant and self.ai_assistant.client:
            try:
                ai_analysis = await self.ai_assistant.analyze_payment_response(
                    request,
                    response.body,
                    method_info or {},
                    transaction_request_data
                )
                details['ai_analysis'] = ai_analysis
                if ai_analysis.get("issues"):
                    issues.extend(ai_analysis["issues"])
                if ai_analysis.get("warnings"):
                    warnings.extend(ai_analysis["warnings"])
            except Exception as e:
                logger.warning(f"AI анализ недоступен: {e}")

        # Определяем severity
        if issues:
            severity = "critical" if any("критич" in i.lower() or "серверная" in i.lower() for i in issues) else "warning"
        elif warnings:
            severity = "warning"
        else:
            severity = "ok"

        return AnalysisResult(
            is_valid=not issues,
            issues=issues,
            warnings=warnings,
            severity=severity,
            details=details
        )

    async def analyze_batch(
        self,
        results: List[TestResult]
    ) -> BatchAnalysis:
        """Анализ пакета результатов тестов"""
        if not results:
            return BatchAnalysis(
                overall_status="unknown",
                success_rate=0,
                avg_response_time=0,
                error_patterns=[],
                performance_issues=[],
                recommendations=["Нет данных для анализа"],
                summary="Тесты не выполнены"
            )

        # Статистика
        total = len(results)
        successful = sum(1 for r in results if r.is_success)
        success_rate = (successful / total) * 100
        avg_response_time = sum(float(r.response_time_ms) for r in results) / total

        # Сбор проблем
        error_patterns = []
        performance_issues = []

        # Группировка ошибок
        error_messages = {}
        for r in results:
            if not r.is_success and r.error_message:
                error_messages[r.error_message] = error_messages.get(r.error_message, 0) + 1

        for msg, count in error_messages.items():
            if count > 1:
                error_patterns.append(f"{msg} (повторяется {count} раз)")
            else:
                error_patterns.append(msg)

        # Проверка производительности
        slow_tests = [r for r in results if r.response_time_ms > self.RESPONSE_TIME_OK]
        if slow_tests:
            performance_issues.append(
                f"{len(slow_tests)} из {total} тестов с временем ответа > {self.RESPONSE_TIME_OK}ms"
            )

        very_slow = [r for r in results if r.response_time_ms > self.RESPONSE_TIME_WARNING]
        if very_slow:
            performance_issues.append(
                f"{len(very_slow)} тестов с критическим временем ответа > {self.RESPONSE_TIME_WARNING}ms"
            )

        # Определяем статус
        if success_rate < 50 or any(r.severity == "critical" for r in results):
            overall_status = "critical"
        elif success_rate < 80 or error_patterns or performance_issues:
            overall_status = "warning"
        else:
            overall_status = "ok"

        # Рекомендации
        recommendations = await self.generate_recommendations(
            success_rate, error_patterns, performance_issues, results
        )

        # Генерируем summary через AI если доступен
        summary = await self._generate_ai_summary(results, success_rate, error_patterns)

        return BatchAnalysis(
            overall_status=overall_status,
            success_rate=success_rate,
            avg_response_time=avg_response_time,
            error_patterns=error_patterns,
            performance_issues=performance_issues,
            recommendations=recommendations,
            summary=summary
        )

    async def generate_recommendations(
        self,
        success_rate: float,
        error_patterns: List[str],
        performance_issues: List[str],
        results: List[TestResult]
    ) -> List[str]:
        """Генерация рекомендаций на основе анализа"""
        recommendations = []

        # Рекомендации по успешности
        if success_rate < 50:
            recommendations.append(
                "Критически низкий процент успешных тестов. "
                "Рекомендуется проверить подключение к платежному шлюзу и корректность учетных данных."
            )
        elif success_rate < 80:
            recommendations.append(
                "Процент успешных тестов ниже нормы. "
                "Рекомендуется проанализировать повторяющиеся ошибки."
            )

        # Рекомендации по ошибкам
        for pattern in error_patterns:
            if "declined" in pattern.lower():
                recommendations.append(
                    "Обнаружены отклоненные транзакции. Проверьте тестовые данные карт."
                )
            elif "timeout" in pattern.lower():
                recommendations.append(
                    "Обнаружены таймауты. Рекомендуется увеличить timeout или проверить сетевое подключение."
                )
            elif "insufficient" in pattern.lower():
                recommendations.append(
                    "Ошибки недостаточности средств корректно обрабатываются шлюзом."
                )

        # Рекомендации по производительности
        if performance_issues:
            recommendations.append(
                "Обнаружены проблемы с производительностью. "
                "Рекомендуется проверить нагрузку на платежный шлюз."
            )

        # Дополнительные рекомендации через AI
        if self.ai_assistant and self.ai_assistant.client and results:
            try:
                ai_recommendations = await self._get_ai_recommendations(results)
                recommendations.extend(ai_recommendations)
            except Exception as e:
                logger.warning(f"Не удалось получить AI рекомендации: {e}")

        return recommendations[:5]  # Ограничиваем количество рекомендаций

    async def _generate_ai_summary(
        self,
        results: List[TestResult],
        success_rate: float,
        error_patterns: List[str]
    ) -> str:
        """Генерация AI summary"""
        if not self.ai_assistant or not self.ai_assistant.client:
            return self._generate_basic_summary(success_rate, len(results), error_patterns)

        try:
            prompt = f"""
Сгенерируй краткое резюме (2-3 предложения) результатов тестирования платежного метода:

- Всего тестов: {len(results)}
- Успешность: {success_rate:.1f}%
- Ошибки: {', '.join(error_patterns) if error_patterns else 'нет'}

Ответ должен быть на русском языке, профессиональным и информативным.
"""
            response = await self.ai_assistant.client.messages.create(
                model=self.ai_assistant.model,
                max_tokens=300,
                temperature=0.3,
                messages=[{"role": "user", "content": prompt}]
            )
            return response.content[0].text.strip()

        except Exception as e:
            logger.warning(f"AI summary недоступен: {e}")
            return self._generate_basic_summary(success_rate, len(results), error_patterns)

    def _generate_basic_summary(
        self,
        success_rate: float,
        total_tests: int,
        error_patterns: List[str]
    ) -> str:
        """Базовое резюме без AI"""
        if success_rate >= 90:
            status = "Тестирование успешно завершено"
        elif success_rate >= 70:
            status = "Тестирование завершено с предупреждениями"
        else:
            status = "Тестирование выявило проблемы"

        summary = f"{status}. Выполнено {total_tests} тестов, успешность {success_rate:.1f}%."

        if error_patterns:
            summary += f" Обнаружено {len(error_patterns)} типов ошибок."

        return summary

    async def _get_ai_recommendations(
        self,
        results: List[TestResult]
    ) -> List[str]:
        """Получение AI рекомендаций"""
        if not self.ai_assistant or not self.ai_assistant.client:
            return []

        # Подготавливаем данные для анализа
        failed_results = [r for r in results if not r.is_success]
        if not failed_results:
            return []

        try:
            prompt = f"""
Проанализируй неуспешные тесты платежной интеграции и дай 2-3 конкретные рекомендации:

{json.dumps([r.to_dict() for r in failed_results[:5]], indent=2, ensure_ascii=False, default=str)}

Верни только список рекомендаций в формате JSON:
["рекомендация 1", "рекомендация 2"]
"""
            response = await self.ai_assistant.client.messages.create(
                model=self.ai_assistant.model,
                max_tokens=500,
                temperature=0.2,
                messages=[{"role": "user", "content": prompt}]
            )

            text = response.content[0].text.strip()
            # Пробуем распарсить JSON из ответа
            if "[" in text:
                start = text.index("[")
                end = text.rindex("]") + 1
                return json.loads(text[start:end])

        except Exception as e:
            logger.warning(f"Ошибка получения AI рекомендаций: {e}")

        return []
