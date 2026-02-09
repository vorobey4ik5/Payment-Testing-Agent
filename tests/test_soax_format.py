# tests/test_soax_format.py
"""
Проверка формата SOAX прокси URL.

Согласно документации SOAX, формат должен быть:
http://package-{package_id}-country-{country}-sessionid-{session_id}:password@host:port

Где:
- package_id: только числовой ID пакета (например, 324254)
- country: двухбуквенный код страны (например, PH)
- sessionid: уникальный идентификатор сессии для sticky sessions
- password: пароль от SOAX
"""

import asyncio
import aiohttp
import sys

sys.path.insert(0, 'C:/pythonProject/payment-testing-agent')

from config.settings import soax_config


def analyze_package_id():
    """Анализ текущего SOAX_PACKAGE_ID"""
    print("=" * 60)
    print("АНАЛИЗ SOAX_PACKAGE_ID")
    print("=" * 60)

    package_id = soax_config.package_id
    print(f"\nТекущий SOAX_PACKAGE_ID: {package_id}")

    # Проверяем, содержит ли package_id дополнительные параметры
    if '-sessionid-' in package_id:
        print("\n[WARN] SOAX_PACKAGE_ID содержит '-sessionid-'")
        print("       Это может вызвать дублирование в proxy URL")

        # Пробуем извлечь чистый package_id
        parts = package_id.split('-')
        numeric_id = parts[0] if parts else package_id
        print(f"       Чистый числовой ID: {numeric_id}")
        return numeric_id

    if '-sessionlength-' in package_id:
        print("\n[WARN] SOAX_PACKAGE_ID содержит '-sessionlength-'")
        print("       Эти параметры уже включены в package_id")

    return package_id


def test_different_proxy_formats():
    """Тестирование разных форматов proxy URL"""
    print("\n" + "=" * 60)
    print("ФОРМАТЫ PROXY URL")
    print("=" * 60)

    password = soax_config.password
    host = soax_config.host
    port = soax_config.port

    # Формат 1: Текущий (с полным package_id)
    current_user = f"package-{soax_config.package_id}-country-PH-sessionid-test123"
    format1 = f"http://{current_user}:{password}@{host}:{port}"

    # Формат 2: С чистым числовым ID
    clean_id = soax_config.package_id.split('-')[0]
    clean_user = f"package-{clean_id}-country-PH-sessionid-test123"
    format2 = f"http://{clean_user}:{password}@{host}:{port}"

    # Формат 3: Без sessionid (для ротации)
    no_session_user = f"package-{clean_id}-country-PH"
    format3 = f"http://{no_session_user}:{password}@{host}:{port}"

    # Формат 4: С sessionlength
    with_length_user = f"package-{clean_id}-country-PH-sessionid-test123-sessionlength-300"
    format4 = f"http://{with_length_user}:{password}@{host}:{port}"

    print(f"\nФормат 1 (текущий, полный package_id):")
    print(f"  {format1.replace(password, '****')}")

    print(f"\nФормат 2 (чистый числовой ID):")
    print(f"  {format2.replace(password, '****')}")

    print(f"\nФормат 3 (без sessionid):")
    print(f"  {format3.replace(password, '****')}")

    print(f"\nФормат 4 (с sessionlength):")
    print(f"  {format4.replace(password, '****')}")

    return [
        ("Текущий формат", format1),
        ("Чистый ID", format2),
        ("Без sessionid", format3),
        ("С sessionlength", format4),
    ]


async def test_proxy_formats():
    """Тестирование разных форматов прокси"""
    print("\n" + "=" * 60)
    print("ТЕСТИРОВАНИЕ ФОРМАТОВ")
    print("=" * 60)

    formats = test_different_proxy_formats()

    for name, proxy_url in formats:
        print(f"\nТест: {name}")
        safe_url = proxy_url.replace(soax_config.password, "****")
        print(f"  URL: {safe_url}")

        try:
            timeout = aiohttp.ClientTimeout(total=20, connect=10)

            async with aiohttp.ClientSession(
                timeout=timeout,
                trust_env=False
            ) as session:
                async with session.get(
                    "https://api.ipify.org?format=json",
                    proxy=proxy_url
                ) as response:
                    if response.status == 200:
                        data = await response.json()
                        print(f"  [OK] IP: {data.get('ip')}")
                    elif response.status == 407:
                        print(f"  [ERROR] Proxy Authentication Required (407)")
                    else:
                        text = await response.text()
                        print(f"  [ERROR] Status: {response.status}")
                        print(f"  Response: {text[:100]}...")

        except aiohttp.ClientProxyConnectionError as e:
            print(f"  [ERROR] Proxy connection: {e}")
        except asyncio.TimeoutError:
            print(f"  [ERROR] Timeout")
        except Exception as e:
            print(f"  [ERROR] {type(e).__name__}: {e}")


async def main():
    analyze_package_id()
    await test_proxy_formats()

    print("\n" + "=" * 60)
    print("РЕКОМЕНДАЦИИ")
    print("=" * 60)
    print("""
Если все форматы дают таймаут, проверьте:

1. Статус аккаунта SOAX - активен ли пакет?
2. Баланс аккаунта - есть ли трафик?
3. IP whitelist - добавлен ли ваш IP в whitelist?
4. Правильность credentials (package_id и password)

Документация SOAX: https://soax.com/documentation/
""")


if __name__ == "__main__":
    asyncio.run(main())
