#!/usr/bin/env python3
# main.py
"""
Payment Testing Agent

Автоматизированное тестирование платежных интеграций с использованием Claude AI.

Использование:

  ── Тестирование депозитных (payment) методов ──────────────────────────

    # Тест депозитного метода → PDF отчет (test_report_payment_<ID>.pdf):
    python main.py test -m <ID>
    # Пример: тест метода 1791 с генерацией PDF + отправкой в Telegram:
    python main.py test -m <ID> --telegram
    # С детальным выводом в консоль:
    python main.py -v test -m <ID> --telegram

    # Тестирование нескольких методов подряд (batch):
    python main.py test -m 1791,1792,1793 --telegram

  ── Тестирование всех методов по гео/валюте ────────────────────────────

    # Тест всех активных депозитных методов для валюты:
    python main.py test-currency -c PHP --telegram

    # Тест всех активных методов для гео:
    python main.py test-geo -g PH --telegram
    python main.py test-geo -g BR --limit 10

  ── Список депозитных методов ──────────────────────────────────────────

    # Все активные депозитные методы:
    python main.py list-methods
    # Фильтр по валюте:
    python main.py list-methods -c PHP
    # Фильтр по гео:
    python main.py list-methods -g PH

  ── Полный тест с анализом платежной страницы ──────────────────────────

    # Полный тест метода: все сценарии + валидация redirect страницы + AI анализ:
    python main.py test-full -m 1791 --telegram
    # С принудительной валидацией страницы даже для non-redirect методов:
    python main.py test-full -m 1791 --force-redirect-validation

  ── Валидация платежной страницы по URL ────────────────────────────────

    # Валидация страницы без создания транзакции:
    python main.py validate-page "https://pay.example.com/form/123"

  ── Проверка конфигурации метода ───────────────────────────────────────

    # Проверить конфигурацию метода без создания транзакции:
    python main.py check-method -m 1791

  ── Анализ существующей транзакции ─────────────────────────────────────

    # Анализ транзакции по ID из БД:
    python main.py analyze-transaction -t 12345
    # С выводом запросов к платежной системе:
    python main.py analyze-transaction -t 12345 --show-requests

  ── Тестирование методов вывода (withdraw) ─────────────────────────────

    # Тест метода вывода → PDF отчет (test_report_withdraw_<ID>.pdf):
    python main.py test-withdrawal -m <ID>
    # Пример: тест метода 552 через мерчанта 893 с отправкой в Telegram:
    python main.py test-withdrawal -m 552 -M 893 --telegram

    # Тестирование нескольких методов вывода подряд:
    python main.py test-withdrawal -m 552,566,570 --telegram

    # Список доступных методов вывода (все / по валюте):
    python main.py list-withdrawal-methods
    python main.py list-withdrawal-methods -c BRL

  ── Отправка готового отчета в Telegram ────────────────────────────────

    python main.py send-report test_report_payment_1791.pdf
    python main.py send-report test_report_withdraw_552.pdf -c "Комментарий"

  ── Проверка конфигурации и окружения ──────────────────────────────────

    python main.py check
    python main.py check-soax -g PH
"""

from cli.commands import cli

if __name__ == "__main__":
    cli()
