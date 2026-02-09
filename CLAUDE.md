# CLAUDE.md

Файл с инструкциями для Claude Code при работе с проектом payment-testing-agent.

## Обзор проекта

**Payment Testing Agent** - система автоматизации тестирования платежных методов с использованием AI-агента на базе Claude.

Проект предоставляет CLI для:
- Автоматического тестирования интеграций платежных методов
- AI-анализа ответов платежных шлюзов
- Генерации отчетов и отправки в Telegram
- Валидации конфигурации платежных систем

## Структура проекта

```
payment-testing-agent/
├── main.py                      # Точка входа приложения
├── requirements.txt             # Зависимости проекта
├── .env                         # Конфигурация (credentials)
├── Reports/                     # Сгенерированные PDF-отчеты
│   ├── test_report_payment_<ID>.pdf   # Отчеты по депозитным методам
│   └── test_report_withdraw_<ID>.pdf  # Отчеты по методам вывода
├── cli/                         # CLI интерфейс (Click)
│   └── commands.py              # Команды: test, test-withdrawal, check, list-withdrawal-methods, send-report
├── config/                      # Конфигурация приложения
│   └── settings.py              # DatabaseConfig, ClaudeConfig, ValorAPIConfig, etc.
├── core/                        # Основные компоненты системы
│   ├── agent.py                 # PaymentTestingAgent - оркестратор тестирования депозитов
│   ├── withdrawal_agent.py      # WithdrawalTestingAgent - оркестратор тестирования выводов
│   ├── claude_integration.py    # ClaudeAIAssistant - интеграция с Claude AI
│   ├── db_connector.py          # FinDatabaseConnector - PostgreSQL через SOCKS5
│   └── payment_analyzer.py      # PaymentAnalyzer - анализ результатов
├── models/                      # Модели данных
│   ├── payment_method.py        # PaymentMethod - модель депозитного метода из БД
│   ├── withdrawal_method.py     # WithdrawalMethod - модель метода вывода из БД
│   └── test_result.py           # TestResult, TestReport, BatchTestReport
├── generators/                  # Генераторы тестовых данных
│   ├── pdf_report.py            # PDFReportGenerator - генерация PDF-отчетов
│   ├── test_scenario_gen.py     # Генератор тестовых сценариев
│   ├── transaction_gen.py       # TransactionGenerator - стандартные сценарии
│   ├── withdrawal_gen.py        # WithdrawalTestScenario - сценарии вывода
│   └── template_manager.py      # Менеджер JSON-шаблонов
├── integrations/                # Внешние интеграции
│   ├── payment_gateways.py      # ValorPaymentClient - Valor.bet API
│   └── telegram_bot.py          # TelegramNotifier - отчеты в Telegram
└── tests/                       # Юнит-тесты проекта
```

## Технологический стек

### Основной стек
- **Python 3.10+**
- **asyncio** - асинхронная архитектура
- **Click 8.1.0+** - CLI интерфейс

### Ключевые зависимости
- **anthropic >= 0.18.0** - Claude AI SDK (модель: claude-3-5-sonnet-20241022)
- **aiohttp >= 3.9.0** - асинхронные HTTP запросы
- **psycopg2-binary >= 2.9.9** - PostgreSQL драйвер
- **PySocks >= 1.7.1** - SOCKS5 прокси для БД
- **pydantic >= 2.5.0** - валидация данных
- **structlog >= 24.1.0** - структурированное логирование
- **tenacity >= 8.2.0** - retry логика с экспоненциальной задержкой
- **pytest >= 8.0.0** + pytest-asyncio - тестирование

## Установка и запуск

### Установка зависимостей
```bash
pip install -r requirements.txt
```

### Основные команды

