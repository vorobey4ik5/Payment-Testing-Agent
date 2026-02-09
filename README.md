# Payment Testing Agent

Автоматизированная система тестирования платёжных интеграций с использованием Claude AI. CLI-приложение для тестирования депозитов и выводов средств, анализа ответов платёжных систем и генерации отчётов.

## Возможности

- **Тестирование депозитов** — автоматическое тестирование платёжных методов (банковские карты, e-wallet, криптовалюта, банковские переводы)
- **Тестирование выводов** — проверка методов вывода средств с двухуровневой валидацией (HTTP-ответ + ответ платёжной системы)
- **AI-анализ** — интеллектуальный анализ ответов платёжных систем с помощью Claude 3.5 Sonnet
- **PDF-отчёты** — генерация детальных отчётов с результатами тестов, рекомендациями и AI-саммари
- **Telegram-уведомления** — отправка результатов тестирования в Telegram
- **Валидация платёжных форм** — автоматическая проверка платёжных страниц через Playwright
- **Пакетное тестирование** — одновременное тестирование нескольких методов
- **Гео-тестирование** — тестирование методов с привязкой к географии через SOAX-прокси

## Технологический стек

| Технология | Версия | Назначение |
|---|---|---|
| Python | 3.10+ | Основной язык |
| asyncio | — | Асинхронная архитектура |
| Click | 8.1+ | CLI-фреймворк |
| Anthropic SDK | 0.18+ | Интеграция с Claude AI |
| aiohttp | 3.9+ | Асинхронный HTTP-клиент |
| psycopg2 | 2.9+ | Драйвер PostgreSQL |
| Pydantic | 2.5+ | Валидация данных |
| Playwright | 1.40+ | Браузерная автоматизация |
| fpdf2 | 2.7+ | Генерация PDF |
| structlog | 24.1+ | Структурированное логирование |
| tenacity | 8.2+ | Retry-логика |
| pytest | 8.0+ | Тестирование |

## Структура проекта

```
payment-testing-agent/
├── main.py                    # Точка входа CLI
├── requirements.txt           # Зависимости
├── .env.example               # Шаблон переменных окружения
│
├── cli/
│   └── commands.py            # Все CLI-команды
│
├── config/
│   ├── settings.py            # Конфигурация БД, API, Claude
│   └── user_profiles.py       # Профили пользователей по географии
│
├── core/
│   ├── agent.py               # PaymentTestingAgent (депозиты)
│   ├── withdrawal_agent.py    # WithdrawalTestingAgent (выводы)
│   ├── claude_integration.py  # Интеграция с Claude AI
│   ├── db_connector.py        # PostgreSQL через SOCKS5
│   ├── payment_analyzer.py    # Анализ HTTP-ответов
│   └── redirect_validator.py  # Валидация платёжных страниц
│
├── models/
│   ├── payment_method.py      # Модель платёжного метода
│   ├── withdrawal_method.py   # Модель метода вывода
│   └── test_result.py         # TestResult, TestReport
│
├── generators/
│   ├── transaction_gen.py     # Генерация тестовых сценариев
│   ├── withdrawal_gen.py      # Сценарии вывода
│   ├── pdf_report.py          # Генерация PDF-отчётов
│   ├── test_scenario_gen.py   # Генерация сценариев
│   └── template_manager.py    # Управление JSON-шаблонами
│
├── integrations/
│   ├── payment_gateways.py    # ValorPaymentClient (Valor.bet API)
│   ├── telegram_bot.py        # Уведомления в Telegram
│   └── main_api.py            # MainAPIClient (обработка выводов)
│
├── tests/                     # Юнит-тесты
├── scripts/                   # Утилитарные скрипты
└── Reports/                   # Сгенерированные PDF-отчёты
```

## Установка

### 1. Клонирование репозитория

```bash
git clone <repository-url>
cd payment-testing-agent
```

### 2. Создание виртуального окружения

```bash
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux/macOS
```

### 3. Установка зависимостей

```bash
pip install -r requirements.txt
playwright install chromium
```

### 4. Настройка окружения

```bash
copy .env.example .env
# Заполните .env необходимыми значениями
```

### Требования к окружению

- SOCKS5-прокси на `localhost:10808` (для доступа к PostgreSQL)
- API-ключ Anthropic (для Claude AI)
- Доступ к базам данных PostgreSQL (fin, main)
- Токен Telegram-бота + Chat ID (опционально)
- Учётные данные Valor.bet API

## Использование

