import contextvars
import json
import os
import re
import sqlite3
import threading
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.mineduc import MALLAS_MINEDUC

BASE_DB_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DB_DIR / "seg_admin.db"
PG_SCHEMA = "seg_admin"

_PG_POOL = None
_PG_POOL_LOCK = threading.Lock()

# Contexto por sesión/hilo para soportar múltiples colegios simultáneos sin cruces de datos
_ACTIVE_SLUG_VAR: contextvars.ContextVar[str] = contextvars.ContextVar("seg_active_slug", default="colegio_1")


def _normalizar_slug(texto: str) -> str:
    txt = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode("ascii").lower()
    txt = re.sub(r"[^a-z0-9]+", "_", txt).strip("_")
    if not txt:
        txt = "colegio"
    if txt[0].isdigit():
        txt = f"c_{txt}"
    return txt[:40]


def establecer_colegio_activo(slug: str) -> str:
    slug_limpio = _normalizar_slug(slug)
    _ACTIVE_SLUG_VAR.set(slug_limpio)
    return slug_limpio


def obtener_slug_activo() -> str:
    return _ACTIVE_SLUG_VAR.get()


def obtener_esquema_activo() -> str:
    return f"{PG_SCHEMA}_{obtener_slug_activo()}"


def _obtener_database_url() -> str:
    """Obtiene DATABASE_URL desde entorno, st.secrets o .streamlit/secrets.toml local."""
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if url:
        return url
    try:
        import streamlit as st

        if "DATABASE_URL" in st.secrets:
            val = str(st.secrets["DATABASE_URL"]).strip()
            if val:
                return val
    except Exception:
        pass
    secrets_path = BASE_DB_DIR / ".streamlit" / "secrets.toml"
    if secrets_path.exists():
        try:
            import tomllib

            data = tomllib.loads(secrets_path.read_text(encoding="utf-8"))
            val = str(data.get("DATABASE_URL") or "").strip()
            if val:
                return val
        except Exception:
            pass
    return ""


def usando_supabase() -> bool:
    return bool(_obtener_database_url())


class _PgRow(dict):
    """Fila compatible con dict (row['col']) y tupla (row[0]) igual que sqlite3.Row."""

    def __init__(self, cols, values):
        super().__init__(zip(cols, values))
        self._values = tuple(values)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def _traducir_sql_sqlite_a_pg(sql: str) -> Tuple[str, bool]:
    """Convierte placeholders y cláusulas SQLite comunes a sintaxis PostgreSQL."""
    q = sql.strip()
    q_up = q.upper()

    if q_up.startswith("INSERT OR REPLACE INTO CONFIGURACION"):
        q = (
            "INSERT INTO configuracion (clave, valor) VALUES (%s, %s) "
            "ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor"
        )
        return q, False
    if q_up.startswith("INSERT OR REPLACE INTO ELECTIVO_DOCENTES"):
        q = (
            "INSERT INTO electivo_docentes (electivo_id, profesor_id, etiqueta_seccion) "
            "VALUES (%s, %s, %s) "
            "ON CONFLICT (electivo_id, profesor_id) DO UPDATE SET etiqueta_seccion = EXCLUDED.etiqueta_seccion"
        )
        return q, False

    if q_up.startswith("INSERT OR IGNORE INTO "):
        q = "INSERT INTO " + q[len("INSERT OR IGNORE INTO "):]
        q = q.rstrip(";") + " ON CONFLICT DO NOTHING"

    partes = []
    en_comilla = False
    for ch in q:
        if ch == "'":
            en_comilla = not en_comilla
            partes.append(ch)
        elif ch == "?" and not en_comilla:
            partes.append("%s")
        else:
            partes.append(ch)
    q = "".join(partes)

    quiere_id = (
        q_up.startswith("INSERT INTO PROFESORES ")
        or q_up.startswith("INSERT INTO ELECTIVOS ")
        or q_up.startswith("INSERT INTO COLEGIOS ")
    ) and "RETURNING " not in q_up and "ON CONFLICT" not in q.upper()
    if quiere_id:
        q = q.rstrip(";") + " RETURNING id"
    return q, quiere_id


class _PgCompatCursor:
    def __init__(self, pg_cursor, quiere_id: bool = False):
        self._cur = pg_cursor
        self.rowcount = pg_cursor.rowcount
        self.lastrowid = None
        self._cols = [d.name for d in pg_cursor.description] if pg_cursor.description else []
        if quiere_id and pg_cursor.description:
            row = pg_cursor.fetchone()
            if row:
                self.lastrowid = int(row[0])

    def _wrap(self, raw_row):
        if raw_row is None:
            return None
        return _PgRow(self._cols, raw_row)

    def fetchone(self):
        if not self._cur.description:
            return None
        return self._wrap(self._cur.fetchone())

    def fetchall(self):
        if not self._cur.description:
            return []
        return [self._wrap(r) for r in self._cur.fetchall()]

    def __iter__(self):
        for r in self.fetchall():
            yield r


class _PgCompatConn:
    def __init__(self, pool, raw_conn):
        self._pool = pool
        self._conn = raw_conn

    def execute(self, sql: str, params=()):
        pg_sql, quiere_id = _traducir_sql_sqlite_a_pg(sql)
        cur = self._conn.cursor()
        cur.execute(pg_sql, tuple(params) if params else None)
        return _PgCompatCursor(cur, quiere_id=quiere_id)

    def executescript(self, script: str):
        pg_script = re.sub(
            r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT",
            "SERIAL PRIMARY KEY",
            script,
            flags=re.IGNORECASE,
        )
        cur = self._conn.cursor()
        for stmt in pg_script.split(";"):
            s = stmt.strip()
            if s:
                cur.execute(s)
        cur.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        broken = False
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        except Exception:
            broken = True
        finally:
            try:
                self._pool.putconn(self._conn, close=broken)
            except Exception:
                pass
        return False


def _get_pg_pool():
    global _PG_POOL
    if _PG_POOL is not None:
        return _PG_POOL
    with _PG_POOL_LOCK:
        if _PG_POOL is not None:
            return _PG_POOL
        import psycopg2.pool

        url = _obtener_database_url()
        _PG_POOL = psycopg2.pool.ThreadedConnectionPool(
            minconn=1,
            maxconn=15,
            dsn=url,
            sslmode="require",
            connect_timeout=10,
        )
        return _PG_POOL


def _abrir_pg_en_esquema(schema_name: str) -> _PgCompatConn:
    pool = _get_pg_pool()
    raw = pool.getconn()
    try:
        if raw.closed:
            raise RuntimeError("closed")
        with raw.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema_name}"')
    except Exception:
        pool.putconn(raw, close=True)
        raw = pool.getconn()
        with raw.cursor() as cur:
            cur.execute(f'SET search_path TO "{schema_name}"')
    return _PgCompatConn(pool, raw)


def _asegurar_esquema_pg(schema_name: str) -> None:
    pool = _get_pg_pool()
    raw = pool.getconn()
    try:
        with raw.cursor() as cur:
            cur.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema_name}"')
        raw.commit()
    finally:
        pool.putconn(raw)


def get_master_connection():
    """Conexión al registro maestro de colegios (esquema seg_admin en Supabase o seg_admin_master.db local)."""
    if usando_supabase():
        return _abrir_pg_en_esquema(PG_SCHEMA)
    conn = sqlite3.connect(BASE_DB_DIR / "seg_admin_master.db")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


COLEGIOS_SEG_DEFAULT = [
    ("Chilean Eagles College Las Vizcachas", "colegio_1"),
    ("Chilean Eagles College La Pintana", "colegio_2"),
    ("Chilean Eagles College La Cisterna", "colegio_3"),
    ("Colegio Politécnico Alemán Albert Einstein", "colegio_4"),
    ("Escuela Básica Campos de Maipú", "colegio_5"),
]