```bash
# ── Тестирование депозитных (payment) методов ──────────────────────────

# Тест депозитного метода → PDF отчет (test_report_payment_<ID>.pdf):
python main.py test -m <ID>
# Пример: тест метода 1791 с генерацией PDF + отправкой в Telegram:
python main.py test -m 1791 --telegram
# С детальным выводом в консоль:
python main.py -v test -m 1791 --telegram
# Вывод результатов в JSON (без PDF):
python main.py test -m 1791 -f json

# ── Тестирование методов вывода (withdraw) ─────────────────────────────

# Тест метода вывода → PDF отчет (test_report_withdraw_<ID>.pdf):
python main.py test-withdrawal -m <ID>
# Пример: тест метода 552 через мерчанта 893 с отправкой в Telegram:
python main.py test-withdrawal -m 552 -M 893 --telegram
# С указанием суммы и кошелька:
python main.py test-withdrawal -m 552 -M 893 -a 100.0 -w 12345
# Список доступных методов вывода (все / по валюте):
python main.py list-withdrawal-methods
python main.py list-withdrawal-methods -c BRL

# ── Отправка готового отчета в Telegram ────────────────────────────────

python main.py send-report test_report_payment_1791.pdf
python main.py send-report test_report_withdraw_552.pdf -c "Комментарий"

# ── Проверка конфигурации и окружения ──────────────────────────────────

python main.py check
python main.py check-soax -g PH
```

### Требования к окружению
- Python 3.10+
- SOCKS5 прокси на localhost:10808 (для подключения к PostgreSQL БД)
- Anthropic API ключ в .env
- PostgreSQL БД (dev-db) с доступом через прокси
- Telegram Bot Token (опционально, для уведомлений)

## Архитектура решения

### Основной поток работы агента

```
1. CLI команда: python main.py test --method-id 1
   ↓
2. PaymentTestingAgent.test_payment_method(method_id)
   ├─ Загрузка данных из БД:
   │  - payment_methods (id, name, alias, enabled)
   │  - merchant_payment_method (fields, default_fields, merchant_id)
   │  - limit_rules (amount_min, amount_max)
   │  - transactions (статистика)
   ├─ Создание PaymentMethod объекта
   ├─ Генерация тестовых сценариев (TransactionGenerator)
   │  - Рассчет сумм на основе лимитов
   │  - Стандартные сценарии: success, error, insufficient_funds, etc.
   ├─ Выполнение тестов параллельно:
   │  для каждого сценария:
   │  ├─ Формирование payload для Valor API
   │  ├─ POST к https://valor.bet API
   │  ├─ Ожидание записей в transaction_requests (попытки каждую секунду в течение TRANSACTION_WAIT_DELAY)
   │  ├─ Анализ response + данные из БД
   │  └─ Создание TestResult
   ├─ Анализ результатов (PaymentAnalyzer + Claude AI)
   │  - Проверка HTTP статусов
   │  - Анализ time-to-response (<3s OK, 3-5s WARNING, >5s CRITICAL)
   │  - AI-анализ через Claude для выявления аномалий
   │  - Генерация рекомендаций
   ├─ Создание TestReport
   └─ Отправка отчета в Telegram (опционально)
   ↓
3. Вывод результатов в консоль (text/json) + Telegram
```

### Интеграция с БД (FinDatabaseConnector)

Подключение к PostgreSQL через SOCKS5 прокси (127.0.0.1:10808).

**Основные таблицы:**
- `public.payment_methods` - основные параметры методов (id, name, alias, enabled)
- `public.merchant_payment_method` - fields и конфигурация (fields, default_fields, merchant_id)
- `public.limit_rules` - лимиты по сумме (amount_min, amount_max)
- `public.transactions` - история транзакций
- `public.transaction_requests` - логи запросов к платежным системам (request/response)

**Ключевые методы:**
- `get_full_payment_method_data(method_id)` - комплексное получение всех данных метода
- `get_latest_transaction_request(user_id)` - получение последнего запроса с ожиданием (для анализа)
- `get_transactions_stats(method_id)` - статистика по транзакциям

### Интеграция с Valor.bet API (ValorPaymentClient)

**Endpoint:** `POST https://valor.bet/api/v2/profile/payments/create`

**Пример payload:**
```python
{
    "amount": 100.0,
    "currency": "RUB",
    "type": "payment",
    "is_mobile": false,
    "meta": {
        "return_url": "https://valor.bet/profile/payments/deposit?d=1234567890",
        "payment_method_id": 1,           # Из payment_methods.id
        "merchant_id": 235,               # Из merchant_payment_method.merchant_id
        "payload": {                       # Сформирован из fields
            "first_name": "Test",
            "last_name": "User",
            "phone": "+79001234567",
            "amount": 100,
            "hosted": false,
            ...дополнительные поля из merchant_payment_method.fields...
        }
    }
}
```

