# core/db_connector.py
import asyncio
import json
import select
import socket
import socketserver
from typing import Dict, List, Any, Optional
from datetime import datetime
import logging
import os
import threading
from contextlib import contextmanager

import psycopg2
import psycopg2.extras
import socks

from config.settings import db_config, main_db_config

logger = logging.getLogger(__name__)

# SOCKS5 прокси настройки (Xray на localhost)
SOCKS5_HOST = os.getenv("SOCKS5_HOST", "127.0.0.1")
SOCKS5_PORT = int(os.getenv("SOCKS5_PORT", "10808"))


class _SocksTunnel:
    """
    Локальный TCP-туннель через SOCKS5 прокси.

    Поднимает TCP-сервер на localhost:0 (случайный порт) и пробрасывает
    каждое входящее соединение к удалённому хосту через SOCKS5 прокси.
    psycopg2 подключается к localhost:local_port — никакого глобального
    monkey-patching socket.socket не происходит.
    """

    def __init__(self, remote_host: str, remote_port: int,
                 socks_host: str, socks_port: int):
        self.remote_host = remote_host
        self.remote_port = remote_port
        self.socks_host = socks_host
        self.socks_port = socks_port
        self._server: Optional[socketserver.ThreadingTCPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.local_port: Optional[int] = None

    def start(self):
        """Запуск туннеля."""
        if self._server is not None:
            return

        tunnel = self

        class _ForwardHandler(socketserver.BaseRequestHandler):
            """Пробрасывает TCP-трафик через SOCKS5 к удалённому хосту."""

            def handle(self):
                remote_sock = socks.socksocket(socket.AF_INET, socket.SOCK_STREAM)
                remote_sock.set_proxy(socks.SOCKS5, tunnel.socks_host, tunnel.socks_port)
                try:
                    remote_sock.connect((tunnel.remote_host, tunnel.remote_port))
                except Exception as e:
                    logger.error(
                        f"SOCKS tunnel: ошибка подключения к "
                        f"{tunnel.remote_host}:{tunnel.remote_port}: {e}"
                    )
                    remote_sock.close()
                    return

                try:
                    pair = [self.request, remote_sock]
                    while True:
                        readable, _, _ = select.select(pair, [], [], 60)
                        if not readable:
                            break
                        for s in readable:
                            data = s.recv(8192)
                            if not data:
                                return
                            target = remote_sock if s is self.request else self.request
                            target.sendall(data)
                except (ConnectionError, OSError):
                    pass
                finally:
                    remote_sock.close()

        self._server = socketserver.ThreadingTCPServer(
            ('127.0.0.1', 0), _ForwardHandler
        )
        self._server.daemon_threads = True
        self.local_port = self._server.server_address[1]
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True
        )
        self._thread.start()
        logger.info(
            f"SOCKS5 tunnel: localhost:{self.local_port} → "
            f"{self.remote_host}:{self.remote_port} "
            f"через {self.socks_host}:{self.socks_port}"
        )

    def stop(self):
        """Остановка туннеля."""
        if self._server:
            self._server.shutdown()
            self._server = None
            self._thread = None
            self.local_port = None


