"""Schema definitions, DDL execution, database migrations, and seed logic.

Separates raw SQL schema statements and data migrations from core database connection pooling.
"""
import os
import sqlite3
import hashlib
import hmac
import json
import uuid
import logging
from pathlib import Path
from app.core.config import settings

logger = logging.getLogger(__name__)

SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "db" / "schemas"


def load_schema_sql(filename: str) -> str:
    """Load raw SQL schema from the schemas directory."""
    file_path = SCHEMAS_DIR / filename
    if not file_path.exists():
        raise FileNotFoundError(f"Schema file not found at {file_path}")
    return file_path.read_text(encoding="utf-8")


def hash_password(password: str) -> str:
    """Hash password using PBKDF2 with SHA-256."""
    salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000)
    return salt.hex() + ":" + key.hex()


def verify_password(password: str, hashed: str) -> bool:
    """Verify standard PBKDF2 hash against input password."""
    if not hashed or ":" not in hashed:
        return False
    try:
        salt_hex, key_hex = hashed.split(":")
        salt = bytes.fromhex(salt_hex)
        expected_key = bytes.fromhex(key_hex)
        actual_key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000)
        return hmac.compare_digest(expected_key, actual_key)
    except Exception:
        return False


def _is_dev_or_test() -> bool:
    is_test = os.environ.get("TEST_MODE", "").lower() in ("1", "true", "yes")
    return is_test or settings.ENV == "development"