После создания транзакции агент ждет записи в `transaction_requests`, проверяя каждую секунду в течение времени, заданного в `TRANSACTION_WAIT_DELAY` (по умолчанию 5 секунд = 5 попыток), и анализирует результат.

### AI-анализ (ClaudeAIAssistant)

**Модель:** claude-3-5-sonnet-20241022

**Функции:**
- `generate_test_scenarios(payment_method)` - генерация тестовых сценариев на основе метода
- `analyze_payment_response(response, method)` - анализ ответов платежных шлюзов
- Парсинг JSON из ответов Claude
- Fallback сценарии при ошибках API

**Критерии анализа:**
- HTTP статусы (2xx - OK, 4xx/5xx - ERROR)
- Time-to-response (RTT):
  - < 3s: OK
  - 3-5s: WARNING
  - \> 5s: CRITICAL
- Структура ответа от ПС
- Выявление аномалий и рекомендации

## Конфигурация (.env)

```bash
# Финансовая БД (Dev PostgreSQL)
FIN_DB_HOST=dev-db-postgresql-fra1-57559-do-user-13407878-0.b.db.ondigitalocean.com
FIN_DB_PORT=25060
FIN_DB_NAME=fin
FIN_DB_USER=qa_user
FIN_DB_PASSWORD=***
FIN_DB_SCHEMA=public
FIN_DB_SSLMODE=prefer

# Claude AI
ANTHROPIC_API_KEY=***
CLAUDE_MODEL=claude-3-5-sonnet-20241022

# Valor.bet API
VALOR_API_URL=https://valor.bet
VALOR_API_TOKEN=***
VALOR_USER_ID=979939627
VALOR_API_TIMEOUT=30
VALOR_RETURN_URL=https://valor.bet/profile/payments/deposit
VALOR_LANGUAGE=ru

# Telegram (опционально)
TELEGRAM_BOT_TOKEN=***
TELEGRAM_CHAT_ID=***
TELEGRAM_ENABLED=true

# Агент
USE_MOCK_PAYMENTS=true          # true/false - использовать mock или реальный API
MOCK_SUCCESS_RATE=0.8           # 0.0-1.0 - процент успешных mock транзакций
LOG_LEVEL=INFO                  # DEBUG, INFO, WARNING, ERROR
TRANSACTION_WAIT_DELAY=5        # количество попыток проверки (каждая попытка = 1 секунда)

# SOAX Proxy (опционально, для гео-привязки запросов)
SOAX_ENABLED=false              # true/false - использовать SOAX прокси
SOAX_PACKAGE_ID=                # ID пакета SOAX
SOAX_PASSWORD=                  # Пароль SOAX
SOAX_HOST=proxy.soax.com        # Хост прокси
SOAX_PORT=5000                  # Порт прокси
SOAX_PROTOCOL=http              # Протокол (http/socks5)
```

### SOAX Proxy - динамическая ротация IP

SOAX прокси обеспечивает динамическую ротацию IP-адресов с привязкой к гео пользователя.
Используется **sticky sessions** - один IP фиксируется на время всего теста (test session),
но разные тесты используют разные IP.

**Архитектура:**
```
┌─────────────────┐     ┌──────────────┐     ┌─────────────┐
│ PaymentAgent    │────▶│ SoaxConfig   │────▶│ SOAX Proxy  │
│ test_method()   │     │ get_proxy()  │     │ (по гео)    │
└─────────────────┘     └──────────────┘     └─────────────┘
        │                      │
        │ session_id           │ country code
        │ (уникальный на тест) │ (из UserProfile.geo)
        ▼                      ▼
┌─────────────────────────────────────────────────────────┐
│ http://package-XXX-country-PH-sessionid-ABC:pass@soax   │
└─────────────────────────────────────────────────────────┘
```