class FinDatabaseConnector:
    """Коннектор к фин БД PostgreSQL через SOCKS5 прокси"""

    def __init__(self, use_proxy: bool = True):
        """
        Args:
            use_proxy: Использовать SOCKS5 прокси для подключения
        """
        self.use_proxy = use_proxy
        self._tunnel: Optional[_SocksTunnel] = None
        self._tunnel_lock = threading.Lock()

    def _ensure_tunnel(self):
        """Ленивый запуск SOCKS5-туннеля (thread-safe)."""
        if self.use_proxy and self._tunnel is None:
            with self._tunnel_lock:
                if self._tunnel is None:
                    self._tunnel = _SocksTunnel(
                        db_config.host, db_config.port,
                        SOCKS5_HOST, SOCKS5_PORT
                    )
                    self._tunnel.start()

    @contextmanager
    def _get_connection(self):
        """Контекстный менеджер для получения соединения"""
        conn = None
        try:
            if self.use_proxy:
                self._ensure_tunnel()
                conn = psycopg2.connect(
                    host='127.0.0.1',
                    port=self._tunnel.local_port,
                    database=db_config.database,
                    user=db_config.user,
                    password=db_config.password,
                    sslmode='require',
                    cursor_factory=psycopg2.extras.RealDictCursor
                )
            else:
                conn = psycopg2.connect(
                    host=db_config.host,
                    port=db_config.port,
                    database=db_config.database,
                    user=db_config.user,
                    password=db_config.password,
                    sslmode='require',
                    cursor_factory=psycopg2.extras.RealDictCursor
                )
            yield conn
        finally:
            if conn:
                conn.close()

    async def connect(self):
        """Проверка соединения с БД"""
        try:
            def _test_connection():
                with self._get_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT 1")
                        return True

            result = await asyncio.to_thread(_test_connection)
            if result:
                logger.info(f"Подключено к фин БД: {db_config.database} через SOCKS5")
            return result
        except Exception as e:
            logger.error(f"Ошибка подключения к БД: {e}")
            raise

    async def get_payment_method_by_id(self, method_id: int) -> Optional[Dict[str, Any]]:
        """
        Получение платежного метода по ID из таблицы public.payment_methods

        Args:
            method_id: ID платежного метода

        Returns:
            Словарь с данными метода
        """
        query = """
        SELECT
            id,
            name,
            alias,
            enabled,
            priority,
            logo,
            deps_min,
            deps_max,
            is_mobile,
            for_validated,
            is_crypto,
            ml_enabled,
            created_at,
            updated_at
        FROM public.payment_methods
        WHERE id = %s
        LIMIT 1
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (method_id,))
                    row = cur.fetchone()
                    return dict(row) if row else None

        try:
            result = await asyncio.to_thread(_execute)
            if result:
                logger.info(f"Найден метод: {result['name']} (ID: {method_id})")
            else:
                logger.warning(f"Метод {method_id} не найден")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения метода {method_id}: {e}")
            return None

    async def get_merchant_payment_method_fields(
            self,
            payment_method_id: int,
            merchant_id: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Получение данных merchant_payment_method для создания транзакции

        Args:
            payment_method_id: ID платежного метода
            merchant_id: ID мерчанта (опционально)

        Returns:
            Словарь с fields, default_fields и другими параметрами
        """
        if merchant_id:
            query = """
            SELECT
                mpm.id,
                mpm.merchant_id,
                mpm.payment_method_id,
                mpm.fields,
                mpm.default_fields,
                mpm.confirm_fields,
                mpm.chance,
                mpm.priority,
                mpm.ml_priority,
                mpm.ml_chance,
                mpm.deleted_at,
                m.name as merchant_name,
                m.alias as merchant_alias
            FROM public.merchant_payment_method mpm
            JOIN public.merchants m ON m.id = mpm.merchant_id
            WHERE mpm.payment_method_id = %s
              AND mpm.merchant_id = %s
              AND mpm.deleted_at IS NULL
            LIMIT 1
            """
            params = (payment_method_id, merchant_id)
        else:
            query = """
            SELECT
                mpm.id,
                mpm.merchant_id,
                mpm.payment_method_id,
                mpm.fields,
                mpm.default_fields,
                mpm.confirm_fields,
                mpm.chance,
                mpm.priority,
                mpm.ml_priority,
                mpm.ml_chance,
                mpm.deleted_at,
                m.name as merchant_name,
                m.alias as merchant_alias
            FROM public.merchant_payment_method mpm
            JOIN public.merchants m ON m.id = mpm.merchant_id
            WHERE mpm.payment_method_id = %s
              AND mpm.deleted_at IS NULL
            ORDER BY mpm.priority DESC, mpm.id
            LIMIT 1
            """
            params = (payment_method_id,)

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                    row = cur.fetchone()
                    return dict(row) if row else None

        try:
            result = await asyncio.to_thread(_execute)
            if result:
                logger.info(f"Получены данные merchant_payment_method для метода {payment_method_id}")
            else:
                logger.warning(f"Данные для метода {payment_method_id} не найдены")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения merchant_payment_method для метода {payment_method_id}: {e}")
            return None

    async def get_all_merchant_payment_methods(
            self,
            payment_method_id: int
    ) -> List[Dict[str, Any]]:
        """
        Получение всех merchant_payment_method для платежного метода

        Args:
            payment_method_id: ID платежного метода

        Returns:
            Список всех связей с мерчантами
        """
        query = """
        SELECT
            mpm.id,
            mpm.merchant_id,
            mpm.payment_method_id,
            mpm.fields,
            mpm.default_fields,
            mpm.chance,
            mpm.priority,
            mpm.ml_priority,
            mpm.ml_chance,
            m.name as merchant_name,
            m.alias as merchant_alias
        FROM public.merchant_payment_method mpm
        JOIN public.merchants m ON m.id = mpm.merchant_id
        WHERE mpm.payment_method_id = %s
          AND mpm.deleted_at IS NULL
        ORDER BY mpm.priority DESC, mpm.id
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (payment_method_id,))
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]

        try:
            result = await asyncio.to_thread(_execute)
            logger.info(f"Получено {len(result)} merchant_payment_method для метода {payment_method_id}")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения merchant_payment_methods: {e}")
            return []

    async def get_payment_limits(
            self,
            method_id: int
    ) -> Optional[Dict[str, Any]]:
        """
        Получение лимитов для платежного метода из таблицы public.limit_rules

        Args:
            method_id: ID платежного метода

        Returns:
            Словарь с amount_min, amount_max, currency_code, country_code
        """
        query = """
        SELECT
            id,
            method_id,
            amount_min,
            amount_max,
            currency_code,
            country_code
        FROM public.limit_rules
        WHERE method_id = %s
        ORDER BY id
        LIMIT 1
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (method_id,))
                    row = cur.fetchone()
                    return dict(row) if row else None

        try:
            result = await asyncio.to_thread(_execute)
            if result:
                logger.info(
                    f"Получены лимиты для метода {method_id}: "
                    f"min={result['amount_min']}, max={result['amount_max']}, "
                    f"currency={result.get('currency_code')}, country={result.get('country_code')}"
                )
            else:
                logger.warning(f"Лимиты для метода {method_id} не найдены")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения лимитов для метода {method_id}: {e}")
            return None

    async def get_transactions(
            self,
            payment_method_id: Optional[int] = None,
            status: Optional[str] = None,
            from_date: Optional[datetime] = None,
            to_date: Optional[datetime] = None,
            limit: int = 100
    ) -> List[Dict[str, Any]]:
        """
        Получение транзакций из таблицы public.transactions

        Args:
            payment_method_id: ID платежного метода для фильтрации
            status: Статус транзакции
            from_date: Начальная дата
            to_date: Конечная дата
            limit: Максимальное количество записей

        Returns:
            Список транзакций
        """
        conditions = ["1=1"]
        params = []

        if payment_method_id is not None:
            conditions.append("payment_method_id = %s")
            params.append(payment_method_id)

        if status is not None:
            conditions.append("status = %s")
            params.append(status)

        if from_date is not None:
            conditions.append("created_at >= %s")
            params.append(from_date)

        if to_date is not None:
            conditions.append("created_at <= %s")
            params.append(to_date)

        params.append(limit)

        query = f"""
        SELECT
            id,
            payment_method_id,
            amount,
            currency,
            status,
            created_at,
            updated_at
        FROM public.transactions
        WHERE {' AND '.join(conditions)}
        ORDER BY created_at DESC
        LIMIT %s
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]

        try:
            result = await asyncio.to_thread(_execute)
            logger.info(f"Получено {len(result)} транзакций")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения транзакций: {e}")
            return []

    async def get_transaction_requests(
            self,
            transaction_id: Optional[int] = None,
            limit: int = 100
    ) -> List[Dict[str, Any]]:
        """
        Получение логов запросов к платежной системе из таблицы public.transaction_requests

        Args:
            transaction_id: ID транзакции для фильтрации
            limit: Максимальное количество записей

        Returns:
            Список запросов
        """
        if transaction_id:
            query = """
            SELECT
                id,
                transaction_id,
                endpoint,
                request,
                response,
                headers,
                status_code,
                duration,
                created_at,
                updated_at
            FROM public.transaction_requests
            WHERE transaction_id = %s
            ORDER BY created_at DESC
            LIMIT %s
            """
            params = (transaction_id, limit)
        else:
            query = """
            SELECT
                id,
                transaction_id,
                endpoint,
                request,
                response,
                headers,
                status_code,
                duration,
                created_at,
                updated_at
            FROM public.transaction_requests
            ORDER BY created_at DESC
            LIMIT %s
            """
            params = (limit,)

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]

        try:
            result = await asyncio.to_thread(_execute)
            logger.info(f"Получено {len(result)} запросов к платежной системе")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения transaction_requests: {e}")
            return []

    async def get_transactions_stats(
            self,
            payment_method_id: int,
            from_date: Optional[datetime] = None,
            to_date: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Получение статистики по транзакциям

        Args:
            payment_method_id: ID платежного метода
            from_date: Начальная дата
            to_date: Конечная дата

        Returns:
            Статистика транзакций
        """
        conditions = ["payment_method_id = %s"]
        params = [payment_method_id]

        if from_date is not None:
            conditions.append("created_at >= %s")
            params.append(from_date)

        if to_date is not None:
            conditions.append("created_at <= %s")
            params.append(to_date)

        query = f"""
        SELECT
            COUNT(*) as total_transactions,
            COUNT(*) FILTER (WHERE status = 'success' OR status = 'completed') as success_count,
            COUNT(*) FILTER (WHERE status = 'error' OR status = 'failed') as error_count,
            COUNT(*) FILTER (WHERE status = 'pending') as pending_count,
            SUM(amount) as total_amount,
            AVG(amount) as avg_amount,
            MIN(created_at) as first_transaction_at,
            MAX(created_at) as last_transaction_at
        FROM public.transactions
        WHERE {' AND '.join(conditions)}
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                    row = cur.fetchone()
                    if row:
                        stats = dict(row)
                        total = stats.get('total_transactions') or 0
                        success = stats.get('success_count') or 0
                        stats['success_rate'] = (success / total * 100) if total > 0 else 0
                        return stats
                    return {}

        try:
            result = await asyncio.to_thread(_execute)
            logger.info(f"Получена статистика для метода {payment_method_id}")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения статистики: {e}")
            return {}

    async def get_currencies(self) -> List[Dict[str, Any]]:
        """Получение списка валют"""
        query = """
        SELECT id, code, name
        FROM public.currencies
        ORDER BY id
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query)
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]

        try:
            result = await asyncio.to_thread(_execute)
            logger.info(f"Получено {len(result)} валют")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения валют: {e}")
            return []

    async def get_full_payment_method_data(
            self,
            method_id: int,
            merchant_id: Optional[int] = None,
            include_stats: bool = True
    ) -> Optional[Dict[str, Any]]:
        """
        Комплексное получение всех данных платежного метода:
        - payment_methods: основные параметры
        - merchant_payment_method: fields, default_fields
        - limit_rules: лимиты
        - transactions: статистика (опционально)

        Args:
            method_id: ID платежного метода
            merchant_id: ID мерчанта (опционально)
            include_stats: Включать ли статистику транзакций

        Returns:
            Полный набор данных платежного метода
        """
        try:
            # 1. Получаем основные данные платежного метода
            method_data = await self.get_payment_method_by_id(method_id)
            if not method_data:
                logger.error(f"Метод {method_id} не найден")
                return None

            result = {
                'method': method_data,
                'merchant_payment_method': None,
                'fields': None,
                'default_fields': None,
                'limits': None,
                'stats': None
            }

            # 2. Получаем данные merchant_payment_method
            mpm_data = await self.get_merchant_payment_method_fields(method_id, merchant_id)
            if mpm_data:
                result['merchant_payment_method'] = mpm_data
                result['fields'] = mpm_data.get('fields')
                result['default_fields'] = mpm_data.get('default_fields')

            # 3. Получаем лимиты и валюту из limit_rules
            limits_data = await self.get_payment_limits(method_id)
            if limits_data:
                result['limits'] = {
                    'amount_min': limits_data.get('amount_min'),
                    'amount_max': limits_data.get('amount_max'),
                    'currency': limits_data.get('currency_code'),
                    'country_code': limits_data.get('country_code')
                }

            # 4. Получаем статистику (опционально)
            if include_stats:
                stats = await self.get_transactions_stats(method_id)
                result['stats'] = stats

            logger.info(f"Получены полные данные для метода {method_id}: {method_data['name']}")
            return result

        except Exception as e:
            logger.error(f"Ошибка получения полных данных метода {method_id}: {e}")
            return None

    async def get_latest_transaction_request(
            self,
            payment_method_id: int,
            since_time: Optional[datetime] = None,
            wait_seconds: int = 5,
            max_attempts: int = 3
    ) -> Optional[Dict[str, Any]]:
        """
        Получение последнего запроса к платежной системе по payment_method_id.
        Ожидает появления записи в таблице transaction_requests.

        Args:
            payment_method_id: ID платежного метода
            since_time: Искать записи после этого времени
            wait_seconds: Задержка между попытками в секундах (рекомендуется 1)
            max_attempts: Максимальное количество попыток (обычно = TRANSACTION_WAIT_DELAY)

        Returns:
            Данные из transaction_requests или None
        """
        query = """
        SELECT
            tr.id,
            tr.transaction_id,
            tr.endpoint,
            tr.request,
            tr.response,
            tr.headers,
            tr.status_code,
            tr.duration,
            tr.created_at,
            tr.updated_at,
            t.payment_method_id,
            t.amount,
            t.currency,
            t.status as transaction_status,
            t.payload,
            t.result as transaction_result
        FROM public.transaction_requests tr
        JOIN public.transactions t ON t.id = tr.transaction_id
        WHERE t.payment_method_id = %s
        """

        params = [payment_method_id]

        if since_time:
            query += " AND tr.created_at >= %s"
            params.append(since_time)
            logger.debug(f"Фильтр по времени: since_time={since_time} (UTC)")

        query += " ORDER BY tr.created_at DESC LIMIT 1"

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                    row = cur.fetchone()
                    if row:
                        result = dict(row)
                        # Парсим JSON поля response и request
                        for json_field in ['response', 'request', 'payload', 'transaction_result']:
                            if json_field in result and result[json_field]:
                                if isinstance(result[json_field], str):
                                    try:
                                        result[json_field] = json.loads(result[json_field])
                                    except json.JSONDecodeError:
                                        pass  # Оставляем как строку если не JSON
                        return result
                    return None

        for attempt in range(max_attempts):
            try:
                result = await asyncio.to_thread(_execute)
                if result:
                    logger.info(
                        f"Получен transaction_request для метода {payment_method_id}: "
                        f"status_code={result.get('status_code')}, "
                        f"endpoint={result.get('endpoint')}"
                    )
                    return result

                if attempt < max_attempts - 1:
                    logger.debug(
                        f"Запись transaction_requests не найдена, попытка {attempt + 1}/{max_attempts}. "
                        f"Ожидание {wait_seconds} сек..."
                    )
                    await asyncio.sleep(wait_seconds)

            except Exception as e:
                logger.error(f"Ошибка получения transaction_request: {e}")
                if attempt < max_attempts - 1:
                    await asyncio.sleep(wait_seconds)

        logger.warning(f"transaction_request для метода {payment_method_id} не найден после {max_attempts} попыток")
        return None

    async def close(self):
        """Закрытие соединения и остановка туннеля"""
        if self._tunnel:
            self._tunnel.stop()
            self._tunnel = None
        logger.info("FinDatabaseConnector закрыт")

    # ==========================================
    # WITHDRAWAL METHODS
    # ==========================================

    async def get_withdrawal_transaction_by_id(
            self,
            transaction_id: int
    ) -> Optional[Dict[str, Any]]:
        """
        Получение withdrawal transaction по transaction_id из БД fin.

        Args:
            transaction_id: ID транзакции

        Returns:
            Данные withdrawal transaction или None
        """
        query = """
        SELECT
            id,
            type,
            amount,
            status,
            created_at,
            updated_at
        FROM public.transactions
        WHERE id = %s
        LIMIT 1
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (transaction_id,))
                    row = cur.fetchone()
                    return dict(row) if row else None

        try:
            result = await asyncio.to_thread(_execute)
            if result:
                logger.info(
                    f"Найдена withdrawal transaction ID={result['id']}, "
                    f"status={result['status']}"
                )
            return result
        except Exception as e:
            logger.error(f"Ошибка поиска withdrawal transaction: {e}")
            return None

    async def get_withdrawal_transaction_by_request_id(
            self,
            withdrawal_request_id: int
    ) -> Optional[Dict[str, Any]]:
        """
        Получение withdrawal transaction из fin БД по withdrawal_request_id.

        Связь: fin.transactions.extra->>'withdrawal_request_id' = main.withdrawal_requests.id

        Args:
            withdrawal_request_id: ID withdrawal request из main БД

        Returns:
            Данные withdrawal transaction или None
        """
        query = """
        SELECT
            id,
            uuid,
            merchant_id,
            user_id,
            type,
            amount,
            currency,
            status,
            withdrawal_method_id,
            result,
            extra,
            decline_reason,
            created_at,
            updated_at
        FROM public.transactions
        WHERE extra->>'withdrawal_request_id' = %s
          AND type = 'withdrawal'
        ORDER BY created_at DESC
        LIMIT 1
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (str(withdrawal_request_id),))
                    row = cur.fetchone()
                    if row:
                        result = dict(row)
                        # Парсим JSON поля
                        for json_field in ['result', 'extra']:
                            if json_field in result and result[json_field]:
                                if isinstance(result[json_field], str):
                                    try:
                                        result[json_field] = json.loads(result[json_field])
                                    except json.JSONDecodeError:
                                        pass
                        return result
                    return None

        try:
            result = await asyncio.to_thread(_execute)
            if result:
                logger.info(
                    f"Найдена withdrawal transaction ID={result['id']} "
                    f"для withdrawal_request_id={withdrawal_request_id}, "
                    f"status={result['status']}"
                )
            return result
        except Exception as e:
            logger.error(f"Ошибка поиска withdrawal transaction по request_id: {e}")
            return None

    async def update_transaction_status(
            self,
            transaction_id: int,
            new_status: str,
            decline_reason: Optional[str] = None
    ) -> bool:
        """
        Обновление статуса транзакции в fin БД

        Args:
            transaction_id: ID транзакции
            new_status: Новый статус
            decline_reason: Причина отклонения (опционально)

        Returns:
            True если обновление успешно, False в случае ошибки
        """
        query = """
        UPDATE public.transactions
        SET status = %s, decline_reason = %s, updated_at = NOW()
        WHERE id = %s
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (new_status, decline_reason, transaction_id))
                    conn.commit()
                    return cur.rowcount > 0

        try:
            updated = await asyncio.to_thread(_execute)
            if updated:
                logger.info(
                    f"Статус транзакции {transaction_id} обновлён на '{new_status}'"
                    + (f", decline_reason='{decline_reason}'" if decline_reason else "")
                )
            else:
                logger.warning(f"Транзакция {transaction_id} не найдена для обновления статуса")
            return updated
        except Exception as e:
            logger.error(f"Ошибка обновления статуса транзакции {transaction_id}: {e}")
            return False

    async def get_withdrawal_method_by_id(self, method_id: int) -> Optional[Dict[str, Any]]:
        """
        Получение метода вывода по ID из таблицы public.withdrawal_methods

        Args:
            method_id: ID метода вывода

        Returns:
            Словарь с данными метода
        """
        query = """
        SELECT
            id,
            name,
            alias,
            enabled,
            priority,
            logo,
            is_crypto,
            time_available_min,
            time_available_max,
            created_at,
            updated_at
        FROM public.withdrawal_methods
        WHERE id = %s
        LIMIT 1
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (method_id,))
                    row = cur.fetchone()
                    return dict(row) if row else None

        try:
            result = await asyncio.to_thread(_execute)
            if result:
                logger.info(f"Найден withdrawal метод: {result['name']} (ID: {method_id})")
            else:
                logger.warning(f"Withdrawal метод {method_id} не найден")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения withdrawal метода {method_id}: {e}")
            return None

    async def get_merchant_withdrawal_method(
            self,
            withdrawal_method_id: int,
            merchant_id: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Получение данных merchant_withdrawal_method для создания вывода

        Args:
            withdrawal_method_id: ID метода вывода
            merchant_id: ID мерчанта (опционально)

        Returns:
            Словарь с данными mwm
        """
        if merchant_id:
            query = """
            SELECT
                mwm.id,
                mwm.merchant_id,
                mwm.withdrawal_method_id,
                mwm.fields,
                mwm.default_fields,
                mwm.priority,
                mwm.fee,
                mwm.plus_amount,
                mwm.deleted_at,
                m.name as merchant_name,
                m.alias as merchant_alias
            FROM public.merchant_withdrawal_method mwm
            JOIN public.merchants m ON m.id = mwm.merchant_id
            WHERE mwm.withdrawal_method_id = %s
              AND mwm.merchant_id = %s
              AND mwm.deleted_at IS NULL
            LIMIT 1
            """
            params = (withdrawal_method_id, merchant_id)
        else:
            query = """
            SELECT
                mwm.id,
                mwm.merchant_id,
                mwm.withdrawal_method_id,
                mwm.fields,
                mwm.default_fields,
                mwm.priority,
                mwm.fee,
                mwm.plus_amount,
                mwm.deleted_at,
                m.name as merchant_name,
                m.alias as merchant_alias
            FROM public.merchant_withdrawal_method mwm
            JOIN public.merchants m ON m.id = mwm.merchant_id
            WHERE mwm.withdrawal_method_id = %s
              AND mwm.deleted_at IS NULL
            ORDER BY mwm.priority DESC, mwm.id
            LIMIT 1
            """
            params = (withdrawal_method_id,)

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                    row = cur.fetchone()
                    return dict(row) if row else None

        try:
            result = await asyncio.to_thread(_execute)
            if result:
                logger.info(f"Получены данные mwm для withdrawal метода {withdrawal_method_id}")
            else:
                logger.warning(f"MWM для withdrawal метода {withdrawal_method_id} не найден")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения mwm для withdrawal метода {withdrawal_method_id}: {e}")
            return None

    async def get_withdrawal_method_fields(
            self,
            merchant_withdrawal_method_id: int
    ) -> List[Dict[str, Any]]:
        """
        Получение полей для метода вывода из field_merchant_withdrawal_method + fields

        Args:
            merchant_withdrawal_method_id: ID записи merchant_withdrawal_method

        Returns:
            Список полей с их настройками
        """
        query = """
        SELECT
            f.id,
            f.system_name,
            f.name,
            f.label,
            f.placeholder,
            f.description,
            f.default_value,
            f.hidden,
            f.type,
            f.options,
            f.rules,
            f.mask,
            f.rules_messages,
            f.inline,
            f.conditions,
            fmwm.id as fmwm_id,
            fmwm."order" as field_order,
            fmwm.enabled
        FROM public.field_merchant_withdrawal_method fmwm
        JOIN public.fields f ON f.id = fmwm.field_id
        WHERE fmwm.merchant_withdrawal_method_id = %s
          AND fmwm.enabled = true
        ORDER BY fmwm."order"
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (merchant_withdrawal_method_id,))
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]

        try:
            result = await asyncio.to_thread(_execute)
            logger.info(f"Получено {len(result)} полей для mwm {merchant_withdrawal_method_id}")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения полей для mwm {merchant_withdrawal_method_id}: {e}")
            return []

    async def get_withdrawal_limits(
            self,
            withdrawal_method_id: int
    ) -> Optional[Dict[str, Any]]:
        """
        Получение лимитов для метода вывода из таблицы public.limit_rules

        Args:
            withdrawal_method_id: ID метода вывода

        Returns:
            Словарь с amount_min, amount_max, currency_code, country_code
        """
        # В limit_rules используется method_id и method_type для различения типов методов
        query = """
        SELECT
            id,
            method_id,
            method_type,
            amount_min,
            amount_max,
            currency_code,
            country_code
        FROM public.limit_rules
        WHERE method_id = %s
          AND method_type = 'App\\Models\\WithdrawalMethod'
        ORDER BY id
        LIMIT 1
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (withdrawal_method_id,))
                    row = cur.fetchone()
                    return dict(row) if row else None

        try:
            result = await asyncio.to_thread(_execute)
            if result:
                logger.info(
                    f"Получены лимиты для withdrawal метода {withdrawal_method_id}: "
                    f"min={result['amount_min']}, max={result['amount_max']}, "
                    f"currency={result.get('currency_code')}"
                )
            else:
                logger.warning(f"Лимиты для withdrawal метода {withdrawal_method_id} не найдены")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения лимитов для withdrawal метода {withdrawal_method_id}: {e}")
            return None

    async def get_full_withdrawal_method_data(
            self,
            method_id: int,
            merchant_id: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Комплексное получение всех данных метода вывода:
        - withdrawal_methods: основные параметры
        - merchant_withdrawal_method: связь с мерчантом
        - field_merchant_withdrawal_method + fields: поля для формы
        - limit_rules: лимиты

        Args:
            method_id: ID метода вывода
            merchant_id: ID мерчанта (опционально)

        Returns:
            Полный набор данных метода вывода
        """
        try:
            # 1. Получаем основные данные метода вывода
            method_data = await self.get_withdrawal_method_by_id(method_id)
            if not method_data:
                logger.error(f"Withdrawal метод {method_id} не найден")
                return None

            result = {
                'method': method_data,
                'merchant_withdrawal_method': None,
                'fields': [],
                'limits': None
            }

            # 2. Получаем данные merchant_withdrawal_method
            mwm_data = await self.get_merchant_withdrawal_method(method_id, merchant_id)
            if mwm_data:
                result['merchant_withdrawal_method'] = mwm_data

                # 3. Получаем поля для этого mwm
                fields = await self.get_withdrawal_method_fields(mwm_data['id'])
                result['fields'] = fields

            # 4. Получаем лимиты
            limits_data = await self.get_withdrawal_limits(method_id)
            if limits_data:
                result['limits'] = limits_data

            logger.info(f"Получены полные данные для withdrawal метода {method_id}: {method_data['name']}")
            return result

        except Exception as e:
            logger.error(f"Ошибка получения полных данных withdrawal метода {method_id}: {e}")
            return None

    async def get_user_withdrawal_wallets(
            self,
            user_id: int,
            merchant_withdrawal_method_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Получение кошельков пользователя для вывода

        Args:
            user_id: ID пользователя
            merchant_withdrawal_method_id: ID mwm для фильтрации (опционально)

        Returns:
            Список кошельков пользователя
        """
        if merchant_withdrawal_method_id:
            query = """
            SELECT
                ww.id,
                ww.user_id,
                ww.merchant_withdrawal_method_id,
                ww.data,
                ww.created_at,
                ww.updated_at,
                mwm.withdrawal_method_id,
                wm.name as withdrawal_method_name
            FROM public.withdrawal_wallets ww
            JOIN public.merchant_withdrawal_method mwm ON mwm.id = ww.merchant_withdrawal_method_id
            JOIN public.withdrawal_methods wm ON wm.id = mwm.withdrawal_method_id
            WHERE ww.user_id = %s
              AND ww.merchant_withdrawal_method_id = %s
            ORDER BY ww.created_at DESC
            """
            params = (user_id, merchant_withdrawal_method_id)
        else:
            query = """
            SELECT
                ww.id,
                ww.user_id,
                ww.merchant_withdrawal_method_id,
                ww.data,
                ww.created_at,
                ww.updated_at,
                mwm.withdrawal_method_id,
                wm.name as withdrawal_method_name
            FROM public.withdrawal_wallets ww
            JOIN public.merchant_withdrawal_method mwm ON mwm.id = ww.merchant_withdrawal_method_id
            JOIN public.withdrawal_methods wm ON wm.id = mwm.withdrawal_method_id
            WHERE ww.user_id = %s
            ORDER BY ww.created_at DESC
            """
            params = (user_id,)

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]

        try:
            result = await asyncio.to_thread(_execute)
            logger.info(f"Получено {len(result)} withdrawal кошельков для пользователя {user_id}")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения withdrawal кошельков для пользователя {user_id}: {e}")
            return []

    async def get_user_wallets(
            self,
            user_id: int
    ) -> List[Dict[str, Any]]:
        """
        Получение кошельков пользователя (user_wallets) - для получения wallet_id

        Args:
            user_id: ID пользователя

        Returns:
            Список кошельков пользователя
        """
        query = """
        SELECT
            id,
            user_id,
            currency,
            amount,
            created_at,
            updated_at
        FROM public.user_wallets
        WHERE user_id = %s
        ORDER BY id
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (user_id,))
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]

        try:
            result = await asyncio.to_thread(_execute)
            logger.info(f"Получено {len(result)} кошельков для пользователя {user_id}")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения кошельков для пользователя {user_id}: {e}")
            return []

    async def get_latest_withdrawal_request(
            self,
            user_id: int,
            since_time: Optional[datetime] = None,
            wait_seconds: int = 1,
            max_attempts: int = 10
    ) -> Optional[Dict[str, Any]]:
        """
        Получение последнего запроса на вывод по user_id.
        Ожидает появления записи в таблице withdrawal_requests.

        Args:
            user_id: ID пользователя
            since_time: Искать записи после этого времени
            wait_seconds: Задержка между попытками в секундах
            max_attempts: Максимальное количество попыток

        Returns:
            Данные из withdrawal_requests или None
        """
        query = """
        SELECT
            wr.id,
            wr.user_id,
            wr.withdrawal_wallet_id,
            wr.amount,
            wr.fee,
            wr.status,
            wr.created_at,
            wr.updated_at,
            ww.merchant_withdrawal_method_id,
            ww.data as wallet_data
        FROM public.withdrawal_requests wr
        LEFT JOIN public.withdrawal_wallets ww ON ww.id = wr.withdrawal_wallet_id
        WHERE wr.user_id = %s
        """

        params = [user_id]

        if since_time:
            query += " AND wr.created_at >= %s"
            params.append(since_time)
            logger.debug(f"Фильтр по времени: since_time={since_time}")

        query += " ORDER BY wr.created_at DESC LIMIT 1"

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                    row = cur.fetchone()
                    if row:
                        result = dict(row)
                        # Парсим JSON поля
                        if 'wallet_data' in result and result['wallet_data']:
                            if isinstance(result['wallet_data'], str):
                                try:
                                    result['wallet_data'] = json.loads(result['wallet_data'])
                                except json.JSONDecodeError:
                                    pass
                        return result
                    return None

        for attempt in range(max_attempts):
            try:
                result = await asyncio.to_thread(_execute)
                if result:
                    logger.info(
                        f"Получен withdrawal_request для пользователя {user_id}: "
                        f"status={result.get('status')}, amount={result.get('amount')}"
                    )
                    return result

                if attempt < max_attempts - 1:
                    logger.debug(
                        f"withdrawal_request не найден, попытка {attempt + 1}/{max_attempts}. "
                        f"Ожидание {wait_seconds} сек..."
                    )
                    await asyncio.sleep(wait_seconds)

            except Exception as e:
                logger.error(f"Ошибка получения withdrawal_request: {e}")
                if attempt < max_attempts - 1:
                    await asyncio.sleep(wait_seconds)

        logger.warning(f"withdrawal_request для пользователя {user_id} не найден после {max_attempts} попыток")
        return None

    async def get_active_withdrawal_methods(
            self,
            currency: Optional[str] = None,
            limit: int = 50
    ) -> List[Dict[str, Any]]:
        """
        Получение списка активных методов вывода

        Args:
            currency: Фильтр по валюте (опционально)
            limit: Максимальное количество записей

        Returns:
            Список активных методов вывода
        """
        # В limit_rules используется method_id + method_type для связи
        query = """
        SELECT DISTINCT
            wm.id,
            wm.name,
            wm.alias,
            wm.enabled,
            lr.currency_code,
            lr.amount_min,
            lr.amount_max
        FROM public.withdrawal_methods wm
        LEFT JOIN public.limit_rules lr ON lr.method_id = wm.id
            AND lr.method_type = 'App\\Models\\WithdrawalMethod'
        WHERE wm.enabled = true
        """

        params = []

        if currency:
            query += " AND lr.currency_code = %s"
            params.append(currency)

        query += " ORDER BY wm.name LIMIT %s"
        params.append(limit)

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]

        try:
            result = await asyncio.to_thread(_execute)
            logger.info(f"Получено {len(result)} активных withdrawal методов")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения активных withdrawal методов: {e}")
            return []


