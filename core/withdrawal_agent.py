# core/withdrawal_agent.py
"""
Агент для автоматизированного тестирования методов вывода средств.
"""
import asyncio
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, field

from core.db_connector import FinDatabaseConnector, MainDatabaseConnector
from integrations.payment_gateways import ValorPaymentClient, PaymentResponse
from integrations.main_api import MainAPIClient
from models.withdrawal_method import WithdrawalMethod, WithdrawalWallet
from generators.withdrawal_gen import WithdrawalGenerator, WithdrawalTestScenario
from generators.pdf_report import PDFReportGenerator
from config.settings import agent_config, reports_config
from config.user_profiles import get_user_profile, UserProfile

logger = logging.getLogger(__name__)


@dataclass
class WithdrawalTestResult:
    """Результат одного теста вывода"""
    scenario_name: str
    is_success: bool
    status_code: int
    response_body: Dict[str, Any]
    request_body: Dict[str, Any]
    response_time_ms: float
    error_message: Optional[str] = None
    is_warning: bool = False
    warning_message: Optional[str] = None
    withdrawal_request_data: Optional[Dict[str, Any]] = None
    fin_transaction_data: Optional[Dict[str, Any]] = None
    fin_transaction_requests: Optional[List[Dict[str, Any]]] = None


@dataclass
class WithdrawalTestReport:
    """Отчет о тестировании метода вывода"""
    method_id: int
    method_name: str
    method_alias: Optional[str]
    merchant_id: Optional[int]
    merchant_name: Optional[str]
    currency: Optional[str]
    amount_min: Optional[float]
    amount_max: Optional[float]
    fields: List[Dict[str, Any]]

    # Результаты тестов
    results: List[WithdrawalTestResult] = field(default_factory=list)

    # Статистика
    total_tests: int = 0
    passed: int = 0
    failed: int = 0
    warnings: int = 0

    # Анализ
    overall_status: str = "ok"  # ok, warning, critical
    ai_summary: Optional[str] = None
    recommendations: List[str] = field(default_factory=list)
    field_validation: Optional[Dict[str, Any]] = None
    created_at: datetime = field(default_factory=datetime.now)
    pdf_path: Optional[str] = None

    @property
    def success_rate(self) -> float:
        """Процент успешных тестов"""
        if self.total_tests == 0:
            return 0.0
        return (self.passed / self.total_tests) * 100

    @property
    def avg_response_time_ms(self) -> float:
        """Среднее время ответа"""
        if not self.results:
            return 0.0
        return sum(r.response_time_ms for r in self.results) / len(self.results)

    def to_dict(self) -> Dict[str, Any]:
        """Преобразование в словарь"""
        return {
            'method_id': self.method_id,
            'method_name': self.method_name,
            'method_alias': self.method_alias,
            'merchant_id': self.merchant_id,
            'merchant_name': self.merchant_name,
            'currency': self.currency,
            'amount_min': self.amount_min,
            'amount_max': self.amount_max,
            'fields': self.fields,
            'total_tests': self.total_tests,
            'passed': self.passed,
            'failed': self.failed,
            'warnings': self.warnings,
            'success_rate': self.success_rate,
            'avg_response_time_ms': self.avg_response_time_ms,
            'overall_status': self.overall_status,
            'ai_summary': self.ai_summary,
            'recommendations': self.recommendations,
            'field_validation': self.field_validation,
            'results': [
                {
                    'scenario_name': r.scenario_name,
                    'is_success': r.is_success,
                    'is_warning': r.is_warning,
                    'status_code': r.status_code,
                    'response_time_ms': r.response_time_ms,
                    'error_message': r.error_message,
                    'warning_message': r.warning_message
                }
                for r in self.results
            ]
        }