**Приоритет прокси:**
1. Если `SOAX_ENABLED=true` и SOAX сконфигурирован → используется SOAX с гео из профиля
2. Если SOAX отключен/не сконфигурирован → используется статический прокси из профиля (USER_PROFILE_<GEO>_PROXY)
3. Если нет никакого прокси → запрос без прокси

**Логирование:**
- `proxy=SOAX/PH` - запрос идет через SOAX с гео Филиппины
- `proxy=Static` - запрос идет через статический прокси из профиля
- `proxy=No` - запрос без прокси

## Поддерживаемые платежные методы

Система работает со следующими типами:

1. **Bank Card** - банковские карты (Visa, Mastercard, MIR)
2. **E-Wallet** - электронные кошельки (Яндекс.Касса, WebMoney, Киви)
3. **Crypto** - криптовалюты (Bitcoin, Ethereum, USDT TRC20)
4. **Bank Transfer** - банковские переводы
5. **SBP** - Система быстрых платежей
6. **Valor.bet** - специальный платежный шлюз

Каждый метод имеет:
- Уникальный ID в БД
- Конфигурационные fields (какие данные передавать)
- Лимиты минимальной и максимальной суммы (из limit_rules)
- Поддерживаемые валюты (по умолчанию RUB)

## Ключевые компоненты для разработки

### 1. PaymentTestingAgent (core/agent.py)
Оркестратор тестирования депозитных методов.

**Основной метод:** `async def test_payment_method(method_id: int) -> TestReport`

### 2. WithdrawalTestingAgent (core/withdrawal_agent.py)
Оркестратор тестирования методов вывода.

**Основной метод:** `async def test_withdrawal_method(method_id: int, ...) -> WithdrawalTestReport`

**Определение успешности теста (двухуровневое):**
1. HTTP-ответ Valor API на создание withdrawal request (201 = запрос принят)
2. Ответ ПС из `transaction_requests` в fin БД — метод `_check_ps_response_error()` анализирует status_code и тело ответа ПС. Если ПС вернула ошибку, тест помечается как FAIL даже при успешном HTTP 201 от API.

### 3. FinDatabaseConnector (core/db_connector.py)
Работа с PostgreSQL через SOCKS5 прокси. Получение данных о методах, лимитах, транзакциях.

### 4. TransactionGenerator (generators/transaction_gen.py)
Генерация стандартных тестовых сценариев на основе лимитов метода.

### 5. PDFReportGenerator (generators/pdf_report.py)
Генерация PDF-отчетов. Принимает параметр `transaction_type` ("payment" / "withdraw") для формирования имени файла.

### 6. PaymentAnalyzer (core/payment_analyzer.py)
Анализ HTTP ответов, времени отклика, использование Claude для глубокого анализа.

### 7. ValorPaymentClient (integrations/payment_gateways.py)
Интеграция с Valor.bet API для создания транзакций.

### 8. TelegramNotifier (integrations/telegram_bot.py)
Отправка отчетов в Telegram (текст + PDF документ).

## Модели данных

### PaymentMethod (models/payment_method.py)
Полная модель депозитного платежного метода из БД:
- id, name, alias, enabled
- fields (список полей для payload)
- merchant_id
- amount_min, amount_max (из limit_rules)
- supported_currencies
- `validate_fields()` — валидация полей: обязательные атрибуты (label, placeholder, name, system_name) + rules/mask для phone, account_number, ifsc

### WithdrawalMethod (models/withdrawal_method.py)
Модель метода вывода из БД:
- id, name, alias, merchant_id, merchant_name
- fields, currency
- amount_min, amount_max
- `validate_fields()` — валидация полей: обязательные атрибуты (label, placeholder, name, system_name) + rules/mask для phone, account_number, ifsc

### TestResult (models/test_result.py)
Результат одного теста:
- scenario_name
- success (bool)
- http_status
- response_time_ms
- request/response payload
- error_message

### TestReport (models/test_result.py)
Итоговый отчет по депозитному методу:
- payment_method_id, name, method_type
- total_tests, passed_tests, failed_tests
- success_rate
- avg_response_time_ms
- results (list[TestResult])
- ai_summary, recommendations
- field_validation (результат validate_fields)