def init_postgres_db():
    """Create PostgreSQL tables, enable extensions, and seed default records."""
    if os.environ.get("TEST_MODE", "").lower() in ("1", "true", "yes"):
        raise RuntimeError(
            "CRITICAL SECURITY BLOCK: Unit tests are strictly forbidden from connecting to PostgreSQL / Supabase!"
        )

    import psycopg

    if not settings.DATABASE_URL:
        raise ValueError("DATABASE_URL is not set but DB_PROVIDER is postgres")

    logger.info("Initializing PostgreSQL schema and seed records...")
    # prepare_threshold=None disables auto-prepared statements for pgBouncer Transaction mode (port 6543)
    conn = psycopg.connect(settings.DATABASE_URL, prepare_threshold=None)
    conn.autocommit = True

    try:
        with conn.cursor() as cursor:
            # 1. Execute full DDL schema from SQL file
            postgres_sql = load_schema_sql("postgres_schema.sql")
            cursor.execute(postgres_sql)

            # 2. Ensure canonical system & PRODUCTION workspaces exist
            cursor.execute("INSERT INTO workspaces (id, name, created_by) VALUES ('ws_system_templates', 'System Templates', 'system') ON CONFLICT (id) DO NOTHING;")
            cursor.execute("INSERT INTO workspaces (id, name, created_by) VALUES ('ws_prod_00000001', 'PRODUCTION', 'system') ON CONFLICT (id) DO UPDATE SET name = 'PRODUCTION';")

            # 3. Remove UNIQUE constraint on workspace name if present
            try:
                cursor.execute("ALTER TABLE workspaces DROP CONSTRAINT IF EXISTS workspaces_name_key;")
            except Exception:
                pass

            # 4. Consolidate any duplicate 'PRODUCTION' workspaces into canonical 'ws_prod_00000001'
            #    so campaigns/documents/workflows are never split or orphaned across two PRODUCTION rows.
            cursor.execute(
                """
                SELECT id FROM workspaces
                WHERE id != 'ws_prod_00000001'
                  AND (UPPER(TRIM(name)) = 'PRODUCTION' OR UPPER(id) = 'PRODUCTION');
                """
            )
            dup_prod_rows = cursor.fetchall()
            for dup_row in dup_prod_rows:
                dup_id = dup_row[0] if isinstance(dup_row, (list, tuple)) else dup_row["id"]
                logger.info("Consolidating duplicate PRODUCTION workspace '%s' into 'ws_prod_00000001'...", dup_id)
                try:
                    # Migrate non-conflicting documents first, then chunks
                    cursor.execute(
                        """
                        UPDATE documents SET workspace_id = 'ws_prod_00000001'
                        WHERE workspace_id = %s
                          AND filename NOT IN (SELECT filename FROM documents WHERE workspace_id = 'ws_prod_00000001');
                        """,
                        (dup_id,),
                    )
                    cursor.execute(
                        """
                        UPDATE document_chunks SET workspace_id = 'ws_prod_00000001'
                        WHERE workspace_id = %s
                          AND document_id IN (SELECT id FROM documents WHERE workspace_id = 'ws_prod_00000001');
                        """,
                        (dup_id,),
                    )
                    cursor.execute("UPDATE dashboards SET workspace_id = 'ws_prod_00000001' WHERE workspace_id = %s;", (dup_id,))
                    cursor.execute("UPDATE coding_workflows SET workspace_id = 'ws_prod_00000001' WHERE workspace_id = %s;", (dup_id,))
                    cursor.execute(
                        """
                        UPDATE coding_workflow_templates SET workspace_id = 'ws_prod_00000001'
                        WHERE workspace_id = %s
                          AND slug NOT IN (SELECT slug FROM coding_workflow_templates WHERE workspace_id = 'ws_prod_00000001');
                        """,
                        (dup_id,),
                    )
                    cursor.execute("UPDATE workflow_jobs SET workspace_id = 'ws_prod_00000001' WHERE workspace_id = %s;", (dup_id,))
                    cursor.execute("UPDATE llm_usage_logs SET workspace_id = 'ws_prod_00000001' WHERE workspace_id = %s;", (dup_id,))
                    cursor.execute(
                        """
                        UPDATE workspace_llm_credentials SET workspace_id = 'ws_prod_00000001'
                        WHERE workspace_id = %s
                          AND provider NOT IN (SELECT provider FROM workspace_llm_credentials WHERE workspace_id = 'ws_prod_00000001');
                        """,
                        (dup_id,),
                    )
                    cursor.execute(
                        """
                        INSERT INTO workspace_memberships (id, workspace_id, user_email, role, status)
                        SELECT id || '_prod', 'ws_prod_00000001', LOWER(user_email), role, status
                        FROM workspace_memberships
                        WHERE workspace_id = %s
                        ON CONFLICT (workspace_id, user_email) DO NOTHING;
                        """,
                        (dup_id,),
                    )
                    # Only delete duplicate workspace if no dashboards/workflows/documents still point to it
                    cursor.execute(
                        """
                        SELECT (
                            (SELECT COUNT(*) FROM dashboards WHERE workspace_id = %s) +
                            (SELECT COUNT(*) FROM coding_workflows WHERE workspace_id = %s) +
                            (SELECT COUNT(*) FROM documents WHERE workspace_id = %s)
                        );
                        """,
                        (dup_id, dup_id, dup_id),
                    )
                    rem_row = cursor.fetchone()
                    remaining = rem_row[0] if isinstance(rem_row, (list, tuple)) else next(iter(rem_row.values()))
                    if int(remaining) == 0:
                        cursor.execute("DELETE FROM workspaces WHERE id = %s;", (dup_id,))
                        logger.info("Deleted empty duplicate PRODUCTION workspace '%s'.", dup_id)
                except Exception as mig_err:
                    logger.warning("Duplicate PRODUCTION workspace consolidation note for %s: %s", dup_id, mig_err)

            # 5. Ensure test@test.com exists (preserve existing password in prod; reset only in dev/test)
            cursor.execute("SELECT id FROM users WHERE email = %s;", ("test@test.com",))
            test_row = cursor.fetchone()
            test_pwd_hash = hash_password("test@test.com")
            if not test_row:
                cursor.execute(
                    "INSERT INTO users (id, email, password_hash, is_admin, can_add, can_delete) VALUES (%s, %s, %s, 0, 1, 1);",
                    ("00000000-0000-0000-0000-000000000001", "test@test.com", test_pwd_hash),
                )
            elif _is_dev_or_test():
                cursor.execute(
                    "UPDATE users SET password_hash = %s WHERE email = %s;",
                    (test_pwd_hash, "test@test.com"),
                )

            cursor.execute(
                "INSERT INTO workspace_memberships (id, workspace_id, user_email, role, status) VALUES (%s, %s, %s, 'owner', 'active') ON CONFLICT (workspace_id, user_email) DO UPDATE SET status = 'active';",
                (str(uuid.uuid4()), "ws_prod_00000001", "test@test.com"),
            )

            if _is_dev_or_test():
                cursor.execute("INSERT INTO workspaces (id, name) VALUES ('TEST', 'TEST') ON CONFLICT (id) DO NOTHING;")
                cursor.execute(
                    "INSERT INTO workspace_memberships (id, workspace_id, user_email, role, status) VALUES (%s, 'TEST', 'test@test.com', 'owner', 'active') ON CONFLICT (workspace_id, user_email) DO NOTHING;",
                    (str(uuid.uuid4()),),
                )

            # 6. Backfill owner role for creators
            cursor.execute("""
                UPDATE workspace_memberships SET role = 'owner'
                WHERE (workspace_id, user_email) IN (
                    SELECT w.id, w.created_by FROM workspaces w WHERE w.created_by IS NOT NULL
                ) AND role != 'owner';
            """)

            # 7. Database cleanup: strip legacy embedded trace/context from coded_values
            _clean_bloated_coded_values(cursor, is_postgres=True)

    finally:
        conn.close()


