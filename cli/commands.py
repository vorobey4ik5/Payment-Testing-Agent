# cli/commands.py
import click
import asyncio
import json
import logging
import sys
from typing import Optional, List

from core.agent import PaymentTestingAgent
from models.test_result import BatchTestReport
from config.settings import validate_config, agent_config


def setup_logging(verbose: bool = False) -> None:
    """Настройка логирования"""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )


def _parse_method_ids(value: str) -> List[int]:
    """Парсинг строки '1,2,3' в список [1, 2, 3] с валидацией"""
    try:
        ids = [int(x.strip()) for x in value.split(',') if x.strip()]
    except ValueError:
        raise click.BadParameter(f"Неверный формат: '{value}'. Ожидается число или числа через запятую (например: 1791,1792)")
    if not ids:
        raise click.BadParameter("Необходимо указать хотя бы один method-id")
    return ids


@click.group()
@click.option('--verbose', '-v', is_flag=True, help='Детальный вывод')
@click.pass_context
def cli(ctx, verbose: bool):
    """Payment Testing Agent CLI

    Автоматизированное тестирование платежных интеграций.
    """
    ctx.ensure_object(dict)
    ctx.obj['verbose'] = verbose
    setup_logging(verbose)


@cli.command()
@click.option('--method-id', '-m', type=str, required=True, help='ID платежного метода (или несколько через запятую: 1791,1792,1793)')
@click.option('--output-format', '-f', default='text', type=click.Choice(['text', 'json']),
              help='Формат вывода результатов')
