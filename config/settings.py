# config/settings.py
import os
from dataclasses import dataclass
from typing import Optional
from dotenv import load_dotenv

load_dotenv()


@dataclass
class DatabaseConfig:
    """Конфигурация подключения к фин БД"""
    host: str = os.getenv("FIN_DB_HOST", "")
    port: int = int(os.getenv("FIN_DB_PORT", "25060"))
    database: str = os.getenv("FIN_DB_NAME", "fin")
    user: str = os.getenv("FIN_DB_USER", "")
    password: str = os.getenv("FIN_DB_PASSWORD", "")
    schema: str = os.getenv("FIN_DB_SCHEMA", "public")
    sslmode: str = os.getenv("FIN_DB_SSLMODE", "prefer")

    @property
    def dsn(self) -> str:
        """DSN строка для подключения"""
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.database}"


@dataclass
class MainDatabaseConfig:
    """Конфигурация подключения к main БД (для withdrawal_requests)"""
    host: str = os.getenv("MAIN_DB_HOST", os.getenv("FIN_DB_HOST", ""))
    port: int = int(os.getenv("MAIN_DB_PORT", os.getenv("FIN_DB_PORT", "25060")))
    database: str = os.getenv("MAIN_DB_NAME", "main")
    user: str = os.getenv("MAIN_DB_USER", os.getenv("FIN_DB_USER", ""))
    password: str = os.getenv("MAIN_DB_PASSWORD", os.getenv("FIN_DB_PASSWORD", ""))
    schema: str = os.getenv("MAIN_DB_SCHEMA", "public")
    sslmode: str = os.getenv("MAIN_DB_SSLMODE", "prefer")

    @property
    def dsn(self) -> str:
        """DSN строка для подключения"""
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.database}"


@dataclass
class ClaudeConfig:
    """Конфигурация Claude Code SDK"""
    api_key: str = os.getenv("ANTHROPIC_API_KEY")
    base_url: str = os.getenv("ANTHROPIC_BASE_URL")
    model: str = os.getenv("CLAUDE_MODEL", "claude-3-5-sonnet-20241022")
    max_tokens: int = 4000
    temperature: float = 0.1  # Низкая температура для детерминированных ответов


@dataclass
class PaymentAPIConfig:
    """Конфигурация платежного API"""
    base_url: str = os.getenv("PAYMENT_API_URL", "")
    token: str = os.getenv("PAYMENT_API_TOKEN", "")
    timeout: int = int(os.getenv("PAYMENT_API_TIMEOUT", 30))

    # Endpoints
    create_transaction_endpoint: str = "/api/v1/transactions"
    get_transaction_endpoint: str = "/api/v1/transactions/{transaction_id}"
    health_endpoint: str = "/api/v1/health"

    @property
    def headers(self) -> dict:
        """Стандартные заголовки для запросов"""
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json"
        }

    def is_configured(self) -> bool:
        """Проверка что API сконфигурирован"""
        return bool(self.base_url and self.token)


@dataclass
class ValorAPIConfig:
    """Конфигурация Valor.bet API для создания транзакций"""
    base_url: str = os.getenv("VALOR_API_URL", "https://dev.valor.bet")
    token: str = os.getenv("VALOR_API_TOKEN", "")
    user_id: str = os.getenv("VALOR_USER_ID", "")
    timeout: int = int(os.getenv("VALOR_API_TIMEOUT", 30))

    # Endpoint для создания транзакций
    create_transaction_endpoint: str = "/m-api/v1/userdatas/{user_id}/transactions"

    # Дефолтные значения для запросов
    default_return_url: str = os.getenv("VALOR_RETURN_URL", "https://dev.valor.bet/profile/payments/deposit")
    default_language: str = os.getenv("VALOR_LANGUAGE", "en")
    default_origin: str = os.getenv("VALOR_ORIGIN", "https://d802cfb4.valor-dev.pages.dev")
    login_password: str = os.getenv("VALOR_LOGIN_PASSWORD", "")

    @property
    def headers(self) -> dict:
        """Стандартные заголовки для запросов Valor API"""
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "accept-language": self.default_language,
            "origin": self.base_url,
            "x-lang": self.default_language
        }

    def get_transaction_url(self) -> str:
        """Получение полного URL для создания транзакции"""
        return f"{self.base_url}{self.create_transaction_endpoint.format(user_id=self.user_id)}"

    def is_configured(self) -> bool:
        """Проверка что API сконфигурирован"""
        return bool(self.base_url and self.token and self.user_id)