def init_sqlite_db():
    """Create all SQLite tables, run defensive migrations, and seed defaults."""
    from app.core.database import get_db_conn

    with get_db_conn() as conn:
        # 1. Execute full DDL schema from SQL file
        sqlite_sql = load_schema_sql("sqlite_schema.sql")
        conn.executescript(sqlite_sql)

        # 2. Defensive schema migrations for existing SQLite databases
        for col in ["llm_provider", "llm_api_key_encrypted", "llm_model", "llm_base_url", "llm_key_preference"]:
            try:
                conn.execute(f"ALTER TABLE users ADD COLUMN {col} TEXT;")
            except sqlite3.OperationalError:
                pass

        for table in ["documents", "document_chunks"]:
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN workspace_id TEXT REFERENCES workspaces(id) ON DELETE CASCADE;")
            except sqlite3.OperationalError:
                pass

        for col, col_type in [("created_by", "TEXT DEFAULT 'test@test.com'"), ("campaign_flow", "TEXT DEFAULT 'RAG Structured Extraction Flow'"), ("is_frozen", "INTEGER DEFAULT 1")]:
            try:
                conn.execute(f"ALTER TABLE dashboards ADD COLUMN {col} {col_type};")
            except sqlite3.OperationalError:
                pass

        for col, col_type in [("role", "TEXT NOT NULL DEFAULT 'member'"), ("status", "TEXT NOT NULL DEFAULT 'active'"), ("created_by", "TEXT")]:
            tbl = "workspaces" if col == "created_by" else "workspace_memberships"
            try:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {col_type};")
            except sqlite3.OperationalError:
                pass

        for col, col_type in [("cached_tokens", "INTEGER DEFAULT 0"), ("generation_id", "TEXT")]:
            try:
                conn.execute(f"ALTER TABLE llm_usage_logs ADD COLUMN {col} {col_type};")
            except sqlite3.OperationalError:
                pass

        # 3. Seed system workspaces
        conn.execute("INSERT OR IGNORE INTO workspaces (id, name, created_by) VALUES ('ws_system_templates', 'System Templates', 'system');")
        conn.execute("INSERT OR IGNORE INTO workspaces (id, name, created_by) VALUES ('ws_prod_00000001', 'PRODUCTION', 'system');")

        # 4. Seed test@test.com ONLY in development / test environments
        if _is_dev_or_test():
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM users WHERE email = ?;", ("test@test.com",))
            test_row = cursor.fetchone()
            test_pwd_hash = hash_password("test@test.com")
            if not test_row:
                conn.execute(
                    "INSERT OR IGNORE INTO users (id, email, password_hash, is_admin, can_add, can_delete) VALUES (?, ?, ?, 0, 1, 1);",
                    ("00000000-0000-0000-0000-000000000001", "test@test.com", test_pwd_hash),
                )
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE email = ?;",
                    (test_pwd_hash, "test@test.com"),
                )

            conn.execute("INSERT OR IGNORE INTO workspaces (id, name) VALUES ('TEST', 'TEST');")
            conn.execute(
                "INSERT OR IGNORE INTO workspace_memberships (id, workspace_id, user_email, role) VALUES (?, 'ws_prod_00000001', 'test@test.com', 'member');",
                (str(uuid.uuid4()),),
            )
            conn.execute(
                "INSERT OR IGNORE INTO workspace_memberships (id, workspace_id, user_email, role) VALUES (?, 'TEST', 'test@test.com', 'owner');",
                (str(uuid.uuid4()),),
            )

        # 5. Database cleanup: strip legacy embedded trace/context from coded_values
        _clean_bloated_coded_values(conn, is_postgres=False)

        conn.commit()


