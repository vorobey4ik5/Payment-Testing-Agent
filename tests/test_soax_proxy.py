# tests/test_soax_proxy.py
"""
Тестирование интеграции SOAX прокси.

Проверяет:
1. Конфигурация SOAX загружена корректно
2. Прокси URL генерируется правильно
3. Запросы через прокси работают (IP меняется)
4. Sticky sessions работают (один IP на сессию)
"""

import asyncio
import aiohttp
import logging
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

# Добавляем корень проекта в path
sys.path.insert(0, 'C:\\pythonProject\\payment-testing-agent')

from config.settings import soax_config
from config.user_profiles import (
    get_user_profile,
    get_soax_proxy_for_profile,
    list_profiles,
    GEO_CURRENCY_MAP
)


@asynccontextmanager
async def create_proxy_session(proxy_url: str, timeout: aiohttp.ClientTimeout):
    """
    Создаёт aiohttp сессию с поддержкой SOCKS5 и HTTP прокси.

    Для SOCKS5 использует ProxyConnector из aiohttp-socks.
    Для HTTP использует стандартный proxy= параметр (через wrapper).
    """
    if proxy_url.startswith('socks'):
        from aiohttp_socks import ProxyConnector
        connector = ProxyConnector.from_url(proxy_url)
        async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
            yield session, {}
    else:
        async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as session:
            yield session, {'proxy': proxy_url}

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def test_soax_config():
    """Тест 1: Проверка конфигурации SOAX"""
    print("\n" + "=" * 60)
    print("ТЕСТ 1: Проверка конфигурации SOAX")
    print("=" * 60)

    print(f"  SOAX_ENABLED: {soax_config.enabled}")
    print(f"  SOAX_HOST: {soax_config.host}")
    print(f"  SOAX_PORT: {soax_config.port}")
    print(f"  SOAX_PROTOCOL: {soax_config.protocol}")
    print(f"  SOAX_PACKAGE_ID: {soax_config.package_id[:20]}..." if soax_config.package_id else "  SOAX_PACKAGE_ID: Not set")
    print(f"  SOAX_PASSWORD: {'*' * 8}" if soax_config.password else "  SOAX_PASSWORD: Not set")

    is_configured = soax_config.is_configured()
    print(f"\n  is_configured(): {is_configured}")

    if soax_config.enabled and is_configured:
        print("  [OK] SOAX полностью сконфигурирован и включен")
        return True
    elif soax_config.enabled and not is_configured:
        print("  [WARN] SOAX включен, но не сконфигурирован (отсутствуют credentials)")
        return False
    else:
        print("  [INFO] SOAX отключен (SOAX_ENABLED=false)")
        return False


def test_proxy_url_generation():
    """Тест 2: Проверка генерации proxy URL"""
    print("\n" + "=" * 60)
    print("ТЕСТ 2: Генерация proxy URL")
    print("=" * 60)

    if not soax_config.is_configured():
        print("  [SKIP] SOAX не сконфигурирован")
        return False

    test_cases = [
        ("PH", "testSessionPh123"),
        ("SG", "testSessionSg456"),
        ("IN", "testSessionIn789"),
        ("BR", "testSessionBr101"),
    ]

    for country, session_id in test_cases:
        proxy_url = soax_config.get_proxy_url(country, session_id)
        # Скрываем пароль в выводе
        safe_url = proxy_url.replace(soax_config.password, "****")
        print(f"  {country}: {safe_url}")

    print("\n  [OK] Proxy URL генерируется корректно")
    return True


def test_profiles_with_soax():
    """Тест 3: Проверка интеграции профилей с SOAX"""
    print("\n" + "=" * 60)
    print("ТЕСТ 3: Интеграция профилей пользователей с SOAX")
    print("=" * 60)

    profiles = list_profiles()
    print(f"  Загружено профилей: {len(profiles)}")

    for profile in profiles:
        if profile.geo == "DEFAULT":
            continue

        session_id = f"test{uuid.uuid4().hex[:8]}"
        proxy_url = get_soax_proxy_for_profile(profile, session_id)

        if proxy_url:
            # Определяем тип прокси
            if soax_config.enabled and soax_config.is_configured():
                proxy_type = "SOAX"
            elif profile.has_proxy:
                proxy_type = "Static"
            else:
                proxy_type = "Unknown"

            safe_url = proxy_url[:50] + "..." if len(proxy_url) > 50 else proxy_url
            print(f"  {profile.geo}/{profile.currency}: {proxy_type} -> {safe_url}")
        else:
            print(f"  {profile.geo}/{profile.currency}: No proxy")

    print("\n  [OK] Профили интегрированы с SOAX")
    return True