@dataclass
class TelegramConfig:
    """Конфигурация Telegram бота"""
    bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id: str = os.getenv("TELEGRAM_CHAT_ID", "")
    enabled: bool = os.getenv("TELEGRAM_ENABLED", "false").lower() == "true"

    def is_configured(self) -> bool:
        """Проверка что Telegram сконфигурирован"""
        return bool(self.bot_token and self.chat_id)


@dataclass
class MainAPIConfig:
    """Конфигурация Main API для обработки withdrawal requests"""
    base_url: str = os.getenv("MAIN_API_URL", "https://main.dev.valor.bet")
    token: str = os.getenv("MAIN_API_TOKEN", "")
    csrf_token: str = os.getenv("MAIN_API_CSRF_TOKEN", "")
    timeout: int = int(os.getenv("MAIN_API_TIMEOUT", 30))

    # Endpoint для обработки withdrawal requests
    process_withdrawal_endpoint: str = "/api/v1/actions/withdrawal-request-process"
    # Endpoint для отклонения withdrawal requests
    decline_withdrawal_endpoint: str = "/api/v1/actions/withdrawal-request-force-decline"

    @property
    def headers(self) -> dict:
        """Стандартные заголовки для запросов Main API"""
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "*/*"
        }
        if self.csrf_token:
            headers["X-CSRF-TOKEN"] = self.csrf_token
        return headers

    def get_process_withdrawal_url(self) -> str:
        """Получение полного URL для обработки withdrawal requests"""
        return f"{self.base_url}{self.process_withdrawal_endpoint}"

    def get_decline_withdrawal_url(self) -> str:
        """Получение полного URL для отклонения withdrawal requests"""
        return f"{self.base_url}{self.decline_withdrawal_endpoint}"

    def is_configured(self) -> bool:
        """Проверка что API сконфигурирован"""
        return bool(self.base_url and self.token)


@dataclass
class ReportsConfig:
    """Конфигурация директории отчётов"""
    # Путь к директории для сохранения отчётов (по умолчанию: папка Reports в корне проекта)
    reports_dir: str = os.getenv(
        "REPORTS_DIR",
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Reports")
    )

    def ensure_dir_exists(self) -> None:
        """Создаёт директорию отчётов, если она не существует"""
        if not os.path.exists(self.reports_dir):
            os.makedirs(self.reports_dir, exist_ok=True)


@dataclass
class AgentConfig:
    """Конфигурация агента"""
    test_timeout: int = 30
    max_retries: int = 3
    log_level: str = os.getenv("LOG_LEVEL", "INFO")

    # Количество попыток проверки transaction_requests (каждая попытка = 1 секунда)
    transaction_wait_delay: int = int(os.getenv("TRANSACTION_WAIT_DELAY", 5))

    # Режим работы с платежами
    use_mock_payments: bool = os.getenv("USE_MOCK_PAYMENTS", "true").lower() == "true"
    mock_success_rate: float = float(os.getenv("MOCK_SUCCESS_RATE", "0.8"))