### WithdrawalTestReport (core/withdrawal_agent.py)
Итоговый отчет по методу вывода:
- method_id, method_name, method_alias
- merchant_id, merchant_name, currency
- amount_min, amount_max, fields
- total_tests, passed, failed
- overall_status, ai_summary, recommendations
- field_validation (результат validate_fields)

## Быстрая навигация для разработки

**Порядок изучения кода:**

1. **Основной поток (депозиты):**
   - main.py → cli/commands.py → core/agent.py

2. **Основной поток (выводы):**
   - main.py → cli/commands.py → core/withdrawal_agent.py

3. **Работа с БД:**
   - core/db_connector.py (структура таблиц)
   - models/payment_method.py (депозитные методы)
   - models/withdrawal_method.py (методы вывода)

4. **Генерация тестов:**
   - generators/transaction_gen.py (сценарии депозитов)
   - generators/withdrawal_gen.py (сценарии выводов)
   - generators/template_manager.py (шаблоны)

5. **PDF-отчеты:**
   - generators/pdf_report.py (генерация PDF, параметр transaction_type)

6. **Анализ:**
   - core/payment_analyzer.py (базовый анализ)
   - core/claude_integration.py (AI анализ)

7. **Интеграции:**
   - integrations/payment_gateways.py (Valor API)
   - integrations/telegram_bot.py (отчетность)

## Валидация полей платежных методов

Обе модели (`PaymentMethod` и `WithdrawalMethod`) имеют метод `validate_fields()`, который проверяет структуру fields.

**Обязательные атрибуты для всех полей:**

| Атрибут | Описание |
|---------|----------|
| `name` | Ключ/идентификатор поля |
| `label` | Человекочитаемое название |
| `placeholder` | Текст-подсказка для UI |
| `system_name` | Системное имя поля |

**Дополнительная проверка для полей `phone`, `account_number`, `ifsc`:**

| Атрибут | Описание |
|---------|----------|
| `rules` | Правила валидации (обязателен если нет mask) |
| `mask` | Маска ввода (обязателен если нет rules) |

Результат валидации сохраняется в `report.field_validation` и выводится в CLI и PDF-отчёте.

## Анализ ответа платежной системы (ПС)

После создания транзакции агенты ожидают записи в `transaction_requests` (fin БД) и анализируют ответ ПС. Успешность теста определяется не только HTTP-ответом API, но и реальным ответом ПС.

**Проверки `_check_ps_response_error()` (withdrawal_agent.py):**

1. **HTTP status code запроса к ПС** — если `status_code >= 400`, тест считается неуспешным
2. **Тело ответа ПС** — распознаются четыре формата:
   - flashpay/eaglepay: `{"code": N, "msg": "..."}` — ошибка если `code != 0`
   - cobranto/p2p: `{"status": "...", "status_code": N}` — ошибка если status = error/failed/declined/rejected
   - epicpay: `{"status": N, "msg": "...", "d": {...}}` — ошибка если числовой `status != 0` (без поля `code`)
   - generic: поля `error`, `errorMessage`, `error_message`
3. **Статус транзакции** — `declined` или `failed` в `transaction_status`

**Классификация ошибок ПС как WARNING (не FAIL):**

Некоторые ошибки ПС не являются ошибками интеграции и помечаются как WARNING:
- **Недостаточный баланс** (`_is_insufficient_balance_error`) — проблема на стороне ПС/мерчанта. Ключевые слова: `insufficient balance`, `insufficient funds`, `not enough balance`, `low balance` и т.д.
- **Ошибки лимитов** (`_is_limit_error`) — расхождение настроек лимитов между нашей системой и ПС. Ключевые слова: `invalid amount`, `amount limit`, `min-max`, `limit exceeded`, `minimum amount`, `maximum amount` и т.д.

Тесты с WARNING не считаются ни passed, ни failed — они учитываются отдельно в `report.warnings`.

**Извлечение текста ошибки (`_extract_ps_error_message`):**
Метод пытается извлечь сообщение из тела ответа ПС по известным форматам (msg, status, message и т.д.). Если формат не распознан — возвращает полное тело ответа ПС как строку, чтобы текст ошибки всегда попадал в отчёт.

