# scripts/fetch_wallet_ids.py
"""
Скрипт для получения wallet_id и withdrawal_wallet_id для всех пользователей из .env
"""
import asyncio
import sys
import os

# Добавляем корень проекта в путь
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from core.db_connector import FinDatabaseConnector


# Список user_id из .env
USER_IDS = {
    'PH': os.getenv('USER_PROFILE_PH_ID'),
    'SG': os.getenv('USER_PROFILE_SG_ID'),
    'MY': os.getenv('USER_PROFILE_MY_ID'),
    'AR': os.getenv('USER_PROFILE_AR_ID'),
    'KR': os.getenv('USER_PROFILE_KR_ID'),
    'JP': os.getenv('USER_PROFILE_JP_ID'),
    'VE': os.getenv('USER_PROFILE_VE_ID'),
    'BR': os.getenv('USER_PROFILE_BR_ID'),
    'BD': os.getenv('USER_PROFILE_BD_ID'),
    'CO': os.getenv('USER_PROFILE_CO_ID'),
    # Также проверим дефолтный VALOR_USER_ID
    'IN (DEFAULT)': os.getenv('VALOR_USER_ID'),
}


async def fetch_wallet_data():
    """Получение данных о кошельках для всех пользователей"""
    db = FinDatabaseConnector()

    try:
        await db.connect()
        print("=" * 80)
        print("WALLET DATA FOR ALL USERS")
        print("=" * 80)

        results = {}

        for geo, user_id in USER_IDS.items():
            if not user_id:
                print(f"\n{geo}: User ID not set in .env")
                continue

            print(f"\n{geo} (user_id={user_id}):")
            print("-" * 40)

            # Получаем user_wallets
            user_wallets = await db.get_user_wallets(int(user_id))
            if user_wallets:
                print(f"  User Wallets ({len(user_wallets)}):")
                for w in user_wallets:
                    print(f"    - id={w['id']}, currency={w.get('currency')}, amount={w.get('amount')}")
                # Берём первый кошелек как основной
                primary_wallet_id = user_wallets[0]['id'] if user_wallets else None
            else:
                print("  User Wallets: None found")
                primary_wallet_id = None

            # Получаем withdrawal_wallets
            withdrawal_wallets = await db.get_user_withdrawal_wallets(int(user_id))
            if withdrawal_wallets:
                print(f"  Withdrawal Wallets ({len(withdrawal_wallets)}):")
                for w in withdrawal_wallets:
                    print(f"    - id={w['id']}, method={w.get('withdrawal_method_name')}, mwm_id={w.get('merchant_withdrawal_method_id')}")
                # Берём первый withdrawal кошелек как основной
                primary_withdrawal_wallet_id = withdrawal_wallets[0]['id'] if withdrawal_wallets else None
            else:
                print("  Withdrawal Wallets: None found")
                primary_withdrawal_wallet_id = None

            results[geo] = {
                'user_id': user_id,
                'wallet_id': primary_wallet_id,
                'withdrawal_wallet_id': primary_withdrawal_wallet_id,
                'all_wallets': user_wallets,
                'all_withdrawal_wallets': withdrawal_wallets
            }

        # Выводим .env формат для удобства
        print("\n" + "=" * 80)
        print("ENV VARIABLES TO ADD:")
        print("=" * 80)

        for geo, data in results.items():
            if geo == 'IN (DEFAULT)':
                continue  # Пропускаем дефолтный

            if data['wallet_id'] or data['withdrawal_wallet_id']:
                print(f"\n# {geo}")
                if data['wallet_id']:
                    print(f"USER_PROFILE_{geo}_WALLET_ID={data['wallet_id']}")
                if data['withdrawal_wallet_id']:
                    print(f"USER_PROFILE_{geo}_WITHDRAWAL_WALLET_ID={data['withdrawal_wallet_id']}")

        return results

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        return {}
    finally:
        await db.close()


if __name__ == '__main__':
    asyncio.run(fetch_wallet_data())
