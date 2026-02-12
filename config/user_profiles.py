# config/user_profiles.py
"""
Модуль для управления профилями пользователей по гео/валюте.

Обеспечивает автоматический выбор user_id и токена для тестирования
платежных методов в зависимости от их валюты и региона.
"""
import os
import logging
from dataclasses import dataclass
from typing import Optional, List, TYPE_CHECKING
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# Для избежания циклических импортов
if TYPE_CHECKING:
    from config.settings import SoaxConfig


@dataclass
class UserProfile:
    """Профиль пользователя для определенного гео/валюты"""
    user_id: str
    token: str
    geo: str  # PH, SG, IN, MY, AR, KR, JP, VE, BR, BD, CO, etc.
    currency: str  # PHP, SGD, INR, MYR, ARS, KRW, JPY, VES, BRL, BDT, COP
    description: str = ""
    # Email/username для логина (для обновления токена)
    username: Optional[str] = None
    # Поля для withdrawal тестирования
    wallet_id: Optional[int] = None  # ID кошелька пользователя (user_wallets.id)
    withdrawal_wallet_id: Optional[int] = None  # ID withdrawal кошелька (withdrawal_wallets.id)
    # Прокси для гео (формат: socks5://user:pass@host:port или http://user:pass@host:port)
    proxy: Optional[str] = None

    def matches(self, currency: str, geo: Optional[str] = None) -> bool:
        """Проверка соответствия профиля валюте и гео"""
        currency_match = self.currency == currency
        if geo:
            return currency_match and self.geo == geo
        return currency_match

    @property
    def has_withdrawal_config(self) -> bool:
        """Проверка наличия конфигурации для withdrawal"""
        return self.wallet_id is not None and self.withdrawal_wallet_id is not None

    @property
    def has_proxy(self) -> bool:
        """Проверка наличия прокси для гео"""
        return self.proxy is not None and len(self.proxy) > 0

    @property
    def has_login_credentials(self) -> bool:
        """Проверка наличия credentials для логина"""
        return self.username is not None and len(self.username) > 0

    def update_token(self, new_token: str) -> None:
        """Обновление токена профиля"""
        self.token = new_token
        logger.info(f"Токен обновлен для профиля {self.geo}/{self.currency}")


# Маппинг гео -> валюта для поддерживаемых регионов
GEO_CURRENCY_MAP = {
    'PH': 'PHP',   # Филиппины - Philippine Peso
    'SG': 'SGD',   # Сингапур - Singapore Dollar
    'IN': 'INR',   # Индия - Indian Rupee
    'MY': 'MYR',   # Малайзия - Malaysian Ringgit
    'AR': 'ARS',   # Аргентина - Argentine Peso
    'KR': 'KRW',   # Южная Корея - South Korean Won
    'JP': 'JPY',   # Япония - Japanese Yen
    'VE': 'VES',   # Венесуэла - Venezuelan Bolivar
    'BR': 'BRL',   # Бразилия - Brazilian Real
    'BD': 'BDT',   # Бангладеш - Bangladeshi Taka
    'CO': 'COP',   # Колумбия - Colombian Peso
    'CI': 'XOF',   # Кот-д'Ивуар - West African CFA Franc
    'EG': 'EGP',   # Египет - Egyptian Pound
}

# Обратный маппинг: валюта -> гео
CURRENCY_GEO_MAP = {v: k for k, v in GEO_CURRENCY_MAP.items()}