**Логика для депозитов (agent.py):** аналогичная проверка встроена в `_execute_single_test()` — анализирует `transaction_request_data` по тем же форматам и учитывает при определении `is_success`.

**Пример:** withdrawal request создан (HTTP 201), но ПС ответила HTTP 400 с телом `{"code": 5, "msg": "Insufficient funds"}` → тест помечается как WARNING (недостаточный баланс). Если ПС ответила `{"status": 113, "msg": "[E-113] - Invalid amount valid. [MIN-MAX]", "d": {"id": ""}}` → тест помечается как WARNING (ошибка лимитов). Остальные ошибки ПС → тест помечается как FAIL. Если формат ответа неизвестен — в ошибку включается всё тело ответа ПС целиком.

## Именование PDF-отчётов

Формат имени файла: `test_report_<type>_<method_id>.pdf`

- Депозитные методы: `test_report_payment_1791.pdf`
- Методы вывода: `test_report_withdraw_552.pdf`

Параметр `transaction_type` передаётся в `PDFReportGenerator.generate()` из агентов:
- `core/agent.py` → `transaction_type="payment"`
- `core/withdrawal_agent.py` → `transaction_type="withdraw"`

**Секция CONCLUSION в PDF:** если присутствует AI summary (`report.ai_summary`), детальный разбор по тестам (`_add_test_analysis`) не дублируется, т.к. AI summary уже содержит анализ каждого теста. Детальный разбор добавляется только в fallback-режиме (без AI).

## Валидация redirect-страниц (RedirectValidator)

После создания депозитной транзакции агент проверяет платёжную страницу, если метод использует redirect.

**Файл:** `core/redirect_validator.py`

**Условия запуска валидации (agent.py `_execute_test`):**

1. `redirect_config.enabled = true` (env `REDIRECT_VALIDATION_ENABLED`, по умолчанию true)
2. Playwright установлен и запущен (`pip install playwright && playwright install chromium`)
3. `transaction_request_data` получен из БД (запись в `transaction_requests` найдена)
4. `method.response_type == 'redirect'` (из `default_fields.responseType` в `merchant_payment_method`)
5. Redirect URL извлечён из ответа ПС или result транзакции

**Источники redirect URL (приоритет):**

1. **Ответ ПС** — `transaction_requests.response` (основной источник)
2. **Result транзакции** — `transactions.result` (fallback, если в ответе ПС URL не найден)

Оба источника обрабатываются одной функцией `RedirectValidator.extract_redirect_url()`.

### Поддерживаемые форматы extract_redirect_url

| Формат | ПС | JSON path | Пример |
|--------|-------|-----------|--------|
| Format 1 | cobranto | `details.payment_form` | `{"details": {"payment_form": "https://..."}}` |
| Format 2 | flashpay/eaglepay | `data.payData` (when `payDataType == 'url'`) | `{"data": {"payDataType": "url", "payData": "https://..."}}` |
| Format 2b | macpay | `data.trade_url` | `{"data": {"trade_url": "https://..."}}` |
| Format 2c | tgpay и подобные | `data.url`, `data.redirect_url`, `data.redirectUrl`, `data.pay_url`, `data.payUrl`, `data.payment_url` | `{"data": {"redirectUrl": "https://..."}}` |
| Format 2d | solvex и подобные | `result.redirectUrl`, `result.redirect_url`, `result.payUrl`, `result.pay_url`, `result.url` | `{"result": {"redirectUrl": "https://..."}}` |
| Format 3 | settlepay | `response.result.pay_url`, `response.result.payUrl`, `response.result.redirect_url`, `response.result.redirectUrl`, `response.result.url` | `{"response": {"result": {"pay_url": "https://..."}}}` |
| Format 4 | 911pay и generic | Прямые ключи: `redirectUrl`, `redirect_url`, `payUrl`, `pay_url`, `payment_link`, `trade_url`, `url` | `{"redirectUrl": "https://..."}` |

Форматы проверяются последовательно (1 → 2 → 2b → 2c → 2d → 3 → 4), используется первый найденный URL.

