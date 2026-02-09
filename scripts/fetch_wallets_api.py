# scripts/fetch_wallets_api.py
"""
Скрипт для получения wallet_id и withdrawal_wallet_id через Valor API
"""
import asyncio
import aiohttp
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from config.settings import valor_api_config

# Список профилей из .env
PROFILES = {
    'PH': {
        'user_id': os.getenv('USER_PROFILE_PH_ID'),
        'token': os.getenv('USER_PROFILE_PH_TOKEN'),
    },
    'SG': {
        'user_id': os.getenv('USER_PROFILE_SG_ID'),
        'token': os.getenv('USER_PROFILE_SG_TOKEN'),
    },
    'MY': {
        'user_id': os.getenv('USER_PROFILE_MY_ID'),
        'token': os.getenv('USER_PROFILE_MY_TOKEN'),
    },
    'AR': {
        'user_id': os.getenv('USER_PROFILE_AR_ID'),
        'token': os.getenv('USER_PROFILE_AR_TOKEN'),
    },
    'KR': {
        'user_id': os.getenv('USER_PROFILE_KR_ID'),
        'token': os.getenv('USER_PROFILE_KR_TOKEN'),
    },
    'JP': {
        'user_id': os.getenv('USER_PROFILE_JP_ID'),
        'token': os.getenv('USER_PROFILE_JP_TOKEN'),
    },
    'VE': {
        'user_id': os.getenv('USER_PROFILE_VE_ID'),
        'token': os.getenv('USER_PROFILE_VE_TOKEN'),
    },
    'BR': {
        'user_id': os.getenv('USER_PROFILE_BR_ID'),
        'token': os.getenv('USER_PROFILE_BR_TOKEN'),
    },
    'BD': {
        'user_id': os.getenv('USER_PROFILE_BD_ID'),
        'token': os.getenv('USER_PROFILE_BD_TOKEN'),
    },
    'CO': {
        'user_id': os.getenv('USER_PROFILE_CO_ID'),
        'token': os.getenv('USER_PROFILE_CO_TOKEN'),
    },
}


def get_headers(token: str) -> dict:
    """Формирование заголовков для запроса"""
    origin = valor_api_config.default_origin
    return {
        "accept": "application/json, text/plain, */*",
        "authorization": f"Bearer {token}",
        "content-type": "application/json",
        "origin": origin,
        "referer": f"{origin}/",
    }


async def fetch_user_wallets(session: aiohttp.ClientSession, user_id: str, token: str) -> list:
    """Получение кошельков пользователя через API"""
    url = f"{valor_api_config.base_url}/m-api/v1/userdatas/{user_id}/wallets"
    headers = get_headers(token)

    try:
        async with session.get(url, headers=headers) as response:
            if response.status == 200:
                data = await response.json()
                return data.get('data', []) if isinstance(data, dict) else data
            else:
                text = await response.text()
                print(f"    Error fetching wallets: {response.status} - {text[:200]}")
                return []
    except Exception as e:
        print(f"    Exception fetching wallets: {e}")
        return []


async def fetch_withdrawal_wallets(session: aiohttp.ClientSession, user_id: str, token: str) -> list:
    """Получение withdrawal кошельков пользователя через API"""
    url = f"{valor_api_config.base_url}/m-api/v1/userdatas/{user_id}/withdrawal-wallets"
    headers = get_headers(token)

    try:
        async with session.get(url, headers=headers) as response:
            if response.status == 200:
                data = await response.json()
                return data.get('data', []) if isinstance(data, dict) else data
            else:
                text = await response.text()
                print(f"    Error fetching withdrawal wallets: {response.status} - {text[:200]}")
                return []
    except Exception as e:
        print(f"    Exception fetching withdrawal wallets: {e}")
        return []


async def main():
    """Основная функция"""
    print("=" * 80)
    print("FETCHING WALLET DATA VIA VALOR API")
    print(f"Base URL: {valor_api_config.base_url}")
    print("=" * 80)

    results = {}

    async with aiohttp.ClientSession() as session:
        for geo, profile in PROFILES.items():
            user_id = profile.get('user_id')
            token = profile.get('token')

            if not user_id or not token:
                print(f"\n{geo}: Missing user_id or token in .env")
                continue

            print(f"\n{geo} (user_id={user_id}):")
            print("-" * 40)

            # Получаем user wallets
            wallets = await fetch_user_wallets(session, user_id, token)
            if wallets:
                print(f"  User Wallets ({len(wallets)}):")
                for w in wallets:
                    w_id = w.get('id')
                    currency = w.get('currency', {}).get('code') if isinstance(w.get('currency'), dict) else w.get('currency')
                    amount = w.get('amount')
                    print(f"    - id={w_id}, currency={currency}, amount={amount}")
                primary_wallet_id = wallets[0].get('id') if wallets else None
            else:
                print("  User Wallets: None found")
                primary_wallet_id = None

            # Получаем withdrawal wallets
            withdrawal_wallets = await fetch_withdrawal_wallets(session, user_id, token)
            if withdrawal_wallets:
                print(f"  Withdrawal Wallets ({len(withdrawal_wallets)}):")
                for w in withdrawal_wallets:
                    w_id = w.get('id')
                    method = w.get('withdrawal_method', {}).get('name') if isinstance(w.get('withdrawal_method'), dict) else 'Unknown'
                    print(f"    - id={w_id}, method={method}")
                primary_withdrawal_wallet_id = withdrawal_wallets[0].get('id') if withdrawal_wallets else None
            else:
                print("  Withdrawal Wallets: None found")
                primary_withdrawal_wallet_id = None

            results[geo] = {
                'user_id': user_id,
                'wallet_id': primary_wallet_id,
                'withdrawal_wallet_id': primary_withdrawal_wallet_id,
            }

            # Небольшая задержка между запросами
            await asyncio.sleep(0.5)

    # Выводим .env формат
    print("\n" + "=" * 80)
    print("ENV VARIABLES TO ADD TO .env:")
    print("=" * 80)

    for geo, data in results.items():
        if data.get('wallet_id') or data.get('withdrawal_wallet_id'):
            print(f"\n# {geo}")
            if data.get('wallet_id'):
                print(f"USER_PROFILE_{geo}_WALLET_ID={data['wallet_id']}")
            if data.get('withdrawal_wallet_id'):
                print(f"USER_PROFILE_{geo}_WITHDRAWAL_WALLET_ID={data['withdrawal_wallet_id']}")


if __name__ == '__main__':
    asyncio.run(main())