def _load_profiles_from_env() -> List[UserProfile]:
    """
    Загрузка профилей пользователей из переменных окружения.

    Формат переменных:
    USER_PROFILE_PH_ID=123456
    USER_PROFILE_PH_TOKEN=eyJhbGc...
    USER_PROFILE_PH_USERNAME=testclaudeph@gmail.com  # Email для логина
    USER_PROFILE_PH_WALLET_ID=789          # ID кошелька для withdrawal
    USER_PROFILE_PH_WITHDRAWAL_WALLET_ID=101  # ID withdrawal кошелька
    USER_PROFILE_SG_ID=234567
    USER_PROFILE_SG_TOKEN=eyJhbGc...
    и т.д.

    Для Индии используется существующий формат:
    VALOR_USER_ID и VALOR_API_TOKEN (или USER_PROFILE_IN_ID/TOKEN)
    """
    profiles = []

    # Загружаем профили для каждого гео из env переменных
    for geo, currency in GEO_CURRENCY_MAP.items():
        user_id = os.getenv(f"USER_PROFILE_{geo}_ID")
        token = os.getenv(f"USER_PROFILE_{geo}_TOKEN")

        if user_id and token:
            # Загружаем опциональные поля для withdrawal
            wallet_id_str = os.getenv(f"USER_PROFILE_{geo}_WALLET_ID")
            withdrawal_wallet_id_str = os.getenv(f"USER_PROFILE_{geo}_WITHDRAWAL_WALLET_ID")
            # Загружаем прокси для гео
            proxy = os.getenv(f"USER_PROFILE_{geo}_PROXY")
            # Загружаем username (email) для логина
            username = os.getenv(f"USER_PROFILE_{geo}_USERNAME")

            wallet_id = int(wallet_id_str) if wallet_id_str else None
            withdrawal_wallet_id = int(withdrawal_wallet_id_str) if withdrawal_wallet_id_str else None

            profiles.append(UserProfile(
                user_id=user_id,
                token=token,
                geo=geo,
                currency=currency,
                username=username,
                description=f"{geo} user for {currency} payments",
                wallet_id=wallet_id,
                withdrawal_wallet_id=withdrawal_wallet_id,
                proxy=proxy
            ))
            logger.debug(
                f"Загружен профиль: {geo}/{currency} (user_id={user_id[:8]}..., "
                f"wallet_id={wallet_id}, withdrawal_wallet_id={withdrawal_wallet_id}, "
                f"proxy={'Yes' if proxy else 'No'})"
            )

    # Для Индии - проверяем также дефолтные переменные VALOR_*
    # (если USER_PROFILE_IN_* не заданы)
    if not any(p.geo == 'IN' for p in profiles):
        india_user_id = os.getenv("VALOR_USER_ID")
        india_token = os.getenv("VALOR_API_TOKEN")
        india_wallet_id_str = os.getenv("VALOR_WALLET_ID")
        india_withdrawal_wallet_id_str = os.getenv("VALOR_WITHDRAWAL_WALLET_ID")

        if india_user_id and india_token:
            profiles.append(UserProfile(
                user_id=india_user_id,
                token=india_token,
                geo="IN",
                currency="INR",
                description="India user for INR payments (from VALOR_* env)",
                wallet_id=int(india_wallet_id_str) if india_wallet_id_str else None,
                withdrawal_wallet_id=int(india_withdrawal_wallet_id_str) if india_withdrawal_wallet_id_str else None
            ))
            logger.debug(f"Загружен профиль Индии из VALOR_*: user_id={india_user_id[:8]}...")

    # Добавляем fallback профиль из основных env переменных
    default_user_id = os.getenv("VALOR_USER_ID")
    default_token = os.getenv("VALOR_API_TOKEN")
    default_wallet_id_str = os.getenv("VALOR_WALLET_ID")
    default_withdrawal_wallet_id_str = os.getenv("VALOR_WITHDRAWAL_WALLET_ID")

    if default_user_id and default_token:
        # Fallback использует INR как дефолтную валюту
        profiles.append(UserProfile(
            user_id=default_user_id,
            token=default_token,
            geo="DEFAULT",
            currency="INR",
            description="Default fallback user",
            wallet_id=int(default_wallet_id_str) if default_wallet_id_str else None,
            withdrawal_wallet_id=int(default_withdrawal_wallet_id_str) if default_withdrawal_wallet_id_str else None
        ))

    return profiles


# Реестр пользовательских профилей (загружается при импорте модуля)
USER_PROFILES: List[UserProfile] = _load_profiles_from_env()


def get_user_profile(currency: str, geo: Optional[str] = None) -> Optional[UserProfile]:
    """
    Получение профиля пользователя по валюте и гео.

    Args:
        currency: Валюта платежного метода (PHP, SGD, INR, etc.)
        geo: Гео (опционально) - PH, SG, IN, etc.

    Returns:
        UserProfile для данного гео/валюты или None если не найден
    """
    # Сначала ищем точное совпадение по geo + currency
    if geo:
        for profile in USER_PROFILES:
            if profile.geo == geo and profile.currency == currency:
                return profile

    # Затем ищем по currency (исключая DEFAULT)
    for profile in USER_PROFILES:
        if profile.currency == currency and profile.geo != "DEFAULT":
            return profile

    # Пробуем определить гео по валюте и найти профиль
    if currency in CURRENCY_GEO_MAP:
        target_geo = CURRENCY_GEO_MAP[currency]
        for profile in USER_PROFILES:
            if profile.geo == target_geo:
                return profile

    # Возвращаем fallback (DEFAULT профиль)
    for profile in USER_PROFILES:
        if profile.geo == "DEFAULT":
            return profile

    return None