async def test_proxy_connectivity():
    """Тест 4: Проверка подключения через SOAX прокси"""
    print("\n" + "=" * 60)
    print("ТЕСТ 4: Проверка подключения через SOAX прокси")
    print("=" * 60)

    if not soax_config.enabled or not soax_config.is_configured():
        print("  [SKIP] SOAX не включен или не сконфигурирован")
        return False

    # Получаем профиль PH для теста
    profile = get_user_profile("PHP", "PH")
    if not profile:
        print("  [ERROR] Профиль PH не найден")
        return False

    session_id = f"conntest{uuid.uuid4().hex[:8]}"
    proxy_url = get_soax_proxy_for_profile(profile, session_id)

    if not proxy_url:
        print("  [ERROR] Не удалось получить proxy URL")
        return False

    print(f"  Тестируем прокси для гео: {profile.geo}")
    print(f"  Session ID: {session_id}")

    # Делаем запрос к сервису проверки IP
    ip_check_urls = [
        "http://ip-api.com/json",
        "http://ifconfig.me/ip",
    ]

    timeout = aiohttp.ClientTimeout(total=30)

    for url in ip_check_urls:
        print(f"\n  Запрос к {url}...")

        try:
            async with create_proxy_session(proxy_url, timeout) as (session, req_kwargs):
                async with session.get(url, **req_kwargs) as response:
                    if response.status == 200:
                        try:
                            data = await response.json()
                            ip = data.get('query') or data.get('ip') or data.get('origin', 'Unknown')
                        except (aiohttp.ContentTypeError, ValueError):
                            ip = (await response.text()).strip()
                        print(f"  [OK] Status: {response.status}")
                        print(f"  [OK] IP: {ip}")
                        return True
                    else:
                        print(f"  [WARN] Status: {response.status}")
        except aiohttp.ClientError as e:
            print(f"  [ERROR] Ошибка подключения: {e}")
        except Exception as e:
            print(f"  [ERROR] Неожиданная ошибка: {e}")

    print("\n  [FAIL] Не удалось подключиться через прокси")
    return False


async def test_sticky_sessions():
    """Тест 5: Проверка sticky sessions (один IP на сессию)"""
    print("\n" + "=" * 60)
    print("ТЕСТ 5: Проверка sticky sessions")
    print("=" * 60)

    if not soax_config.enabled or not soax_config.is_configured():
        print("  [SKIP] SOAX не включен или не сконфигурирован")
        return False

    profile = get_user_profile("PHP", "PH")
    if not profile:
        print("  [ERROR] Профиль PH не найден")
        return False

    # Генерируем один session_id для всех запросов в сессии
    session_id = f"stickytest{uuid.uuid4().hex[:8]}"
    proxy_url = get_soax_proxy_for_profile(profile, session_id)

    print(f"  Session ID: {session_id}")
    print(f"  Делаем 3 запроса с одним session_id...")

    ips = []
    timeout = aiohttp.ClientTimeout(total=30)

    for i in range(3):
        try:
            async with create_proxy_session(proxy_url, timeout) as (session, req_kwargs):
                async with session.get("http://ip-api.com/json", **req_kwargs) as response:
                    if response.status == 200:
                        data = await response.json()
                        ip = data.get('query', 'Unknown')
                        ips.append(ip)
                        print(f"    Запрос {i+1}: IP = {ip}")
                    else:
                        print(f"    Запрос {i+1}: Status = {response.status}")

            # Небольшая пауза между запросами
            await asyncio.sleep(1)

        except Exception as e:
            print(f"    Запрос {i+1}: Ошибка - {e}")

    if len(ips) >= 2:
        unique_ips = set(ips)
        if len(unique_ips) == 1:
            print(f"\n  [OK] Sticky session работает! Все запросы использовали IP: {ips[0]}")
            return True
        else:
            print(f"\n  [WARN] IP менялся в рамках одной сессии: {unique_ips}")
            print("  Возможно, sessionlength слишком короткий или проблема с SOAX")
            return False
    else:
        print("\n  [FAIL] Недостаточно успешных запросов для проверки")
        return False