def init_master_db() -> None:
    """Inicializa el esquema maestro de colegios (separado de public/SEG-Panel) y carga los 5 colegios de Fundación SEG."""
    if usando_supabase():
        _asegurar_esquema_pg(PG_SCHEMA)
    with get_master_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS colegios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE,
                slug TEXT NOT NULL UNIQUE,
                pin_acceso TEXT NOT NULL DEFAULT '',
                activo INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS paneles_admin (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE,
                descripcion TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                icono TEXT NOT NULL DEFAULT '📊',
                orden INTEGER NOT NULL DEFAULT 1,
                activo INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        cnt = conn.execute("SELECT COUNT(*) FROM colegios").fetchone()[0]
        if cnt == 0:
            for nombre_seg, slug_seg in COLEGIOS_SEG_DEFAULT:
                conn.execute(
                    "INSERT INTO colegios (nombre, slug, pin_acceso, activo) VALUES (?, ?, '', 1)",
                    (nombre_seg, slug_seg),
                )
        else:
            # Actualiza nombres genéricos ("Colegio 1".."Colegio 5") a los nombres oficiales sin tocar sus slugs/datos
            for idx, (nombre_seg, slug_seg) in enumerate(COLEGIOS_SEG_DEFAULT, start=1):
                existe_nom = conn.execute(
                    "SELECT id FROM colegios WHERE nombre = ?", (nombre_seg,)
                ).fetchone()
                if not existe_nom:
                    conn.execute(
                        "UPDATE colegios SET nombre = ? WHERE slug = ? AND nombre = ?",
                        (nombre_seg, slug_seg, f"Colegio {idx}"),
                    )

        cnt_pan = conn.execute("SELECT COUNT(*) FROM paneles_admin").fetchone()[0]
        if cnt_pan == 0:
            url_def = _obtener_seg_panel_url_default()
            conn.execute(
                "INSERT INTO paneles_admin (nombre, descripcion, url, icono, orden, activo) VALUES (?, ?, ?, ?, 1, 1)",
                (
                    "SEG-Panel · Seguimiento Educativo",
                    "Evaluaciones, Asistencia, Lectura, Cruce 360°, Mapa de Calor y Focos Críticos.",
                    url_def,
                    "📈",
                ),
            )


def _obtener_seg_panel_url_default() -> str:
    try:
        import streamlit as st
        if "SEG_PANEL_URL" in st.secrets and st.secrets["SEG_PANEL_URL"]:
            return str(st.secrets["SEG_PANEL_URL"]).strip()
    except Exception:
        pass
    return os.environ.get("SEG_PANEL_URL", "").strip()


def listar_paneles_admin(solo_activos: bool = True) -> List[Dict]:
    q = "SELECT * FROM paneles_admin"
    if solo_activos:
        q += " WHERE activo = 1"
    q += " ORDER BY orden ASC, id ASC"
    try:
        with get_master_connection() as conn:
            return [dict(r) for r in conn.execute(q).fetchall()]
    except Exception:
        # Auto-repara si la sesión estaba abierta antes de crear la tabla paneles_admin
        init_master_db()
        with get_master_connection() as conn:
            return [dict(r) for r in conn.execute(q).fetchall()]


def crear_panel_admin(nombre: str, url: str, descripcion: str = "", icono: str = "📊") -> Dict:
    with get_master_connection() as conn:
        max_ord = conn.execute("SELECT COALESCE(MAX(orden), 0) FROM paneles_admin").fetchone()[0]
        cur = conn.execute(
            "INSERT INTO paneles_admin (nombre, descripcion, url, icono, orden, activo) VALUES (?, ?, ?, ?, ?, 1)",
            (nombre.strip(), (descripcion or "").strip(), (url or "").strip(), (icono or "📊").strip(), int(max_ord) + 1),
        )
        pid = cur.lastrowid
        row = conn.execute("SELECT * FROM paneles_admin WHERE id = ?", (pid,)).fetchone()
        return dict(row) if row else {"id": pid, "nombre": nombre.strip(), "url": (url or "").strip()}


def actualizar_panel_admin(panel_id: int, nombre: str, url: str, descripcion: str = "", icono: str = "📊") -> None:
    with get_master_connection() as conn:
        conn.execute(
            "UPDATE paneles_admin SET nombre = ?, url = ?, descripcion = ?, icono = ? WHERE id = ?",
            (nombre.strip(), (url or "").strip(), (descripcion or "").strip(), (icono or "📊").strip(), int(panel_id)),
        )


def eliminar_panel_admin(panel_id: int) -> None:
    with get_master_connection() as conn:
        conn.execute("DELETE FROM paneles_admin WHERE id = ?", (int(panel_id),))


def obtener_resumen_red_colegios() -> List[Dict]:
    """Devuelve métricas operativas resumidas de todos los colegios activos de la red."""
    colegios = listar_colegios(solo_activos=True)
    slug_previo = obtener_slug_activo()
    resultados = []
    try:
        for col in colegios:
            slug = col["slug"]
            establecer_colegio_activo(slug)
            item = {
                "id": col["id"],
                "nombre": col["nombre"],
                "slug": slug,
                "tiene_clave": bool((col.get("pin_acceso") or "").strip()),
                "cursos": 0,
                "profesores": 0,
                "asignaturas": 0,
                "bloques_horario": 0,
                "reemplazos": 0,
                "inicializado": False,
            }
            try:
                if not usando_supabase():
                    db_file = BASE_DB_DIR / f"seg_admin_{slug}.db"
                    if not db_file.exists():
                        resultados.append(item)
                        continue
                with get_connection() as conn:
                    item["cursos"] = int(conn.execute("SELECT COUNT(*) FROM cursos").fetchone()[0])
                    item["profesores"] = int(conn.execute("SELECT COUNT(*) FROM profesores").fetchone()[0])
                    item["asignaturas"] = int(conn.execute("SELECT COUNT(*) FROM asignaturas").fetchone()[0])
                    h_reg = int(conn.execute("SELECT COUNT(*) FROM horario_generado").fetchone()[0])
                    h_el = int(conn.execute("SELECT COUNT(*) FROM horario_electivos").fetchone()[0])
                    item["bloques_horario"] = h_reg + h_el
                    item["reemplazos"] = int(conn.execute("SELECT COUNT(*) FROM reemplazos").fetchone()[0])
                    item["inicializado"] = True
            except Exception:
                # El colegio aún no tiene tablas inicializadas en Supabase
                pass
            resultados.append(item)
    finally:
        establecer_colegio_activo(slug_previo)
    return resultados


def listar_colegios(solo_activos: bool = True) -> List[Dict]:
    with get_master_connection() as conn:
        q = "SELECT * FROM colegios"
        if solo_activos:
            q += " WHERE activo = 1"
        q += " ORDER BY id ASC"
        return [dict(r) for r in conn.execute(q).fetchall()]


def crear_colegio(nombre: str, pin_acceso: str = "") -> Dict:
    nom = nombre.strip()
    base_slug = _normalizar_slug(nom)
    with get_master_connection() as conn:
        existentes = {r["slug"] for r in conn.execute("SELECT slug FROM colegios").fetchall()}
        slug = base_slug
        n = 2
        while slug in existentes:
            slug = f"{base_slug}_{n}"
            n += 1
        cur = conn.execute(
            "INSERT INTO colegios (nombre, slug, pin_acceso, activo) VALUES (?, ?, ?, 1)",
            (nom, slug, (pin_acceso or "").strip()),
        )
        cid = cur.lastrowid
        row = conn.execute("SELECT * FROM colegios WHERE id = ?", (cid,)).fetchone()
        return dict(row) if row else {"id": cid, "nombre": nom, "slug": slug, "pin_acceso": (pin_acceso or "").strip(), "activo": 1}


def actualizar_colegio(colegio_id: int, nombre: str, pin_acceso: str) -> None:
    """Renombra un colegio y/o cambia su clave sin alterar su slug ni perder su base de datos."""
    with get_master_connection() as conn:
        conn.execute(
            "UPDATE colegios SET nombre = ?, pin_acceso = ? WHERE id = ?",
            (nombre.strip(), (pin_acceso or "").strip(), int(colegio_id)),
        )


def verificar_estado_bd() -> Dict:
    """Ejecuta una consulta real a la base de datos activa para confirmar la conexión con Supabase o SQLite."""
    es_supa = usando_supabase()
    try:
        with get_master_connection() as conn:
            n_col = conn.execute("SELECT COUNT(*) FROM colegios WHERE activo = 1").fetchone()[0]
            if es_supa:
                info = conn.execute("SELECT current_database() AS db, current_schema() AS sch").fetchone()
                return {
                    "usando_supabase": True,
                    "conectado": True,
                    "motor": "Supabase (PostgreSQL)",
                    "db_nombre": info["db"] if info else "postgres",
                    "esquema_maestro": PG_SCHEMA,
                    "esquema_colegio": obtener_esquema_activo(),
                    "total_colegios": int(n_col),
                    "error": None,
                }
            return {
                "usando_supabase": False,
                "conectado": True,
                "motor": "SQLite local",
                "db_nombre": f"seg_admin_{obtener_slug_activo()}.db",
                "esquema_maestro": "seg_admin_master.db",
                "esquema_colegio": f"seg_admin_{obtener_slug_activo()}.db",
                "total_colegios": int(n_col),
                "error": None,
            }
    except Exception as e:
        return {
            "usando_supabase": es_supa,
            "conectado": False,
            "motor": "Supabase (PostgreSQL)" if es_supa else "SQLite local",
            "db_nombre": "",
            "esquema_maestro": PG_SCHEMA,
            "esquema_colegio": obtener_esquema_activo(),
            "total_colegios": 0,
            "error": str(e),
        }


DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes"]

# Niveles de exigencia para prioridad temprano / tarde (por defecto no estricta)
INTENSIDAD_LABELS = {
    1: "Suave (flexible)",
    2: "Media (recomendada)",
    3: "Alta (fuerte, no estricta)",
    4: "Estricta (obligatoria)",
}

FRANJA_LABELS = {
    "sin_preferencia": "Sin preferencia",
    "temprano": "🌅 Temprano (mañana)",
    "tarde": "🌇 Tarde",
}

# Jornada escolar unificada por bloques físicos (soporta turnos de almuerzo Básica vs Media):
# Básica: 2B · R · 2B · R · 2B · Almuerzo (B7) · 2B (B8-B9) = 8 bloques de clase (40/sem)
# Media:  2B · R · 2B · R · 3B (B5-B7) · Almuerzo (B8) · 2B (B9-B10) = 9 bloques de clase (45/sem)
JORNADA_DEFAULT = [
    # (orden, tipo, numero_bloque, etiqueta, hora_inicio, hora_fin, es_manana)
    (1, "clase", 1, "Bloque 1", "", "", 1),
    (2, "clase", 2, "Bloque 2", "", "", 1),
    (3, "recreo", None, "Recreo 1", "", "", 1),
    (4, "clase", 3, "Bloque 3", "", "", 1),
    (5, "clase", 4, "Bloque 4", "", "", 1),
    (6, "recreo", None, "Recreo 2", "", "", 1),
    (7, "clase", 5, "Bloque 5", "", "", 1),
    (8, "clase", 6, "Bloque 6", "", "", 1),
    (9, "clase", 7, "Bloque 7", "", "", 0),
    (10, "clase", 8, "Bloque 8", "", "", 0),
    (11, "clase", 9, "Bloque 9", "", "", 0),
    (12, "clase", 10, "Bloque 10", "", "", 0),
]


def get_connection():
    """Conexión aislada a la base de datos del colegio activo (esquema seg_admin_<slug> en Supabase)."""
    if usando_supabase():
        return _abrir_pg_en_esquema(obtener_esquema_activo())

    db_file = BASE_DB_DIR / f"seg_admin_{obtener_slug_activo()}.db"
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _migrar_columnas_faltantes(conn) -> None:
    """Agrega columnas nuevas sin romper bases creadas en versiones anteriores."""
    if usando_supabase():
        alter_stmts = [
            "ALTER TABLE profesores ADD COLUMN IF NOT EXISTS horas_contrato INTEGER NOT NULL DEFAULT 44",
            "ALTER TABLE profesores ADD COLUMN IF NOT EXISTS horas_en_sala INTEGER NOT NULL DEFAULT 30",
            "ALTER TABLE profesores ADD COLUMN IF NOT EXISTS horas_no_lectivas INTEGER NOT NULL DEFAULT 14",
            "ALTER TABLE cursos ADD COLUMN IF NOT EXISTS nivel_mineduc TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE cursos ADD COLUMN IF NOT EXISTS ciclo TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE asignaturas ADD COLUMN IF NOT EXISTS preferencia_franja TEXT NOT NULL DEFAULT 'sin_preferencia'",
            "ALTER TABLE asignaturas ADD COLUMN IF NOT EXISTS intensidad_franja INTEGER NOT NULL DEFAULT 2",
            "ALTER TABLE jornada_profesor ADD COLUMN IF NOT EXISTS bloque_llegada INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE jornada_profesor ADD COLUMN IF NOT EXISTS bloque_salida INTEGER NOT NULL DEFAULT 8",
        ]
        for stmt in alter_stmts:
            conn.execute(stmt)
        return

    cols_prof = {r["name"] for r in conn.execute("PRAGMA table_info(profesores)")}
    if "horas_contrato" not in cols_prof:
        conn.execute("ALTER TABLE profesores ADD COLUMN horas_contrato INTEGER NOT NULL DEFAULT 44")
    if "horas_en_sala" not in cols_prof:
        conn.execute("ALTER TABLE profesores ADD COLUMN horas_en_sala INTEGER NOT NULL DEFAULT 30")
    if "horas_no_lectivas" not in cols_prof:
        conn.execute("ALTER TABLE profesores ADD COLUMN horas_no_lectivas INTEGER NOT NULL DEFAULT 14")

    cols_cursos = {r["name"] for r in conn.execute("PRAGMA table_info(cursos)")}
    if "nivel_mineduc" not in cols_cursos:
        conn.execute("ALTER TABLE cursos ADD COLUMN nivel_mineduc TEXT NOT NULL DEFAULT ''")
    if "ciclo" not in cols_cursos:
        conn.execute("ALTER TABLE cursos ADD COLUMN ciclo TEXT NOT NULL DEFAULT ''")

    cols_asig = {r["name"] for r in conn.execute("PRAGMA table_info(asignaturas)")}
    if "preferencia_franja" not in cols_asig:
        conn.execute(
            "ALTER TABLE asignaturas ADD COLUMN preferencia_franja TEXT NOT NULL DEFAULT 'sin_preferencia'"
        )
        conn.execute(
            "UPDATE asignaturas SET preferencia_franja = 'temprano' WHERE prioridad_manana = 1"
        )
    if "intensidad_franja" not in cols_asig:
        conn.execute(
            "ALTER TABLE asignaturas ADD COLUMN intensidad_franja INTEGER NOT NULL DEFAULT 2"
        )

    cols_jp = {r["name"] for r in conn.execute("PRAGMA table_info(jornada_profesor)")}
    if "bloque_llegada" not in cols_jp:
        conn.execute("ALTER TABLE jornada_profesor ADD COLUMN bloque_llegada INTEGER NOT NULL DEFAULT 1")
    if "bloque_salida" not in cols_jp:
        conn.execute("ALTER TABLE jornada_profesor ADD COLUMN bloque_salida INTEGER NOT NULL DEFAULT 8")


def init_db() -> None:
    if usando_supabase():
        _asegurar_esquema_pg(obtener_esquema_activo())

    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS configuracion (
                clave TEXT PRIMARY KEY,
                valor TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jornada_bloques (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                orden INTEGER NOT NULL,
                tipo TEXT NOT NULL CHECK(tipo IN ('clase', 'recreo', 'almuerzo')),
                numero_bloque INTEGER,
                etiqueta TEXT NOT NULL,
                hora_inicio TEXT NOT NULL,
                hora_fin TEXT NOT NULL,
                es_manana INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS cursos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE,
                nivel_mineduc TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS bloqueo_curso (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                curso_id INTEGER NOT NULL,
                dia INTEGER NOT NULL,
                bloque INTEGER NOT NULL,
                UNIQUE(curso_id, dia, bloque),
                FOREIGN KEY (curso_id) REFERENCES cursos(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS asignaturas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE,
                prioridad_manana INTEGER NOT NULL DEFAULT 0,
                prefiere_bloque_doble INTEGER NOT NULL DEFAULT 0,
                preferencia_franja TEXT NOT NULL DEFAULT 'sin_preferencia',
                intensidad_franja INTEGER NOT NULL DEFAULT 2
            );

            CREATE TABLE IF NOT EXISTS profesores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE,
                especialidades TEXT NOT NULL DEFAULT '',
                horas_contrato INTEGER NOT NULL DEFAULT 44,
                horas_en_sala INTEGER NOT NULL DEFAULT 30,
                horas_no_lectivas INTEGER NOT NULL DEFAULT 14,
                max_horas_dia INTEGER NOT NULL DEFAULT 6
            );

            CREATE TABLE IF NOT EXISTS indisponibilidad_profesor (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profesor_id INTEGER NOT NULL,
                dia INTEGER NOT NULL,
                bloque INTEGER NOT NULL,
                UNIQUE(profesor_id, dia, bloque),
                FOREIGN KEY (profesor_id) REFERENCES profesores(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS profesor_cursos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profesor_id INTEGER NOT NULL,
                curso_id INTEGER NOT NULL,
                UNIQUE(profesor_id, curso_id),
                FOREIGN KEY (profesor_id) REFERENCES profesores(id) ON DELETE CASCADE,
                FOREIGN KEY (curso_id) REFERENCES cursos(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS jornada_profesor (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profesor_id INTEGER NOT NULL,
                dia INTEGER NOT NULL,
                asiste INTEGER NOT NULL DEFAULT 1,
                hora_llegada TEXT NOT NULL DEFAULT '08:00',
                hora_salida TEXT NOT NULL DEFAULT '15:20',
                UNIQUE(profesor_id, dia),
                FOREIGN KEY (profesor_id) REFERENCES profesores(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS carga_academica (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                curso_id INTEGER NOT NULL,
                asignatura_id INTEGER NOT NULL,
                profesor_id INTEGER NOT NULL,
                horas_semanales INTEGER NOT NULL,
                UNIQUE(curso_id, asignatura_id),
                FOREIGN KEY (curso_id) REFERENCES cursos(id) ON DELETE CASCADE,
                FOREIGN KEY (asignatura_id) REFERENCES asignaturas(id) ON DELETE CASCADE,
                FOREIGN KEY (profesor_id) REFERENCES profesores(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reglas_personalizadas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                texto_original TEXT NOT NULL,
                explicacion TEXT NOT NULL,
                tipo_regla TEXT NOT NULL,
                parametros_json TEXT NOT NULL,
                es_dura INTEGER NOT NULL DEFAULT 1,
                peso INTEGER NOT NULL DEFAULT 15,
                activa INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS electivos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE,
                horas_semanales INTEGER NOT NULL,
                preferencia_franja TEXT NOT NULL DEFAULT 'sin_preferencia',
                intensidad_franja INTEGER NOT NULL DEFAULT 2,
                prefiere_bloque_doble INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS electivo_cursos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                electivo_id INTEGER NOT NULL,
                curso_id INTEGER NOT NULL,
                UNIQUE(electivo_id, curso_id),
                FOREIGN KEY (electivo_id) REFERENCES electivos(id) ON DELETE CASCADE,
                FOREIGN KEY (curso_id) REFERENCES cursos(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS electivo_docentes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                electivo_id INTEGER NOT NULL,
                profesor_id INTEGER NOT NULL,
                etiqueta_seccion TEXT NOT NULL DEFAULT '',
                UNIQUE(electivo_id, profesor_id),
                FOREIGN KEY (electivo_id) REFERENCES electivos(id) ON DELETE CASCADE,
                FOREIGN KEY (profesor_id) REFERENCES profesores(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS horarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                curso_id INTEGER NOT NULL,
                asignatura_id INTEGER NOT NULL,
                profesor_id INTEGER NOT NULL,
                dia INTEGER NOT NULL,
                bloque INTEGER NOT NULL,
                FOREIGN KEY (curso_id) REFERENCES cursos(id) ON DELETE CASCADE,
                FOREIGN KEY (asignatura_id) REFERENCES asignaturas(id) ON DELETE CASCADE,
                FOREIGN KEY (profesor_id) REFERENCES profesores(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS horarios_electivos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                electivo_id INTEGER NOT NULL,
                dia INTEGER NOT NULL,
                bloque INTEGER NOT NULL,
                FOREIGN KEY (electivo_id) REFERENCES electivos(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reemplazos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                dia INTEGER NOT NULL,
                bloque INTEGER NOT NULL,
                curso_id INTEGER NOT NULL,
                asignatura_id INTEGER NOT NULL,
                profesor_ausente_id INTEGER NOT NULL,
                profesor_reemplazo_id INTEGER NOT NULL,
                motivo TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (curso_id) REFERENCES cursos(id) ON DELETE CASCADE,
                FOREIGN KEY (asignatura_id) REFERENCES asignaturas(id) ON DELETE CASCADE,
                FOREIGN KEY (profesor_ausente_id) REFERENCES profesores(id) ON DELETE CASCADE,
                FOREIGN KEY (profesor_reemplazo_id) REFERENCES profesores(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reemplazos_electivos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                dia INTEGER NOT NULL,
                bloque INTEGER NOT NULL,
                electivo_id INTEGER NOT NULL,
                profesor_ausente_id INTEGER NOT NULL,
                profesor_reemplazo_id INTEGER NOT NULL,
                motivo TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (electivo_id) REFERENCES electivos(id) ON DELETE CASCADE,
                FOREIGN KEY (profesor_ausente_id) REFERENCES profesores(id) ON DELETE CASCADE,
                FOREIGN KEY (profesor_reemplazo_id) REFERENCES profesores(id) ON DELETE CASCADE
            );
            """
        )
        _migrar_columnas_faltantes(conn)

        cnt_j = conn.execute("SELECT COUNT(*) FROM jornada_bloques").fetchone()[0]
        if cnt_j == 0:
            for row in JORNADA_DEFAULT:
                conn.execute(
                    """
                    INSERT INTO jornada_bloques (orden, tipo, numero_bloque, etiqueta, hora_inicio, hora_fin, es_manana)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )


def db_esta_vacia() -> bool:
    with get_connection() as conn:
        count = conn.execute("SELECT COUNT(*) FROM cursos").fetchone()[0]
        return count == 0


def limpiar_todo() -> None:
    with get_connection() as conn:
        conn.executescript(
            """
            DELETE FROM reemplazos_electivos;
            DELETE FROM reemplazos;
            DELETE FROM horarios_electivos;
            DELETE FROM horarios;
            DELETE FROM electivo_docentes;
            DELETE FROM electivo_cursos;
            DELETE FROM electivos;
            DELETE FROM reglas_personalizadas;
            DELETE FROM carga_academica;
            DELETE FROM profesor_cursos;
            DELETE FROM jornada_profesor;
            DELETE FROM indisponibilidad_profesor;
            DELETE FROM bloqueo_curso;
            DELETE FROM profesores;
            DELETE FROM asignaturas;
            DELETE FROM cursos;
            DELETE FROM jornada_bloques;
            """
        )
        for row in JORNADA_DEFAULT:
            conn.execute(
                """
                INSERT INTO jornada_bloques (orden, tipo, numero_bloque, etiqueta, hora_inicio, hora_fin, es_manana)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )


def cargar_datos_ejemplo() -> None:
    """Carga un colegio de ejemplo con asignaturas oficiales MINEDUC, jornada JEC con recreos y horas lectivas/no lectivas."""
    limpiar_todo()
    with get_connection() as conn:
        cursos_demo = [
            ("7° Básico A", "7° y 8° Básico (JEC - Decreto 169)"),
            ("8° Básico A", "7° y 8° Básico (JEC - Decreto 169)"),
            ("1° Medio A", "1° y 2° Medio (JEC - Decreto 1264)"),
            ("1° Medio B", "1° y 2° Medio (JEC - Decreto 1264)"),
        ]
        for nombre, nivel in cursos_demo:
            conn.execute(
                "INSERT INTO cursos (nombre, nivel_mineduc) VALUES (?, ?)", (nombre, nivel)
            )

        asigs_unicas = {}
        for nivel_key in [
            "7° y 8° Básico (JEC - Decreto 169)",
            "1° y 2° Medio (JEC - Decreto 1264)",
        ]:
            for nombre, _h, prio, doble in MALLAS_MINEDUC[nivel_key]["asignaturas"]:
                if nombre not in asigs_unicas:
                    franja = "temprano" if prio else (
                        "tarde" if "Talleres" in nombre or "Artes" in nombre else "sin_preferencia"
                    )
                    asigs_unicas[nombre] = (int(prio), int(doble), franja, 2)

        for nombre, (prio, doble, franja, intens) in asigs_unicas.items():
            conn.execute(
                """
                INSERT INTO asignaturas (
                    nombre, prioridad_manana, prefiere_bloque_doble, preferencia_franja, intensidad_franja
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (nombre, prio, doble, franja, intens),
            )

        profesores = [
            ("Camila Rojas", "Matemática", 44, 30, 14, 6),
            ("Diego Morales", "Matemática, Tecnología", 44, 30, 14, 6),
            ("Francisca Muñoz", "Lengua y Literatura, Orientación", 44, 30, 14, 6),
            ("Sebastián Díaz", "Historia, Geografía y Cs. Sociales, Orientación", 40, 26, 14, 6),
            ("Valentina Castro", "Ciencias Naturales, Ciencias Naturales (Biología), Ciencias Naturales (Química)", 44, 30, 14, 6),
            ("Rodrigo Peña", "Ciencias Naturales (Física), Tecnología", 30, 20, 10, 6),
            ("Javiera Herrera", "Inglés", 38, 25, 13, 6),
            ("Cristóbal Vega", "Educación Física y Salud, Libre Disposición / Talleres", 40, 26, 14, 6),
            ("Antonia Silva", "Artes Visuales y Música, Artes Visuales / Música, Religión", 38, 25, 13, 6),
        ]
        for p in profesores:
            conn.execute(
                """
                INSERT INTO profesores (nombre, especialidades, horas_contrato, horas_en_sala, horas_no_lectivas, max_horas_dia)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                p,
            )

        curso_ids = {r["nombre"]: r["id"] for r in conn.execute("SELECT id, nombre FROM cursos")}
        asig_ids = {r["nombre"]: r["id"] for r in conn.execute("SELECT id, nombre FROM asignaturas")}
        prof_ids = {r["nombre"]: r["id"] for r in conn.execute("SELECT id, nombre FROM profesores")}

        # Ejemplo: 7° y 8° Básico salen antes los viernes (bloques 8 y 9 bloqueados; bloque 7 es su almuerzo)
        for c_nom in ["7° Básico A", "8° Básico A"]:
            for b in [8, 9]:
                conn.execute(
                    "INSERT INTO bloqueo_curso (curso_id, dia, bloque) VALUES (?, ?, ?)",
                    (curso_ids[c_nom], 4, b),
                )

        # Turnos de almuerzo diferenciados (Básica B7 / Media B8) y 3 bloques post-clases docentes (B10-B12)
        conn.execute(
            "INSERT OR REPLACE INTO configuracion (clave, valor) VALUES ('bloques_extra_docente', '3')"
        )
        conn.execute(
            "INSERT OR REPLACE INTO configuracion (clave, valor) VALUES ('almuerzo_diferenciado', '1')"
        )
        conn.execute(
            "INSERT OR REPLACE INTO configuracion (clave, valor) VALUES ('almuerzo_basica_bloque', '7')"
        )
        conn.execute(
            "INSERT OR REPLACE INTO configuracion (clave, valor) VALUES ('almuerzo_media_bloque', '8')"
        )

        # Ejemplo jornada de llegada/salida por día (en bloques genéricos, incluyendo post-clases)
        for p_nom, pid in prof_ids.items():
            for d_idx in range(len(DIAS_SEMANA)):
                b_sal = 6 if (p_nom == "Camila Rojas" and d_idx == 4) else 11
                conn.execute(
                    """
                    INSERT INTO jornada_profesor (
                        profesor_id, dia, asiste, hora_llegada, hora_salida, bloque_llegada, bloque_salida
                    ) VALUES (?, ?, 1, '', '', 1, ?)
                    """,
                    (pid, d_idx, b_sal),
                )
                for b_extra in range(b_sal + 1, 13):
                    conn.execute(
                        "INSERT OR IGNORE INTO indisponibilidad_profesor (profesor_id, dia, bloque) VALUES (?, ?, ?)",
                        (pid, d_idx, b_extra),
                    )

        # Ejemplo cursos semi-asignados por docente (ej. Matemática Básica vs. Matemática Media)
        cursos_semi_ejemplo = {
            "Camila Rojas": ["7° Básico A", "8° Básico A"],
            "Diego Morales": ["1° Medio A", "1° Medio B"],
        }
        for p_nom, lista_c in cursos_semi_ejemplo.items():
            for c_nom in lista_c:
                conn.execute(
                    "INSERT INTO profesor_cursos (profesor_id, curso_id) VALUES (?, ?)",
                    (prof_ids[p_nom], curso_ids[c_nom]),
                )

        cargas = [
            # 7° Básico A (36 hrs sobre 38 bloques habilitados)
            ("7° Básico A", "Lengua y Literatura", "Francisca Muñoz", 6),
            ("7° Básico A", "Matemática", "Camila Rojas", 6),
            ("7° Básico A", "Inglés", "Javiera Herrera", 3),
            ("7° Básico A", "Historia, Geografía y Cs. Sociales", "Sebastián Díaz", 4),
            ("7° Básico A", "Ciencias Naturales", "Valentina Castro", 4),
            ("7° Básico A", "Artes Visuales y Música", "Antonia Silva", 3),
            ("7° Básico A", "Educación Física y Salud", "Cristóbal Vega", 2),
            ("7° Básico A", "Tecnología", "Rodrigo Peña", 1),
            ("7° Básico A", "Orientación", "Francisca Muñoz", 1),
            ("7° Básico A", "Religión", "Antonia Silva", 2),
            ("7° Básico A", "Libre Disposición / Talleres", "Cristóbal Vega", 4),
            # 8° Básico A (36 hrs)
            ("8° Básico A", "Lengua y Literatura", "Francisca Muñoz", 6),
            ("8° Básico A", "Matemática", "Camila Rojas", 6),
            ("8° Básico A", "Inglés", "Javiera Herrera", 3),
            ("8° Básico A", "Historia, Geografía y Cs. Sociales", "Sebastián Díaz", 4),
            ("8° Básico A", "Ciencias Naturales", "Valentina Castro", 4),
            ("8° Básico A", "Artes Visuales y Música", "Antonia Silva", 3),
            ("8° Básico A", "Educación Física y Salud", "Cristóbal Vega", 2),
            ("8° Básico A", "Tecnología", "Rodrigo Peña", 1),
            ("8° Básico A", "Orientación", "Sebastián Díaz", 1),
            ("8° Básico A", "Religión", "Antonia Silva", 2),
            ("8° Básico A", "Libre Disposición / Talleres", "Cristóbal Vega", 4),
            # 1° Medio A (38 hrs)
            ("1° Medio A", "Lengua y Literatura", "Francisca Muñoz", 6),
            ("1° Medio A", "Matemática", "Diego Morales", 7),
            ("1° Medio A", "Inglés", "Javiera Herrera", 4),
            ("1° Medio A", "Historia, Geografía y Cs. Sociales", "Sebastián Díaz", 4),
            ("1° Medio A", "Ciencias Naturales (Biología)", "Valentina Castro", 2),
            ("1° Medio A", "Ciencias Naturales (Física)", "Rodrigo Peña", 2),
            ("1° Medio A", "Ciencias Naturales (Química)", "Valentina Castro", 2),
            ("1° Medio A", "Artes Visuales / Música", "Antonia Silva", 2),
            ("1° Medio A", "Educación Física y Salud", "Cristóbal Vega", 2),
            ("1° Medio A", "Tecnología", "Diego Morales", 2),
            ("1° Medio A", "Orientación", "Sebastián Díaz", 1),
            ("1° Medio A", "Religión", "Antonia Silva", 2),
            # 1° Medio B (36 hrs + 2 hrs de Electivo compartido con 1° Medio A = 38 hrs)
            ("1° Medio B", "Lengua y Literatura", "Francisca Muñoz", 6),
            ("1° Medio B", "Matemática", "Diego Morales", 7),
            ("1° Medio B", "Inglés", "Javiera Herrera", 4),
            ("1° Medio B", "Historia, Geografía y Cs. Sociales", "Sebastián Díaz", 4),
            ("1° Medio B", "Ciencias Naturales (Biología)", "Valentina Castro", 2),
            ("1° Medio B", "Ciencias Naturales (Física)", "Rodrigo Peña", 2),
            ("1° Medio B", "Ciencias Naturales (Química)", "Valentina Castro", 2),
            ("1° Medio B", "Artes Visuales / Música", "Antonia Silva", 2),
            ("1° Medio B", "Educación Física y Salud", "Cristóbal Vega", 2),
            ("1° Medio B", "Tecnología", "Rodrigo Peña", 2),
            ("1° Medio B", "Orientación", "Francisca Muñoz", 1),
            ("1° Medio B", "Religión", "Antonia Silva", 2),
        ]
        for c_nom, a_nom, p_nom, horas in cargas:
            conn.execute(
                """
                INSERT INTO carga_academica (curso_id, asignatura_id, profesor_id, horas_semanales)
                VALUES (?, ?, ?, ?)
                """,
                (curso_ids[c_nom], asig_ids[a_nom], prof_ids[p_nom], horas),
            )

        # Ejemplo de electivo compartido: mezcla 1° Medio A y 1° Medio B en el mismo bloque con 2 docentes simultáneos
        cur_el = conn.execute(
            """
            INSERT INTO electivos (nombre, horas_semanales, preferencia_franja, intensidad_franja, prefiere_bloque_doble)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("Electivo / Talleres 1° Medio", 2, "tarde", 2, 1),
        )
        el_id = cur_el.lastrowid
        for c_nom in ["1° Medio A", "1° Medio B"]:
            conn.execute(
                "INSERT INTO electivo_cursos (electivo_id, curso_id) VALUES (?, ?)",
                (el_id, curso_ids[c_nom]),
            )
        for p_nom, seccion in [
            ("Cristóbal Vega", "Deportes y Vida Activa"),
            ("Antonia Silva", "Taller de Artes"),
        ]:
            conn.execute(
                "INSERT INTO electivo_docentes (electivo_id, profesor_id, etiqueta_seccion) VALUES (?, ?, ?)",
                (el_id, prof_ids[p_nom], seccion),
            )

        conn.execute(
            """
            INSERT INTO reglas_personalizadas (texto_original, explicacion, tipo_regla, parametros_json, es_dura, peso, activa)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Educación Física nunca justo después de almuerzo (bloque 7)",
                "Regla DURA: Educación Física y Salud no se asignará en el bloque 7 (post-almuerzo).",
                "asignatura_evitar_bloques",
                json.dumps({"asignatura": "Educación Física y Salud", "bloques": [7]}),
                1,
                15,
                1,
            ),
        )


# --- Jornada, bloques y recreos ---

def listar_jornada() -> List[Dict]:
    with get_connection() as conn:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM jornada_bloques ORDER BY orden ASC")
        ]


def guardar_jornada(items: List[Dict]) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM jornada_bloques")
        num_bloque = 0
        for idx, it in enumerate(items, start=1):
            tipo = it["tipo"]
            if tipo == "clase":
                num_bloque += 1
                nb = num_bloque
            else:
                nb = None
            hi = str(it.get("hora_inicio") or "").strip()
            hf = str(it.get("hora_fin") or "").strip()
            conn.execute(
                """
                INSERT INTO jornada_bloques (orden, tipo, numero_bloque, etiqueta, hora_inicio, hora_fin, es_manana)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    idx,
                    tipo,
                    nb,
                    str(it["etiqueta"]).strip(),
                    hi,
                    hf,
                    int(it.get("es_manana", 1)),
                ),
            )


def limpiar_horas_jornada() -> None:
    """Borra todas las horas reloj de la jornada para dejarla 100% genérica por bloques."""
    with get_connection() as conn:
        conn.execute("UPDATE jornada_bloques SET hora_inicio = '', hora_fin = ''")


def obtener_bloques_extra_docente() -> int:
    """Cantidad de bloques adicionales post-clases para docentes (trabajo no lectivo / salida más tarde)."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT valor FROM configuracion WHERE clave = 'bloques_extra_docente'"
        ).fetchone()
    if not row:
        return 3
    try:
        return max(0, min(10, int(row["valor"])))
    except Exception:
        return 3


def guardar_bloques_extra_docente(cantidad: int) -> None:
    val = max(0, min(10, int(cantidad)))
    with get_connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO configuracion (clave, valor) VALUES ('bloques_extra_docente', ?)",
            (str(val),),
        )


def obtener_config_almuerzos() -> Dict:
    """Devuelve la configuración de turnos de almuerzo diferenciados Básica vs Media."""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT clave, valor FROM configuracion WHERE clave IN ('almuerzo_diferenciado', 'almuerzo_basica_bloque', 'almuerzo_media_bloque')"
        ).fetchall()
    kv = {r["clave"]: r["valor"] for r in rows}
    activo = kv.get("almuerzo_diferenciado", "1") == "1"
    try:
        b_bas = int(kv.get("almuerzo_basica_bloque", "7"))
    except Exception:
        b_bas = 7
    try:
        b_med = int(kv.get("almuerzo_media_bloque", "8"))
    except Exception:
        b_med = 8
    return {"activo": activo, "bloque_basica": b_bas, "bloque_media": b_med}


def guardar_config_almuerzos(activo: bool, bloque_basica: int, bloque_media: int) -> None:
    with get_connection() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO configuracion (clave, valor) VALUES ('almuerzo_diferenciado', ?)",
            ("1" if activo else "0",),
        )
        conn.execute(
            "INSERT OR REPLACE INTO configuracion (clave, valor) VALUES ('almuerzo_basica_bloque', ?)",
            (str(int(bloque_basica)),),
        )
        conn.execute(
            "INSERT OR REPLACE INTO configuracion (clave, valor) VALUES ('almuerzo_media_bloque', ?)",
            (str(int(bloque_media)),),
        )


def aplicar_jornada_almuerzos_turnos() -> None:
    """Restablece la jornada a 9 bloques físicos (2-2-2-Alm-2 Básica / 2-2-3-Alm-1 Media) y activa los turnos."""
    with get_connection() as conn:
        conn.execute("DELETE FROM jornada_bloques")
        for row in JORNADA_DEFAULT:
            conn.execute(
                """
                INSERT INTO jornada_bloques (orden, tipo, numero_bloque, etiqueta, hora_inicio, hora_fin, es_manana)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )
    guardar_config_almuerzos(True, 7, 8)


def obtener_info_bloques_clase() -> Dict:
    jornada = listar_jornada()
    bloques = []
    horarios = {}
    bloques_manana = set()
    pares_sin_pausa = []

    prev_item = None
    for item in jornada:
        if item["tipo"] == "clase" and item["numero_bloque"] is not None:
            b = item["numero_bloque"]
            bloques.append(b)
            hi = str(item.get("hora_inicio") or "").strip()
            hf = str(item.get("hora_fin") or "").strip()
            horarios[b] = f"{hi} - {hf}" if (hi and hf) else (hi or hf)
            if item["es_manana"]:
                bloques_manana.add(b)
            if prev_item is not None and prev_item["tipo"] == "clase":
                pares_sin_pausa.append((prev_item["numero_bloque"], b))
        prev_item = item

    n_extra = obtener_bloques_extra_docente()
    max_b = max(bloques) if bloques else 0
    bloques_extra = [max_b + i for i in range(1, n_extra + 1)]
    bloques_todos_docente = bloques + bloques_extra
    cfg_alm = obtener_config_almuerzos()
    alm_activo = (
        bool(cfg_alm["activo"])
        and cfg_alm["bloque_basica"] in bloques
        and cfg_alm["bloque_media"] in bloques
        and cfg_alm["bloque_basica"] != cfg_alm["bloque_media"]
    )
    bloque_solo_media = max_b if (alm_activo and len(bloques) >= 10) else None

    return {
        "jornada": jornada,
        "bloques": bloques,
        "bloques_extra_docente": bloques_extra,
        "bloques_todos_docente": bloques_todos_docente,
        "num_bloques_extra_docente": n_extra,
        "almuerzo_diferenciado": alm_activo,
        "bloque_almuerzo_basica": cfg_alm["bloque_basica"] if alm_activo else None,
        "bloque_almuerzo_media": cfg_alm["bloque_media"] if alm_activo else None,
        "bloque_solo_media": bloque_solo_media,
        "horarios": horarios,
        "bloques_manana": bloques_manana,
        "pares_consecutivos_sin_pausa": pares_sin_pausa,
    }


def inferir_ciclo_curso(nombre: str, nivel_mineduc: str = "") -> str:
    """Infiere 'media' o 'basica' a partir del nombre y nivel MINEDUC del curso."""
    import re as _re
    import unicodedata as _ud

    txt = f"{nombre or ''} {nivel_mineduc or ''}".replace("°", " ").replace("º", " ")
    txt = _ud.normalize("NFKD", txt).encode("ascii", "ignore").decode("ascii").lower()
    if "medio" in txt or "media" in txt:
        return "media"
    nom_c = str(nombre or "").replace("°", "").replace("º", "").replace(" ", "").lower()
    if _re.match(r"^(i{1,3}|iv)[a-z]?$", nom_c):
        return "media"
    return "basica"


def obtener_ciclo_curso(curso: Dict) -> str:
    c_exp = (curso.get("ciclo") or "").strip().lower()
    if c_exp in ("basica", "media"):
        return c_exp
    return inferir_ciclo_curso(curso.get("nombre", ""), curso.get("nivel_mineduc", ""))


def obtener_bloque_almuerzo_curso(curso: Dict, info_jornada: Dict) -> Optional[int]:
    if not info_jornada.get("almuerzo_diferenciado"):
        return None
    ciclo = obtener_ciclo_curso(curso)
    return info_jornada.get("bloque_almuerzo_media") if ciclo == "media" else info_jornada.get("bloque_almuerzo_basica")


def actualizar_ciclo_curso(curso_id: int, ciclo: str) -> None:
    val = ciclo if ciclo in ("basica", "media") else ""
    with get_connection() as conn:
        conn.execute("UPDATE cursos SET ciclo = ? WHERE id = ?", (val, curso_id))


def obtener_bloqueos_efectivos_cursos(
    cursos: List[Dict], bloqueos_curso: List[Tuple[int, int, int]], info_jornada: Dict
) -> List[Tuple[int, int, int]]:
    """Combina los bloqueos manuales del curso con su bloque de almuerzo y el bloque exclusivo de Media (B10) para Básica."""
    res = set(bloqueos_curso)
    if info_jornada.get("almuerzo_diferenciado"):
        b_solo_media = info_jornada.get("bloque_solo_media")
        for c in cursos:
            ciclo = obtener_ciclo_curso(c)
            b_alm = obtener_bloque_almuerzo_curso(c, info_jornada)
            if b_alm is not None:
                for d_idx in range(len(DIAS_SEMANA)):
                    res.add((c["id"], d_idx, b_alm))
            if ciclo == "basica" and b_solo_media is not None:
                for d_idx in range(len(DIAS_SEMANA)):
                    res.add((c["id"], d_idx, b_solo_media))
    return sorted(res)


# --- Cursos y su matriz de bloques ---

def listar_cursos() -> List[Dict]:
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM cursos ORDER BY nombre")]


def crear_curso(nombre: str, nivel_mineduc: str = "") -> None:
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO cursos (nombre, nivel_mineduc) VALUES (?, ?)",
            (nombre.strip(), nivel_mineduc.strip()),
        )


def eliminar_curso(curso_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM cursos WHERE id = ?", (curso_id,))


def obtener_bloqueos_curso(curso_id: Optional[int] = None) -> List[Tuple[int, int, int]]:
    with get_connection() as conn:
        if curso_id is not None:
            rows = conn.execute(
                "SELECT curso_id, dia, bloque FROM bloqueo_curso WHERE curso_id = ?",
                (curso_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT curso_id, dia, bloque FROM bloqueo_curso").fetchall()
        return [(r["curso_id"], r["dia"], r["bloque"]) for r in rows]


def guardar_bloqueos_curso(curso_id: int, bloques_bloqueados: List[Tuple[int, int]]) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM bloqueo_curso WHERE curso_id = ?", (curso_id,))
        for dia, bloque in bloques_bloqueados:
            conn.execute(
                "INSERT INTO bloqueo_curso (curso_id, dia, bloque) VALUES (?, ?, ?)",
                (curso_id, dia, bloque),
            )


# --- Asignaturas con prioridad flexible (temprano/tarde + intensidad) ---

def listar_asignaturas() -> List[Dict]:
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM asignaturas ORDER BY nombre")]


def crear_asignatura(
    nombre: str,
    preferencia_franja: str = "sin_preferencia",
    intensidad_franja: int = 2,
    prefiere_bloque_doble: bool = True,
) -> None:
    prio_m = 1 if preferencia_franja == "temprano" else 0
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO asignaturas (
                nombre, prioridad_manana, prefiere_bloque_doble, preferencia_franja, intensidad_franja
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(nombre) DO UPDATE SET
                prioridad_manana = excluded.prioridad_manana,
                prefiere_bloque_doble = excluded.prefiere_bloque_doble,
                preferencia_franja = excluded.preferencia_franja,
                intensidad_franja = excluded.intensidad_franja
            """,
            (
                nombre.strip(),
                prio_m,
                int(prefiere_bloque_doble),
                preferencia_franja,
                int(intensidad_franja),
            ),
        )


def actualizar_asignatura(
    asignatura_id: int,
    preferencia_franja: str,
    intensidad_franja: int,
    prefiere_bloque_doble: bool,
) -> None:
    prio_m = 1 if preferencia_franja == "temprano" else 0
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE asignaturas
            SET prioridad_manana = ?, preferencia_franja = ?, intensidad_franja = ?, prefiere_bloque_doble = ?
            WHERE id = ?
            """,
            (
                prio_m,
                preferencia_franja,
                int(intensidad_franja),
                int(prefiere_bloque_doble),
                asignatura_id,
            ),
        )


def actualizar_asignaturas_masivo(actualizaciones: List[Tuple[int, str, int, bool]]) -> int:
    """Actualiza múltiples asignaturas en una sola transacción (mucho más rápido en Supabase)."""
    if not actualizaciones:
        return 0
    with get_connection() as conn:
        for asignatura_id, preferencia_franja, intensidad_franja, prefiere_bloque_doble in actualizaciones:
            prio_m = 1 if preferencia_franja == "temprano" else 0
            conn.execute(
                """
                UPDATE asignaturas
                SET prioridad_manana = ?, preferencia_franja = ?, intensidad_franja = ?, prefiere_bloque_doble = ?
                WHERE id = ?
                """,
                (
                    prio_m,
                    preferencia_franja,
                    int(intensidad_franja),
                    int(prefiere_bloque_doble),
                    int(asignatura_id),
                ),
            )
    return len(actualizaciones)


def eliminar_asignatura(asignatura_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM asignaturas WHERE id = ?", (asignatura_id,))


def importar_malla_mineduc_nivel(nivel_key: str) -> int:
    malla = MALLAS_MINEDUC.get(nivel_key)
    if not malla:
        return 0
    agregadas = 0
    with get_connection() as conn:
        for nombre, _horas, prio, doble in malla["asignaturas"]:
            franja = "temprano" if prio else "sin_preferencia"
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO asignaturas (
                    nombre, prioridad_manana, prefiere_bloque_doble, preferencia_franja, intensidad_franja
                ) VALUES (?, ?, ?, ?, 2)
                """,
                (nombre, int(prio), int(doble), franja),
            )
            if cur.rowcount > 0:
                agregadas += 1
    return agregadas


# --- Profesores ---

def listar_profesores() -> List[Dict]:
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM profesores ORDER BY nombre")]


def crear_profesor(
    nombre: str,
    especialidades: str,
    horas_contrato: int,
    horas_en_sala: int,
    horas_no_lectivas: int,
    max_horas_dia: int,
) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO profesores (
                nombre, especialidades, horas_contrato, horas_en_sala, horas_no_lectivas, max_horas_dia
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                nombre.strip(),
                especialidades.strip(),
                int(horas_contrato),
                int(horas_en_sala),
                int(horas_no_lectivas),
                int(max_horas_dia),
            ),
        )
        return int(cur.lastrowid)


def actualizar_profesor(
    profesor_id: int,
    especialidades: str,
    horas_contrato: int,
    horas_en_sala: int,
    horas_no_lectivas: int,
    max_horas_dia: int,
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE profesores
            SET especialidades = ?, horas_contrato = ?, horas_en_sala = ?, horas_no_lectivas = ?, max_horas_dia = ?
            WHERE id = ?
            """,
            (
                especialidades.strip(),
                int(horas_contrato),
                int(horas_en_sala),
                int(horas_no_lectivas),
                int(max_horas_dia),
                profesor_id,
            ),
        )


def eliminar_profesor(profesor_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM profesores WHERE id = ?", (profesor_id,))


def obtener_cursos_profesor(profesor_id: Optional[int] = None) -> Dict[int, List[int]]:
    """Devuelve {profesor_id: [curso_id, ...]} con los cursos semi-asignados/permitidos. Lista vacía = todos."""
    with get_connection() as conn:
        if profesor_id is not None:
            rows = conn.execute(
                "SELECT profesor_id, curso_id FROM profesor_cursos WHERE profesor_id = ?",
                (profesor_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT profesor_id, curso_id FROM profesor_cursos").fetchall()
    resultado: Dict[int, List[int]] = {}
    for r in rows:
        resultado.setdefault(r["profesor_id"], []).append(r["curso_id"])
    return resultado


def guardar_cursos_profesor(profesor_id: int, curso_ids: List[int]) -> None:
    """Guarda los cursos semi-asignados a un docente (lista vacía significa todos los cursos)."""
    with get_connection() as conn:
        conn.execute("DELETE FROM profesor_cursos WHERE profesor_id = ?", (profesor_id,))
        for cid in dict.fromkeys(int(c) for c in curso_ids):
            conn.execute(
                "INSERT INTO profesor_cursos (profesor_id, curso_id) VALUES (?, ?)",
                (profesor_id, cid),
            )


def obtener_indisponibilidades(profesor_id: Optional[int] = None) -> List[Tuple[int, int, int]]:
    with get_connection() as conn:
        if profesor_id is not None:
            rows = conn.execute(
                "SELECT profesor_id, dia, bloque FROM indisponibilidad_profesor WHERE profesor_id = ?",
                (profesor_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT profesor_id, dia, bloque FROM indisponibilidad_profesor"
            ).fetchall()
        return [(r["profesor_id"], r["dia"], r["bloque"]) for r in rows]


def guardar_indisponibilidades_profesor(profesor_id: int, bloques_bloqueados: List[Tuple[int, int]]) -> None:
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM indisponibilidad_profesor WHERE profesor_id = ?", (profesor_id,)
        )
        for dia, bloque in bloques_bloqueados:
            conn.execute(
                "INSERT INTO indisponibilidad_profesor (profesor_id, dia, bloque) VALUES (?, ?, ?)",
                (profesor_id, dia, bloque),
            )


def hhmm_a_minutos(hhmm: str) -> Optional[int]:
    try:
        partes = str(hhmm).strip().split(":")
        if len(partes) != 2:
            return None
        return int(partes[0]) * 60 + int(partes[1])
    except Exception:
        return None


def obtener_jornada_profesor(profesor_id: Optional[int] = None) -> Dict[int, Dict[int, Dict]]:
    with get_connection() as conn:
        if profesor_id is not None:
            rows = conn.execute(
                """
                SELECT profesor_id, dia, asiste, hora_llegada, hora_salida, bloque_llegada, bloque_salida
                FROM jornada_profesor WHERE profesor_id = ?
                """,
                (profesor_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT profesor_id, dia, asiste, hora_llegada, hora_salida, bloque_llegada, bloque_salida
                FROM jornada_profesor
                """
            ).fetchall()
    resultado: Dict[int, Dict[int, Dict]] = {}
    for r in rows:
        pid = r["profesor_id"]
        resultado.setdefault(pid, {})[r["dia"]] = {
            "asiste": bool(r["asiste"]),
            "hora_llegada": r["hora_llegada"] or "",
            "hora_salida": r["hora_salida"] or "",
            "bloque_llegada": int(r["bloque_llegada"]) if r["bloque_llegada"] is not None else 1,
            "bloque_salida": int(r["bloque_salida"]) if r["bloque_salida"] is not None else 8,
        }
    return resultado


def guardar_jornada_profesor(profesor_id: int, filas_dias: List[Dict]) -> None:
    with get_connection() as conn:
        for fila in filas_dias:
            conn.execute(
                """
                INSERT INTO jornada_profesor (
                    profesor_id, dia, asiste, hora_llegada, hora_salida, bloque_llegada, bloque_salida
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(profesor_id, dia) DO UPDATE SET
                    asiste = excluded.asiste,
                    hora_llegada = excluded.hora_llegada,
                    hora_salida = excluded.hora_salida,
                    bloque_llegada = excluded.bloque_llegada,
                    bloque_salida = excluded.bloque_salida
                """,
                (
                    profesor_id,
                    int(fila["dia"]),
                    int(bool(fila.get("asiste", True))),
                    str(fila.get("hora_llegada") or "").strip(),
                    str(fila.get("hora_salida") or "").strip(),
                    int(fila.get("bloque_llegada", 1)),
                    int(fila.get("bloque_salida", 8)),
                ),
            )


def aplicar_jornada_a_matriz_profesor(
    profesor_id: int, filas_dias: List[Dict], info_jornada: Dict
) -> int:
    """Guarda llegada/salida por bloque y bloquea automáticamente los bloques fuera de esa jornada (incluyendo post-clases)."""
    guardar_jornada_profesor(profesor_id, filas_dias)
    mapa_dias = {int(f["dia"]): f for f in filas_dias}
    bloques = info_jornada.get("bloques_todos_docente") or info_jornada.get("bloques", [])
    bloqueados = []
    for b in bloques:
        for d_idx in range(len(DIAS_SEMANA)):
            f = mapa_dias.get(d_idx)
            if not f:
                continue
            if not bool(f.get("asiste", True)):
                bloqueados.append((d_idx, b))
                continue
            b_lleg = int(f.get("bloque_llegada", min(bloques) if bloques else 1))
            b_sal = int(f.get("bloque_salida", max(bloques) if bloques else 8))
            if b < b_lleg or b > b_sal:
                bloqueados.append((d_idx, b))
    guardar_indisponibilidades_profesor(profesor_id, sorted(set(bloqueados)))
    return len(bloqueados)


# --- Carga académica por curso ---

def listar_carga_academica(curso_id: Optional[int] = None) -> List[Dict]:
    with get_connection() as conn:
        base_q = """
            SELECT
                ca.id,
                ca.curso_id,
                c.nombre AS curso_nombre,
                ca.asignatura_id,
                a.nombre AS asignatura_nombre,
                a.prioridad_manana,
                a.preferencia_franja,
                a.intensidad_franja,
                a.prefiere_bloque_doble,
                ca.profesor_id,
                p.nombre AS profesor_nombre,
                p.horas_en_sala,
                p.horas_no_lectivas,
                p.max_horas_dia,
                ca.horas_semanales
            FROM carga_academica ca
            JOIN cursos c ON c.id = ca.curso_id
            JOIN asignaturas a ON a.id = ca.asignatura_id
            JOIN profesores p ON p.id = ca.profesor_id
        """
        if curso_id is not None:
            rows = conn.execute(
                base_q + " WHERE ca.curso_id = ? ORDER BY a.nombre", (curso_id,)
            ).fetchall()
        else:
            rows = conn.execute(base_q + " ORDER BY c.nombre, a.nombre").fetchall()
        return [dict(r) for r in rows]


def guardar_carga_academica(curso_id: int, asignatura_id: int, profesor_id: int, horas_semanales: int) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO carga_academica (curso_id, asignatura_id, profesor_id, horas_semanales)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(curso_id, asignatura_id)
            DO UPDATE SET profesor_id = excluded.profesor_id, horas_semanales = excluded.horas_semanales
            """,
            (curso_id, asignatura_id, profesor_id, horas_semanales),
        )


def eliminar_carga_academica(carga_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM carga_academica WHERE id = ?", (carga_id,))


# --- Reglas personalizadas (IA o manuales) ---

def listar_reglas(solo_activas: bool = False) -> List[Dict]:
    with get_connection() as conn:
        query = "SELECT * FROM reglas_personalizadas"
        if solo_activas:
            query += " WHERE activa = 1"
        query += " ORDER BY id DESC"
        rows = conn.execute(query).fetchall()
        resultado = []
        for r in rows:
            d = dict(r)
            d["parametros"] = json.loads(d["parametros_json"])
            resultado.append(d)
        return resultado


def guardar_regla(
    texto_original: str,
    explicacion: str,
    tipo_regla: str,
    parametros: Dict,
    es_dura: bool = True,
    peso: int = 15,
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO reglas_personalizadas (
                texto_original, explicacion, tipo_regla, parametros_json, es_dura, peso, activa
            ) VALUES (?, ?, ?, ?, ?, ?, 1)
            """,
            (
                texto_original.strip(),
                explicacion.strip(),
                tipo_regla,
                json.dumps(parametros, ensure_ascii=False),
                int(es_dura),
                int(peso),
            ),
        )


def toggle_regla(regla_id: int, activa: bool) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE reglas_personalizadas SET activa = ? WHERE id = ?",
            (int(activa), regla_id),
        )


def eliminar_regla(regla_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM reglas_personalizadas WHERE id = ?", (regla_id,))


# --- Electivos / Bloques compartidos (cursos mezclados + múltiples docentes) ---

def listar_electivos() -> List[Dict]:
    with get_connection() as conn:
        electivos = [dict(r) for r in conn.execute("SELECT * FROM electivos ORDER BY nombre")]
        for el in electivos:
            eid = el["id"]
            el["cursos"] = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT ec.curso_id, c.nombre AS curso_nombre
                    FROM electivo_cursos ec
                    JOIN cursos c ON c.id = ec.curso_id
                    WHERE ec.electivo_id = ?
                    ORDER BY c.nombre
                    """,
                    (eid,),
                )
            ]
            el["docentes"] = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT
                        ed.profesor_id,
                        p.nombre AS profesor_nombre,
                        ed.etiqueta_seccion,
                        p.horas_en_sala,
                        p.horas_no_lectivas,
                        p.max_horas_dia
                    FROM electivo_docentes ed
                    JOIN profesores p ON p.id = ed.profesor_id
                    WHERE ed.electivo_id = ?
                    ORDER BY p.nombre
                    """,
                    (eid,),
                )
            ]
            el["curso_ids"] = [c["curso_id"] for c in el["cursos"]]
            el["profesor_ids"] = [d["profesor_id"] for d in el["docentes"]]
        return electivos


def crear_electivo(
    nombre: str,
    horas_semanales: int,
    curso_ids: List[int],
    docentes_con_seccion: List[Tuple[int, str]],
    preferencia_franja: str = "sin_preferencia",
    intensidad_franja: int = 2,
    prefiere_bloque_doble: bool = True,
) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO electivos (
                nombre, horas_semanales, preferencia_franja, intensidad_franja, prefiere_bloque_doble
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                nombre.strip(),
                int(horas_semanales),
                preferencia_franja,
                int(intensidad_franja),
                int(prefiere_bloque_doble),
            ),
        )
        eid = cur.lastrowid
        for cid in curso_ids:
            conn.execute(
                "INSERT OR IGNORE INTO electivo_cursos (electivo_id, curso_id) VALUES (?, ?)",
                (eid, int(cid)),
            )
        for pid, seccion in docentes_con_seccion:
            conn.execute(
                """
                INSERT OR REPLACE INTO electivo_docentes (electivo_id, profesor_id, etiqueta_seccion)
                VALUES (?, ?, ?)
                """,
                (eid, int(pid), (seccion or "").strip()),
            )
        return eid


def actualizar_electivo(
    electivo_id: int,
    nombre: str,
    horas_semanales: int,
    curso_ids: List[int],
    docentes_con_seccion: List[Tuple[int, str]],
    preferencia_franja: str,
    intensidad_franja: int,
    prefiere_bloque_doble: bool,
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE electivos
            SET nombre = ?, horas_semanales = ?, preferencia_franja = ?, intensidad_franja = ?, prefiere_bloque_doble = ?
            WHERE id = ?
            """,
            (
                nombre.strip(),
                int(horas_semanales),
                preferencia_franja,
                int(intensidad_franja),
                int(prefiere_bloque_doble),
                electivo_id,
            ),
        )
        conn.execute("DELETE FROM electivo_cursos WHERE electivo_id = ?", (electivo_id,))
        for cid in curso_ids:
            conn.execute(
                "INSERT OR IGNORE INTO electivo_cursos (electivo_id, curso_id) VALUES (?, ?)",
                (electivo_id, int(cid)),
            )
        conn.execute("DELETE FROM electivo_docentes WHERE electivo_id = ?", (electivo_id,))
        for pid, seccion in docentes_con_seccion:
            conn.execute(
                """
                INSERT OR REPLACE INTO electivo_docentes (electivo_id, profesor_id, etiqueta_seccion)
                VALUES (?, ?, ?)
                """,
                (electivo_id, int(pid), (seccion or "").strip()),
            )


def eliminar_electivo(electivo_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM electivos WHERE id = ?", (electivo_id,))


# --- Horarios y Reemplazos ---

def guardar_horario(entradas: List[Dict], entradas_electivos: Optional[List[Dict]] = None) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM horarios")
        conn.execute("DELETE FROM horarios_electivos")
        for e in entradas:
            conn.execute(
                """
                INSERT INTO horarios (curso_id, asignatura_id, profesor_id, dia, bloque)
                VALUES (?, ?, ?, ?, ?)
                """,
                (e["curso_id"], e["asignatura_id"], e["profesor_id"], e["dia"], e["bloque"]),
            )
        for ee in (entradas_electivos or []):
            conn.execute(
                """
                INSERT INTO horarios_electivos (electivo_id, dia, bloque)
                VALUES (?, ?, ?)
                """,
                (ee["electivo_id"], ee["dia"], ee["bloque"]),
            )


def obtener_horario() -> List[Dict]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT
                h.id,
                h.curso_id,
                c.nombre AS curso_nombre,
                h.asignatura_id,
                a.nombre AS asignatura_nombre,
                a.prioridad_manana,
                h.profesor_id,
                p.nombre AS profesor_nombre,
                h.dia,
                h.bloque
            FROM horarios h
            JOIN cursos c ON c.id = h.curso_id
            JOIN asignaturas a ON a.id = h.asignatura_id
            JOIN profesores p ON p.id = h.profesor_id
            ORDER BY h.dia, h.bloque, c.nombre
            """
        ).fetchall()
        return [dict(r) for r in rows]


def actualizar_celda_horario(
    curso_id: int,
    dia: int,
    bloque: int,
    asignatura_id: Optional[int],
    profesor_id: Optional[int],
) -> None:
    """Edita manualmente una celda (curso, día, bloque) del horario regular. Si asignatura_id es None, la vacía."""
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM horarios WHERE curso_id = ? AND dia = ? AND bloque = ?",
            (curso_id, dia, bloque),
        )
        if asignatura_id is not None and profesor_id is not None:
            conn.execute(
                """
                INSERT INTO horarios (curso_id, asignatura_id, profesor_id, dia, bloque)
                VALUES (?, ?, ?, ?, ?)
                """,
                (curso_id, asignatura_id, profesor_id, dia, bloque),
            )


def intercambiar_bloques_curso(
    curso_id: int, dia1: int, bloque1: int, dia2: int, bloque2: int
) -> None:
    """Intercambia el contenido regular de dos bloques dentro de un mismo curso."""
    with get_connection() as conn:
        r1 = conn.execute(
            "SELECT asignatura_id, profesor_id FROM horarios WHERE curso_id = ? AND dia = ? AND bloque = ?",
            (curso_id, dia1, bloque1),
        ).fetchone()
        r2 = conn.execute(
            "SELECT asignatura_id, profesor_id FROM horarios WHERE curso_id = ? AND dia = ? AND bloque = ?",
            (curso_id, dia2, bloque2),
        ).fetchone()
        conn.execute(
            "DELETE FROM horarios WHERE curso_id = ? AND ((dia = ? AND bloque = ?) OR (dia = ? AND bloque = ?))",
            (curso_id, dia1, bloque1, dia2, bloque2),
        )
        if r1 is not None:
            conn.execute(
                "INSERT INTO horarios (curso_id, asignatura_id, profesor_id, dia, bloque) VALUES (?, ?, ?, ?, ?)",
                (curso_id, r1["asignatura_id"], r1["profesor_id"], dia2, bloque2),
            )
        if r2 is not None:
            conn.execute(
                "INSERT INTO horarios (curso_id, asignatura_id, profesor_id, dia, bloque) VALUES (?, ?, ?, ?, ?)",
                (curso_id, r2["asignatura_id"], r2["profesor_id"], dia1, bloque1),
            )


def mover_bloque_electivo(
    electivo_id: int, dia_origen: int, bloque_origen: int, dia_destino: int, bloque_destino: int
) -> None:
    """Mueve un bloque de electivo compartido de (dia_origen, bloque_origen) a (dia_destino, bloque_destino)."""
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE horarios_electivos
            SET dia = ?, bloque = ?
            WHERE electivo_id = ? AND dia = ? AND bloque = ?
            """,
            (dia_destino, bloque_destino, electivo_id, dia_origen, bloque_origen),
        )


def obtener_horario_electivos() -> List[Dict]:
    electivos_map = {el["id"]: el for el in listar_electivos()}
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, electivo_id, dia, bloque
            FROM horarios_electivos
            ORDER BY dia, bloque, electivo_id
            """
        ).fetchall()
    resultado = []
    for r in rows:
        el = electivos_map.get(r["electivo_id"])
        if not el:
            continue
        resultado.append(
            {
                "id": r["id"],
                "electivo_id": r["electivo_id"],
                "electivo_nombre": el["nombre"],
                "dia": r["dia"],
                "bloque": r["bloque"],
                "cursos": el["cursos"],
                "docentes": el["docentes"],
                "curso_ids": el["curso_ids"],
                "profesor_ids": el["profesor_ids"],
            }
        )
    return resultado


def registrar_reemplazo(
    fecha: str,
    dia: int,
    bloque: int,
    curso_id: int,
    asignatura_id: int,
    profesor_ausente_id: int,
    profesor_reemplazo_id: int,
    motivo: str = "",
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO reemplazos (
                fecha, dia, bloque, curso_id, asignatura_id,
                profesor_ausente_id, profesor_reemplazo_id, motivo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fecha,
                dia,
                bloque,
                curso_id,
                asignatura_id,
                profesor_ausente_id,
                profesor_reemplazo_id,
                motivo.strip(),
            ),
        )


def registrar_reemplazo_electivo(
    fecha: str,
    dia: int,
    bloque: int,
    electivo_id: int,
    profesor_ausente_id: int,
    profesor_reemplazo_id: int,
    motivo: str = "",
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO reemplazos_electivos (
                fecha, dia, bloque, electivo_id,
                profesor_ausente_id, profesor_reemplazo_id, motivo
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fecha,
                dia,
                bloque,
                electivo_id,
                profesor_ausente_id,
                profesor_reemplazo_id,
                motivo.strip(),
            ),
        )


def listar_reemplazos() -> List[Dict]:
    with get_connection() as conn:
        regulares = [
            dict(r)
            for r in conn.execute(
                """
                SELECT
                    r.id,
                    r.fecha,
                    r.dia,
                    r.bloque,
                    c.nombre AS curso_nombre,
                    a.nombre AS asignatura_nombre,
                    pa.nombre AS profesor_ausente,
                    pr.nombre AS profesor_reemplazo,
                    r.motivo,
                    r.created_at
                FROM reemplazos r
                JOIN cursos c ON c.id = r.curso_id
                JOIN asignaturas a ON a.id = r.asignatura_id
                JOIN profesores pa ON pa.id = r.profesor_ausente_id
                JOIN profesores pr ON pr.id = r.profesor_reemplazo_id
                """
            ).fetchall()
        ]
        electivos_rep = [
            dict(r)
            for r in conn.execute(
                """
                SELECT
                    re.id,
                    re.fecha,
                    re.dia,
                    re.bloque,
                    'Electivo compartido' AS curso_nombre,
                    e.nombre AS asignatura_nombre,
                    pa.nombre AS profesor_ausente,
                    pr.nombre AS profesor_reemplazo,
                    re.motivo,
                    re.created_at
                FROM reemplazos_electivos re
                JOIN electivos e ON e.id = re.electivo_id
                JOIN profesores pa ON pa.id = re.profesor_ausente_id
                JOIN profesores pr ON pr.id = re.profesor_reemplazo_id
                """
            ).fetchall()
        ]
        todos = regulares + electivos_rep
        todos.sort(key=lambda x: x["created_at"] or "", reverse=True)
        return todos
