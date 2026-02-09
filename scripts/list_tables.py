# scripts/list_tables.py
"""
Скрипт для просмотра структуры БД - таблицы и их колонки
"""
import asyncio
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from core.db_connector import FinDatabaseConnector


async def list_tables():
    """Получение списка таблиц в БД"""
    db = FinDatabaseConnector()

    try:
        await db.connect()

        # Получаем список таблиц
        def _execute():
            with db._get_connection() as conn:
                with conn.cursor() as cur:
                    # Список всех таблиц
                    cur.execute("""
                        SELECT table_schema, table_name
                        FROM information_schema.tables
                        WHERE table_type = 'BASE TABLE'
                          AND table_schema NOT IN ('pg_catalog', 'information_schema')
                        ORDER BY table_schema, table_name
                    """)
                    return cur.fetchall()

        tables = await asyncio.to_thread(_execute)

        print("=" * 80)
        print("TABLES IN DATABASE")
        print("=" * 80)

        for t in tables:
            print(f"  {t['table_schema']}.{t['table_name']}")

        # Ищем таблицы связанные с wallet
        print("\n" + "=" * 80)
        print("TABLES WITH 'wallet' in name:")
        print("=" * 80)

        for t in tables:
            if 'wallet' in t['table_name'].lower():
                print(f"  {t['table_schema']}.{t['table_name']}")

        # Ищем таблицы связанные с withdrawal
        print("\n" + "=" * 80)
        print("TABLES WITH 'withdrawal' in name:")
        print("=" * 80)

        for t in tables:
            if 'withdrawal' in t['table_name'].lower():
                print(f"  {t['table_schema']}.{t['table_name']}")

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        await db.close()


if __name__ == '__main__':
    asyncio.run(list_tables())