def get_geo_by_currency(currency: str) -> Optional[str]:
    """
    Получение гео по валюте.

    Args:
        currency: Код валюты (PHP, INR, etc.)

    Returns:
        Код гео или None
    """
    return CURRENCY_GEO_MAP.get(currency)


def get_currency_by_geo(geo: str) -> Optional[str]:
    """
    Получение валюты по гео.

    Args:
        geo: Код гео (PH, IN, etc.)

    Returns:
        Код валюты или None
    """
    return GEO_CURRENCY_MAP.get(geo)


def add_profile(profile: UserProfile) -> None:
    """
    Добавление профиля в реестр (для программного добавления).

    Args:
        profile: UserProfile для добавления
    """
    # Проверяем, нет ли уже такого профиля
    for i, existing in enumerate(USER_PROFILES):
        if existing.geo == profile.geo and existing.currency == profile.currency:
            USER_PROFILES[i] = profile
            return

    USER_PROFILES.append(profile)


def list_profiles() -> List[UserProfile]:
    """Получение списка всех профилей"""
    return USER_PROFILES.copy()


def get_profile_summary() -> str:
    """Получение краткого описания загруженных профилей"""
    if not USER_PROFILES:
        return "Профили не загружены. Задайте переменные окружения USER_PROFILE_<GEO>_ID и USER_PROFILE_<GEO>_TOKEN"

    lines = ["Загруженные профили пользователей:"]
    for p in USER_PROFILES:
        user_id_short = p.user_id[:8] + "..." if len(p.user_id) > 8 else p.user_id
        withdrawal_status = "✓" if p.has_withdrawal_config else "✗"
        proxy_status = "✓" if p.has_proxy else "✗"
        lines.append(
            f"  - {p.geo}/{p.currency}: user_id={user_id_short}, "
            f"withdrawal={withdrawal_status}, proxy={proxy_status} ({p.description})"
        )

    # Показываем какие гео не настроены
    configured_geos = {p.geo for p in USER_PROFILES if p.geo != "DEFAULT"}
    missing_geos = set(GEO_CURRENCY_MAP.keys()) - configured_geos
    if missing_geos:
        lines.append(f"\nНе настроены профили для: {', '.join(sorted(missing_geos))}")

    # Показываем профили без withdrawal конфигурации
    profiles_without_withdrawal = [p for p in USER_PROFILES if not p.has_withdrawal_config and p.geo != "DEFAULT"]
    if profiles_without_withdrawal:
        geos_without_withdrawal = [p.geo for p in profiles_without_withdrawal]
        lines.append(f"\nНет withdrawal конфигурации для: {', '.join(geos_without_withdrawal)}")
        lines.append("  Добавьте USER_PROFILE_<GEO>_WALLET_ID и USER_PROFILE_<GEO>_WITHDRAWAL_WALLET_ID")

    # Показываем профили без прокси
    profiles_without_proxy = [p for p in USER_PROFILES if not p.has_proxy and p.geo != "DEFAULT"]
    if profiles_without_proxy:
        geos_without_proxy = [p.geo for p in profiles_without_proxy]
        lines.append(f"\nНет прокси для: {', '.join(geos_without_proxy)}")
        lines.append("  Добавьте USER_PROFILE_<GEO>_PROXY (формат: socks5://user:pass@host:port)")

    return "\n".join(lines)


def get_soax_proxy_for_profile(profile: UserProfile, session_id: str) -> Optional[str]:
    """
    Получает SOAX прокси для профиля пользователя.

    Если SOAX включен и сконфигурирован, генерирует динамический прокси URL
    с привязкой к гео профиля и sticky session. Иначе возвращает статический
    прокси из профиля (если есть).

    Args:
        profile: Профиль пользователя с информацией о гео
        session_id: Уникальный ID сессии для sticky session (один на весь тест)

    Returns:
        URL прокси или None если прокси недоступен
    """
    # Импортируем здесь чтобы избежать циклических импортов
    from config.settings import soax_config

    # Если SOAX включен и сконфигурирован - используем его
    if soax_config.enabled and soax_config.is_configured():
        # Для DEFAULT профиля нельзя определить гео
        if profile.geo == "DEFAULT":
            logger.warning(
                "SOAX включен, но профиль DEFAULT - невозможно определить гео. "
                "Используется статический прокси из профиля."
            )
            return profile.proxy if profile.has_proxy else None

        proxy_url = soax_config.get_proxy_url(profile.geo, session_id)
        logger.debug(f"SOAX прокси для {profile.geo}: {proxy_url[:50]}...")
        return proxy_url

    # Fallback на статический прокси из профиля
    return profile.proxy if profile.has_proxy else None