class WithdrawalTestingAgent:
    """
    Агент для тестирования методов вывода средств.

    Обеспечивает:
    - Получение данных метода вывода из БД
    - Получение withdrawal wallet пользователя
    - Создание тестовых запросов на вывод
    - Анализ результатов
    - Генерация отчета
    """

    def __init__(
        self,
        telegram_enabled: bool = False,
        verbose: bool = False
    ):
        self.db = FinDatabaseConnector()
        self.main_db = MainDatabaseConnector()  # Для работы с withdrawal_requests
        self.main_api: Optional[MainAPIClient] = None
        self.valor_client: Optional[ValorPaymentClient] = None
        self.generator = WithdrawalGenerator()
        self.telegram_enabled = telegram_enabled
        self.verbose = verbose

        # PDF генератор
        reports_config.ensure_dir_exists()
        self.pdf_generator = PDFReportGenerator(output_dir=reports_config.reports_dir)

    async def __aenter__(self):
        await self.db.connect()
        await self.main_db.connect()
        self.valor_client = ValorPaymentClient()
        await self.valor_client.connect()
        self.main_api = MainAPIClient()
        await self.main_api.connect()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.main_api:
            await self.main_api.close()
        if self.valor_client:
            await self.valor_client.close()
        await self.db.close()
        await self.main_db.close()

    async def test_withdrawal_method(
        self,
        method_id: int,
        wallet_id: Optional[int] = None,
        withdrawal_wallet_id: Optional[int] = None,
        amount: Optional[float] = None,
        merchant_id: Optional[int] = None,
        user_id: Optional[str] = None,
        custom_fields_values: Optional[Dict[str, Any]] = None
    ) -> WithdrawalTestReport:
        """
        Тестирование метода вывода средств.

        Args:
            method_id: ID метода вывода
            wallet_id: ID кошелька пользователя (опционально, берется из профиля)
            withdrawal_wallet_id: ID withdrawal кошелька (опционально, создаётся через API)
            amount: Сумма вывода (опционально, по умолчанию min лимит)
            merchant_id: ID мерчанта (опционально)
            user_id: ID пользователя для тестирования (опционально)
            custom_fields_values: Пользовательские значения полей для withdrawal wallet

        Returns:
            WithdrawalTestReport с результатами тестирования

        Note:
            Если withdrawal_wallet_id не указан, он будет создан автоматически
            через API /m-api/v1/userdatas/{user_id}/withdrawal-wallets.
            wallet_id берётся из профиля пользователя (USER_PROFILE_<GEO>_WALLET_ID).
        """
        logger.info(f"Начало тестирования withdrawal метода {method_id}")

        # 1. Получаем данные метода вывода из БД
        method_data = await self.db.get_full_withdrawal_method_data(method_id, merchant_id)
        if not method_data:
            raise ValueError(f"Withdrawal метод {method_id} не найден")

        method = WithdrawalMethod.from_full_data(method_data)

        # 2. Выбираем профиль пользователя
        profile = self._select_user_profile(method, user_id)
        if not profile:
            raise ValueError(f"Не удалось найти профиль пользователя для метода {method_id}")

        logger.info(f"Выбран профиль: user_id={profile.user_id[:8]}..., geo={profile.geo}")

        # 3. Определяем wallet_id (берём из профиля или переданного параметра)
        effective_wallet_id = wallet_id if wallet_id is not None else profile.wallet_id

        if effective_wallet_id is None:
            raise ValueError(
                f"Отсутствует wallet_id для withdrawal. "
                f"Укажите USER_PROFILE_{profile.geo}_WALLET_ID в .env или передайте как параметр."
            )

        # 4. Получаем withdrawal_wallet_id (создаём через API если не указан)
        effective_withdrawal_wallet_id = await self._get_or_create_withdrawal_wallet(
            method=method,
            profile=profile,
            withdrawal_wallet_id=withdrawal_wallet_id,
            custom_fields_values=custom_fields_values
        )

        if effective_withdrawal_wallet_id is None:
            raise ValueError(
                f"Не удалось получить withdrawal_wallet_id для метода {method_id}. "
                f"Проверьте конфигурацию метода и реквизиты."
            )

        logger.info(
            f"Параметры withdrawal: wallet_id={effective_wallet_id}, "
            f"withdrawal_wallet_id={effective_withdrawal_wallet_id}"
        )

        # 5. Создаем отчет
        report = WithdrawalTestReport(
            method_id=method.id,
            method_name=method.name,
            method_alias=method.alias,
            merchant_id=method.merchant_id,
            merchant_name=method.merchant_name,
            currency=method.currency,
            amount_min=float(method.amount_min) if method.amount_min else None,
            amount_max=float(method.amount_max) if method.amount_max else None,
            fields=method.fields or []
        )

        # 3. Валидация полей
        report.field_validation = method.validate_fields()

        # 4. Генерируем тестовые сценарии
        if amount:
            # Если указана конкретная сумма, создаем один сценарий
            from generators.withdrawal_gen import WithdrawalTestScenario
            scenarios = [WithdrawalTestScenario(
                name="Тест вывода с указанной суммой",
                amount=amount,
                currency=method.currency,
                scenario_type="success",
                expected_status="success",
                description=f"Проверка вывода с суммой {amount} {method.currency}"
            )]
        else:
            # Генерируем стандартные сценарии по лимитам
            scenarios = self.generator.generate_standard_scenarios(method)

        # 5. Выполняем тесты
        for scenario in scenarios:
            result = await self._execute_withdrawal_test(
                scenario=scenario,
                wallet_id=effective_wallet_id,
                withdrawal_wallet_id=effective_withdrawal_wallet_id,
                profile=profile
            )
            report.results.append(result)
            report.total_tests += 1

            if result.is_warning:
                report.warnings += 1
            elif result.is_success:
                report.passed += 1
            else:
                report.failed += 1

        # 9. Определяем общий статус
        report.overall_status = self._determine_overall_status(report)

        # 10. Генерируем рекомендации
        report.recommendations = self._generate_recommendations(report, method)

        # 11. AI резюме
        report.ai_summary = self._generate_summary(report)

        logger.info(
            f"Тестирование withdrawal метода {method_id} завершено: "
            f"{report.passed}/{report.total_tests} успешно"
        )

        # Генерируем PDF отчет
        try:
            pdf_path = self.pdf_generator.generate(
                report=report,
                user_id=str(profile.user_id) if profile else None,
                geo_profile=profile.geo if profile else None,
                transaction_type="withdraw"
            )
            report.pdf_path = pdf_path
            logger.info(f"PDF отчет сгенерирован: {pdf_path}")
        except Exception as e:
            logger.error(f"Ошибка генерации PDF отчета: {e}")

        return report

    def _select_user_profile(
        self,
        method: WithdrawalMethod,
        user_id: Optional[str] = None
    ) -> Optional[UserProfile]:
        """Выбор профиля пользователя для тестирования"""
        if user_id:
            # Используем переданный user_id
            from config.user_profiles import USER_PROFILES
            for profile in USER_PROFILES:
                if profile.user_id == user_id:
                    return profile

        # Ищем профиль по валюте/гео метода
        profile = get_user_profile(
            currency=method.currency,
            geo=method.geo
        )

        return profile

    async def _get_or_create_withdrawal_wallet(
        self,
        method: WithdrawalMethod,
        profile: UserProfile,
        withdrawal_wallet_id: Optional[int] = None,
        custom_fields_values: Optional[Dict[str, Any]] = None
    ) -> Optional[int]:
        """
        Получение или создание withdrawal wallet для тестирования.

        Если withdrawal_wallet_id передан - использует его.
        Иначе создаёт новый withdrawal wallet через API.

        Args:
            method: WithdrawalMethod с данными метода
            profile: UserProfile для авторизации
            withdrawal_wallet_id: Опциональный ID существующего withdrawal wallet
            custom_fields_values: Пользовательские значения полей

        Returns:
            withdrawal_wallet_id или None если не удалось создать
        """
        # Если withdrawal_wallet_id уже передан - используем его
        if withdrawal_wallet_id is not None:
            logger.info(f"Используется переданный withdrawal_wallet_id: {withdrawal_wallet_id}")
            return withdrawal_wallet_id

        # Проверяем наличие в профиле (fallback на старое поведение)
        if profile.withdrawal_wallet_id is not None:
            logger.info(
                f"Используется withdrawal_wallet_id из профиля: {profile.withdrawal_wallet_id}"
            )
            return profile.withdrawal_wallet_id

        # Создаём новый withdrawal wallet через API
        logger.info(f"Создание нового withdrawal wallet для метода {method.id}")

        # Проверяем обязательные параметры метода
        if not method.merchant_id:
            logger.error(f"Метод {method.id} не имеет merchant_id")
            return None

        # Генерируем тестовые значения полей
        fields_values = self.generator.generate_fields_values(
            method=method,
            custom_values=custom_fields_values
        )

        if not fields_values:
            logger.warning(
                f"Не удалось сгенерировать fields_values для метода {method.id}. "
                f"Метод может не иметь настроенных полей."
            )
            # Пустой fields_values может быть допустим для некоторых методов
            fields_values = {}

        # Формируем имя для withdrawal wallet
        wallet_name = self.generator.build_withdrawal_wallet_name(method)

        # Создаём withdrawal wallet через API
        response = await self.valor_client.create_withdrawal_wallet(
            name=wallet_name,
            merchant_id=method.merchant_id,
            method_id=method.id,
            fields_values=fields_values,
            status="active",
            confirm=0,
            profile=profile
        )

        if not response.is_success:
            error_msg = self._extract_error_message(response)
            logger.error(
                f"Ошибка создания withdrawal wallet: {error_msg} "
                f"(status={response.status_code})"
            )
            logger.debug(f"Response body: {response.body}")
            return None

        # Извлекаем withdrawal_wallet_id из ответа
        created_wallet_id = self.valor_client.extract_withdrawal_wallet_id(response)

        if created_wallet_id:
            logger.info(f"Создан withdrawal wallet с ID: {created_wallet_id}")
        else:
            logger.error(
                f"Не удалось извлечь withdrawal_wallet_id из ответа: {response.body}"
            )

        return created_wallet_id

    async def _execute_withdrawal_test(
        self,
        scenario: WithdrawalTestScenario,
        wallet_id: int,
        withdrawal_wallet_id: int,
        profile: UserProfile
    ) -> WithdrawalTestResult:
        """
        Выполнение одного теста вывода.

        Args:
            scenario: Тестовый сценарий
            wallet_id: ID кошелька пользователя
            withdrawal_wallet_id: ID withdrawal кошелька
            profile: Профиль пользователя

        Returns:
            WithdrawalTestResult с результатом
        """
        logger.info(f"Выполнение теста: {scenario.name} (amount={scenario.amount})")

        # Запоминаем время для поиска withdrawal_request
        request_time = datetime.now()

        # Формируем payload
        payload = self.generator.build_withdrawal_payload(
            amount=scenario.amount,
            wallet_id=wallet_id,
            withdrawal_wallet_id=withdrawal_wallet_id,
            confirm=0
        )

        # Выполняем запрос
        response = await self.valor_client.create_withdrawal_request(
            amount=scenario.amount,
            wallet_id=wallet_id,
            withdrawal_wallet_id=withdrawal_wallet_id,
            confirm=0,
            profile=profile
        )

        # Анализируем результат
        is_success = response.is_success
        error_message = None
        is_warning = False
        warning_message = None

        if not is_success:
            error_message = self._extract_error_message(response)

        # Ожидаем появления withdrawal_request в БД main
        withdrawal_request_data = None
        if is_success:
            # Ищем withdrawal_request в БД main по withdrawal_wallet_id
            withdrawal_request_data = await self.main_db.find_withdrawal_request_by_wallet_id(
                withdrawal_wallet_id=withdrawal_wallet_id,
                wait_seconds=1,
                max_attempts=agent_config.transaction_wait_delay
            )

            if withdrawal_request_data:
                wr_id = withdrawal_request_data['id']
                logger.info(
                    f"withdrawal_request ID={wr_id} найден, "
                    f"status={withdrawal_request_data['status']}"
                )

                # Обновляем статус через API (бэкенд создаёт транзакцию)
                api_response = await self.main_api.process_single_withdrawal_request(wr_id)

                if api_response.is_success:
                    withdrawal_request_data['status'] = 'in_progress'
                    logger.info(
                        f"withdrawal_request ID={wr_id} обработан через API, "
                        f"статус -> 'in_progress'"
                    )
                else:
                    logger.error(
                        f"Ошибка обработки withdrawal_request ID={wr_id} через API: "
                        f"{api_response.error or api_response.body}"
                    )

                response.body['_withdrawal_request'] = withdrawal_request_data
            else:
                logger.warning(
                    f"withdrawal_request для withdrawal_wallet_id={withdrawal_wallet_id} "
                    f"не найден в БД main"
                )

        # Поиск транзакции и запросов к ПС в fin БД
        # Связь: fin.transactions.extra->>'withdrawal_request_id' = withdrawal_requests.id
        fin_transaction_data = None
        fin_transaction_requests = None

        if withdrawal_request_data:
            wr_id = withdrawal_request_data['id']
            fin_wait_attempts = agent_config.transaction_wait_delay

            logger.info(f"Поиск транзакции в fin БД по withdrawal_request_id={wr_id}")

            # Ищем транзакцию в fin БД по withdrawal_request_id (с ожиданием)
            fin_transaction_data = await self._wait_for_fin_transaction(
                withdrawal_request_id=wr_id,
                wait_seconds=2,
                max_attempts=fin_wait_attempts
            )

            if fin_transaction_data:
                fin_tx_id = fin_transaction_data['id']
                logger.info(
                    f"Транзакция найдена в fin БД: ID={fin_tx_id}, "
                    f"status={fin_transaction_data['status']}"
                )
                response.body['_fin_transaction'] = fin_transaction_data

                # Запросы к ПС ищем по fin transaction ID
                fin_transaction_requests = await self._wait_for_transaction_requests(
                    transaction_id=fin_tx_id,
                    wait_seconds=2,
                    max_attempts=fin_wait_attempts
                )

                if fin_transaction_requests:
                    logger.info(
                        f"Найдено {len(fin_transaction_requests)} запросов к ПС "
                        f"для транзакции {fin_tx_id}"
                    )
                    latest_tr = fin_transaction_requests[0]
                    response.body['_transaction_request'] = latest_tr
                    logger.info(
                        f"Последний запрос к ПС: endpoint={latest_tr.get('endpoint')}, "
                        f"status_code={latest_tr.get('status_code')}, "
                        f"duration={latest_tr.get('duration')}ms"
                    )

                    # Проверяем ответ ПС на ошибки
                    ps_error = self._check_ps_response_error(latest_tr)
                    if ps_error:
                        if self._is_insufficient_balance_error(latest_tr):
                            is_warning = True
                            warning_message = ps_error
                            logger.warning(
                                f"ПС: недостаточный баланс для транзакции {fin_tx_id}: {ps_error}"
                            )
                        elif self._is_limit_error(latest_tr):
                            is_warning = True
                            warning_message = ps_error
                            logger.warning(
                                f"ПС: ошибка лимитов для транзакции {fin_tx_id}: {ps_error}"
                            )
                        else:
                            is_success = False
                            error_message = ps_error
                            logger.warning(
                                f"ПС вернула ошибку для транзакции {fin_tx_id}: {ps_error}"
                            )

                else:
                    logger.warning(
                        f"Запросы к ПС не найдены для транзакции {fin_tx_id}"
                    )
            else:
                logger.warning(
                    f"Транзакция не найдена в fin БД для withdrawal_request_id={wr_id}"
                )

        # Проверяем result fin транзакции на ошибки интеграции
        if fin_transaction_data and not error_message and not is_warning:
            fin_error = self._check_fin_transaction_error(fin_transaction_data)
            if fin_error:
                is_success = False
                error_message = fin_error
                logger.warning(
                    f"Ошибка интеграции в result транзакции {fin_transaction_data['id']}: {fin_error}"
                )

        result = WithdrawalTestResult(
            scenario_name=scenario.name,
            is_success=is_success,
            status_code=response.status_code,
            response_body=response.body,
            request_body=payload,
            response_time_ms=response.response_time_ms,
            error_message=error_message,
            is_warning=is_warning,
            warning_message=warning_message,
            withdrawal_request_data=withdrawal_request_data,
            fin_transaction_data=fin_transaction_data,
            fin_transaction_requests=fin_transaction_requests
        )

        if is_warning:
            status_label = 'WARNING'
        elif is_success:
            status_label = 'OK'
        else:
            status_label = 'FAIL'

        logger.info(
            f"Тест '{scenario.name}': {status_label} "
            f"(status={response.status_code}, time={response.response_time_ms:.0f}ms)"
        )

        return result

    async def _wait_for_transaction_id(
        self,
        withdrawal_wallet_id: int,
        wait_seconds: int = 1,
        max_attempts: int = 10
    ) -> Optional[int]:
        """
        Ожидание появления transaction_id в withdrawal_request.

        После обновления статуса на in_progress, transaction_id может
        появиться не сразу. Перечитываем запись из main БД.

        Args:
            withdrawal_wallet_id: ID withdrawal кошелька
            wait_seconds: Задержка между попытками
            max_attempts: Максимальное количество попыток

        Returns:
            transaction_id или None
        """
        for attempt in range(max_attempts):
            await asyncio.sleep(wait_seconds)

            wr_data = await self.main_db.find_withdrawal_request_by_wallet_id(
                withdrawal_wallet_id=withdrawal_wallet_id,
                wait_seconds=0,
                max_attempts=1
            )

            if wr_data and wr_data.get('transaction_id'):
                logger.info(
                    f"transaction_id={wr_data['transaction_id']} появился "
                    f"(попытка {attempt + 1}/{max_attempts})"
                )
                return wr_data['transaction_id']

            logger.debug(
                f"transaction_id ещё не появился, "
                f"попытка {attempt + 1}/{max_attempts}"
            )

        logger.warning(
            f"transaction_id не появился для withdrawal_wallet_id={withdrawal_wallet_id} "
            f"после {max_attempts} попыток"
        )
        return None

    async def _wait_for_fin_transaction(
        self,
        withdrawal_request_id: int,
        wait_seconds: int = 1,
        max_attempts: int = 10
    ) -> Optional[Dict[str, Any]]:
        """
        Ожидание появления транзакции в fin БД по withdrawal_request_id.

        Связь: fin.transactions.extra->>'withdrawal_request_id' = withdrawal_requests.id

        Args:
            withdrawal_request_id: ID withdrawal request из main БД
            wait_seconds: Задержка между попытками
            max_attempts: Максимальное количество попыток

        Returns:
            Данные транзакции или None
        """
        for attempt in range(max_attempts):
            result = await self.db.get_withdrawal_transaction_by_request_id(withdrawal_request_id)
            if result:
                return result

            if attempt < max_attempts - 1:
                logger.debug(
                    f"Транзакция для withdrawal_request_id={withdrawal_request_id} "
                    f"не найдена в fin БД, попытка {attempt + 1}/{max_attempts}"
                )
                await asyncio.sleep(wait_seconds)

        logger.warning(
            f"Транзакция для withdrawal_request_id={withdrawal_request_id} "
            f"не найдена в fin БД после {max_attempts} попыток"
        )
        return None

    async def _wait_for_transaction_requests(
        self,
        transaction_id: int,
        wait_seconds: int = 1,
        max_attempts: int = 10
    ) -> Optional[List[Dict[str, Any]]]:
        """
        Ожидание появления запросов к ПС в fin БД.

        Args:
            transaction_id: ID транзакции
            wait_seconds: Задержка между попытками
            max_attempts: Максимальное количество попыток

        Returns:
            Список запросов к ПС или None
        """
        for attempt in range(max_attempts):
            result = await self.db.get_transaction_requests(transaction_id=transaction_id)
            if result:
                return result

            if attempt < max_attempts - 1:
                logger.debug(
                    f"Запросы к ПС для транзакции {transaction_id} не найдены, "
                    f"попытка {attempt + 1}/{max_attempts}"
                )
                await asyncio.sleep(wait_seconds)

        logger.warning(
            f"Запросы к ПС для транзакции {transaction_id} не найдены "
            f"после {max_attempts} попыток"
        )
        return None

    def _check_ps_response_error(self, transaction_request: Dict[str, Any]) -> Optional[str]:
        """
        Проверка ответа ПС на наличие ошибок.

        Анализирует status_code запроса к ПС и тело ответа (response).
        Возвращает сообщение об ошибке или None если ошибок нет.
        """
        tr_status_code = transaction_request.get('status_code')
        ps_response = transaction_request.get('response', {})
        tx_status = transaction_request.get('transaction_status', '')

        # 1. HTTP status code запроса к ПС >= 400
        if tr_status_code is not None and int(tr_status_code) >= 400:
            ps_msg = self._extract_ps_error_message(ps_response)
            return f"ПС ответила HTTP {tr_status_code}: {ps_msg}" if ps_msg else f"ПС ответила HTTP {tr_status_code}"

        # 2. Проверяем тело ответа ПС по известным форматам
        if isinstance(ps_response, dict):
            # Формат flashpay/eaglepay: {"code": N, "msg": "..."}
            if 'code' in ps_response and 'msg' in ps_response:
                code = ps_response.get('code')
                if code is not None and code != 0:
                    msg = ps_response.get('msg', '')
                    return f"ПС вернула ошибку (code={code}): {msg}"

            # Формат cobranto/p2p: {"status": "...", "status_code": N}
            if 'status' in ps_response and 'status_code' in ps_response:
                status = str(ps_response.get('status', '')).lower()
                if status in ('error', 'failed', 'declined', 'rejected'):
                    return f"ПС вернула статус: {ps_response.get('status')}"

            # Формат epicpay: {"status": N, "msg": "...", "d": {...}} — числовой status != 0
            if 'status' in ps_response and 'msg' in ps_response and 'code' not in ps_response:
                status = ps_response.get('status')
                if isinstance(status, (int, float)) and status != 0:
                    msg = ps_response.get('msg', '')
                    return f"ПС вернула ошибку (status={int(status)}): {msg}"

            # Generic: поле error/errorMessage
            for key in ['error', 'errorMessage', 'error_message']:
                if key in ps_response and ps_response[key]:
                    return f"ПС вернула ошибку: {ps_response[key]}"

        # 3. Статус транзакции declined/failed
        if tx_status in ('declined', 'failed'):
            ps_msg = self._extract_ps_error_message(ps_response)
            return f"Транзакция {tx_status}: {ps_msg}" if ps_msg else f"Транзакция {tx_status}"

        return None

    def _check_fin_transaction_error(self, fin_transaction_data: Dict[str, Any]) -> Optional[str]:
        """
        Проверка поля result и других полей fin транзакции на ошибки интеграции.

        Возвращает сообщение об ошибке или None.
        """
        if not fin_transaction_data:
            return None

        # Проверяем статус транзакции
        status = fin_transaction_data.get('status')
        if status in ('failed', 'declined', 'error'):
            decline_reason = fin_transaction_data.get('decline_reason', '')
            if decline_reason:
                return f"Транзакция {status}: {decline_reason}"
            return f"Транзакция {status}"

        # Проверяем decline_reason даже при других статусах
        decline_reason = fin_transaction_data.get('decline_reason')
        if decline_reason:
            return f"Decline reason: {decline_reason}"

        # Проверяем поле result
        result = fin_transaction_data.get('result')
        if not result:
            return None

        if isinstance(result, str):
            try:
                import json
                result = json.loads(result)
            except (json.JSONDecodeError, TypeError):
                return None

        if not isinstance(result, dict):
            return None

        # result.error (dict с code/message — формат из бага)
        error = result.get('error')
        if error:
            if isinstance(error, dict):
                code = error.get('code', '')
                message = error.get('message', '')
                return f"Ошибка в result транзакции (code={code}): {message}"
            if isinstance(error, str) and error:
                return f"Ошибка в result транзакции: {error}"

        # result.errorMessage / result.error_message
        for key in ('errorMessage', 'error_message'):
            val = result.get(key)
            if val:
                return f"Ошибка в result транзакции: {val}"

        # result.message при error-индикаторном статусе
        result_status = result.get('status')
        if isinstance(result_status, str) and result_status.lower() in ('error', 'failed', 'declined', 'fail'):
            message = result.get('message', '')
            return f"Ошибка в result транзакции (status={result_status}): {message}"

        return None

    def _extract_ps_error_message(self, ps_response) -> str:
        """Извлечение сообщения об ошибке из ответа ПС"""
        if not ps_response:
            return ""

        if not isinstance(ps_response, dict):
            return str(ps_response)

        # flashpay/eaglepay
        if 'code' in ps_response and 'msg' in ps_response:
            msg = ps_response.get('msg', '')
            if msg:
                return str(msg)

        # cobranto/p2p
        if 'status' in ps_response and 'status_code' in ps_response:
            status = ps_response.get('status', '')
            if status:
                return str(status)

        # generic
        for key in ['message', 'msg', 'error', 'errorMessage', 'error_message']:
            if key in ps_response and ps_response[key]:
                return str(ps_response[key])

        # Fallback: возвращаем всё тело ответа ПС
        return str(ps_response)

    def _extract_error_message(self, response: PaymentResponse) -> str:
        """Извлечение сообщения об ошибке из ответа"""
        body = response.body

        # Проверяем разные форматы ошибок
        if 'error' in body:
            if isinstance(body['error'], dict):
                return body['error'].get('message', str(body['error']))
            return str(body['error'])

        if 'message' in body:
            return body['message']

        if 'errors' in body:
            if isinstance(body['errors'], list) and body['errors']:
                return str(body['errors'][0])
            return str(body['errors'])

        if response.error:
            return response.error

        return f"HTTP {response.status_code}"

    def _is_insufficient_balance_error(self, transaction_request: Dict[str, Any]) -> bool:
        """
        Проверка, является ли ошибка ПС недостаточным балансом.

        Недостаточный баланс — не ошибка интеграции, а проблема на стороне ПС/мерчанта.
        Такие случаи помечаются как WARNING, а не FAIL.
        """
        ps_response = transaction_request.get('response', {})
        if not isinstance(ps_response, dict):
            return False

        BALANCE_KEYWORDS = [
            'insufficient balance',
            'insufficient funds',
            'not enough balance',
            'low balance',
            'balance not enough',
            'недостаточно средств',
        ]

        # Проверяем все текстовые поля ответа ПС
        for key in ['message', 'msg', 'error', 'errorMessage', 'error_message', 'status']:
            value = ps_response.get(key)
            if value and isinstance(value, str):
                if any(kw in value.lower() for kw in BALANCE_KEYWORDS):
                    return True

        return False

    def _is_limit_error(self, transaction_request: Dict[str, Any]) -> bool:
        """
        Проверка, является ли ошибка ПС ошибкой по лимитам.

        Ошибки лимитов — не ошибка интеграции, а расхождение настроек лимитов
        между нашей системой и ПС. Такие случаи помечаются как WARNING, а не FAIL.
        """
        ps_response = transaction_request.get('response', {})
        if not isinstance(ps_response, dict):
            return False

        LIMIT_KEYWORDS = [
            'invalid amount',
            'amount limit',
            'min-max',
            'min max',
            'amount valid',
            'limit exceeded',
            'exceeds limit',
            'amount too low',
            'amount too high',
            'minimum amount',
            'maximum amount',
            'below minimum',
            'above maximum',
            'out of range',
            'amount is less',
            'amount is greater',
            'лимит',
        ]

        # Проверяем все текстовые поля ответа ПС
        for key in ['message', 'msg', 'error', 'errorMessage', 'error_message', 'status']:
            value = ps_response.get(key)
            if value and isinstance(value, str):
                if any(kw in value.lower() for kw in LIMIT_KEYWORDS):
                    return True

        return False

    def _determine_overall_status(self, report: WithdrawalTestReport) -> str:
        """Определение общего статуса тестирования"""
        if report.warnings > 0 and report.failed == 0:
            return "warning"
        if report.success_rate >= 80:
            return "ok"
        elif report.success_rate >= 50:
            return "warning"
        else:
            return "critical"

    def _generate_recommendations(
        self,
        report: WithdrawalTestReport,
        method: WithdrawalMethod
    ) -> List[str]:
        """Генерация рекомендаций на основе результатов"""
        recommendations = []

        # Проверяем валидацию полей
        if report.field_validation and not report.field_validation.get('is_valid', True):
            for error in report.field_validation.get('errors', []):
                recommendations.append(
                    f"Поле '{error.get('field')}': добавить {', '.join(error.get('missing', []))}"
                )

        # Проверяем результаты тестов
        if report.failed > 0:
            for result in report.results:
                if not result.is_success and not result.is_warning:
                    recommendations.append(
                        f"Тест '{result.scenario_name}' не прошел: {result.error_message}"
                    )

        # Проверяем warnings (детали уже есть в AI summary и секции TRANSACTION DETAILS)
        if report.warnings > 0:
            has_balance_warning = False
            has_limit_warning = False
            for result in report.results:
                if result.is_warning and result.warning_message:
                    msg_lower = result.warning_message.lower()
                    if 'balance' in msg_lower or 'insufficient' in msg_lower:
                        has_balance_warning = True
                    elif any(kw in msg_lower for kw in ['limit', 'amount', 'min', 'max']):
                        has_limit_warning = True
            if has_balance_warning:
                recommendations.append(
                    "Пополните баланс мерчанта у ПС для полного прохождения тестов вывода"
                )
            if has_limit_warning:
                recommendations.append(
                    "Проверьте соответствие лимитов между системой и ПС"
                )

        # Проверяем лимиты
        if not method.has_limits:
            recommendations.append("Рекомендуется настроить лимиты для метода вывода")

        return recommendations

    def _generate_summary(self, report: WithdrawalTestReport) -> str:
        """Генерация AI резюме"""
        status_text = {
            "ok": "работает корректно",
            "warning": "работает с замечаниями",
            "critical": "требует внимания"
        }

        summary = (
            f"Метод вывода {report.method_name} {status_text.get(report.overall_status, 'протестирован')}. "
            f"Успешность: {report.success_rate:.0f}% ({report.passed}/{report.total_tests}). "
        )

        if report.warnings > 0:
            summary += (
                f"Предупреждений: {report.warnings} (интеграция корректна, "
                f"тесты не завершены полностью из-за внешних причин). "
            )

        summary += f"Среднее время ответа: {report.avg_response_time_ms:.0f}ms."

        return summary

    async def list_available_withdrawal_methods(
        self,
        currency: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Получение списка доступных методов вывода.

        Args:
            currency: Фильтр по валюте

        Returns:
            Список методов вывода
        """
        return await self.db.get_active_withdrawal_methods(currency)

    async def get_user_withdrawal_info(
        self,
        user_id: str
    ) -> Dict[str, Any]:
        """
        Получение информации о withdrawal кошельках пользователя.

        Args:
            user_id: ID пользователя

        Returns:
            Информация о кошельках
        """
        user_wallets = await self.db.get_user_wallets(int(user_id))
        withdrawal_wallets = await self.db.get_user_withdrawal_wallets(int(user_id))

        return {
            'user_id': user_id,
            'wallets': user_wallets,
            'withdrawal_wallets': withdrawal_wallets
        }