Все команды выполняются через: `python main.py [команда] [опции]`

### Тестирование депозитов

```bash
# Тестирование одного метода
python main.py test -m 1791 --telegram

# Пакетное тестирование
python main.py test -m 1791,1792,1793 --telegram

# Тестирование по валюте
python main.py test-currency -c PHP --telegram

# Тестирование по географии
python main.py test-geo -g PH --telegram

# Полное тестирование с валидацией редиректа
python main.py test-full -m 1791 --telegram
```

### Тестирование выводов

```bash
# Тестирование метода вывода
python main.py test-withdrawal -m 552 -M 893 --telegram

# Пакетное тестирование выводов
python main.py test-withdrawal -m 552,566,570 --telegram

# Обработка запроса на вывод
python main.py process-withdrawal-request -r 4022
```

### Просмотр методов

```bash
# Все платёжные методы
python main.py list-methods

# Фильтр по валюте
python main.py list-methods -c PHP

# Фильтр по географии
python main.py list-methods -g PH

# Методы вывода
python main.py list-withdrawal-methods
python main.py list-withdrawal-methods -c BRL
```

### Утилиты

```bash
# Проверка конфигурации
python main.py check

# Проверка метода
python main.py check-method -m 1791

# Анализ транзакции
python main.py analyze-transaction -t 12345 --show-requests

# Отправка отчёта в Telegram
python main.py send-report test_report_payment_1791.pdf -c "Комментарий"

# Валидация платёжной страницы
python main.py validate-page "https://pay.example.com/form/123" --ai-analysis

# Проверка SOAX-прокси
python main.py check-soax -g PH --timeout 60
```

### Глобальные опции

| Опция | Описание |
|---|---|
| `-v, --verbose` | Детальный вывод |
| `-f, --output-format [text\|json]` | Формат вывода |
| `-t, --telegram` | Отправка отчёта в Telegram |

## Конфигурация

Основные переменные окружения (`.env`):

| Переменная | Описание |
|---|---|
| `ANTHROPIC_API_KEY` | Ключ API Anthropic |
| `CLAUDE_MODEL` | Модель Claude (по умолчанию: `claude-3-5-sonnet-20241022`) |
| `FIN_DB_HOST`, `FIN_DB_PORT`, ... | Подключение к БД fin |
| `MAIN_DB_HOST`, `MAIN_DB_PORT`, ... | Подключение к БД main |
| `VALOR_API_URL`, `VALOR_API_TOKEN` | Valor.bet API |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Telegram-уведомления |
| `SOAX_ENABLED`, `SOAX_PACKAGE_ID`, ... | SOAX-прокси |
| `USE_MOCK_PAYMENTS` | Мок-режим для разработки |
| `LOG_LEVEL` | Уровень логирования (по умолчанию: `INFO`) |

Полный список — в файле `.env.example`.

## Поддерживаемые регионы

| Гео | Валюта | Регион |
|---|---|---|
| PH | PHP | Филиппины |
| SG | SGD | Сингапур |
| IN | INR | Индия |
| MY | MYR | Малайзия |
| AR | ARS | Аргентина |
| KR | KRW | Южная Корея |
| JP | JPY | Япония |
| VE | VES | Венесуэла |
| BR | BRL | Бразилия |
| BD | BDT | Бангладеш |
| CO | COP | Колумбия |

## Тестирование

```bash
# Запуск всех тестов
pytest

# С подробным выводом
pytest -v

# Конкретный файл
pytest tests/test_soax_proxy.py -v

# Асинхронные тесты
pytest tests/ --asyncio-mode=auto
```

## Формат отчётов

PDF-отчёты сохраняются в директории `Reports/`:

- Депозиты: `test_report_payment_<method_id>.pdf`
- Выводы: `test_report_withdraw_<method_id>.pdf`

Содержание отчёта:
- Информация о платёжном методе
- Результаты валидации полей
- Итоги тестирования (passed/failed/warnings)
- Детали каждого теста с ответами ПС
- AI-саммари и рекомендации

## Архитектурные особенности

- **Async/Await** — все I/O-операции асинхронные
- **Retry-логика** — автоматические повторы с экспоненциальной задержкой (tenacity)
- **Structured logging** — машиночитаемые логи (structlog)
- **SOCKS5-прокси** — безопасный доступ к БД
- **Множественные форматы ПС** — поддержка ответов cobranto, flashpay, epicpay и других
- **Двухуровневая валидация выводов** — HTTP-ответ API + ответ платёжной системы в БД