# Синглтон для удобства использования
_db_connector: Optional[FinDatabaseConnector] = None


def get_db_connector(use_proxy: bool = True) -> FinDatabaseConnector:
    """Получение экземпляра коннектора"""
    global _db_connector
    if _db_connector is None:
        _db_connector = FinDatabaseConnector(use_proxy=use_proxy)
    return _db_connector


class MainDatabaseConnector:
    """Коннектор к main БД PostgreSQL через SOCKS5 прокси.

    Используется для работы с таблицей withdrawal_requests.
    """

    def __init__(self, use_proxy: bool = True):
        self.use_proxy = use_proxy
        self._tunnel: Optional[_SocksTunnel] = None
        self._tunnel_lock = threading.Lock()

    def _ensure_tunnel(self):
        """Ленивый запуск SOCKS5-туннеля (thread-safe)."""
        if self.use_proxy and self._tunnel is None:
            with self._tunnel_lock:
                if self._tunnel is None:
                    self._tunnel = _SocksTunnel(
                        main_db_config.host, main_db_config.port,
                        SOCKS5_HOST, SOCKS5_PORT
                    )
                    self._tunnel.start()

    @contextmanager
    def _get_connection(self):
        """Контекстный менеджер для получения соединения к main БД"""
        conn = None
        try:
            if self.use_proxy:
                self._ensure_tunnel()
                conn = psycopg2.connect(
                    host='127.0.0.1',
                    port=self._tunnel.local_port,
                    database=main_db_config.database,
                    user=main_db_config.user,
                    password=main_db_config.password,
                    sslmode='require',
                    cursor_factory=psycopg2.extras.RealDictCursor
                )
            else:
                conn = psycopg2.connect(
                    host=main_db_config.host,
                    port=main_db_config.port,
                    database=main_db_config.database,
                    user=main_db_config.user,
                    password=main_db_config.password,
                    sslmode='require',
                    cursor_factory=psycopg2.extras.RealDictCursor
                )
            yield conn
        finally:
            if conn:
                conn.close()

    async def connect(self):
        """Проверка соединения с main БД"""
        try:
            def _test_connection():
                with self._get_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT 1")
                        return True

            result = await asyncio.to_thread(_test_connection)
            if result:
                logger.info(f"Подключено к main БД: {main_db_config.database} через SOCKS5")
            return result
        except Exception as e:
            logger.error(f"Ошибка подключения к main БД: {e}")
            raise

    async def find_withdrawal_request_by_wallet_id(
            self,
            withdrawal_wallet_id: int,
            wait_seconds: int = 1,
            max_attempts: int = 10
    ) -> Optional[Dict[str, Any]]:
        """
        Поиск withdrawal_request по withdrawal_wallet_id в БД main.

        Args:
            withdrawal_wallet_id: ID withdrawal кошелька
            wait_seconds: Задержка между попытками
            max_attempts: Максимальное количество попыток

        Returns:
            Данные withdrawal_request или None
        """
        query = """
        SELECT
            id,
            user_id,
            wallet_id,
            withdrawal_wallet_id,
            amount,
            status,
            auto,
            transaction_id,
            comment_to_user,
            created_at,
            updated_at
        FROM public.withdrawal_requests
        WHERE withdrawal_wallet_id = %s
        ORDER BY created_at DESC
        LIMIT 1
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (withdrawal_wallet_id,))
                    row = cur.fetchone()
                    return dict(row) if row else None

        for attempt in range(max_attempts):
            try:
                result = await asyncio.to_thread(_execute)
                if result:
                    logger.info(
                        f"Найден withdrawal_request ID={result['id']} "
                        f"для withdrawal_wallet_id={withdrawal_wallet_id}, "
                        f"status={result['status']}"
                    )
                    return result

                if attempt < max_attempts - 1:
                    logger.debug(
                        f"withdrawal_request не найден, попытка {attempt + 1}/{max_attempts}. "
                        f"Ожидание {wait_seconds} сек..."
                    )
                    await asyncio.sleep(wait_seconds)

            except Exception as e:
                logger.error(f"Ошибка поиска withdrawal_request: {e}")
                if attempt < max_attempts - 1:
                    await asyncio.sleep(wait_seconds)

        logger.warning(
            f"withdrawal_request для withdrawal_wallet_id={withdrawal_wallet_id} "
            f"не найден после {max_attempts} попыток"
        )
        return None

    async def update_withdrawal_request_status(
            self,
            withdrawal_request_id: int,
            new_status: str
    ) -> bool:
        """
        Обновление статуса withdrawal_request в БД main.

        Args:
            withdrawal_request_id: ID записи withdrawal_request
            new_status: Новый статус (например 'in_progress')

        Returns:
            True если обновление успешно, False иначе
        """
        query = """
        UPDATE public.withdrawal_requests
        SET status = %s, updated_at = NOW()
        WHERE id = %s
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (new_status, withdrawal_request_id))
                    conn.commit()
                    return cur.rowcount > 0

        try:
            result = await asyncio.to_thread(_execute)
            if result:
                logger.info(
                    f"Статус withdrawal_request ID={withdrawal_request_id} "
                    f"обновлён на '{new_status}'"
                )
            else:
                logger.warning(
                    f"withdrawal_request ID={withdrawal_request_id} не найден для обновления"
                )
            return result
        except Exception as e:
            logger.error(f"Ошибка обновления статуса withdrawal_request: {e}")
            return False

    async def find_and_update_withdrawal_request(
            self,
            withdrawal_wallet_id: int,
            new_status: str = "in_progress",
            wait_seconds: int = 1,
            max_attempts: int = 10
    ) -> Optional[Dict[str, Any]]:
        """
        Поиск withdrawal_request по withdrawal_wallet_id и обновление статуса.

        Комбинированный метод: сначала ищет запись, затем обновляет статус.

        Args:
            withdrawal_wallet_id: ID withdrawal кошелька
            new_status: Новый статус (по умолчанию 'in_progress')
            wait_seconds: Задержка между попытками поиска
            max_attempts: Максимальное количество попыток поиска

        Returns:
            Данные withdrawal_request с обновлённым статусом или None
        """
        # 1. Ищем withdrawal_request
        wr_data = await self.find_withdrawal_request_by_wallet_id(
            withdrawal_wallet_id=withdrawal_wallet_id,
            wait_seconds=wait_seconds,
            max_attempts=max_attempts
        )

        if not wr_data:
            return None

        # 2. Обновляем статус
        success = await self.update_withdrawal_request_status(
            withdrawal_request_id=wr_data['id'],
            new_status=new_status
        )

        if success:
            wr_data['status'] = new_status
            logger.info(
                f"withdrawal_request ID={wr_data['id']} найден и обновлён: "
                f"status -> '{new_status}'"
            )

        return wr_data

    async def get_pending_withdrawal_requests(
            self,
            limit: int = 10,
            user_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Получение withdrawal requests со статусом 'pending'.

        Args:
            limit: Максимальное количество записей
            user_id: Фильтр по user_id (опционально)

        Returns:
            Список withdrawal requests со статусом pending
        """
        query = """
        SELECT
            id,
            user_id,
            wallet_id,
            withdrawal_wallet_id,
            amount,
            status,
            created_at,
            updated_at
        FROM public.withdrawal_requests
        WHERE status = 'pending'
        """

        params = []

        if user_id is not None:
            query += " AND user_id = %s"
            params.append(user_id)

        query += " ORDER BY created_at DESC LIMIT %s"
        params.append(limit)

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, params)
                    rows = cur.fetchall()
                    return [dict(row) for row in rows]

        try:
            result = await asyncio.to_thread(_execute)
            logger.info(f"Получено {len(result)} pending withdrawal requests")
            return result
        except Exception as e:
            logger.error(f"Ошибка получения pending withdrawal requests: {e}")
            return []

    async def get_withdrawal_transaction_by_id(
            self,
            transaction_id: int
    ) -> Optional[Dict[str, Any]]:
        """
        Получение withdrawal transaction по transaction_id из БД fin.

        Args:
            transaction_id: ID транзакции

        Returns:
            Данные withdrawal transaction или None
        """
        query = """
        SELECT
            id,
            type,
            amount,
            status,
            created_at,
            updated_at
        FROM public.transactions
        WHERE id = %s
        LIMIT 1
        """

        def _execute():
            with self._get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(query, (transaction_id,))
                    row = cur.fetchone()
                    return dict(row) if row else None

        try:
            result = await asyncio.to_thread(_execute)
            if result:
                logger.info(
                    f"Найдена withdrawal transaction ID={result['id']}, "
                    f"status={result['status']}"
                )
            return result
        except Exception as e:
            logger.error(f"Ошибка поиска withdrawal transaction: {e}")
            return None


    async def close(self):
        """Закрытие соединения и остановка туннеля"""
        if self._tunnel:
            self._tunnel.stop()
            self._tunnel = None
        logger.info("MainDatabaseConnector закрыт")


# Синглтон для main БД
_main_db_connector: Optional[MainDatabaseConnector] = None


def get_main_db_connector(use_proxy: bool = True) -> MainDatabaseConnector:
    """Получение экземпляра коннектора к main БД"""
    global _main_db_connector
    if _main_db_connector is None:
        _main_db_connector = MainDatabaseConnector(use_proxy=use_proxy)
    return _main_db_connector
