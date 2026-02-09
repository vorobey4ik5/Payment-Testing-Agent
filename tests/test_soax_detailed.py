# tests/test_soax_detailed.py
"""
Детальное тестирование SOAX прокси с расширенной диагностикой.
"""

import asyncio
import json
import aiohttp
import socket
import sys

sys.path.insert(0, 'C:/pythonProject/payment-testing-agent')

from config.settings import soax_config
from config.user_profiles import get_user_profile, get_soax_proxy_for_profile


async def detailed_proxy_test():
    """Детальный тест подключения к SOAX прокси"""
    print("=" * 60)
    print("ДЕТАЛЬНАЯ ДИАГНОСТИКА SOAX ПРОКСИ")
    print("=" * 60)

    # 1. Проверка конфигурации
    print("\n1. КОНФИГУРАЦИЯ:")
    print(f"   SOAX_ENABLED: {soax_config.enabled}")
    print(f"   SOAX_HOST: {soax_config.host}")
    print(f"   SOAX_PORT: {soax_config.port}")
    print(f"   SOAX_PROTOCOL: {soax_config.protocol}")
    print(f"   is_configured(): {soax_config.is_configured()}")

    if not soax_config.enabled or not soax_config.is_configured():
        print("\n   [ERROR] SOAX не сконфигурирован!")
        return

    # 2. Проверка DNS разрешения
    print("\n2. DNS РАЗРЕШЕНИЕ:")
    try:
        ip = socket.gethostbyname(soax_config.host)
        print(f"   {soax_config.host} -> {ip}")
        print("   [OK] DNS разрешение работает")
    except socket.gaierror as e:
        print(f"   [ERROR] Не удалось разрешить DNS: {e}")
        return

    # 3. Проверка TCP соединения к прокси
    print("\n3. TCP СОЕДИНЕНИЕ:")
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(10)
        result = sock.connect_ex((soax_config.host, soax_config.port))
        sock.close()

        if result == 0:
            print(f"   [OK] Порт {soax_config.port} открыт")
        else:
            print(f"   [ERROR] Порт {soax_config.port} закрыт (код: {result})")
            return
    except Exception as e:
        print(f"   [ERROR] Ошибка TCP соединения: {e}")
        return

    # 4. Тест HTTP запроса через прокси
    print("\n4. HTTP ЗАПРОС ЧЕРЕЗ ПРОКСИ:")

    profile = get_user_profile("PHP", "PH")
    if not profile:
        print("   [ERROR] Профиль PH не найден")
        return

    session_id = "testDetailed001"
    proxy_url = get_soax_proxy_for_profile(profile, session_id)

    print(f"   Гео: {profile.geo}")
    print(f"   Session ID: {session_id}")

    # Маскируем пароль
    safe_proxy = proxy_url.replace(soax_config.password, "****") if proxy_url else "None"
    print(f"   Proxy URL: {safe_proxy}")

    # Тестируем с разными URL
    test_urls = [
        ("http://ip-api.com/json", "ip-api (HTTP)"),
        ("http://ifconfig.me/ip", "ifconfig.me (HTTP)"),
    ]

    for url, name in test_urls:
        print(f"\n   Тест: {name} ({url})")

        try:
            timeout = aiohttp.ClientTimeout(total=30, connect=15)
            print(f"      Отправка запроса...")

            if proxy_url.startswith('socks'):
                from aiohttp_socks import ProxyConnector
                connector = ProxyConnector.from_url(proxy_url)
                async with aiohttp.ClientSession(
                    timeout=timeout,
                    connector=connector
                ) as session:
                    async with session.get(url) as response:
                        print(f"      HTTP Status: {response.status}")

                        if response.status == 200:
                            try:
                                data = await response.json()
                                ip = data.get('query') or data.get('ip') or data.get('origin', 'Unknown')
                                print(f"      IP: {ip}")
                                print(f"      [OK] Запрос успешен!")
                            except (aiohttp.ContentTypeError, json.JSONDecodeError, ValueError):
                                text = await response.text()
                                print(f"      IP: {text.strip()}")
                                print(f"      [OK] Запрос успешен!")
                        else:
                            text = await response.text()
                            print(f"      Response: {text[:200]}...")
            else:
                async with aiohttp.ClientSession(
                    timeout=timeout,
                    trust_env=False
                ) as session:
                    async with session.get(url, proxy=proxy_url) as response:
                        print(f"      HTTP Status: {response.status}")

                        if response.status == 200:
                            try:
                                data = await response.json()
                                ip = data.get('ip') or data.get('origin', 'Unknown')
                                print(f"      IP: {ip}")
                                print(f"      [OK] Запрос успешен!")
                            except (aiohttp.ContentTypeError, json.JSONDecodeError, ValueError):
                                text = await response.text()
                                print(f"      Response: {text[:100]}...")
                        else:
                            text = await response.text()
                            print(f"      Response: {text[:200]}...")

        except aiohttp.ClientProxyConnectionError as e:
            print(f"      [ERROR] Proxy connection error: {e}")
        except aiohttp.ClientConnectorError as e:
            print(f"      [ERROR] Connector error: {e}")
        except aiohttp.ClientError as e:
            print(f"      [ERROR] Client error: {type(e).__name__}: {e}")
        except asyncio.TimeoutError:
            print(f"      [ERROR] Timeout (30s)")
        except Exception as e:
            print(f"      [ERROR] {type(e).__name__}: {e}")

    # 5. Тест без SSL верификации и с альтернативным подходом
    print("\n5. АЛЬТЕРНАТИВНЫЙ ТЕСТ (без прокси, для сравнения):")

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.get("https://api.ipify.org?format=json") as response:
                if response.status == 200:
                    data = await response.json()
                    print(f"   Прямой IP (без прокси): {data.get('ip')}")
                    print("   [OK] Интернет доступен напрямую")
                else:
                    print(f"   HTTP Status: {response.status}")
    except Exception as e:
        print(f"   [ERROR] Ошибка прямого подключения: {e}")

    print("\n" + "=" * 60)
    print("ДИАГНОСТИКА ЗАВЕРШЕНА")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(detailed_proxy_test())