@click.option('--telegram', '-t', is_flag=True, help='Отправить отчет в Telegram')
@click.pass_context
def test(ctx, method_id: str, output_format: str, telegram: bool):
    """Запуск тестирования платежного метода

    Автоматически генерирует PDF отчет и отправляет его в Telegram (если --telegram).

    Примеры:

        # Тестирование конкретного метода
        python main.py test --method-id 1

        # Тестирование нескольких методов
        python main.py test -m 1791,1792,1793

        # Полный тест с генерацией PDF и отправкой в Telegram
        python main.py test -m 1 --telegram
    """
    verbose = ctx.obj.get('verbose', False)
    method_ids = _parse_method_ids(method_id)

    # Валидация конфигурации
    errors = validate_config()
    if errors:
        for error in errors:
            click.echo(f"Ошибка конфигурации: {error}", err=True)
        sys.exit(1)

    if len(method_ids) == 1:
        # Одиночный тест — текущая логика
        single_id = method_ids[0]

        async def run_tests():
            async with PaymentTestingAgent(
                telegram_enabled=telegram,
                verbose=verbose
            ) as agent:
                report = await agent.test_payment_method(single_id)
                return report

        click.echo(f"Запуск тестирования метода {single_id} (telegram={telegram})...")

        try:
            report = asyncio.run(run_tests())

            if output_format == 'json':
                click.echo(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
            else:
                _print_report(report)

            if hasattr(report, 'pdf_path') and report.pdf_path:
                click.echo(f"\nPDF отчет: {report.pdf_path}")

        except Exception as e:
            click.echo(f"Ошибка: {e}", err=True)
            if verbose:
                import traceback
                traceback.print_exc()
            sys.exit(1)
    else:
        # Пакетный тест — несколько методов
        async def run_batch_tests():
            async with PaymentTestingAgent(
                telegram_enabled=telegram,
                verbose=verbose
            ) as agent:
                reports = []
                for mid in method_ids:
                    click.echo(f"\n{'=' * 60}")
                    click.echo(f"Тестирование метода {mid}...")
                    click.echo(f"{'=' * 60}")
                    try:
                        report = await agent.test_payment_method(mid)
                        reports.append(report)
                    except Exception as e:
                        click.echo(f"[ERROR] Ошибка тестирования метода {mid}: {e}", err=True)
                        if verbose:
                            import traceback
                            traceback.print_exc()
                return reports

        click.echo(f"Запуск пакетного тестирования методов {', '.join(map(str, method_ids))} (telegram={telegram})...")

        try:
            reports = asyncio.run(run_batch_tests())

            if not reports:
                click.echo("[ERROR] Ни один метод не был успешно протестирован", err=True)
                sys.exit(1)

            batch = BatchTestReport(
                reports=reports,
                total_methods=len(reports),
                successful_methods=sum(1 for r in reports if r.overall_status == "ok")
            )

            if output_format == 'json':
                click.echo(json.dumps(batch.to_dict(), indent=2, ensure_ascii=False))
            else:
                # Выводим каждый отчет
                for report in reports:
                    _print_single_report(report)
                    if hasattr(report, 'pdf_path') and report.pdf_path:
                        click.echo(f"\nPDF отчет: {report.pdf_path}")
                # Выводим сводку
                _print_batch_report(batch)

            # Telegram: отправляем батч-саммари
            if telegram:
                async def send_batch():
                    from integrations.telegram_bot import TelegramReporter
                    async with TelegramReporter(enabled=True) as reporter:
                        await reporter.send_batch_report(batch)

                asyncio.run(send_batch())

        except Exception as e:
            click.echo(f"Ошибка: {e}", err=True)
            if verbose:
                import traceback
                traceback.print_exc()
            sys.exit(1)


def _print_report(report) -> None:
    """Вывод отчета в текстовом формате"""
    # Проверяем тип отчета
    if hasattr(report, 'reports'):  # BatchTestReport
        _print_batch_report(report)
    else:  # TestReport
        _print_single_report(report)


def _print_single_report(report) -> None:
    """Вывод одиночного отчета"""
    status_icons = {
        'ok': '[OK]',
        'warning': '[WARN]',
        'critical': '[CRIT]'
    }
    icon = status_icons.get(report.overall_status, '[?]')

    click.echo("")
    click.echo(f"{icon} Отчет тестирования платежного метода")
    click.echo("=" * 60)

    # Информация о платежном методе
    click.echo("")
    click.echo("ИНФОРМАЦИЯ О МЕТОДЕ:")
    click.echo("-" * 40)
    click.echo(f"  ID:          {report.method_id}")
    click.echo(f"  Name:        {report.method_name}")
    click.echo(f"  Alias:       {report.method_alias or 'N/A'}")
    click.echo(f"  Merchant ID: {report.merchant_id or 'N/A'}")
    click.echo(f"  Currency:    {report.currency or 'N/A'}")

    # Лимиты
    if report.amount_min is not None or report.amount_max is not None:
        min_str = f"{report.amount_min:,.2f}" if report.amount_min else "N/A"
        max_str = f"{report.amount_max:,.2f}" if report.amount_max else "N/A"
        click.echo(f"  Лимиты:      {min_str} - {max_str} {report.currency or ''}")

    # Fields
    if report.fields:
        click.echo(f"  Fields:")
        for field in report.fields:
            if isinstance(field, dict):
                field_name = field.get('name', field.get('key', 'unknown'))
                field_type = field.get('type', 'text')
                required = field.get('rules', {}).get('required', False) if isinstance(field.get('rules'), dict) else False
                req_mark = "*" if required else ""
                click.echo(f"    - {field_name}{req_mark} ({field_type})")

    # Валидация полей
    if report.field_validation:
        click.echo("")
        click.echo("ВАЛИДАЦИЯ ПОЛЕЙ:")
        click.echo("-" * 40)
        validation = report.field_validation
        is_valid = validation.get('is_valid', True)
        total_fields = validation.get('total_fields', 0)
        errors = validation.get('errors', [])

        if is_valid:
            click.echo(f"  [OK] Валидация пройдена ({total_fields} полей)")
        else:
            click.echo(f"  [FAIL] Валидация не пройдена ({len(errors)} ошибок)")
            for error in errors:
                field_name = error.get('field', 'unknown')
                missing = error.get('missing', [])
                click.echo(f"    - {field_name}: отсутствуют {', '.join(missing)}")

    click.echo("")
    click.echo("РЕЗУЛЬТАТЫ ТЕСТИРОВАНИЯ:")
    click.echo("-" * 40)
    click.echo(f"  Всего тестов:        {report.total_tests}")
    click.echo(f"  Успешных:            {report.passed}")
    click.echo(f"  Неудачных:           {report.failed}")
    click.echo(f"  Предупреждений:      {report.warnings}")
    click.echo(f"  Успешность:          {report.success_rate:.1f}%")
    click.echo(f"  Среднее время:       {report.avg_response_time_ms:.0f}ms")

    if report.ai_summary:
        click.echo("")
        click.echo("РЕЗЮМЕ:")
        click.echo("-" * 40)
        click.echo(f"  {report.ai_summary}")

    if report.recommendations:
        click.echo("")
        click.echo("РЕКОМЕНДАЦИИ:")
        click.echo("-" * 40)
        for rec in report.recommendations:
            click.echo(f"  - {rec}")

    # Детали тестов с анализом ответов ПС
    click.echo("")
    click.echo("ДЕТАЛИ ТРАНЗАКЦИЙ:")
    click.echo("-" * 40)

    for i, result in enumerate(report.results, 1):
        if getattr(result, 'is_warning', False):
            status = "[WARN]"
        elif result.is_success:
            status = "[OK]"
        else:
            status = "[FAIL]"
        click.echo("")
        click.echo(f"  {i}. {status} {result.scenario_name}")
        click.echo(f"     Сумма: {result.request_body.get('amount', 'N/A')} {report.currency or ''}")
        click.echo(f"     Время ответа: {result.response_time_ms:.0f}ms")
        click.echo(f"     HTTP статус: {result.status_code}")

        if result.error_message:
            click.echo(f"     Ошибка: {result.error_message}")

        if getattr(result, 'warning_message', None):
            click.echo(f"     Предупреждение: {result.warning_message}")

        # Анализ ответа платежной системы из transaction_requests
        tr_data = result.response_body.get('_transaction_request', {})
        if tr_data:
            click.echo("")
            click.echo("     --- Ответ платежной системы ---")
            click.echo(f"     Endpoint: {tr_data.get('endpoint', 'N/A')}")
            click.echo(f"     Status Code: {tr_data.get('status_code', 'N/A')}")
            click.echo(f"     Duration: {tr_data.get('duration', 'N/A')}ms")

            ps_response = tr_data.get('response', {})
            if ps_response and isinstance(ps_response, dict):
                # Определяем формат ответа ПС и выводим соответствующие данные
                _print_ps_response(ps_response)

            tx_status = tr_data.get('transaction_status')
            if tx_status:
                click.echo(f"     Transaction Status: {tx_status}")

        # Redirect page validation
        rd = result.redirect_validation if hasattr(result, 'redirect_validation') else None
        if rd and isinstance(rd, dict) and rd.get('was_validated'):
            _print_redirect_validation(rd)

    click.echo("")
    click.echo("=" * 60)


def _print_ps_response(ps_response: dict) -> None:
    """Вывод ответа платежной системы с поддержкой разных форматов"""

    # Формат 1: cobranto/p2p (status, status_code, card, details)
    if 'status' in ps_response and 'status_code' in ps_response:
        ps_status = ps_response.get('status', 'N/A')
        ps_status_code = ps_response.get('status_code', 'N/A')
        ps_id = ps_response.get('id')
        ps_amount = ps_response.get('amount')
        ps_fee = ps_response.get('fee')

        click.echo(f"     PS Status: {ps_status}")
        click.echo(f"     PS Status Code: {ps_status_code}")
        if ps_id:
            click.echo(f"     PS Transaction ID: {ps_id}")
        if ps_amount:
            click.echo(f"     PS Amount: {ps_amount}")
        if ps_fee and ps_fee != "0.00":
            click.echo(f"     PS Fee: {ps_fee}")

        # Данные карты/счета
        card_data = ps_response.get('card')
        if card_data and isinstance(card_data, dict):
            card_number = card_data.get('number')
            recipient = card_data.get('recipient_name')
            if card_number:
                click.echo(f"     Card/Account: {card_number}")
            if recipient:
                click.echo(f"     Recipient: {recipient}")

        # Детали (redirect_url, payment_form)
        details = ps_response.get('details', {})
        if details and isinstance(details, dict):
            payment_form = details.get('payment_form')
            if payment_form:
                url_display = payment_form[:60] + "..." if len(str(payment_form)) > 60 else payment_form
                click.echo(f"     Payment Form: {url_display}")

    # Формат 2: flashpay/eaglepay (code, msg, data)
    elif 'code' in ps_response and 'msg' in ps_response:
        code = ps_response.get('code')
        msg = ps_response.get('msg', 'N/A')
        data = ps_response.get('data', {})

        # Определяем статус по code
        status = "SUCCESS" if code == 0 else f"ERROR (code={code})"
        click.echo(f"     PS Status: {status}")
        click.echo(f"     PS Message: {msg}")

        if data and isinstance(data, dict):
            order_id = data.get('payOrderId') or data.get('mchOrderNo')
            order_state = data.get('orderState')
            pay_data = data.get('payData')
            pay_type = data.get('payDataType')

            if order_id:
                click.echo(f"     PS Order ID: {order_id}")
            if order_state is not None:
                state_map = {0: 'created', 1: 'pending', 2: 'success', 3: 'failed'}
                state_str = state_map.get(order_state, str(order_state))
                click.echo(f"     PS Order State: {state_str}")
            if pay_type:
                click.echo(f"     Pay Type: {pay_type}")
            if pay_data:
                url_display = pay_data[:70] + "..." if len(str(pay_data)) > 70 else pay_data
                click.echo(f"     Pay URL: {url_display}")

    # Формат 3: универсальный (пробуем извлечь типичные поля)
    else:
        # Пробуем найти общие поля
        for key in ['transactionId', 'transaction_id', 'orderId', 'order_id', 'id']:
            if key in ps_response:
                click.echo(f"     PS ID: {ps_response[key]}")
                break

        for key in ['status', 'state', 'result']:
            if key in ps_response:
                click.echo(f"     PS Status: {ps_response[key]}")
                break

        for key in ['message', 'msg', 'error', 'errorMessage']:
            if key in ps_response and ps_response[key]:
                click.echo(f"     PS Message: {ps_response[key]}")
                break

        for key in ['redirectUrl', 'redirect_url', 'payUrl', 'pay_url', 'url']:
            if key in ps_response and ps_response[key]:
                url = ps_response[key]
                url_display = url[:70] + "..." if len(str(url)) > 70 else url
                click.echo(f"     PS URL: {url_display}")
                break


def _print_redirect_validation(rd: dict) -> None:
    """Display redirect page validation results"""
    click.echo("")
    click.echo("     --- Redirect Page Validation ---")

    url = rd.get('url', '')
    if url:
        url_display = url[:70] + "..." if len(url) > 70 else url
        click.echo(f"     URL: {url_display}")

    http_status = rd.get('http_status')
    if http_status is not None:
        click.echo(f"     HTTP Status: {http_status}")

    title = rd.get('page_title')
    if title:
        click.echo(f"     Page Title: {title[:60]}")

    load_time = rd.get('load_time_ms', 0)
    if load_time:
        click.echo(f"     Load Time: {load_time:.0f}ms")

    is_ok = rd.get('is_page_ok', False)
    if is_ok:
        click.echo(f"     Page Status: [OK] Page loaded correctly")
    else:
        click.echo(f"     Page Status: [FAIL] Issues detected")
        errors = rd.get('detected_errors', [])
        for error in errors[:5]:
            click.echo(f"       - {error[:100]}")

    # AI analysis
    ai = rd.get('ai_analysis')
    if ai and isinstance(ai, dict):
        summary = ai.get('summary', '')
        page_type = ai.get('page_type', '')
        if summary:
            safe_summary = summary[:100].encode('ascii', errors='replace').decode('ascii')
            click.echo(f"     AI Analysis: [{page_type}] {safe_summary}")

    screenshot = rd.get('screenshot_path')
    if screenshot:
        click.echo(f"     Screenshot: {screenshot}")


def _print_batch_report(report) -> None:
    """Вывод пакетного отчета"""
    status_icons = {
        'ok': '[OK]',
        'warning': '[WARN]',
        'critical': '[CRIT]'
    }
    icon = status_icons.get(report.overall_status, '[?]')

    click.echo("")
    click.echo(f"{icon} Пакетный отчет тестирования")
    click.echo("=" * 50)
    click.echo(f"Всего методов: {report.total_methods}")
    click.echo(f"Успешных: {report.successful_methods}")
    click.echo(f"С проблемами: {report.failed_methods}")
    click.echo("")

    click.echo("Детализация по методам:")
    for r in report.reports:
        status_icon = status_icons.get(r.overall_status, '[?]')
        click.echo(f"  {status_icon} {r.method_name}: {r.success_rate:.0f}% ({r.passed}/{r.total_tests})")


@cli.command()
@click.option('--method-id', '-m', type=str, required=True, help='ID метода вывода (или несколько через запятую: 552,566,570)')
@click.option('--merchant-id', '-M', type=int, default=None, help='ID мерчанта (опционально)')
@click.option('--wallet-id', '-w', type=int, default=None, help='ID кошелька пользователя (берётся из профиля если не указан)')
@click.option('--withdrawal-wallet-id', '-ww', type=int, default=None, help='ID withdrawal кошелька (создаётся через API если не указан)')
@click.option('--amount', '-a', type=float, default=None, help='Сумма вывода (по умолчанию min лимит)')
@click.option('--output-format', '-f', default='text', type=click.Choice(['text', 'json']),
              help='Формат вывода результатов')
@click.option('--telegram', '-t', is_flag=True, help='Отправить отчет в Telegram')
@click.pass_context
def test_withdrawal(ctx, method_id: str, merchant_id: Optional[int], wallet_id: Optional[int],
                    withdrawal_wallet_id: Optional[int], amount: Optional[float],
                    output_format: str, telegram: bool):
    """Запуск тестирования метода вывода средств

    Примеры:

        # Автоматическое тестирование (withdrawal_wallet создаётся через API)
        python main.py test-withdrawal -m 552 -M 893

        # Тестирование нескольких методов вывода
        python main.py test-withdrawal -m 552,566,570

        # Тестирование с указанием wallet_id из профиля
        python main.py test-withdrawal -m 552 -M 893 -w 123106

        # Тестирование с существующим withdrawal_wallet_id
        python main.py test-withdrawal -m 552 -w 123106 -ww 3180

        # Тестирование с указанием суммы
        python main.py test-withdrawal -m 552 -M 893 -a 1000

    Параметры:
    - method_id: ID метода вывода (или несколько через запятую)
    - merchant_id: ID мерчанта (рекомендуется для автоматического создания withdrawal wallet)
    - wallet_id: ID кошелька пользователя (берётся из профиля USER_PROFILE_<GEO>_WALLET_ID)
    - withdrawal_wallet_id: Если не указан - создаётся автоматически через API
    """
    verbose = ctx.obj.get('verbose', False)
    method_ids = _parse_method_ids(method_id)

    # Валидация конфигурации
    errors = validate_config()
    if errors:
        for error in errors:
            click.echo(f"Ошибка конфигурации: {error}", err=True)
        sys.exit(1)

    if len(method_ids) == 1:
        # Одиночный тест — текущая логика
        single_id = method_ids[0]

        async def run_tests():
            from core.withdrawal_agent import WithdrawalTestingAgent
            async with WithdrawalTestingAgent(
                telegram_enabled=telegram,
                verbose=verbose
            ) as agent:
                report = await agent.test_withdrawal_method(
                    method_id=single_id,
                    merchant_id=merchant_id,
                    wallet_id=wallet_id,
                    withdrawal_wallet_id=withdrawal_wallet_id,
                    amount=amount
                )
                return report

        click.echo(f"Запуск тестирования метода вывода {single_id}...")
        if merchant_id:
            click.echo(f"  merchant_id={merchant_id}")
        if wallet_id:
            click.echo(f"  wallet_id={wallet_id}")
        if withdrawal_wallet_id:
            click.echo(f"  withdrawal_wallet_id={withdrawal_wallet_id}")
        else:
            click.echo(f"  withdrawal_wallet будет создан автоматически через API")
        if amount:
            click.echo(f"  amount={amount}")

        try:
            report = asyncio.run(run_tests())

            if output_format == 'json':
                click.echo(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
            else:
                _print_withdrawal_report(report)

        except Exception as e:
            click.echo(f"Ошибка: {e}", err=True)
            if verbose:
                import traceback
                traceback.print_exc()
            sys.exit(1)
    else:
        # Пакетный тест — несколько методов вывода
        async def run_batch_tests():
            from core.withdrawal_agent import WithdrawalTestingAgent
            async with WithdrawalTestingAgent(
                telegram_enabled=telegram,
                verbose=verbose
            ) as agent:
                reports = []
                for mid in method_ids:
                    click.echo(f"\n{'=' * 60}")
                    click.echo(f"Тестирование метода вывода {mid}...")
                    click.echo(f"{'=' * 60}")
                    try:
                        report = await agent.test_withdrawal_method(
                            method_id=mid,
                            merchant_id=merchant_id,
                            wallet_id=wallet_id,
                            withdrawal_wallet_id=withdrawal_wallet_id,
                            amount=amount
                        )
                        reports.append(report)
                    except Exception as e:
                        click.echo(f"[ERROR] Ошибка тестирования метода вывода {mid}: {e}", err=True)
                        if verbose:
                            import traceback
                            traceback.print_exc()
                return reports

        click.echo(f"Запуск пакетного тестирования методов вывода {', '.join(map(str, method_ids))} (telegram={telegram})...")
        if merchant_id:
            click.echo(f"  merchant_id={merchant_id}")
        if wallet_id:
            click.echo(f"  wallet_id={wallet_id}")
        if withdrawal_wallet_id:
            click.echo(f"  withdrawal_wallet_id={withdrawal_wallet_id}")
        if amount:
            click.echo(f"  amount={amount}")

        try:
            reports = asyncio.run(run_batch_tests())

            if not reports:
                click.echo("[ERROR] Ни один метод вывода не был успешно протестирован", err=True)
                sys.exit(1)

            if output_format == 'json':
                click.echo(json.dumps({
                    "total_methods": len(reports),
                    "successful_methods": sum(1 for r in reports if r.overall_status == "ok"),
                    "reports": [r.to_dict() for r in reports]
                }, indent=2, ensure_ascii=False))
            else:
                # Выводим каждый отчет
                for report in reports:
                    _print_withdrawal_report(report)
                # Выводим сводку
                _print_withdrawal_batch_summary(reports)

        except Exception as e:
            click.echo(f"Ошибка: {e}", err=True)
            if verbose:
                import traceback
                traceback.print_exc()
            sys.exit(1)


def _print_withdrawal_report(report) -> None:
    """Вывод отчета о тестировании метода вывода"""
    status_icons = {
        'ok': '[OK]',
        'warning': '[WARN]',
        'critical': '[CRIT]'
    }
    icon = status_icons.get(report.overall_status, '[?]')

    click.echo("")
    click.echo(f"{icon} Отчет тестирования метода вывода")
    click.echo("=" * 60)

    # Информация о методе
    click.echo("")
    click.echo("ИНФОРМАЦИЯ О МЕТОДЕ ВЫВОДА:")
    click.echo("-" * 40)
    click.echo(f"  ID:            {report.method_id}")
    click.echo(f"  Name:          {report.method_name}")
    click.echo(f"  Alias:         {report.method_alias or 'N/A'}")
    click.echo(f"  Merchant:      {report.merchant_name or 'N/A'} (ID: {report.merchant_id or 'N/A'})")
    click.echo(f"  Currency:      {report.currency or 'N/A'}")

    # Лимиты
    if report.amount_min is not None or report.amount_max is not None:
        min_str = f"{report.amount_min:,.2f}" if report.amount_min else "N/A"
        max_str = f"{report.amount_max:,.2f}" if report.amount_max else "N/A"
        click.echo(f"  Лимиты:        {min_str} - {max_str} {report.currency or ''}")

    # Fields
    if report.fields:
        click.echo(f"  Fields ({len(report.fields)}):")
        for field in report.fields[:5]:  # Показываем первые 5
            if isinstance(field, dict):
                field_name = field.get('name', 'unknown')
                field_type = field.get('type', 'text')
                label = field.get('label', '')
                click.echo(f"    - {field_name} ({field_type}): {label}")

    # Валидация полей
    if report.field_validation:
        click.echo("")
        click.echo("ВАЛИДАЦИЯ ПОЛЕЙ:")
        click.echo("-" * 40)
        validation = report.field_validation
        is_valid = validation.get('is_valid', True)
        total_fields = validation.get('total_fields', 0)
        errors = validation.get('errors', [])

        if is_valid:
            click.echo(f"  [OK] Валидация пройдена ({total_fields} полей)")
        else:
            click.echo(f"  [FAIL] Валидация не пройдена ({len(errors)} ошибок)")
            for error in errors[:5]:
                field_name = error.get('field', 'unknown')
                missing = error.get('missing', [])
                click.echo(f"    - {field_name}: отсутствуют {', '.join(missing)}")

    click.echo("")
    click.echo("РЕЗУЛЬТАТЫ ТЕСТИРОВАНИЯ:")
    click.echo("-" * 40)
    click.echo(f"  Всего тестов:        {report.total_tests}")
    click.echo(f"  Успешных:            {report.passed}")
    click.echo(f"  Неудачных:           {report.failed}")
    if hasattr(report, 'warnings'):
        click.echo(f"  Предупреждений:      {report.warnings}")
    click.echo(f"  Успешность:          {report.success_rate:.1f}%")
    click.echo(f"  Среднее время:       {report.avg_response_time_ms:.0f}ms")

    if report.ai_summary:
        click.echo("")
        click.echo("РЕЗЮМЕ:")
        click.echo("-" * 40)
        click.echo(f"  {report.ai_summary}")

    if report.recommendations:
        click.echo("")
        click.echo("РЕКОМЕНДАЦИИ:")
        click.echo("-" * 40)
        for rec in report.recommendations[:5]:
            click.echo(f"  - {rec}")

    # Детали тестов
    click.echo("")
    click.echo("ДЕТАЛИ ТЕСТОВ:")
    click.echo("-" * 40)

    for i, result in enumerate(report.results, 1):
        if getattr(result, 'is_warning', False):
            status = "[WARN]"
        elif result.is_success:
            status = "[OK]"
        else:
            status = "[FAIL]"
        click.echo("")
        click.echo(f"  {i}. {status} {result.scenario_name}")
        click.echo(f"     Сумма: {result.request_body.get('amount', 'N/A')} {report.currency or ''}")
        click.echo(f"     Время ответа: {result.response_time_ms:.0f}ms")
        click.echo(f"     HTTP статус: {result.status_code}")

        if result.error_message:
            click.echo(f"     Ошибка: {result.error_message}")

        if getattr(result, 'warning_message', None):
            click.echo(f"     Предупреждение: {result.warning_message}")

        # Данные из withdrawal_requests (main БД)
        if result.withdrawal_request_data:
            wr = result.withdrawal_request_data
            click.echo("")
            click.echo("     --- Withdrawal Request (main БД) ---")
            click.echo(f"     WR ID: {wr.get('id')}")
            click.echo(f"     Status: {wr.get('status')}")
            click.echo(f"     Amount: {wr.get('amount')}")
            click.echo(f"     Transaction ID: {wr.get('transaction_id', 'N/A')}")

        # Данные транзакции из fin БД
        if result.fin_transaction_data:
            tx = result.fin_transaction_data
            click.echo("")
            click.echo("     --- Транзакция (fin БД) ---")
            click.echo(f"     Fin Transaction ID: {tx.get('id')}")
            click.echo(f"     Type: {tx.get('type')}")
            click.echo(f"     Amount: {tx.get('amount')} {tx.get('currency', '')}")
            click.echo(f"     Status: {tx.get('status')}")
            if tx.get('decline_reason'):
                click.echo(f"     Decline Reason: {tx.get('decline_reason')}")
            click.echo(f"     Created: {tx.get('created_at')}")
            # Результат от ПС из поля result
            tx_result = tx.get('result')
            if tx_result and isinstance(tx_result, dict):
                ps_data = tx_result.get('data', {})
                if isinstance(ps_data, dict) and ps_data.get('response'):
                    ps_resp = ps_data['response']
                    if isinstance(ps_resp, dict) and ps_resp.get('message'):
                        click.echo(f"     PS Message: {ps_resp['message']}")

        # Запросы к платежной системе из fin БД
        if result.fin_transaction_requests:
            click.echo("")
            click.echo("     --- Ответ платежной системы (fin БД) ---")
            for tr in result.fin_transaction_requests:
                click.echo(f"     Endpoint: {tr.get('endpoint', 'N/A')}")
                click.echo(f"     Status Code: {tr.get('status_code', 'N/A')}")
                click.echo(f"     Duration: {tr.get('duration', 'N/A')}ms")

                ps_response = tr.get('response', {})
                if ps_response and isinstance(ps_response, dict):
                    _print_ps_response(ps_response)

    click.echo("")
    click.echo("=" * 60)


def _print_withdrawal_batch_summary(reports: list) -> None:
    """Вывод сводки по пакету withdrawal тестов"""
    status_icons = {
        'ok': '[OK]',
        'warning': '[WARN]',
        'critical': '[CRIT]'
    }

    successful = sum(1 for r in reports if r.overall_status == "ok")
    total = len(reports)

    if successful == total:
        overall_icon = '[OK]'
    elif successful == 0:
        overall_icon = '[CRIT]'
    else:
        overall_icon = '[WARN]'

    click.echo("")
    click.echo(f"{overall_icon} Сводка пакетного тестирования методов вывода")
    click.echo("=" * 50)
    click.echo(f"Всего методов: {total}")
    click.echo(f"Успешных: {successful}")
    click.echo(f"С проблемами: {total - successful}")
    click.echo("")

    click.echo("Детализация по методам:")
    for r in reports:
        status_icon = status_icons.get(r.overall_status, '[?]')
        click.echo(f"  {status_icon} {r.method_name} (ID: {r.method_id}): {r.success_rate:.0f}% ({r.passed}/{r.total_tests})")


@cli.command()
@click.option('--currency', '-c', help='Фильтр по валюте (PHP, INR, BRL, etc.)')
@click.pass_context
def list_withdrawal_methods(ctx, currency: Optional[str]):
    """Список активных методов вывода

    Примеры:

        # Все методы вывода
        python main.py list-withdrawal-methods

        # Методы для BRL
        python main.py list-withdrawal-methods -c BRL
    """
    async def run():
        from core.withdrawal_agent import WithdrawalTestingAgent
        async with WithdrawalTestingAgent() as agent:
            methods = await agent.list_available_withdrawal_methods(currency)
            return methods

    try:
        methods = asyncio.run(run())

        click.echo("")
        click.echo(f"Активные методы вывода{f' ({currency})' if currency else ''}:")
        click.echo("-" * 60)

        if not methods:
            click.echo("  Методы не найдены")
        else:
            for m in methods:
                limits = ""
                if m.get('amount_min') or m.get('amount_max'):
                    min_amt = f"{m.get('amount_min', 0):,.0f}"
                    max_amt = f"{m.get('amount_max', 0):,.0f}"
                    limits = f" [{min_amt} - {max_amt}]"
                click.echo(f"  ID: {m['id']:4d} | {m['name'][:40]:40s} | {m.get('currency_code', 'N/A'):4s}{limits}")

        click.echo("")
        click.echo(f"Всего: {len(methods)}")

    except Exception as e:
        click.echo(f"Ошибка: {e}", err=True)
        sys.exit(1)


async def _analyze_withdrawal_request(main_db, withdrawal_request_id: int, verbose: bool = False):
    """Анализ withdrawal request: получение транзакции и запросов к ПС"""
    import asyncio
    from core.db_connector import FinDatabaseConnector

    click.echo(f"\nАнализ withdrawal request...")

    # Получаем withdrawal_request из main БД для получения transaction_id
    wr_query = f"SELECT id, user_id, transaction_id, amount, status FROM public.withdrawal_requests WHERE id = {withdrawal_request_id}"

    try:
        # Простой запрос к main БД для получения transaction_id
        import psycopg2
        from config.settings import main_db_config

        conn_params = {
            'host': main_db_config.host,
            'port': main_db_config.port,
            'dbname': main_db_config.database,
            'user': main_db_config.user,
            'password': main_db_config.password,
            'sslmode': main_db_config.sslmode,
        }

        def _get_wr():
            with psycopg2.connect(**conn_params) as conn:
                with conn.cursor() as cur:
                    cur.execute(wr_query)
                    row = cur.fetchone()
                    if row:
                        return {
                            'id': row[0],
                            'user_id': row[1],
                            'transaction_id': row[2],
                            'amount': row[3],
                            'status': row[4]
                        }
                    return None

        wr = await asyncio.to_thread(_get_wr)

        if not wr or not wr.get('transaction_id'):
            click.echo(f"[WARN] Withdrawal request {withdrawal_request_id} не найден или не имеет transaction_id")
            return

        transaction_id = wr['transaction_id']
        click.echo(f"  Withdrawal request ID: {withdrawal_request_id}")
        click.echo(f"  Transaction ID: {transaction_id}")
        click.echo(f"  User ID: {wr.get('user_id')}")
        click.echo(f"  Amount: {wr.get('amount')}")
        click.echo(f"  WR Status: {wr.get('status')}")

    except Exception as e:
        click.echo(f"[ERROR] Ошибка получения withdrawal request: {e}")
        return

    # Используем fin БД для получения транзакции и запросов к ПС
    fin_db = FinDatabaseConnector()
    await fin_db.connect()

    try:
        # 1. Получаем withdrawal transaction из fin БД
        withdrawal_tx = await fin_db.get_withdrawal_transaction_by_id(transaction_id)

        if not withdrawal_tx:
            click.echo(f"\n[WARN] Transaction {transaction_id} не найдена в fin БД")
            return

        click.echo(f"\nWithdrawal Transaction (fin БД):")
        click.echo(f"  Transaction ID: {withdrawal_tx['id']}")
        click.echo(f"  Type: {withdrawal_tx['type']}")
        click.echo(f"  Amount: {withdrawal_tx['amount']}")
        click.echo(f"  Status: {withdrawal_tx['status']}")
        click.echo(f"  Created: {withdrawal_tx['created_at']}")

        # 2. Получаем transaction_requests из fin БД через существующий метод
        # Используем метод get_transaction_requests_for_transaction
        tx_requests = await fin_db.get_transaction_requests_for_transaction(transaction_id)

        if not tx_requests or len(tx_requests) == 0:
            click.echo(f"\n[WARN] Transaction requests не найдены для transaction {withdrawal_tx['id']}")
            return

        # Берем последний запрос
        tx_request = tx_requests[-1]

        click.echo(f"\nПлатежная система (Transaction Request):")
        click.echo(f"  Endpoint: {tx_request.get('endpoint', 'N/A')}")
        click.echo(f"  HTTP Status: {tx_request.get('status_code', 'N/A')}")
        click.echo(f"  Duration: {tx_request.get('duration', 'N/A')}ms")
        click.echo(f"  Created: {tx_request.get('created_at', 'N/A')}")

        # 3. Анализируем ответ ПС
        ps_response = tx_request.get('response', {})
        if ps_response and isinstance(ps_response, dict):
            click.echo(f"\nОтвет платежной системы:")
            _print_ps_response(ps_response)

        if verbose and tx_request.get('request'):
            click.echo(f"\nЗапрос к ПС:")
            click.echo(f"  {json.dumps(tx_request['request'], ensure_ascii=False, indent=2)}")

    finally:
        await fin_db.close()


@cli.command()
@click.option('--request-id', '-r', type=int, default=None, help='ID конкретного withdrawal request')
@click.option('--user-id', '-u', type=int, default=None, help='Фильтр по user_id')
@click.option('--limit', '-l', type=int, default=1, help='Количество pending requests для обработки')
@click.option('--list-only', is_flag=True, help='Только вывести список pending requests без обработки')
@click.pass_context
def process_withdrawal_request(ctx, request_id: Optional[int], user_id: Optional[int],
                                limit: int, list_only: bool):
    """Обработка withdrawal request (изменение статуса pending -> in_progress)

    Примеры:

        # Обработать конкретный withdrawal request по ID
        python main.py process-withdrawal-request -r 4022

        # Обработать последний pending request
        python main.py process-withdrawal-request

        # Обработать 3 последних pending requests
        python main.py process-withdrawal-request -l 3

        # Только показать список pending requests
        python main.py process-withdrawal-request --list-only -l 10

        # Обработать pending request конкретного пользователя
        python main.py process-withdrawal-request -u 7667
    """
    verbose = ctx.obj.get('verbose', False)

    # Валидация конфигурации
    errors = validate_config()
    if errors:
        for error in errors:
            click.echo(f"Ошибка конфигурации: {error}", err=True)
        sys.exit(1)

    async def run():
        from core.db_connector import MainDatabaseConnector
        from integrations.main_api import MainAPIClient

        main_db = MainDatabaseConnector()

        try:
            # Если указан конкретный request_id
            if request_id:
                click.echo(f"Обработка withdrawal request ID: {request_id}")

                async with MainAPIClient() as client:
                    response = await client.process_single_withdrawal_request(request_id)

                    if response.is_success:
                        click.echo(f"[OK] Статус успешно изменён на 'in_progress'")
                        if verbose:
                            click.echo(f"  Response: {json.dumps(response.body, ensure_ascii=False)}")
                    else:
                        click.echo(f"[ERROR] Ошибка: {response.error or response.body}", err=True)
                        sys.exit(1)

                # Анализируем транзакцию и запросы к ПС
                await _analyze_withdrawal_request(main_db, request_id, verbose)

                return

            # Получаем pending requests из БД
            pending_requests = await main_db.get_pending_withdrawal_requests(
                limit=limit,
                user_id=user_id
            )

            if not pending_requests:
                click.echo("Pending withdrawal requests не найдены")
                return

            # Выводим список
            click.echo(f"\nНайдено {len(pending_requests)} pending withdrawal request(s):")
            click.echo("-" * 80)
            for wr in pending_requests:
                click.echo(
                    f"ID: {wr['id']:6d} | User: {wr['user_id']:6d} | "
                    f"Amount: {wr['amount']:8.2f} | Status: {wr['status']:10s} | "
                    f"Created: {wr['created_at']}"
                )

            if list_only:
                return

            # Обработка через API
            request_ids = [wr['id'] for wr in pending_requests]

            click.echo(f"\nОбработка {len(request_ids)} withdrawal request(s) через API...")

            async with MainAPIClient() as client:
                response = await client.process_withdrawal_requests(request_ids)

                if response.is_success:
                    click.echo(f"[OK] Статусы успешно изменены на 'in_progress'")
                    click.echo(f"  Обработано: {len(request_ids)} request(s)")
                    if verbose:
                        click.echo(f"  Response: {json.dumps(response.body, ensure_ascii=False)}")

                    # Анализируем каждый withdrawal request
                    for req_id in request_ids:
                        click.echo(f"\n{'=' * 80}")
                        click.echo(f"Анализ withdrawal request ID: {req_id}")
                        click.echo(f"{'=' * 80}")
                        await _analyze_withdrawal_request(main_db, req_id, verbose)
                else:
                    click.echo(f"[ERROR] Ошибка: {response.error or response.body}", err=True)
                    sys.exit(1)

        except Exception as e:
            click.echo(f"Ошибка: {e}", err=True)
            if verbose:
                import traceback
                traceback.print_exc()
            sys.exit(1)
        finally:
            await main_db.close()

    try:
        asyncio.run(run())
    except Exception as e:
        click.echo(f"Ошибка: {e}", err=True)
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


@cli.command()
@click.argument('file_path', type=click.Path(exists=True))
@click.option('--caption', '-c', default=None, help='Подпись к файлу (Markdown)')
@click.pass_context
def send_report(ctx, file_path: str, caption: Optional[str]):
    """Отправка файла отчета (PDF/JSON) в Telegram

    Примеры:

        # Отправка PDF отчета
        python main.py send-report test_report_1791.pdf

        # Отправка с подписью
        python main.py send-report test_report_1791.pdf -c "Отчет по методу 1791"
    """
    import os
    verbose = ctx.obj.get('verbose', False)

    abs_path = os.path.abspath(file_path)
    filename = os.path.basename(abs_path)

    if not caption:
        caption = f"*Отчет тестирования*\nФайл: `{filename}`"

    async def run():
        from integrations.telegram_bot import TelegramReporter
        async with TelegramReporter(enabled=True) as reporter:
            success = await reporter.send_file(
                file_path=abs_path,
                caption=caption
            )
            return success

    click.echo(f"Отправка отчета в Telegram: {filename}")

    try:
        success = asyncio.run(run())
        if success:
            click.echo("[OK] Отчет успешно отправлен в Telegram")
        else:
            click.echo("[ERROR] Не удалось отправить отчет", err=True)
            sys.exit(1)
    except Exception as e:
        click.echo(f"Ошибка: {e}", err=True)
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


@cli.command()
def check():
    """Проверка конфигурации и подключения к БД"""
    click.echo("Проверка конфигурации...")

    errors = validate_config()
    if errors:
        click.echo("Найдены проблемы:")
        for error in errors:
            click.echo(f"  - {error}")
    else:
        click.echo("Конфигурация в порядке")

    # Проверка подключения к БД
    click.echo("\nПроверка подключения к БД...")

    async def check_db():
        from core.db_connector import FinDatabaseConnector
        db = FinDatabaseConnector()
        try:
            await db.connect()
            await db.close()
            return True
        except Exception as e:
            return str(e)

    result = asyncio.run(check_db())
    if result is True:
        click.echo("  БД доступна")
    else:
        click.echo(f"  Ошибка подключения: {result}")


@cli.command()
@click.option('--currency', '-c', help='Фильтр по валюте (PHP, INR, BRL, etc.)')
@click.option('--geo', '-g', help='Фильтр по гео (PH, IN, BR, etc.)')
@click.pass_context
def list_methods(ctx, currency: Optional[str], geo: Optional[str]):
    """Список активных депозитных методов

    Примеры:

        # Все методы
        python main.py list-methods

        # Методы для PHP
        python main.py list-methods -c PHP

        # Методы для гео PH
        python main.py list-methods -g PH
    """
    from config.user_profiles import GEO_CURRENCY_MAP

    # Если указан гео, получаем валюту
    if geo and not currency:
        currency = GEO_CURRENCY_MAP.get(geo.upper())
        if not currency:
            click.echo(f"[ERROR] Неизвестный код гео: {geo}", err=True)
            click.echo(f"Доступные: {', '.join(GEO_CURRENCY_MAP.keys())}")
            sys.exit(1)

    async def run():
        from core.db_connector import FinDatabaseConnector
        db = FinDatabaseConnector()
        await db.connect()

        try:
            # Получаем методы из limit_rules с фильтром по валюте
            query = """
            SELECT DISTINCT
                pm.id,
                pm.name,
                pm.alias,
                pm.enabled,
                lr.currency_code,
                lr.amount_min,
                lr.amount_max
            FROM public.payment_methods pm
            LEFT JOIN public.limit_rules lr ON lr.method_id = pm.id
                AND lr.method_type = 'App\\Models\\PaymentMethod'
            WHERE pm.enabled = true
            """

            params = []
            if currency:
                query += " AND lr.currency_code = %s"
                params.append(currency.upper())

            query += " ORDER BY pm.name LIMIT 100"

            def _execute():
                with db._get_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(query, params)
                        rows = cur.fetchall()
                        return [dict(row) for row in rows]

            methods = await asyncio.to_thread(_execute)
            return methods
        finally:
            await db.close()

    try:
        methods = asyncio.run(run())

        filter_str = ""
        if currency:
            filter_str = f" ({currency})"
        if geo:
            filter_str = f" ({geo}/{currency})"

        click.echo("")
        click.echo(f"Активные депозитные методы{filter_str}:")
        click.echo("-" * 70)

        if not methods:
            click.echo("  Методы не найдены")
        else:
            for m in methods:
                limits = ""
                if m.get('amount_min') or m.get('amount_max'):
                    min_amt = f"{m.get('amount_min', 0):,.0f}"
                    max_amt = f"{m.get('amount_max', 0):,.0f}"
                    limits = f" [{min_amt} - {max_amt}]"
                cur = m.get('currency_code', 'N/A') or 'N/A'
                click.echo(f"  ID: {m['id']:4d} | {m['name'][:40]:40s} | {cur:4s}{limits}")

        click.echo("")
        click.echo(f"Всего: {len(methods)}")

    except Exception as e:
        click.echo(f"Ошибка: {e}", err=True)
        sys.exit(1)


@cli.command()
@click.option('--currency', '-c', required=True, help='Валюта (PHP, INR, BRL, etc.)')
@click.option('--limit', '-l', default=20, help='Максимальное количество методов для теста')
@click.option('--output-format', '-f', default='text', type=click.Choice(['text', 'json']),
              help='Формат вывода результатов')
@click.option('--telegram', '-t', is_flag=True, help='Отправить отчет в Telegram')
@click.pass_context
def test_currency(ctx, currency: str, limit: int, output_format: str, telegram: bool):
    """Тестирование всех активных методов для валюты

    Примеры:

        # Тест всех PHP методов
        python main.py test-currency -c PHP --telegram

        # Тест BRL методов с лимитом
        python main.py test-currency -c BRL --limit 10
    """
    verbose = ctx.obj.get('verbose', False)

    errors = validate_config()
    if errors:
        for error in errors:
            click.echo(f"Ошибка конфигурации: {error}", err=True)
        sys.exit(1)

    async def get_method_ids():
        from core.db_connector import FinDatabaseConnector
        db = FinDatabaseConnector()
        await db.connect()

        try:
            query = """
            SELECT DISTINCT pm.id
            FROM public.payment_methods pm
            JOIN public.limit_rules lr ON lr.method_id = pm.id
                AND lr.method_type = 'App\\Models\\PaymentMethod'
            WHERE pm.enabled = true AND lr.currency_code = %s
            ORDER BY pm.id
            LIMIT %s
            """

            def _execute():
                with db._get_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(query, (currency.upper(), limit))
                        rows = cur.fetchall()
                        return [row['id'] for row in rows]

            return await asyncio.to_thread(_execute)
        finally:
            await db.close()

    try:
        method_ids = asyncio.run(get_method_ids())

        if not method_ids:
            click.echo(f"[ERROR] Не найдено активных методов для валюты {currency}", err=True)
            sys.exit(1)

        click.echo(f"Найдено {len(method_ids)} методов для {currency}: {method_ids}")

        # Используем существующую логику batch тестирования
        ctx.invoke(test, method_id=','.join(map(str, method_ids)),
                   output_format=output_format, telegram=telegram)

    except Exception as e:
        click.echo(f"Ошибка: {e}", err=True)
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


@cli.command()
@click.option('--geo', '-g', required=True, help='Код гео (PH, IN, BR, etc.)')
@click.option('--limit', '-l', default=20, help='Максимальное количество методов для теста')
@click.option('--output-format', '-f', default='text', type=click.Choice(['text', 'json']),
              help='Формат вывода результатов')
@click.option('--telegram', '-t', is_flag=True, help='Отправить отчет в Telegram')
@click.pass_context
def test_geo(ctx, geo: str, limit: int, output_format: str, telegram: bool):
    """Тестирование всех активных методов для гео

    Примеры:

        # Тест всех методов для PH
        python main.py test-geo -g PH --telegram

        # Тест методов для BR с лимитом
        python main.py test-geo -g BR --limit 10
    """
    from config.user_profiles import GEO_CURRENCY_MAP

    currency = GEO_CURRENCY_MAP.get(geo.upper())
    if not currency:
        click.echo(f"[ERROR] Неизвестный код гео: {geo}", err=True)
        click.echo(f"Доступные: {', '.join(GEO_CURRENCY_MAP.keys())}")
        sys.exit(1)

    click.echo(f"Гео {geo} -> валюта {currency}")

    # Делегируем в test-currency
    ctx.invoke(test_currency, currency=currency, limit=limit,
               output_format=output_format, telegram=telegram)


@cli.command()
@click.option('--method-id', '-m', type=int, required=True, help='ID платежного метода')
@click.option('--force-redirect-validation', is_flag=True,
              help='Принудительная валидация redirect страницы')
@click.option('--telegram', '-t', is_flag=True, help='Отправить отчет в Telegram')
@click.pass_context
def test_full(ctx, method_id: int, force_redirect_validation: bool, telegram: bool):
    """Полный тест метода с анализом платежной страницы

    Включает:
    - Все стандартные сценарии (min, max, mid, below_min, above_max)
    - Валидацию redirect страницы (если responseType=redirect)
    - AI анализ содержимого страницы
    - Скриншот платежной формы

    Примеры:

        # Полный тест метода
        python main.py test-full -m 1791 --telegram

        # С принудительной валидацией страницы
        python main.py test-full -m 1791 --force-redirect-validation
    """
    verbose = ctx.obj.get('verbose', False)

    errors = validate_config()
    if errors:
        for error in errors:
            click.echo(f"Ошибка конфигурации: {error}", err=True)
        sys.exit(1)

    async def run_full_test():
        from core.agent import PaymentTestingAgent
        from config.settings import redirect_config

        # Временно включаем redirect validation если force
        original_enabled = redirect_config.enabled
        if force_redirect_validation:
            redirect_config.enabled = True

        try:
            async with PaymentTestingAgent(
                telegram_enabled=telegram,
                verbose=verbose
            ) as agent:
                report = await agent.test_payment_method(method_id)
                return report
        finally:
            redirect_config.enabled = original_enabled

    click.echo(f"Запуск полного тестирования метода {method_id}...")
    click.echo(f"  redirect_validation={force_redirect_validation or 'auto'}")
    click.echo(f"  telegram={telegram}")

    try:
        report = asyncio.run(run_full_test())
        _print_single_report(report)

        if hasattr(report, 'pdf_path') and report.pdf_path:
            click.echo(f"\nPDF отчет: {report.pdf_path}")

        # Выводим информацию о redirect validation
        for result in report.results:
            rd = getattr(result, 'redirect_validation', None)
            if rd and isinstance(rd, dict) and rd.get('was_validated'):
                click.echo(f"\n[INFO] Redirect validation выполнена для сценария '{result.scenario_name}'")
                if rd.get('screenshot_path'):
                    click.echo(f"  Screenshot: {rd['screenshot_path']}")

    except Exception as e:
        click.echo(f"Ошибка: {e}", err=True)
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


@cli.command()
@click.argument('url')
@click.option('--ai-analysis', '-a', is_flag=True, help='Включить AI анализ содержимого')
@click.option('--screenshot', '-s', is_flag=True, help='Сохранить скриншот')
@click.option('--mobile', '-m', is_flag=True, default=True, help='Эмуляция мобильного устройства (по умолчанию)')
@click.pass_context
def validate_page(ctx, url: str, ai_analysis: bool, screenshot: bool, mobile: bool):
    """Валидация платежной страницы по URL

    Проверяет страницу без создания транзакции:
    - HTTP статус и время загрузки
    - Наличие ошибок на странице
    - Stack trace и технические ошибки
    - AI анализ содержимого (опционально)

    Примеры:

        # Базовая валидация
        python main.py validate-page "https://pay.example.com/form/123"

        # С AI анализом
        python main.py validate-page "https://pay.example.com/form/123" --ai-analysis

        # Со скриншотом
        python main.py validate-page "https://pay.example.com/form/123" --screenshot
    """
    verbose = ctx.obj.get('verbose', False)

    if not url.startswith(('http://', 'https://')):
        click.echo(f"[ERROR] Некорректный URL: {url}", err=True)
        sys.exit(1)

    async def run_validation():
        from core.redirect_validator import RedirectValidator
        from config.settings import redirect_config

        # Временно включаем AI analysis если запрошено
        original_ai = redirect_config.use_ai_analysis
        if ai_analysis:
            redirect_config.use_ai_analysis = True

        validator = RedirectValidator()

        try:
            await validator.start()
            result = await validator.validate_url(url=url, method_id=0)
            return result
        finally:
            await validator.stop()
            redirect_config.use_ai_analysis = original_ai

    click.echo(f"Валидация страницы: {url}")
    click.echo("-" * 60)

    try:
        result = asyncio.run(run_validation())

        click.echo(f"URL: {result.url}")
        click.echo(f"Final URL: {result.final_url or 'N/A'}")
        click.echo(f"HTTP Status: {result.http_status or 'N/A'}")
        click.echo(f"Page Title: {result.page_title or 'N/A'}")
        click.echo(f"Load Time: {result.load_time_ms:.0f}ms")
        click.echo("")

        if result.is_page_ok:
            click.echo("[OK] Страница загружена корректно")
        else:
            click.echo("[FAIL] Обнаружены проблемы:")
            if result.is_empty_page:
                click.echo("  - Страница пустая или содержит мало контента")
            if result.has_stack_trace:
                click.echo("  - Обнаружен stack trace")
            for error in result.detected_errors[:5]:
                click.echo(f"  - {error[:100]}")

        if result.ai_analysis:
            click.echo("")
            click.echo("AI Analysis:")
            ai = result.ai_analysis
            click.echo(f"  Page Type: {ai.get('page_type', 'N/A')}")
            click.echo(f"  Valid: {ai.get('is_valid_page', 'N/A')}")
            click.echo(f"  Summary: {ai.get('summary', 'N/A')}")
            if ai.get('issues'):
                click.echo(f"  Issues: {', '.join(ai['issues'][:3])}")

        if result.screenshot_path:
            click.echo(f"\nScreenshot: {result.screenshot_path}")

    except Exception as e:
        click.echo(f"Ошибка: {e}", err=True)
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


@cli.command()
@click.option('--method-id', '-m', type=int, required=True, help='ID платежного метода')
@click.option('--merchant-id', '-M', type=int, default=None, help='ID мерчанта (опционально)')
@click.pass_context
def check_method(ctx, method_id: int, merchant_id: Optional[int]):
    """Проверка конфигурации платежного метода

    Выводит информацию о методе без создания транзакции:
    - Основные параметры из payment_methods
    - Данные merchant_payment_method (fields, default_fields)
    - Лимиты из limit_rules
    - Валидация полей

    Примеры:

        # Проверка метода
        python main.py check-method -m 1791

        # С указанием мерчанта
        python main.py check-method -m 1791 -M 893
    """
    verbose = ctx.obj.get('verbose', False)

    async def run_check():
        from core.db_connector import FinDatabaseConnector
        from models.payment_method import PaymentMethod

        db = FinDatabaseConnector()
        await db.connect()

        try:
            full_data = await db.get_full_payment_method_data(method_id, merchant_id)
            return full_data
        finally:
            await db.close()

    click.echo(f"Проверка конфигурации метода {method_id}...")
    click.echo("=" * 60)

    try:
        data = asyncio.run(run_check())

        if not data:
            click.echo(f"[ERROR] Метод {method_id} не найден", err=True)
            sys.exit(1)

        # Основные данные метода
        method = data.get('method', {})
        click.echo("")
        click.echo("PAYMENT METHOD:")
        click.echo("-" * 40)
        click.echo(f"  ID:       {method.get('id')}")
        click.echo(f"  Name:     {method.get('name')}")
        click.echo(f"  Alias:    {method.get('alias')}")
        click.echo(f"  Enabled:  {method.get('enabled')}")
        click.echo(f"  Priority: {method.get('priority')}")
        click.echo(f"  Mobile:   {method.get('is_mobile')}")
        click.echo(f"  Crypto:   {method.get('is_crypto')}")

        # Merchant Payment Method
        mpm = data.get('merchant_payment_method')
        if mpm:
            click.echo("")
            click.echo("MERCHANT PAYMENT METHOD:")
            click.echo("-" * 40)
            click.echo(f"  MPM ID:        {mpm.get('id')}")
            click.echo(f"  Merchant ID:   {mpm.get('merchant_id')}")
            click.echo(f"  Merchant:      {mpm.get('merchant_name')} ({mpm.get('merchant_alias')})")
            click.echo(f"  Chance:        {mpm.get('chance')}")
            click.echo(f"  Priority:      {mpm.get('priority')}")

        # Fields
        fields = data.get('fields')
        if fields:
            click.echo("")
            click.echo("FIELDS:")
            click.echo("-" * 40)
            if isinstance(fields, list):
                for f in fields:
                    if isinstance(f, dict):
                        name = f.get('name', f.get('key', 'unknown'))
                        ftype = f.get('type', 'text')
                        rules = f.get('rules', {})
                        required = rules.get('required', False) if isinstance(rules, dict) else False
                        req_mark = "*" if required else ""
                        click.echo(f"  - {name}{req_mark} ({ftype})")
            elif isinstance(fields, dict):
                for key, val in fields.items():
                    click.echo(f"  - {key}: {val}")

        # Default Fields
        default_fields = data.get('default_fields')
        if default_fields and verbose:
            click.echo("")
            click.echo("DEFAULT FIELDS:")
            click.echo("-" * 40)
            if isinstance(default_fields, dict):
                for key, val in default_fields.items():
                    val_str = str(val)[:50] if val else 'null'
                    click.echo(f"  {key}: {val_str}")

        # Limits
        limits = data.get('limits')
        if limits:
            click.echo("")
            click.echo("LIMITS:")
            click.echo("-" * 40)
            click.echo(f"  Currency:   {limits.get('currency')}")
            click.echo(f"  Country:    {limits.get('country_code')}")
            click.echo(f"  Min Amount: {limits.get('amount_min')}")
            click.echo(f"  Max Amount: {limits.get('amount_max')}")

        # Stats
        stats = data.get('stats')
        if stats and stats.get('total_transactions'):
            click.echo("")
            click.echo("STATISTICS:")
            click.echo("-" * 40)
            click.echo(f"  Total Transactions: {stats.get('total_transactions')}")
            click.echo(f"  Success:            {stats.get('success_count')}")
            click.echo(f"  Errors:             {stats.get('error_count')}")
            click.echo(f"  Success Rate:       {stats.get('success_rate', 0):.1f}%")

        # Валидация
        from models.payment_method import PaymentMethod
        pm = PaymentMethod.from_full_data(data)
        validation = pm.validate_fields()

        click.echo("")
        click.echo("VALIDATION:")
        click.echo("-" * 40)
        if validation['is_valid']:
            click.echo(f"  [OK] Валидация пройдена ({validation['total_fields']} полей)")
        else:
            click.echo(f"  [FAIL] Валидация не пройдена ({len(validation['errors'])} ошибок)")
            for error in validation['errors'][:5]:
                click.echo(f"    - {error.get('field')}: {error.get('message')}")

        click.echo("")
        click.echo("=" * 60)
        click.echo("[OK] Конфигурация метода проверена")

    except Exception as e:
        click.echo(f"Ошибка: {e}", err=True)
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


@cli.command()
@click.option('--transaction-id', '-t', type=int, required=True, help='ID транзакции')
@click.option('--show-requests', '-r', is_flag=True, help='Показать запросы к платежной системе')
@click.pass_context
def analyze_transaction(ctx, transaction_id: int, show_requests: bool):
    """Анализ существующей транзакции из БД

    Выводит информацию о транзакции:
    - Основные данные транзакции
    - Статус и результат
    - Запросы к платежной системе (опционально)

    Примеры:

        # Анализ транзакции
        python main.py analyze-transaction -t 12345

        # С запросами к ПС
        python main.py analyze-transaction -t 12345 --show-requests
    """
    verbose = ctx.obj.get('verbose', False)

    async def run_analysis():
        from core.db_connector import FinDatabaseConnector

        db = FinDatabaseConnector()
        await db.connect()

        try:
            # Получаем транзакцию
            query = """
            SELECT
                t.id,
                t.uuid,
                t.payment_method_id,
                t.merchant_id,
                t.user_id,
                t.amount,
                t.currency,
                t.status,
                t.type,
                t.payload,
                t.result,
                t.decline_reason,
                t.created_at,
                t.updated_at,
                pm.name as payment_method_name,
                pm.alias as payment_method_alias
            FROM public.transactions t
            LEFT JOIN public.payment_methods pm ON pm.id = t.payment_method_id
            WHERE t.id = %s
            LIMIT 1
            """

            def _get_transaction():
                with db._get_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(query, (transaction_id,))
                        row = cur.fetchone()
                        if row:
                            result = dict(row)
                            for json_field in ['payload', 'result']:
                                if json_field in result and result[json_field]:
                                    if isinstance(result[json_field], str):
                                        try:
                                            result[json_field] = json.loads(result[json_field])
                                        except json.JSONDecodeError:
                                            pass
                            return result
                        return None

            tx = await asyncio.to_thread(_get_transaction)

            # Получаем transaction_requests если нужно
            tx_requests = []
            if show_requests:
                tx_requests = await db.get_transaction_requests(transaction_id)

            return tx, tx_requests
        finally:
            await db.close()

    click.echo(f"Анализ транзакции {transaction_id}...")
    click.echo("=" * 60)

    try:
        tx, tx_requests = asyncio.run(run_analysis())

        if not tx:
            click.echo(f"[ERROR] Транзакция {transaction_id} не найдена", err=True)
            sys.exit(1)

        click.echo("")
        click.echo("TRANSACTION:")
        click.echo("-" * 40)
        click.echo(f"  ID:             {tx.get('id')}")
        click.echo(f"  UUID:           {tx.get('uuid')}")
        click.echo(f"  Type:           {tx.get('type')}")
        click.echo(f"  Status:         {tx.get('status')}")
        click.echo(f"  Amount:         {tx.get('amount')} {tx.get('currency')}")
        click.echo(f"  User ID:        {tx.get('user_id')}")
        click.echo(f"  Merchant ID:    {tx.get('merchant_id')}")
        click.echo(f"  Payment Method: {tx.get('payment_method_name')} (ID: {tx.get('payment_method_id')})")
        click.echo(f"  Created:        {tx.get('created_at')}")
        click.echo(f"  Updated:        {tx.get('updated_at')}")

        if tx.get('decline_reason'):
            click.echo(f"  Decline Reason: {tx.get('decline_reason')}")

        # Result
        result = tx.get('result')
        if result and isinstance(result, dict):
            click.echo("")
            click.echo("RESULT:")
            click.echo("-" * 40)
            for key, val in result.items():
                val_str = str(val)[:80] if val else 'null'
                click.echo(f"  {key}: {val_str}")

        # Transaction Requests
        if show_requests and tx_requests:
            click.echo("")
            click.echo(f"TRANSACTION REQUESTS ({len(tx_requests)}):")
            click.echo("-" * 40)

            for i, tr in enumerate(tx_requests, 1):
                click.echo(f"\n  [{i}] {tr.get('endpoint', 'N/A')}")
                click.echo(f"      Status: {tr.get('status_code')} | Duration: {tr.get('duration')}ms")
                click.echo(f"      Created: {tr.get('created_at')}")

                ps_response = tr.get('response', {})
                if ps_response and isinstance(ps_response, dict):
                    click.echo("      Response:")
                    _print_ps_response(ps_response)

        click.echo("")
        click.echo("=" * 60)

    except Exception as e:
        click.echo(f"Ошибка: {e}", err=True)
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


@cli.command()
@click.option('--geo', '-g', default='PH', help='Код гео для теста (PH, SG, IN, BR, etc.)')
@click.option('--timeout', '-t', default=30, help='Таймаут в секундах')
@click.pass_context
def check_soax(ctx, geo: str, timeout: int):
    """Проверка работоспособности SOAX прокси

    Примеры:

        # Проверка SOAX с гео по умолчанию (PH)
        python main.py check-soax

        # Проверка SOAX с конкретным гео
        python main.py check-soax --geo BR

        # Проверка с увеличенным таймаутом
        python main.py check-soax --timeout 60
    """
    import aiohttp
    import uuid
    from config.settings import soax_config
    from config.user_profiles import get_user_profile, GEO_CURRENCY_MAP

    verbose = ctx.obj.get('verbose', False)

    click.echo("=" * 60)
    click.echo("ПРОВЕРКА SOAX ПРОКСИ")
    click.echo("=" * 60)

    # 1. Проверка конфигурации
    click.echo("\n1. Конфигурация SOAX:")
    click.echo(f"   SOAX_ENABLED: {soax_config.enabled}")
    click.echo(f"   SOAX_HOST: {soax_config.host}")
    click.echo(f"   SOAX_PORT: {soax_config.port}")
    click.echo(f"   SOAX_PROTOCOL: {soax_config.protocol}")

    if soax_config.package_id:
        click.echo(f"   SOAX_PACKAGE_ID: {soax_config.package_id[:20]}...")
        click.echo(f"   Clean Package ID: {soax_config.clean_package_id}")
    else:
        click.echo("   SOAX_PACKAGE_ID: Не задан")

    click.echo(f"   SOAX_PASSWORD: {'*' * 8 if soax_config.password else 'Не задан'}")
    click.echo(f"   is_configured(): {soax_config.is_configured()}")

    if not soax_config.enabled:
        click.echo("\n[INFO] SOAX отключен (SOAX_ENABLED=false)")
        return

    if not soax_config.is_configured():
        click.echo("\n[ERROR] SOAX не сконфигурирован (отсутствуют credentials)")
        sys.exit(1)

    click.echo("   [OK] SOAX сконфигурирован")

    # 2. Получение профиля
    click.echo(f"\n2. Профиль для гео {geo}:")
    currency = GEO_CURRENCY_MAP.get(geo.upper())
    if not currency:
        click.echo(f"   [ERROR] Неизвестный код гео: {geo}")
        click.echo(f"   Доступные: {', '.join(GEO_CURRENCY_MAP.keys())}")
        sys.exit(1)

    profile = get_user_profile(currency, geo.upper())
    if profile:
        click.echo(f"   Найден профиль: {profile.geo}/{profile.currency}")
    else:
        click.echo(f"   [WARN] Профиль не найден, используем DEFAULT")

    # 3. Генерация proxy URL
    click.echo(f"\n3. Proxy URL:")
    session_id = f"check{uuid.uuid4().hex[:8]}"
    proxy_url = soax_config.get_proxy_url(geo.upper(), session_id)
    safe_url = proxy_url.replace(soax_config.password, "****")
    click.echo(f"   {safe_url}")

    # 4. Тест подключения
    click.echo(f"\n4. Тест подключения (таймаут {timeout}s):")

    async def test_proxy():
        import socket

        # DNS проверка
        try:
            ip = socket.gethostbyname(soax_config.host)
            click.echo(f"   DNS: {soax_config.host} -> {ip}")
        except socket.gaierror as e:
            click.echo(f"   [ERROR] DNS ошибка: {e}")
            return False

        # TCP проверка
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(10)
            result = sock.connect_ex((soax_config.host, soax_config.port))
            sock.close()
            if result == 0:
                click.echo(f"   TCP: Порт {soax_config.port} открыт")
            else:
                click.echo(f"   [ERROR] TCP: Порт {soax_config.port} закрыт")
                return False
        except Exception as e:
            click.echo(f"   [ERROR] TCP ошибка: {e}")
            return False

        # HTTP запрос через прокси
        click.echo(f"   HTTP: Отправка запроса через прокси ({soax_config.protocol})...")

        try:
            client_timeout = aiohttp.ClientTimeout(total=timeout, connect=timeout//2)

            if proxy_url.startswith('socks'):
                # SOCKS5 прокси — используем ProxyConnector из aiohttp-socks
                from aiohttp_socks import ProxyConnector
                connector = ProxyConnector.from_url(proxy_url)
                async with aiohttp.ClientSession(
                    connector=connector,
                    timeout=client_timeout
                ) as session:
                    async with session.get("http://ip-api.com/json") as response:
                        if response.status == 200:
                            data = await response.json()
                            ip = data.get('query', 'Unknown')
                            country = data.get('country', 'Unknown')
                            click.echo(f"   [OK] Статус: {response.status}")
                            click.echo(f"   [OK] IP через прокси: {ip}")
                            click.echo(f"   [OK] Страна: {country} ({data.get('countryCode', '?')})")
                            return True
                        else:
                            text = await response.text()
                            click.echo(f"   [ERROR] Статус: {response.status}")
                            if verbose:
                                click.echo(f"   Response: {text[:200]}")
                            return False
            else:
                # HTTP прокси — стандартный aiohttp proxy параметр
                async with aiohttp.ClientSession(
                    timeout=client_timeout,
                    trust_env=False
                ) as session:
                    async with session.get(
                        "https://api.ipify.org?format=json",
                        proxy=proxy_url
                    ) as response:
                        if response.status == 200:
                            data = await response.json()
                            ip = data.get('ip', 'Unknown')
                            click.echo(f"   [OK] Статус: {response.status}")
                            click.echo(f"   [OK] IP через прокси: {ip}")
                            return True
                        elif response.status == 407:
                            click.echo(f"   [ERROR] Proxy Authentication Required (407)")
                            click.echo("   Проверьте credentials SOAX")
                            return False
                        else:
                            text = await response.text()
                            click.echo(f"   [ERROR] Статус: {response.status}")
                            if verbose:
                                click.echo(f"   Response: {text[:200]}")
                            return False

        except asyncio.TimeoutError:
            click.echo(f"   [ERROR] Таймаут ({timeout}s)")
            click.echo("   Возможные причины:")
            click.echo("   - IP не добавлен в whitelist SOAX")
            click.echo("   - Пакет SOAX неактивен")
            click.echo("   - Закончился трафик")
            return False
        except aiohttp.ClientProxyConnectionError as e:
            click.echo(f"   [ERROR] Proxy connection error: {e}")
            return False
        except Exception as e:
            click.echo(f"   [ERROR] {type(e).__name__}: {e}")
            return False

    success = asyncio.run(test_proxy())

    # 5. Итог
    click.echo("\n" + "=" * 60)
    if success:
        click.echo("[OK] SOAX прокси работает корректно!")
    else:
        click.echo("[FAIL] SOAX прокси не работает")
        click.echo("\nРекомендации:")
        click.echo("1. Проверьте статус аккаунта SOAX")
        click.echo("2. Проверьте баланс/трафик")
        click.echo("3. Добавьте ваш IP в whitelist на dashboard.soax.com")
        click.echo("4. Проверьте правильность SOAX_PACKAGE_ID и SOAX_PASSWORD")
        sys.exit(1)


if __name__ == '__main__':
    cli()
