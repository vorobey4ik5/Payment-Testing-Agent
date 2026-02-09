# core/agent.py
import asyncio
import json
import time
from typing import Dict, List, Any, Optional
from datetime import datetime
import logging

from core.db_connector import FinDatabaseConnector
from core.claude_integration import ClaudeAIAssistant
from core.payment_analyzer import PaymentAnalyzer
from generators.test_scenario_gen import TestScenarioGenerator
from generators.transaction_gen import TransactionGenerator
from generators.template_manager import TemplateManager
from integrations.telegram_bot import TelegramReporter
from integrations.payment_gateways import ValorPaymentClient
from generators.pdf_report import PDFReportGenerator
from models.payment_method import PaymentMethod
from models.test_result import TestResult, TestReport
from config.settings import agent_config, telegram_config, reports_config, redirect_config, soax_config
from core.redirect_validator import RedirectValidator

logger = logging.getLogger(__name__)


class PaymentTestingAgent:
    """Основной ИИ агент для тестирования платежных методов"""

    def __init__(
        self,
        telegram_enabled: Optional[bool] = None,
        verbose: bool = False
    ):
        # Режимы работы
        self.telegram_enabled = telegram_enabled if telegram_enabled is not None else telegram_config.enabled
        self.verbose = verbose

        # Инициализация компонентов
        self.db = FinDatabaseConnector()
        self.ai_assistant = ClaudeAIAssistant()
        self.scenario_generator = TestScenarioGenerator(ai_assistant=self.ai_assistant)
        self.template_manager = TemplateManager()
        self.transaction_gen = TransactionGenerator(template_manager=self.template_manager)
        self.payment_client = ValorPaymentClient()
        self.analyzer = PaymentAnalyzer(ai_assistant=self.ai_assistant)
        self.telegram = TelegramReporter(enabled=self.telegram_enabled)

        # Инициализация генератора PDF с директорией для отчётов
        reports_config.ensure_dir_exists()
        self.pdf_generator = PDFReportGenerator(output_dir=reports_config.reports_dir)

        # Redirect validator (Playwright)
        self.redirect_validator: Optional[RedirectValidator] = None
        if redirect_config.enabled:
            self.redirect_validator = RedirectValidator()

        # Состояние агента
        self.test_results: List[TestResult] = []
        self.stats = {
            'total_tests': 0,
            'successful_tests': 0,
            'failed_tests': 0,
            'start_time': None
        }

        self._initialized = False

    @property
    def use_mock(self) -> bool:
        """Использовать ли mock для платежей"""
        return agent_config.use_mock_payments

    async def initialize(self) -> bool:
        """Инициализация агента"""
        if self._initialized:
            return True

        logger.info("Инициализация Payment Testing Agent")

        try:
            # Подключаемся к БД
            await self.db.connect()
            logger.info("Подключение к БД установлено")

            # Проверяем AI
            if not self.ai_assistant.client:
                logger.warning("Claude AI недоступен, работаем в базовом режиме")

            # Проверяем Payment API
            if not self.use_mock:
                health = await self.payment_client.health_check()
                if not health:
                    logger.warning("Payment API недоступен")

            # Start redirect validator browser
            if self.redirect_validator:
                await self.redirect_validator.start()

            self.stats['start_time'] = datetime.now()
            self._initialized = True
            logger.info(f"Агент инициализирован (mock={self.use_mock}, telegram={self.telegram_enabled})")
            return True

        except Exception as e:
            logger.error(f"Ошибка инициализации: {e}")
            return False

    async def close(self) -> None:
        """Закрытие соединений"""
        if self.redirect_validator:
            await self.redirect_validator.stop()
        await self.db.close()
        await self.payment_client.close()
        await self.telegram.close()
        logger.info("Агент остановлен")

    async def __aenter__(self):
        await self.initialize()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def test_payment_method(self, method_id: int) -> TestReport:
        """Тестирование конкретного платежного метода"""
        logger.info(f"Начинаю тестирование метода: {method_id}")

        # Генерируем session_id для всего теста (SOAX sticky session)
        # Это обеспечивает один IP на весь тест при использовании SOAX
        test_session_id = f"test{method_id}t{int(time.time())}"
        self.payment_client.set_session_id(test_session_id)
        logger.debug(f"Установлен session_id для теста: {test_session_id}")

        try:
            # 1. Получаем полные данные метода из всех таблиц БД
            full_data = await self.db.get_full_payment_method_data(method_id)
            if not full_data:
                raise ValueError(f"Метод {method_id} не найден в БД")

            method = PaymentMethod.from_full_data(full_data)
            logger.info(f"Метод загружен: {method.name} (alias: {method.alias})")

            # Логируем информацию о лимитах и fields
            if method.has_limits:
                logger.info(f"Лимиты: min={method.amount_min}, max={method.amount_max}")
            if method.has_fields:
                logger.info(f"Fields для транзакции: {method.get_field_names()}")

            # Валидация полей
            field_validation = method.validate_fields()
            if not field_validation['is_valid']:
                logger.warning(f"Валидация полей не пройдена: {len(field_validation['errors'])} ошибок")
                for error in field_validation['errors']:
                    logger.warning(f"  - {error['message']}")
            else:
                logger.info(f"Валидация полей пройдена: {field_validation['total_fields']} полей")

            # 2. Генерируем тестовые сценарии
            scenarios = self.transaction_gen.generate_standard_scenarios(method)
            logger.info(f"Сгенерировано {len(scenarios)} тестовых сценариев")

            # 3. Выполняем тесты
            results: List[TestResult] = []
            for i, scenario in enumerate(scenarios):
                if self.verbose:
                    logger.info(f"  [{i+1}/{len(scenarios)}] {scenario.name}")

                result = await self._execute_test(method, scenario)
                results.append(result)

                # Небольшая задержка между тестами
                if i < len(scenarios) - 1:
                    await asyncio.sleep(0.5)

            # 4. Анализируем результаты
            batch_analysis = await self.analyzer.analyze_batch(results)

            # 5. Создаем отчет с полной информацией о методе
            report = TestReport.from_results(
                method_id=method.id,
                method_name=method.name,
                method_type=method.type,
                provider=method.provider,
                results=results,
                ai_summary=batch_analysis.summary,
                recommendations=batch_analysis.recommendations,
                # Дополнительная информация о методе
                method_alias=method.alias,
                merchant_id=method.merchant_id,
                amount_min=float(method.amount_min) if method.amount_min else None,
                amount_max=float(method.amount_max) if method.amount_max else None,
                currency=method.currency,
                fields=method.fields if isinstance(method.fields, list) else (
                    list(method.fields.values()) if isinstance(method.fields, dict) else None
                ),
                field_validation=field_validation
            )

            # 6. Генерируем PDF отчет
            pdf_path = self.pdf_generator.generate(
                report=report,
                user_id=str(self.payment_client.user_id) if hasattr(self.payment_client, 'user_id') else None,
                transaction_type="payment"
            )
            report.pdf_path = pdf_path
            logger.info(f"PDF отчет сгенерирован: {pdf_path}")

            # 7. Отправляем в Telegram (текст + PDF)
            if self.telegram_enabled:
                await self.telegram.send_report(report)
                if pdf_path:
                    caption = (
                        f"*Отчет тестирования*\n"
                        f"Метод: `{report.method_name}` (ID: {method_id})\n"
                        f"Успешность: {report.success_rate:.1f}%"
                    )
                    await self.telegram.send_file(file_path=pdf_path, caption=caption)

            # 8. Обновляем статистику
            self._update_stats(report)

            logger.info(f"Тестирование метода {method_id} завершено: {report.success_rate:.1f}%")
            return report

        except Exception as e:
            logger.error(f"Ошибка тестирования метода {method_id}: {e}")
            raise

        finally:
            # Очищаем session_id после завершения теста
            self.payment_client.clear_session_id()

    async def _execute_test(
        self,
        method: PaymentMethod,
        scenario
    ) -> TestResult:
        """Выполнение одного тестового сценария"""
        try:
            # Запоминаем время до создания транзакции (в UTC для корректного сравнения с БД)
            from datetime import timezone
            test_start_time = datetime.now(timezone.utc).replace(tzinfo=None)

            # Формируем payload для Valor API на основе данных из БД
            request_body = self.payment_client.build_transaction_payload(
                method=method,
                amount=scenario.amount,
                currency=scenario.currency,
                is_mobile=False
            )

            # Отправляем запрос к Valor API
            response = await self.payment_client.create_transaction(
                method=method,
                amount=scenario.amount,
                currency=scenario.currency,
                is_mobile=False
            )

            # Получаем данные из transaction_requests для анализа
            # Делаем попытки каждую секунду в течение transaction_wait_delay секунд
            transaction_request_data = await self.db.get_latest_transaction_request(
                payment_method_id=method.id,
                since_time=test_start_time,
                wait_seconds=1,  # Проверяем каждую секунду
                max_attempts=agent_config.transaction_wait_delay  # Количество попыток = время ожидания
            )

            # Анализируем ответ с данными из transaction_requests
            analysis = await self.analyzer.analyze_response(
                request_body,
                response,
                method.__dict__,
                transaction_request_data=transaction_request_data
            )

            # Определяем успешность на основе transaction_requests
            if transaction_request_data:
                # Проверяем HTTP status_code и содержимое response
                http_ok = transaction_request_data.get('status_code', 0) in [200, 201]
                ps_response = transaction_request_data.get('response', {}) or {}
                transaction_status = transaction_request_data.get('transaction_status', '')

                actual_success = False

                if isinstance(ps_response, dict):
                    # Формат 1: cobranto/p2p (status, status_code)
                    if 'status' in ps_response and 'status_code' in ps_response:
                        ps_status = ps_response.get('status', '')
                        ps_status_code = ps_response.get('status_code', '')

                        actual_success = (
                            http_ok and
                            ps_status not in ['failed', 'error'] and
                            ps_status_code == 'ok' and
                            transaction_status not in ['declined', 'failed', 'error']
                        )

                        logger.debug(
                            f"cobranto формат: http_ok={http_ok}, ps_status={ps_status}, "
                            f"ps_status_code={ps_status_code}, tx_status={transaction_status} -> {actual_success}"
                        )

                    # Формат 2: flashpay/eaglepay (code, msg, data)
                    elif 'code' in ps_response and 'msg' in ps_response:
                        code = ps_response.get('code')
                        msg = ps_response.get('msg', '')
                        data = ps_response.get('data', {})
                        order_state = data.get('orderState') if isinstance(data, dict) else None

                        # code=0 и msg="SUCCESS" = успешно создан платеж
                        actual_success = (
                            http_ok and
                            code == 0 and
                            msg.upper() == 'SUCCESS' and
                            transaction_status not in ['declined', 'failed', 'error']
                        )

                        logger.debug(
                            f"flashpay формат: http_ok={http_ok}, code={code}, msg={msg}, "
                            f"orderState={order_state}, tx_status={transaction_status} -> {actual_success}"
                        )

                    # Формат 3: другие форматы - считаем по HTTP статусу и tx_status
                    else:
                        actual_success = (
                            http_ok and
                            transaction_status not in ['declined', 'failed', 'error']
                        )

                        logger.debug(
                            f"generic формат: http_ok={http_ok}, tx_status={transaction_status} -> {actual_success}"
                        )
            else:
                actual_success = response.is_success

            expected_success = scenario.expected_status == "success"

            # Тест успешен если результат соответствует ожиданию
            is_success = (expected_success == actual_success) or (
                not expected_success and not actual_success
            )

            # Формируем response_body с данными из transaction_requests
            final_response_body = response.body.copy() if response.body else {}
            if transaction_request_data:
                final_response_body['_transaction_request'] = {
                    'endpoint': transaction_request_data.get('endpoint'),
                    'status_code': transaction_request_data.get('status_code'),
                    'duration': transaction_request_data.get('duration'),
                    'response': transaction_request_data.get('response'),
                    'transaction_status': transaction_request_data.get('transaction_status')
                }

            # Формируем error_message с учетом данных из платежной системы
            error_message = None
            if not is_success:
                if transaction_request_data:
                    ps_response = transaction_request_data.get('response', {}) or {}
                    tx_status = transaction_request_data.get('transaction_status', '')

                    if isinstance(ps_response, dict):
                        # Формат 1: cobranto/p2p
                        if 'status' in ps_response and 'status_code' in ps_response:
                            ps_status = ps_response.get('status', '')
                            ps_status_code = ps_response.get('status_code', '')

                            if ps_status == 'failed' or tx_status == 'declined':
                                if ps_status_code and ps_status_code != 'ok':
                                    error_message = f"PS error: {ps_status_code} (status={ps_status}, tx={tx_status})"
                                else:
                                    error_message = f"Transaction {tx_status}: PS status={ps_status}"

                        # Формат 2: flashpay/eaglepay
                        elif 'code' in ps_response and 'msg' in ps_response:
                            code = ps_response.get('code')
                            msg = ps_response.get('msg', '')

                            if code != 0 or msg.upper() != 'SUCCESS':
                                error_message = f"PS error: code={code}, msg={msg}"
                            elif tx_status in ['declined', 'failed', 'error']:
                                error_message = f"Transaction {tx_status}"

                        # Fallback на analysis.issues
                        if not error_message and analysis.issues:
                            error_message = analysis.issues[0]
                    elif analysis.issues:
                        error_message = analysis.issues[0]
                elif response.error:
                    error_message = response.error
                elif analysis.issues:
                    error_message = analysis.issues[0]

            # Redirect page validation
            redirect_validation_data = None
            if self.redirect_validator and transaction_request_data:
                # Check responseType from method's default_fields configuration
                response_type = method.response_type or ''

                if response_type != 'redirect':
                    if response_type:
                        logger.debug(f"Skipping redirect validation: responseType={response_type}")
                else:
                    ps_resp = transaction_request_data.get('response', {}) or {}
                    redirect_url = RedirectValidator.extract_redirect_url(ps_resp)
                    if not redirect_url:
                        logger.debug(f"No redirect URL in PS response, trying transaction result...")
                        tx_result = transaction_request_data.get('transaction_result', {}) or {}
                        if isinstance(tx_result, dict):
                            redirect_url = RedirectValidator.extract_redirect_url(tx_result)
                            if redirect_url:
                                logger.info(f"Redirect URL found in transaction result")
                    if not redirect_url:
                        logger.debug(f"responseType=redirect but no redirect URL extracted from PS response or transaction result")
                    if redirect_url:
                        logger.info(f"Redirect URL found (responseType={response_type}): {redirect_url[:80]}...")
                        # Note: proxy_url is disabled for redirect validation
                        # because payment pages often block proxy IPs
                        # and Playwright has issues with per-context proxy override
                        proxy_url = None

                        try:
                            validation_result = await self.redirect_validator.validate_url(
                                url=redirect_url,
                                proxy_url=proxy_url,
                                method_id=method.id,
                            )
                            redirect_validation_data = validation_result.to_dict()
                        except Exception as rv_err:
                            logger.warning(f"Redirect validation error: {rv_err}")
                            redirect_validation_data = {
                                "url": redirect_url,
                                "was_validated": False,
                                "error": str(rv_err),
                            }

            return TestResult(
                method_id=method.id,
                scenario_name=scenario.name,
                request_body=request_body,
                response_body=final_response_body,
                status_code=transaction_request_data.get('status_code', response.status_code) if transaction_request_data else response.status_code,
                response_time_ms=transaction_request_data.get('duration', response.response_time_ms) if transaction_request_data else response.response_time_ms,
                is_success=is_success,
                error_message=error_message,
                ai_analysis=analysis.details,
                redirect_validation=redirect_validation_data,
            )

        except Exception as e:
            logger.error(f"Ошибка выполнения теста: {e}")
            return TestResult(
                method_id=method.id,
                scenario_name=scenario.name,
                request_body={},
                response_body={},
                status_code=0,
                response_time_ms=0,
                is_success=False,
                error_message=str(e)
            )

    def _update_stats(self, report: TestReport) -> None:
        """Обновление статистики"""
        self.stats['total_tests'] += report.total_tests
        self.stats['successful_tests'] += report.passed
        self.stats['failed_tests'] += report.failed

    def get_stats(self) -> Dict[str, Any]:
        """Получение статистики"""
        elapsed = None
        if self.stats['start_time']:
            elapsed = (datetime.now() - self.stats['start_time']).total_seconds()

        return {
            **self.stats,
            'elapsed_seconds': elapsed,
            'success_rate': (
                self.stats['successful_tests'] / self.stats['total_tests'] * 100
                if self.stats['total_tests'] > 0 else 0
            )
        }