def _clean_bloated_coded_values(conn_or_cursor, is_postgres: bool = False):
    """Database cleanup: strip bulky trace and context from coded_values column directly in the database.

    Extracts embedded traces/contexts to workflow_trace/workflow_context (if not already set),
    shrinking stored coded_values row size by ~98% directly in PostgreSQL/Supabase and SQLite.
    """
    try:
        select_sql = (
            "SELECT dashboard_id, document_id, coded_values, workflow_trace, workflow_context "
            "FROM dashboard_documents "
            "WHERE coded_values LIKE '%\"trace\"%' OR coded_values LIKE '%\"context\"%';"
        )
        cursor = conn_or_cursor if is_postgres else conn_or_cursor.cursor()
        cursor.execute(select_sql)
        rows = cursor.fetchall()
        if not rows:
            return

        update_sql = (
            """
            UPDATE dashboard_documents
            SET coded_values = %s,
                workflow_trace = COALESCE(workflow_trace, %s),
                workflow_context = COALESCE(workflow_context, %s)
            WHERE dashboard_id = %s AND document_id = %s;
        """
            if is_postgres
            else """
            UPDATE dashboard_documents
            SET coded_values = ?,
                workflow_trace = COALESCE(workflow_trace, ?),
                workflow_context = COALESCE(workflow_context, ?)
            WHERE dashboard_id = ? AND document_id = ?;
        """
        )

        for r in rows:
            row_dict = (
                dict(r)
                if hasattr(r, "keys")
                else {
                    "dashboard_id": r[0],
                    "document_id": r[1],
                    "coded_values": r[2],
                    "workflow_trace": r[3],
                    "workflow_context": r[4],
                }
            )
            raw = row_dict.get("coded_values")
            if not raw or not isinstance(raw, str):
                continue
            try:
                data = json.loads(raw)
            except Exception:
                continue
            if not isinstance(data, dict):
                continue

            extracted_traces = {}
            extracted_contexts = {}
            cleaned_data = {}
            modified = False

            for k, v in data.items():
                if isinstance(v, dict) and ("values" in v or "status" in v):
                    model_run = dict(v)
                    if "trace" in model_run:
                        extracted_traces[k] = model_run.pop("trace")
                        modified = True
                    if "context" in model_run:
                        extracted_contexts[k] = model_run.pop("context")
                        modified = True
                    cleaned_data[k] = model_run
                else:
                    cleaned_data[k] = v

            if modified:
                new_coded = json.dumps(cleaned_data)
                existing_trace = row_dict.get("workflow_trace")
                existing_ctx = row_dict.get("workflow_context")
                new_trace = existing_trace or (json.dumps(extracted_traces) if extracted_traces else None)
                new_ctx = existing_ctx or (json.dumps(extracted_contexts) if extracted_contexts else None)
                cursor.execute(
                    update_sql,
                    (new_coded, new_trace, new_ctx, row_dict["dashboard_id"], row_dict["document_id"]),
                )
    except Exception as e:
        logger.warning(f"Database cleanup of bloated coded_values note: {e}")