**Формат transactions.result для депозитов (пример Solvex):**
```json
{
  "data": {
    "type": "redirect",
    "message": "Please go to the payment form.",
    "redirectUrl": "https://engine.pspy.io/payment/abc123"
  },
  "success": true,
  "externalId": "abc123"
}
```
Извлекается через Format 2c (`data.redirectUrl`).

### Что проверяет валидация страницы

- HTTP статус и время загрузки
- Пустая страница (< 50 символов текста)
- Stack trace и технические ошибки (500, 502, 503, 404)
- Платёжные ошибки (declined, rejected, expired)
- AI-анализ содержимого страницы (Claude)
- Скриншот (сохраняется в `Reports/screenshots/`)

### Конфигурация (.env)

```bash
REDIRECT_VALIDATION_ENABLED=true       # Включить/выключить валидацию (по умолчанию true)
REDIRECT_BROWSER_TIMEOUT=30000         # Таймаут запуска браузера (мс)
REDIRECT_PAGE_TIMEOUT=20000            # Таймаут загрузки страницы (мс)
REDIRECT_PAGE_SETTLE_DELAY=3000        # Ожидание после загрузки для JS-рендеринга (мс)
REDIRECT_USE_AI_ANALYSIS=true          # AI-анализ страницы через Claude
REDIRECT_IS_MOBILE=true                # Мобильная эмуляция (iPhone 14 Pro)
REDIRECT_VIEWPORT_WIDTH=393            # Ширина viewport
REDIRECT_VIEWPORT_HEIGHT=852           # Высота viewport
```

### CLI команды

```bash
# Полный тест с валидацией redirect-страницы
python main.py test-full -m 1985 --telegram

# Принудительная валидация (даже если responseType != redirect)
python main.py test-full -m 1985 --force-redirect-validation

# Валидация страницы по URL без создания транзакции
python main.py validate-page "https://engine.pspy.io/payment/abc123" --ai-analysis --screenshot
```

## Важные параметры

- **USE_MOCK_PAYMENTS**: Использовать mock или реальный Valor API
- **MOCK_SUCCESS_RATE**: Процент успешных mock транзакций (для тестирования)
- **TRANSACTION_WAIT_DELAY**: Количество попыток проверки transaction_requests (каждая попытка = 1 секунда, по умолчанию 5)
- **ANTHROPIC_API_KEY**: Без него Claude функции не работают (fallback на стандартные сценарии)
- **SOAX_ENABLED**: Использовать SOAX прокси для гео-привязки (по умолчанию false)
- **SOAX_PACKAGE_ID** + **SOAX_PASSWORD**: Credentials для SOAX (обязательны если SOAX_ENABLED=true)

## Тестирование

```bash
# Запуск всех тестов
pytest

# Запуск с выводом
pytest -v

# Запуск конкретного теста
pytest tests/test_agent.py -v

# Асинхронные тесты
pytest tests/ --asyncio-mode=auto
```

## Разработка новых фич

При добавлении нового функционала учитывайте:

1. **Асинхронность** - все IO операции должны быть async
2. **Retry логика** - используйте @retry декоратор из tenacity для надежности
3. **Логирование** - используйте structlog для структурированных логов
4. **Валидация** - используйте Pydantic модели для валидации данных
5. **Типизация** - используйте type hints для всех функций
6. **Конфигурация** - добавляйте новые параметры в config/settings.py и .env

## Troubleshooting

**Проблемы с подключением к БД:**
- Проверьте SOCKS5 прокси на localhost:10808
- Убедитесь что credentials в .env корректны
- Используйте `python main.py check` для диагностики

**Claude API ошибки:**
- Проверьте ANTHROPIC_API_KEY
- При ошибках используется fallback на стандартные сценарии
- Логи содержат детали ошибок API

**Timeout ошибки:**
- Увеличьте TRANSACTION_WAIT_DELAY если транзакции обрабатываются медленно (значение = количество попыток проверки с интервалом 1 секунда)
- Проверьте VALOR_API_TIMEOUT для HTTP запросов

## Полезные ссылки

- Anthropic API Docs: https://docs.anthropic.com/
- Click Documentation: https://click.palletsprojects.com/
- aiohttp Docs: https://docs.aiohttp.org/
- Pydantic Docs: https://docs.pydantic.dev/