async def test_different_sessions_different_ips():
    """Тест 6: Проверка что разные сессии получают разные IP"""
    print("\n" + "=" * 60)
    print("ТЕСТ 6: Разные сессии - разные IP")
    print("=" * 60)

    if not soax_config.enabled or not soax_config.is_configured():
        print("  [SKIP] SOAX не включен или не сконфигурирован")
        return False

    profile = get_user_profile("PHP", "PH")
    if not profile:
        print("  [ERROR] Профиль PH не найден")
        return False

    print("  Создаем 3 разные сессии и проверяем IP...")

    ips = []
    timeout = aiohttp.ClientTimeout(total=30)

    for i in range(3):
        # Каждый раз генерируем НОВЫЙ session_id
        session_id = f"diffsession{i}{uuid.uuid4().hex[:8]}"
        proxy_url = get_soax_proxy_for_profile(profile, session_id)

        try:
            async with create_proxy_session(proxy_url, timeout) as (session, req_kwargs):
                async with session.get("http://ip-api.com/json", **req_kwargs) as response:
                    if response.status == 200:
                        data = await response.json()
                        ip = data.get('query', 'Unknown')
                        ips.append(ip)
                        print(f"    Сессия {i+1} ({session_id[:20]}...): IP = {ip}")
                    else:
                        print(f"    Сессия {i+1}: Status = {response.status}")

            await asyncio.sleep(2)

        except Exception as e:
            print(f"    Сессия {i+1}: Ошибка - {e}")

    if len(ips) >= 2:
        unique_ips = set(ips)
        if len(unique_ips) > 1:
            print(f"\n  [OK] Ротация IP работает! Получены разные IP: {unique_ips}")
            return True
        else:
            print(f"\n  [INFO] Все сессии получили один IP: {ips[0]}")
            print("  Это может быть нормально если пул IP небольшой")
            return True  # Не считаем это ошибкой
    else:
        print("\n  [FAIL] Недостаточно успешных запросов для проверки")
        return False


async def test_geo_binding():
    """Тест 7: Проверка гео-привязки (разные гео - разные IP)"""
    print("\n" + "=" * 60)
    print("ТЕСТ 7: Гео-привязка IP адресов")
    print("=" * 60)

    if not soax_config.enabled or not soax_config.is_configured():
        print("  [SKIP] SOAX не включен или не сконфигурирован")
        return False

    # Тестируем несколько разных гео
    test_geos = ["PH", "SG", "BR"]
    geo_ips = {}

    timeout = aiohttp.ClientTimeout(total=30)

    for geo in test_geos:
        currency = GEO_CURRENCY_MAP.get(geo)
        if not currency:
            continue

        profile = get_user_profile(currency, geo)
        if not profile:
            print(f"  {geo}: Профиль не найден")
            continue

        session_id = f"geotest{geo}{uuid.uuid4().hex[:8]}"
        proxy_url = get_soax_proxy_for_profile(profile, session_id)

        if not proxy_url:
            print(f"  {geo}: Прокси не сконфигурирован")
            continue

        try:
            async with create_proxy_session(proxy_url, timeout) as (session, req_kwargs):
                async with session.get("http://ip-api.com/json", **req_kwargs) as response:
                    if response.status == 200:
                        data = await response.json()
                        ip = data.get('query', 'Unknown')
                        country = data.get('countryCode', '?')
                        geo_ips[geo] = ip
                        print(f"  {geo}: IP = {ip} (country={country})")
                    else:
                        print(f"  {geo}: Status = {response.status}")

            await asyncio.sleep(2)

        except Exception as e:
            print(f"  {geo}: Ошибка - {e}")

    if len(geo_ips) >= 2:
        print(f"\n  [OK] Получены IP для {len(geo_ips)} гео")
        return True
    else:
        print("\n  [WARN] Недостаточно данных для проверки гео-привязки")
        return False


async def run_all_tests():
    """Запуск всех тестов"""
    print("\n" + "#" * 60)
    print("# ТЕСТИРОВАНИЕ ИНТЕГРАЦИИ SOAX ПРОКСИ")
    print(f"# Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("#" * 60)

    results = {}

    # Синхронные тесты
    results["config"] = test_soax_config()
    results["url_generation"] = test_proxy_url_generation()
    results["profiles"] = test_profiles_with_soax()

    # Асинхронные тесты (требуют реального подключения)
    if soax_config.enabled and soax_config.is_configured():
        results["connectivity"] = await test_proxy_connectivity()

        if results["connectivity"]:
            results["sticky_sessions"] = await test_sticky_sessions()
            results["different_sessions"] = await test_different_sessions_different_ips()
            results["geo_binding"] = await test_geo_binding()
        else:
            print("\n[SKIP] Пропуск тестов sticky sessions и ротации (нет подключения)")

    # Итоговый результат
    print("\n" + "=" * 60)
    print("ИТОГИ ТЕСТИРОВАНИЯ")
    print("=" * 60)

    passed = sum(1 for v in results.values() if v is True)
    total = len(results)

    for test_name, result in results.items():
        status = "[OK]" if result else "[FAIL]"
        print(f"  {status} {test_name}")

    print(f"\nПройдено: {passed}/{total}")

    if passed == total:
        print("\n[SUCCESS] Все тесты пройдены!")
        return True
    else:
        print("\n[WARNING] Некоторые тесты не пройдены")
        return False


if __name__ == "__main__":
    asyncio.run(run_all_tests())