@dataclass
class SoaxConfig:
    """
    Конфигурация SOAX прокси для гео-привязки запросов.

    SOAX обеспечивает динамическую ротацию IP с возможностью sticky sessions,
    где один IP фиксируется на время теста через параметр sessionid в URL.
    """
    enabled: bool = os.getenv("SOAX_ENABLED", "false").lower() == "true"
    package_id: str = os.getenv("SOAX_PACKAGE_ID", "")
    password: str = os.getenv("SOAX_PASSWORD", "")
    host: str = os.getenv("SOAX_HOST", "proxy.soax.com")
    port: int = int(os.getenv("SOAX_PORT", "5000"))
    protocol: str = os.getenv("SOAX_PROTOCOL", "http")

    def is_configured(self) -> bool:
        """Проверка что SOAX сконфигурирован с необходимыми credentials"""
        return bool(self.package_id and self.password)

    @property
    def clean_package_id(self) -> str:
        """
        Возвращает чистый числовой package_id.

        Если SOAX_PACKAGE_ID содержит дополнительные параметры
        (например, '324254-sessionid-XXX-sessionlength-300'),
        извлекает только числовой ID.
        """
        if not self.package_id:
            return ""
        # Берем первую часть до первого дефиса (числовой ID)
        parts = self.package_id.split('-')
        return parts[0] if parts else self.package_id

    def get_proxy_url(self, country: str, session_id: str, session_length: int = 300) -> str:
        """
        Генерирует proxy URL для указанной страны с sticky session.

        Args:
            country: Двухбуквенный код страны (PH, SG, IN, MY, etc.)
            session_id: Уникальный ID сессии для фиксации IP
            session_length: Время жизни сессии в секундах (по умолчанию 300)

        Returns:
            Полный URL прокси в формате:
            http://package-XXX-country-ph-sessionid-ABC-sessionlength-300:pass@proxy.soax.com:5000
        """
        pkg_id = self.clean_package_id
        # SOAX требует код страны в нижнем регистре
        country_lower = country.lower()
        user = f"package-{pkg_id}-country-{country_lower}-sessionid-{session_id}-sessionlength-{session_length}"
        return f"{self.protocol}://{user}:{self.password}@{self.host}:{self.port}"

    def get_proxy_url_no_session(self, country: str) -> str:
        """
        Генерирует proxy URL для указанной страны без sticky session (ротация IP).

        Args:
            country: Двухбуквенный код страны (PH, SG, IN, MY, etc.)

        Returns:
            Полный URL прокси в формате:
            http://package-XXX-country-ph:pass@proxy.soax.com:5000
        """
        pkg_id = self.clean_package_id
        # SOAX требует код страны в нижнем регистре
        country_lower = country.lower()
        user = f"package-{pkg_id}-country-{country_lower}"
        return f"{self.protocol}://{user}:{self.password}@{self.host}:{self.port}"


@dataclass
class RedirectValidationConfig:
    """Конфигурация валидации redirect-страниц платежных систем"""
    enabled: bool = os.getenv("REDIRECT_VALIDATION_ENABLED", "true").lower() == "true"
    browser_timeout: int = int(os.getenv("REDIRECT_BROWSER_TIMEOUT", 30000))
    page_timeout: int = int(os.getenv("REDIRECT_PAGE_TIMEOUT", 20000))
    page_settle_delay: int = int(os.getenv("REDIRECT_PAGE_SETTLE_DELAY", 3000))
    screenshot_dir: str = os.getenv("REDIRECT_SCREENSHOT_DIR", "screenshots")
    use_ai_analysis: bool = os.getenv("REDIRECT_USE_AI_ANALYSIS", "true").lower() == "true"
    # Mobile viewport by default (iPhone 14 Pro)
    viewport_width: int = int(os.getenv("REDIRECT_VIEWPORT_WIDTH", 393))
    viewport_height: int = int(os.getenv("REDIRECT_VIEWPORT_HEIGHT", 852))
    is_mobile: bool = os.getenv("REDIRECT_IS_MOBILE", "true").lower() == "true"
    mobile_user_agent: str = os.getenv(
        "REDIRECT_MOBILE_USER_AGENT",
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    )


# Экспорт конфигурации
db_config = DatabaseConfig()
main_db_config = MainDatabaseConfig()
claude_config = ClaudeConfig()
payment_api_config = PaymentAPIConfig()
valor_api_config = ValorAPIConfig()
main_api_config = MainAPIConfig()
telegram_config = TelegramConfig()
agent_config = AgentConfig()
reports_config = ReportsConfig()
soax_config = SoaxConfig()
redirect_config = RedirectValidationConfig()


def validate_config() -> list[str]:
    """Валидация конфигурации, возвращает список ошибок"""
    errors = []

    if not claude_config.api_key:
        errors.append("ANTHROPIC_API_KEY не задан")

    if not agent_config.use_mock_payments and not payment_api_config.is_configured():
        errors.append("PAYMENT_API_URL и PAYMENT_API_TOKEN должны быть заданы для реального режима")

    if telegram_config.enabled and not telegram_config.is_configured():
        errors.append("TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID должны быть заданы если Telegram включен")

    if not db_config.host or not db_config.user or not db_config.password:
        errors.append("FIN_DB_HOST, FIN_DB_USER и FIN_DB_PASSWORD должны быть заданы в .env")

    if not main_db_config.host or not main_db_config.user or not main_db_config.password:
        errors.append("MAIN_DB_HOST (или FIN_DB_HOST), MAIN_DB_USER и MAIN_DB_PASSWORD должны быть заданы в .env")

    if valor_api_config.is_configured() and not valor_api_config.login_password:
        errors.append("VALOR_LOGIN_PASSWORD должен быть задан в .env для логина тестовых пользователей")

    return errors
