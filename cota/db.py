"""
Motor de base de datos, esquemas de tablas, sincronización con Google Sheets,
migraciones automáticas no destructivas y operaciones en cascada.
"""

import datetime
import hashlib
import json
import os
import re
import time
import uuid
import openpyxl
import pandas as pd
import streamlit as st
from cota.config import (
    BANCO_FASES_DEFAULT,
    ESPECIALIDADES_DEFAULT,
    FASES_CANONICAS,
    SOCIOS_DEFAULT,
    TIPOS_PROYECTO,
    UBICACIONES_DEFAULT,
    UNIDADES_MEDIDA,
    get_secret,
)
from cota.utils import to_bool, parse_date


# ==========================================
# ESQUEMAS DE TABLAS (SCHEMA DEFINITION)
# ==========================================
COLS_PROY = [
    'Nombre', 'Encargado', 'Ubicación', 'Estado', 'Inicio', 'Fin', 'Notas',
    'Color', 'Cliente', 'Presupuesto', 'Utilidades', 'GG_Presupuesto',
    'Archivado', 'Metodologia', 'Division', 'Tipo_Proyecto', 'Num_Pisos', 'Num_Sotanos',
    'Presupuesto_FFE', 'Honorarios_Diseno',
    'TC_Presupuesto', 'GG_Pct', 'Utilidades_Pct', 'Incluir_IGV',
    'Modo_GG', 'Monto_Fijo_GG', 'Modo_Utilidades', 'Monto_Fijo_Utilidades',
    'Link_Drive', 'Pagos_Semanales_JSON', 'Presupuesto_JSON'
]

COLS_TASKS = [
    'Proyecto', 'Partida', 'Orden', 'Codigo_Item', 'Tarea', 'Especialidad', 'Contratista',
    'Estado', 'Supervisado', 'Inicio', 'Fin', 'Causa_Cumplimiento', 'Culpa_Contratista',
    'Permitir_Cruce', 'Dependencia', 'Notas',
    'Moneda', 'Unidad', 'Metrado', 'Valor_Unitario', 'Presupuesto'
]

COLS_MAESTRO = ['ID_Contratista', 'Especialidad', 'Ubicación_Base', 'Notas']
COLS_HIST = ['ID_Contratista', 'Estado', 'Responsable']
COLS_GG = ['ID', 'Proyecto', 'Fecha', 'Responsable', 'Concepto', 'Tipo', 'Pagado', 'Monto', 'Notas', 'Origen_Ref']
COLS_TODO = ['ID', 'Proyecto', 'Categoria', 'Tarea', 'Responsable', 'Check']
COLS_PAGOS = ['ID', 'Proyecto', 'Partida', 'Contratista', 'Fecha', 'Monto', 'Tipo', 'Notas']
COLS_P_INFO = [
    'Proyecto', 'Nombre_Partida', 'Monto_Pactado', 'Nivel_Actual',
    'Contratista', 'Inicio', 'Fin', 'Estado', 'Etapa', 'Nivel_Inicio', 'Nivel_Fin'
]
COLS_INGRESOS = ['ID', 'Fecha', 'Proyecto', 'Socio', 'Categoria', 'Monto', 'Notas']

# Especificaciones FF&E y Materiales
COLS_MAT = [
    'ID', 'Proyecto', 'Ambiente', 'Categoria', 'Codigo_Ref', 'Material',
    'Cantidad', 'Unidad', 'Precio_Unit_Estimado', 'Costo_Estimado', 'Costo_Real',
    'Proveedor', 'Estado', 'Link_Ref', 'Notas'
]

# Etapas exclusivas de Gestión del Diseño (02. Diseño)
COLS_FASES = [
    'ID', 'Proyecto', 'Orden', 'Fase', 'Etapa', 'Inicio', 'Fin',
    'Estado', 'Avance_Pct', 'Cambios_Realizados', 'Fecha_Ultimo_Cambio',
    'Responsable', 'Aprobado_Cliente', 'Notas'
]

# Cobros e Hitos Financieros hacia el Cliente
COLS_COBROS = [
    'ID', 'Proyecto', 'Hito', 'Tipo', 'Monto_Pactado', 'Fecha_Vencimiento',
    'Monto_Cobrado', 'Fecha_Cobro', 'Estado', 'Notas'
]

# Punch List / Pendientes de Entrega
COLS_PUNCH = [
    'ID', 'Proyecto', 'Ambiente', 'Elemento', 'Descripcion',
    'Responsable', 'Prioridad', 'Estado', 'Fecha_Deteccion', 'Fecha_Solucion', 'Notas'
]

# Actas de Reunión (antes ICE Sessions)
COLS_ICE_SESIONES = [
    'ID_Sesion', 'Proyecto', 'Nombre_Sesion', 'Tipo_Reunion', 'Etapa',
    'Fecha_Prog', 'Fecha_Real', 'Hora', 'Organizador', 'Lider'
]
COLS_ICE_INVITADOS = ['ID_Sesion', 'Nombre', 'Empresa', 'Cargo', 'Asistencia']
COLS_ICE_ACUERDOS = ['ID_Sesion', 'Descripcion', 'Responsable', 'Acuerdo']

# Entregables de Diseño (Planos, Renders, 3D) y Registro de Cambios por Fecha
COLS_ENTREGABLES = [
    'ID', 'Proyecto', 'Especialidad', 'Nombre_Entregable', 'Revision',
    'Nro_Cambios', 'Fecha_Cambio', 'Detalle_Cambio',
    'Estado', 'Fecha_Limite', 'Responsable', 'Fase', 'Link'
]

COLS_OBSERVACIONES = [
    'ID', 'Proyecto', 'Nro_Observacion', 'Especialidad', 'Descripcion',
    'Estado', 'Fecha_Ingreso', 'Fecha_Subsanacion', 'Responsable', 'Tipo_Origen', 'Notas'
]

COLS_DOSSIER = ['ID', 'Proyecto', 'Especialidad', 'Documento', 'Estado', 'Responsable', 'Notas']
COLS_UNIDADES = ['ID', 'Proyecto', 'Unidad', 'Propietario', 'Estado', 'Fecha_Inspeccion', 'Fecha_Entrega', 'Detalle_Observaciones']


def get_proyectos_activos(df_proy):
    """Retorna un DataFrame con los proyectos no archivados, garantizando todas las columnas."""
    if df_proy is None or df_proy.empty:
        return pd.DataFrame(columns=COLS_PROY)
    mask = ~df_proy['Archivado'].apply(to_bool) if 'Archivado' in df_proy.columns else pd.Series(True, index=df_proy.index)
    res = df_proy[mask].copy()
    for col in COLS_PROY:
        if col not in res.columns:
            res[col] = ""
    return res


def get_proyectos_archivados(df_proy):
    """Retorna un DataFrame con los proyectos archivados, garantizando todas las columnas."""
    if df_proy is None or df_proy.empty:
        return pd.DataFrame(columns=COLS_PROY)
    mask = df_proy['Archivado'].apply(to_bool) if 'Archivado' in df_proy.columns else pd.Series(False, index=df_proy.index)
    res = df_proy[mask].copy()
    for col in COLS_PROY:
        if col not in res.columns:
            res[col] = ""
    return res


import io
import re


def _normalizar_supervisado(val):
    """Normaliza el campo Supervisado a 'Sí' o 'No'."""
    if val is True:
        return "Sí"
    if val is False or val is None or pd.isna(val):
        return "No"
    s = str(val).strip().lower()
    if s in ["sí", "si", "true", "1", "s", "yes"]:
        return "Sí"
    return "No"


def _normalizar_estado_diseno(val) -> str:
    """Normaliza cualquier estado de etapa o entregable de diseño al catálogo oficial STATUS_FASES."""
    s = str(val or "").strip()
    s_low = s.lower()
    if "aprob" in s_low or "completad" in s_low:
        return "🟢 Aprobado"
    if "revisi" in s_low:
        return "🔵 En revisión cliente"
    if "cambio" in s_low or "observ" in s_low or "correcci" in s_low:
        return "🟠 Con cambios / Observado"
    if "proceso" in s_low or "desarrollo" in s_low or "fabricaci" in s_low:
        return "🟡 En proceso"
    return "⚪ Pendiente"


def _es_fase_no_diseno(nom) -> bool:
    """Detecta fases de obra, cierre, FF&E o trámites que no pertenecen a 02. Gestión del Diseño."""
    s = str(nom or "").strip()
    if not s:
        return True
    return bool(
        re.search(
            r"ff&e|ffe|presupuesto\s*&\s*compras|ejecuci[oó]n|\bobra\b|montaje|partidas\s+y\s+tareas|cierre|entrega\s+final|observaciones|punch\s+list|licencias|supervisi[oó]n",
            s,
            re.IGNORECASE,
        )
    )


def _migrar_nombre_fase_diseno(nom) -> str:
    """Migra nombres antiguos de fases a la nomenclatura enfocada en Gestión del Diseño."""
    s = str(nom or "").strip()
    if re.search(r"concepto\s*&\s*moodboard", s, re.IGNORECASE):
        return "02. Moodboard & Concepto"
    if re.search(r"anteproyecto\s*/\s*distribuci[oó]n", s, re.IGNORECASE):
        return "03. Plano Preliminar / Distribución"
    if re.search(r"desarrollo\s+de\s+dise[ñn]o\s*&\s*3d", s, re.IGNORECASE):
        return "04. Modelado 3D Volumétrico"
    if re.search(r"expediente\s+t[eé]cnico\s*&\s*planos", s, re.IGNORECASE):
        return "06. Planos de Detalle & Mobiliario"
    return s



def _get_local_excel_path():
    """Retorna la ruta al archivo Excel de base de datos en Drive, directorio del proyecto o nube."""
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidatos = [
        r"G:\My Drive\Cota App\BD_COTA_APP_PRUEBAS.xlsx",
        os.path.join(repo_root, "BD_COTA_APP_PRUEBAS.xlsx"),
        r"D:\cota-app\BD_COTA_APP_PRUEBAS.xlsx",
    ]
    for c in candidatos:
        if os.path.exists(c):
            return c
    return candidatos[1]


def _extraer_file_id(sheet_url: str) -> str:
    """Extrae el ID del documento de un enlace de Google Sheets o Google Drive."""
    if not sheet_url:
        return ""
    m = re.search(r"/d/([a-zA-Z0-9-_]+)", str(sheet_url))
    if m:
        return m.group(1)
    m2 = re.search(r"[?&]id=([a-zA-Z0-9-_]+)", str(sheet_url))
    return m2.group(1) if m2 else ""


def _obtener_sesion_google():
    """Construye una sesión autenticada de Google (Drive + Sheets) usando la Service Account de st.secrets."""
    try:
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession

        conn_secrets = get_secret("connections", {})
        gsheets_secrets = conn_secrets.get("gsheets", {}) if hasattr(conn_secrets, "get") else {}
        if not hasattr(gsheets_secrets, "get"):
            return None

        sa_info = dict(gsheets_secrets)
        if "private_key" not in sa_info:
            return None

        scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ]
        creds = Credentials.from_service_account_info(sa_info, scopes=scopes)
        return AuthorizedSession(creds)
    except Exception:
        return None


def _descargar_workbook_nube(sheet_url: str):
    """
    Descarga el archivo completo desde Google Drive/Sheets en una sola petición.
    Soporta tanto archivos .XLSX subidos a Google Drive como Hojas de Cálculo nativas de Google.
    """
    if "_cloud_xlsx_bytes" in st.session_state and st.session_state._cloud_xlsx_bytes:
        return st.session_state._cloud_xlsx_bytes
    if st.session_state.get("_cloud_xlsx_tried", False):
        return None

    st.session_state._cloud_xlsx_tried = True
    file_id = _extraer_file_id(sheet_url)
    if not file_id:
        return None

    session = _obtener_sesion_google()
    if session is None:
        return None

    urls_intento = [
        f"https://www.googleapis.com/drive/v3/files/{file_id}?alt=media&supportsAllDrives=true",
        f"https://www.googleapis.com/drive/v3/files/{file_id}/export?mimeType=application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=xlsx",
    ]

    for url in urls_intento:
        try:
            resp = session.get(url, timeout=12)
            if resp.status_code == 200 and resp.content and resp.content[:2] == b"PK":
                st.session_state._cloud_xlsx_bytes = resp.content
                return resp.content
        except Exception:
            continue

    return None


def _guardar_hoja_excel(file_path, sheet_name, df):
    """Guarda o actualiza una pestaña en el archivo Excel local/Drive."""
    try:
        dir_p = os.path.dirname(file_path)
        if not os.path.exists(dir_p):
            return False
        if not os.path.exists(file_path):
            with pd.ExcelWriter(file_path, engine='openpyxl') as writer:
                df.to_excel(writer, sheet_name=sheet_name, index=False)
            return True
        wb = openpyxl.load_workbook(file_path)
        if sheet_name in wb.sheetnames:
            del wb[sheet_name]
        wb.save(file_path)
        with pd.ExcelWriter(file_path, engine='openpyxl', mode='a', if_sheet_exists='replace') as writer:
            df.to_excel(writer, sheet_name=sheet_name, index=False)
        return True
    except Exception:
        return False


def inicializar_conexion_gsheets():
    """Inicializa la conexión con Google Sheets si está disponible en st.secrets con Service Account."""
    try:
        from streamlit_gsheets import GSheetsConnection
        sheet_url = get_secret("GSHEETS_URL", "")
        conn_secrets = get_secret("connections", {})
        gsheets_secrets = conn_secrets.get("gsheets", {}) if hasattr(conn_secrets, "get") else {}
        if not sheet_url and hasattr(gsheets_secrets, "get"):
            sheet_url = str(gsheets_secrets.get("spreadsheet", "")).strip()
        if not sheet_url and hasattr(gsheets_secrets, "get"):
            sheet_url = str(gsheets_secrets.get("url", "")).strip()
        has_sa = hasattr(gsheets_secrets, "get") and (
            gsheets_secrets.get("type") == "service_account" or "private_key" in gsheets_secrets
        )

        if sheet_url and has_sa:
            conn = st.connection("gsheets", type=GSheetsConnection)
            return conn, sheet_url, True
        return None, sheet_url, False
    except Exception:
        return None, "", False


def cargar_tabla(conn, sheet_url, nube_ok, pestaña, columnas):
    """Carga una pestaña desde Google Drive (.XLSX o Google Sheet) o desde el respaldo local con sanitización."""
    if 'original_tables' not in st.session_state:
        st.session_state.original_tables = {}

    df = None

    # 1. Intentar desde workbook descargado de Google Drive / Sheets (soporta .XLSX nativo en Drive y Google Sheets)
    if nube_ok and sheet_url:
        cloud_bytes = _descargar_workbook_nube(sheet_url)
        if cloud_bytes:
            try:
                df = pd.read_excel(io.BytesIO(cloud_bytes), sheet_name=pestaña)
            except Exception:
                df = None

    # 2. Si no hubo bytes de Drive, intentar conector directo de Google Sheets
    if df is None and nube_ok and sheet_url and conn is not None and not st.session_state.get("_gsheets_direct_failed", False):
        try:
            df = conn.read(spreadsheet=sheet_url, worksheet=pestaña, ttl=300)
        except Exception:
            st.session_state._gsheets_direct_failed = True
            df = None

    # 3. Carga desde Excel (Google Drive montado o Respaldo en Repositorio BD_COTA_APP_PRUEBAS.xlsx)
    if df is None:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        candidatos_excel = list(dict.fromkeys([
            os.path.join(repo_root, "BD_COTA_APP_PRUEBAS.xlsx"),
            r"D:\cota-app\BD_COTA_APP_PRUEBAS.xlsx",
            r"G:\My Drive\Cota App\BD_COTA_APP_PRUEBAS.xlsx",
        ]))
        for excel_path in candidatos_excel:
            if excel_path and os.path.exists(excel_path):
                try:
                    df = pd.read_excel(excel_path, sheet_name=pestaña)
                    if df is not None:
                        break
                except Exception:
                    df = None

    if df is None:
        df = pd.DataFrame(columns=columnas)
        st.session_state.original_tables[pestaña] = df.copy()
        return df

    # Migración y retrocompatibilidad para materiales / FF&E
    if pestaña == 'materiales':
        if 'Ppto_Estimado' in df.columns and 'Costo_Estimado' not in df.columns:
            df['Costo_Estimado'] = df['Ppto_Estimado']
        if 'Ppto_Real' in df.columns and 'Costo_Real' not in df.columns:
            df['Costo_Real'] = df['Ppto_Real']
        if 'Estado' in df.columns:
            df['Estado'] = df['Estado'].replace({
                'No Comprado': '⚪ Propuesto',
                'Comprado': '🟢 Instalado / Recibido',
                '🔴 No Comprado': '⚪ Propuesto',
                '🟢 Comprado': '🟢 Instalado / Recibido'
            })

    # Asegurar que todas las columnas esperadas existan con valores y dtypes seguros
    bool_cols_set = {'Archivado', 'Check', 'Aprobado_Cliente', 'Culpa_Contratista', 'Permitir_Cruce', 'Incluir_IGV'}
    float_cols_set = {
        'Presupuesto', 'Utilidades', 'GG_Presupuesto', 'Presupuesto_FFE', 'Honorarios_Diseno',
        'Costo_Estimado', 'Costo_Real', 'Precio_Unit_Estimado', 'Monto_Pactado', 'Monto_Cobrado', 'Monto',
        'Metrado', 'Valor_Unitario', 'TC_Presupuesto', 'GG_Pct', 'Utilidades_Pct'
    }
    int_cols_set = {'Orden', 'Num_Pisos', 'Num_Sotanos', 'Avance_Pct', 'Cambios_Realizados', 'Nro_Cambios'}

    for col in columnas:
        if col not in df.columns:
            if col in bool_cols_set:
                df[col] = False
            elif col in float_cols_set:
                if col == 'TC_Presupuesto':
                    df[col] = 3.42
                elif col == 'GG_Pct':
                    df[col] = 2.0
                elif col == 'Utilidades_Pct':
                    df[col] = 15.0
                else:
                    df[col] = 0.0
            elif col == 'Moneda' and pestaña == 'tasks':
                df[col] = "Soles"
            elif col == 'Supervisado' and pestaña == 'tasks':
                df[col] = "No"
            elif col in int_cols_set:
                df[col] = 0
            elif col == 'Division':
                df[col] = "General"
            elif col == 'Ambiente':
                df[col] = "General / Toda la casa"
            elif col == 'Categoria' and pestaña == 'materiales':
                df[col] = "Mobiliario Suelto"
            elif col == 'Estado' and pestaña == 'materiales':
                df[col] = "⚪ Propuesto"
            elif col == 'Estado' and pestaña == 'fases':
                df[col] = "⚪ Pendiente"
            elif col == 'Estado' and pestaña == 'entregables_planos':
                df[col] = "🟡 En proceso"
            elif col == 'Estado' and pestaña == 'cobros':
                df[col] = "🟡 Pendiente"
            elif col == 'Estado' and pestaña == 'pendientes_entrega':
                df[col] = "🔴 Pendiente"
            elif col == 'Prioridad' and pestaña == 'pendientes_entrega':
                df[col] = "Media"
            elif col == 'Tipo_Reunion':
                df[col] = "Con Cliente"
            else:
                df[col] = ""

        # Garantizar dtype compatible en pandas 2.x para evitar LossySetitemError / TypeError al usar .at[]
        if col in bool_cols_set:
            df[col] = df[col].apply(to_bool).astype(bool)
        elif col in float_cols_set:
            default_f = 3.42 if col == 'TC_Presupuesto' else (2.0 if col == 'GG_Pct' else (15.0 if col == 'Utilidades_Pct' else 0.0))
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(default_f).astype(float)
        elif col in int_cols_set:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0).astype(int)
        else:
            df[col] = df[col].fillna("").astype(str).replace({"nan": "", "None": "", "<NA>": ""}).astype(object)

    # Normalizar Supervisado en tareas
    if pestaña == 'tasks':
        if 'Supervisado' not in df.columns:
            df['Supervisado'] = "No"
        else:
            df['Supervisado'] = df['Supervisado'].apply(_normalizar_supervisado).astype(object)

    if pestaña == 'proyectos':
        for c_extra in ['Link_Drive', 'Pagos_Semanales_JSON', 'Presupuesto_JSON']:
            if c_extra not in df.columns:
                df[c_extra] = ""
            df[c_extra] = df[c_extra].fillna("").astype(str).replace({"nan": "", "None": "", "<NA>": ""}).astype(object)

    if pestaña == 'fases':
        mask_no_diseno = df['Fase'].apply(_es_fase_no_diseno)
        if mask_no_diseno.any():
            df = df[~mask_no_diseno].copy()
        df['Fase'] = df['Fase'].apply(_migrar_nombre_fase_diseno)
        df['Estado'] = df['Estado'].apply(_normalizar_estado_diseno)

    if pestaña == 'entregables_planos' and not df.empty:
        df['Estado'] = df['Estado'].apply(_normalizar_estado_diseno)
        for i_e, r_e in df.iterrows():
            if int(r_e.get('Nro_Cambios', 0) or 0) == 0:
                m_rev = re.search(r'(\d+)', str(r_e.get('Revision', '')))
                if m_rev:
                    df.at[i_e, 'Nro_Cambios'] = int(m_rev.group(1))
            if not str(r_e.get('Fecha_Cambio', '')).strip() and str(r_e.get('Fecha_Limite', '')).strip():
                df.at[i_e, 'Fecha_Cambio'] = str(r_e.get('Fecha_Limite', '')).strip()

    if pestaña == 'gg_log':
        seen_gg_ids = set()
        for i_g, r_g in df.iterrows():
            raw_m = float(pd.to_numeric(r_g.get('Monto', 0.0), errors='coerce') or 0.0)
            raw_t = str(r_g.get('Tipo', '') or '').strip().lower()
            if 'neteo' in raw_t or 'liquid' in raw_t or 'transf' in raw_t:
                t_norm = 'Neteo (Cobro)' if ('cobro' in raw_t or 'recib' in raw_t or '+' in raw_t) else 'Neteo (Pago)'
            elif 'ingr' in raw_t or 'depos' in raw_t or 'abon' in raw_t or raw_t == '+':
                t_norm = 'Ingreso'
            else:
                t_norm = 'Gasto'
            df.at[i_g, 'Tipo'] = t_norm
            df.at[i_g, 'Monto'] = round(abs(raw_m), 2)

            raw_pag = str(r_g.get('Pagado', '') or '').strip().lower()
            if raw_pag in ('no', 'false', '0', 'n', 'pendiente', 'por pagar', '🟡 no', '⏳ no'):
                df.at[i_g, 'Pagado'] = 'NO'
            else:
                df.at[i_g, 'Pagado'] = 'SI'

            d_g = parse_date(r_g.get('Fecha', ''))
            df.at[i_g, 'Fecha'] = d_g.strftime('%Y-%m-%d') if d_g is not None else ''

            id_g = str(r_g.get('ID', '') or '').strip()
            if not id_g or id_g in seen_gg_ids:
                seed_g = "|".join([
                    str(i_g),
                    str(r_g.get('Proyecto', '') or '').strip(),
                    df.at[i_g, 'Fecha'],
                    str(r_g.get('Responsable', '') or '').strip(),
                    str(r_g.get('Concepto', '') or '').strip(),
                    f"{df.at[i_g, 'Monto']:.2f}",
                ])
                id_g = f"GG_LEG_{i_g + 1:04d}_{hashlib.md5(seed_g.encode('utf-8')).hexdigest()[:8]}"
                while id_g in seen_gg_ids:
                    id_g = f"{id_g}_{len(seen_gg_ids)}"
            seen_gg_ids.add(id_g)
            df.at[i_g, 'ID'] = id_g
        df = df[COLS_GG].reset_index(drop=True)

    st.session_state.original_tables[pestaña] = df.copy()
    return df


def guardar_tabla(conn, sheet_url, nube_ok, df, pestaña):
    """Guarda una tabla a Google Sheets / Google Drive (.XLSX) y a Excel local con validaciones de integridad."""
    # Protección contra borrado accidental de tablas críticas
    if pestaña in ['proyectos', 'tasks', 'maestro'] and (df is None or len(df) == 0):
        st.error(f"Guardado cancelado para '{pestaña}': Intento de sobreescribir con 0 filas.")
        return False

    original_df = st.session_state.get('original_tables', {}).get(pestaña)
    if original_df is not None and original_df.equals(df):
        return True

    # 1. Actualizar siempre el archivo Excel local / respaldo
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rutas_excel = list(dict.fromkeys([
        r"G:\My Drive\Cota App\BD_COTA_APP_PRUEBAS.xlsx",
        os.path.join(repo_root, "BD_COTA_APP_PRUEBAS.xlsx"),
        r"D:\cota-app\BD_COTA_APP_PRUEBAS.xlsx",
    ]))
    local_saved_path = None
    for p in rutas_excel:
        if _guardar_hoja_excel(p, pestaña, df) and local_saved_path is None:
            local_saved_path = p

    # 2. Si hay conexión en nube (Google Sheets nativo o archivo .XLSX en Google Drive)
    if nube_ok and sheet_url:
        guardado_nube = False
        if conn is not None:
            try:
                conn.update(spreadsheet=sheet_url, worksheet=pestaña, data=df)
                guardado_nube = True
            except Exception:
                try:
                    import gspread
                    client = conn.client._client
                    spreadsheet = client.open_by_url(sheet_url)
                    try:
                        spreadsheet.worksheet(pestaña)
                    except gspread.exceptions.WorksheetNotFound:
                        spreadsheet.add_worksheet(title=pestaña, rows="100", cols="25")
                    conn.update(spreadsheet=sheet_url, worksheet=pestaña, data=df)
                    guardado_nube = True
                except Exception:
                    guardado_nube = False

        # Si el archivo en Google Drive es un .XLSX (con etiqueta .XLSX), actualizar vía Google Drive API
        if not guardado_nube and local_saved_path and os.path.exists(local_saved_path):
            file_id = _extraer_file_id(sheet_url)
            session = _obtener_sesion_google()
            if file_id and session is not None:
                try:
                    with open(local_saved_path, "rb") as f_xlsx:
                        xlsx_bytes = f_xlsx.read()
                    up_url = f"https://www.googleapis.com/upload/drive/v3/files/{file_id}?uploadType=media&supportsAllDrives=true"
                    resp = session.patch(
                        up_url,
                        data=xlsx_bytes,
                        headers={"Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
                        timeout=20,
                    )
                    if resp.status_code in (200, 201):
                        st.session_state._cloud_xlsx_bytes = xlsx_bytes
                        guardado_nube = True
                except Exception:
                    pass

    if 'original_tables' in st.session_state:
        st.session_state.original_tables[pestaña] = df.copy()
    st.cache_data.clear()
    return True


def obtener_banco_fases() -> list[dict]:
    """
    Retorna el catálogo del Banco de Etapas de Diseño del estudio, combinando las etapas predeterminadas
    con cualquier etapa de diseño personalizada creada o existente en los proyectos.
    """
    if "banco_fases" not in st.session_state or not st.session_state.banco_fases:
        st.session_state.banco_fases = [dict(f) for f in BANCO_FASES_DEFAULT]

    # Eliminar cualquier fase residual que no sea de diseño (obra, FF&E, cierre, observaciones, etc.)
    cleaned_banco = []
    seen_names = set()
    for f in st.session_state.banco_fases:
        nom_raw = str(f.get("Fase", "")).strip()
        if not nom_raw or _es_fase_no_diseno(nom_raw):
            continue
        nom_mig = _migrar_nombre_fase_diseno(nom_raw)
        if nom_mig not in seen_names:
            f_copy = dict(f)
            f_copy["Fase"] = nom_mig
            cleaned_banco.append(f_copy)
            seen_names.add(nom_mig)

    # Asegurar que las etapas por defecto de BANCO_FASES_DEFAULT estén presentes
    for bf in BANCO_FASES_DEFAULT:
        if bf["Fase"] not in seen_names:
            cleaned_banco.append(dict(bf))
            seen_names.add(bf["Fase"])

    st.session_state.banco_fases = cleaned_banco
    nombres_en_banco = {f["Fase"] for f in st.session_state.banco_fases}

    # Incorporar etapas personalizadas de diseño que ya existan en la tabla fases de la BD
    if "fases" in st.session_state and isinstance(st.session_state.fases, pd.DataFrame) and not st.session_state.fases.empty:
        for _, r in st.session_state.fases.iterrows():
            f_nom = _migrar_nombre_fase_diseno(str(r.get("Fase", "")).strip())
            if f_nom and not _es_fase_no_diseno(f_nom) and f_nom not in nombres_en_banco:
                orden_max = max((item.get("Orden", 0) for item in st.session_state.banco_fases), default=0) + 1
                st.session_state.banco_fases.append({
                    "Orden": int(r.get("Orden", orden_max) or orden_max),
                    "Fase": f_nom,
                    "Etapa": str(r.get("Etapa", "Planos") or "Planos"),
                    "Dias": 10,
                    "Por_Defecto": False,
                })
                nombres_en_banco.add(f_nom)

    return sorted(st.session_state.banco_fases, key=lambda x: x.get("Orden", 99))


def agregar_fase_banco(nombre_fase: str, etapa: str = "Planos", dias: int = 10, por_defecto: bool = False) -> dict:
    """Agrega una nueva etapa de diseño al Banco de Etapas de Diseño del estudio si no existe."""
    banco = obtener_banco_fases()
    limpio = str(nombre_fase).strip()
    for f in banco:
        if f["Fase"].lower() == limpio.lower():
            return f
    nuevo_orden = max((f.get("Orden", 0) for f in banco), default=0) + 1
    nueva = {
        "Orden": nuevo_orden,
        "Fase": limpio,
        "Etapa": etapa,
        "Dias": max(1, int(dias)),
        "Por_Defecto": por_defecto,
    }
    st.session_state.banco_fases.append(nueva)
    return nueva


def sembrar_fases_default(nombre_proyecto, fecha_inicio=None, fases_seleccionadas=None):
    """
    Crea los entregables / etapas de Gestión del Diseño para un proyecto.
    No planifica hitos ni fechas de cronograma (Inicio/Fin vacíos); se gestiona por estado y aprobaciones.
    Si `fases_seleccionadas` es None, siembra las etapas canónicas de diseño por defecto.
    Si se pasa una lista de nombres de etapas, siembra únicamente las activadas.
    """
    _ = fecha_inicio  # Se conserva el parámetro por compatibilidad con llamadas previas
    rows = []

    if fases_seleccionadas is None:
        plantilla = FASES_CANONICAS
    else:
        banco = obtener_banco_fases()
        mapa_banco = {f["Fase"]: f for f in banco}
        plantilla = []
        for idx_f, item in enumerate(fases_seleccionadas, start=1):
            if isinstance(item, dict):
                plantilla.append(item)
            elif str(item) in mapa_banco:
                plantilla.append(mapa_banco[str(item)])
            else:
                plantilla.append({"Orden": idx_f, "Fase": str(item), "Etapa": "Planos"})

    for idx_ord, f in enumerate(plantilla, start=1):
        rows.append({
            'ID': f"FASE_{int(time.time())}_{uuid.uuid4().hex[:6]}",
            'Proyecto': nombre_proyecto,
            'Orden': f.get('Orden', idx_ord) if fases_seleccionadas is None else idx_ord,
            'Fase': f['Fase'],
            'Etapa': f.get('Etapa', 'Planos'),
            'Inicio': '',
            'Fin': '',
            'Estado': '⚪ Pendiente',
            'Avance_Pct': 0,
            'Cambios_Realizados': 0,
            'Fecha_Ultimo_Cambio': '',
            'Responsable': '',
            'Aprobado_Cliente': False,
            'Notas': ''
        })

    return pd.DataFrame(rows, columns=COLS_FASES) if rows else pd.DataFrame(columns=COLS_FASES)


def sincronizar_fases_proyecto(nombre_proyecto: str, fases_activas_nombres: list[str], fecha_inicio=None):
    """
    Activa o desactiva etapas/entregables de diseño para un proyecto según el Banco de Diseño.
    Conserva intactos los datos (estado, avance, cambios, aprobaciones, notas) de las etapas ya activas
    sin planificar hitos con fechas.
    """
    _ = fecha_inicio  # Se conserva el parámetro por compatibilidad con llamadas previas
    if 'fases' not in st.session_state or not isinstance(st.session_state.fases, pd.DataFrame):
        st.session_state.fases = pd.DataFrame(columns=COLS_FASES)

    df_all = st.session_state.fases
    df_otros = df_all[df_all['Proyecto'] != nombre_proyecto].copy()
    df_proy = df_all[df_all['Proyecto'] == nombre_proyecto].copy()

    banco = obtener_banco_fases()
    mapa_banco = {f["Fase"]: f for f in banco}
    orden_banco = {f["Fase"]: idx for idx, f in enumerate(banco, start=1)}

    nuevas_filas_proy = []
    # Ordenar las etapas seleccionadas según su orden en el banco
    fases_ordenadas = sorted(
        list(dict.fromkeys(fases_activas_nombres)),
        key=lambda nom: orden_banco.get(nom, 999)
    )

    for nuevo_ord, f_nom in enumerate(fases_ordenadas, start=1):
        match_exist = df_proy[df_proy['Fase'] == f_nom]
        if not match_exist.empty:
            fila = match_exist.iloc[0].to_dict()
            fila['Orden'] = nuevo_ord
            if 'Cambios_Realizados' not in fila or pd.isna(fila.get('Cambios_Realizados')):
                fila['Cambios_Realizados'] = 0
            if 'Fecha_Ultimo_Cambio' not in fila or pd.isna(fila.get('Fecha_Ultimo_Cambio')):
                fila['Fecha_Ultimo_Cambio'] = ''
            nuevas_filas_proy.append(fila)
        else:
            info_b = mapa_banco.get(f_nom, {"Fase": f_nom, "Etapa": "Planos"})
            nuevas_filas_proy.append({
                'ID': f"FASE_{int(time.time())}_{uuid.uuid4().hex[:6]}",
                'Proyecto': nombre_proyecto,
                'Orden': nuevo_ord,
                'Fase': f_nom,
                'Etapa': info_b.get('Etapa', 'Planos'),
                'Inicio': '',
                'Fin': '',
                'Estado': '⚪ Pendiente',
                'Avance_Pct': 0,
                'Cambios_Realizados': 0,
                'Fecha_Ultimo_Cambio': '',
                'Responsable': '',
                'Aprobado_Cliente': False,
                'Notas': ''
            })

    df_proy_nuevo = pd.DataFrame(nuevas_filas_proy, columns=COLS_FASES) if nuevas_filas_proy else pd.DataFrame(columns=COLS_FASES)
    st.session_state.fases = pd.concat([df_otros, df_proy_nuevo], ignore_index=True)
    clear_base_dfs()


def renombrar_proyecto(viejo_nombre, nuevo_nombre):
    """
    Propaga el cambio de nombre de un proyecto en cascada a todas las tablas secundarias
    para mantener la integridad referencial.
    """
    if not viejo_nombre or not nuevo_nombre or viejo_nombre == nuevo_nombre:
        return

    tablas_con_proyecto = [
        'tasks', 'partidas_info', 'pagos_maestros', 'gg_log', 'todo_list',
        'ingresos_socios', 'materiales', 'ice_sesiones', 'entregables_planos',
        'observaciones_municipales', 'fases', 'cobros', 'pendientes_entrega',
        'partidas'
    ]

    # Actualizar tabla principal
    if 'proyectos' in st.session_state:
        mask = st.session_state.proyectos['Nombre'] == viejo_nombre
        st.session_state.proyectos.loc[mask, 'Nombre'] = nuevo_nombre

    # Actualizar tablas secundarias
    for t_key in tablas_con_proyecto:
        if t_key in st.session_state and isinstance(st.session_state[t_key], pd.DataFrame):
            df = st.session_state[t_key]
            if 'Proyecto' in df.columns:
                mask = df['Proyecto'] == viejo_nombre
                df.loc[mask, 'Proyecto'] = nuevo_nombre
            if t_key == 'gg_log' and 'Origen_Ref' in df.columns:
                old_pref = f"CPGG::{viejo_nombre}::"
                new_pref = f"CPGG::{nuevo_nombre}::"
                df['Origen_Ref'] = df['Origen_Ref'].astype(str).apply(
                    lambda s: new_pref + s[len(old_pref):] if s.startswith(old_pref) else s
                )

    # Actualizar estado de proyecto activo si corresponde
    if st.session_state.get('proy_activo') == viejo_nombre:
        st.session_state.proy_activo = nuevo_nombre


def purgar_proyecto_cascada(nombre_proyecto):
    """Elimina definitivamente un proyecto y todos sus registros asociados."""
    if not nombre_proyecto:
        return

    tablas = [
        ('proyectos', 'Nombre'),
        ('tasks', 'Proyecto'),
        ('p_info', 'Proyecto'),
        ('pagos', 'Proyecto'),
        ('gg_log', 'Proyecto'),
        ('todo_list', 'Proyecto'),
        ('ingresos_socios', 'Proyecto'),
        ('materiales', 'Proyecto'),
        ('ice_sesiones', 'Proyecto'),
        ('entregables_planos', 'Proyecto'),
        ('observaciones_municipales', 'Proyecto'),
        ('fases', 'Proyecto'),
        ('cobros', 'Proyecto'),
        ('pendientes_entrega', 'Proyecto'),
        ('partidas', 'Proyecto')
    ]

    for k, col in tablas:
        if k in st.session_state and isinstance(st.session_state[k], pd.DataFrame):
            df = st.session_state[k]
            if col in df.columns:
                st.session_state[k] = df[df[col] != nombre_proyecto].reset_index(drop=True)

    if st.session_state.get('proy_activo') == nombre_proyecto:
        st.session_state.proy_activo = None
        st.session_state.vista_actual = 'main'


def sanitizar_fases_estudio():
    """
    Limpia y actualiza el DataFrame de fases en st.session_state para que sea exclusivamente
    de Gestión del Diseño (02. Diseño):
    - Elimina fases de obra, construcción, FF&E, cierre u observaciones
    - Migra nombres antiguos de etapas de diseño (Moodboard, Plano Preliminar, Modelado 3D, etc.)
    - Asegura columnas de conteo y fecha de cambios (Cambios_Realizados, Fecha_Ultimo_Cambio)
    - Normaliza el orden de 1 a N por proyecto
    """
    if "fases" not in st.session_state or not isinstance(st.session_state.fases, pd.DataFrame) or st.session_state.fases.empty:
        return

    df_f = st.session_state.fases.copy()

    # 1. Eliminar fases que no pertenecen a Gestión del Diseño (obra, FF&E, cierre, observaciones, etc.)
    mask_no_diseno = df_f['Fase'].apply(_es_fase_no_diseno)
    if mask_no_diseno.any():
        df_f = df_f[~mask_no_diseno].copy()

    # 2. Migrar nombres antiguos de etapas de diseño y estados
    df_f['Fase'] = df_f['Fase'].apply(_migrar_nombre_fase_diseno)
    if 'Estado' in df_f.columns:
        df_f['Estado'] = df_f['Estado'].apply(_normalizar_estado_diseno)
    else:
        df_f['Estado'] = "⚪ Pendiente"

    # Asegurar columnas de control de cambios de diseño
    if 'Cambios_Realizados' not in df_f.columns:
        df_f['Cambios_Realizados'] = 0
    df_f['Cambios_Realizados'] = pd.to_numeric(df_f['Cambios_Realizados'], errors='coerce').fillna(0).clip(lower=0).astype(int)

    if 'Fecha_Ultimo_Cambio' not in df_f.columns:
        df_f['Fecha_Ultimo_Cambio'] = ""
    df_f['Fecha_Ultimo_Cambio'] = df_f['Fecha_Ultimo_Cambio'].fillna("").astype(str).replace({"nan": "", "None": "", "<NA>": ""}).astype(object)

    # 3. Re-indexar orden por proyecto
    dfs_proy = []
    if 'Orden' not in df_f.columns:
        df_f['Orden'] = list(range(1, len(df_f) + 1))
    else:
        df_f['Orden'] = pd.to_numeric(df_f['Orden'], errors='coerce').fillna(999).astype(int)
    for proy_k, grp in df_f.groupby('Proyecto', sort=False):
        grp_sorted = grp.sort_values(by='Orden').copy()
        grp_sorted['Orden'] = list(range(1, len(grp_sorted) + 1))
        dfs_proy.append(grp_sorted)

    if dfs_proy:
        st.session_state.fases = pd.concat(dfs_proy, ignore_index=True)
    else:
        st.session_state.fases = df_f


def registrar_cambio_diseno(
    proy_name: str,
    fase_diseno: str,
    tipo_entregable: str,
    nombre_entregable: str,
    fecha_cambio=None,
    detalle_cambio: str = "",
    estado: str = "🟡 En proceso",
    responsable: str = "",
    nro_cambios: int = 1,
    link: str = "",
) -> dict:
    """
    Registra un cambio / entregable de diseño (Plano, Render, 3D, Moodboard) con su fecha y conteo de cambios,
    y sincroniza automáticamente el conteo de cambios y fecha de último cambio en la etapa correspondiente de `fases`.
    """
    d_cambio = parse_date(fecha_cambio) or datetime.date.today()
    fecha_str = d_cambio.strftime("%Y-%m-%d")
    est_norm = _normalizar_estado_diseno(estado)
    cant_cambios = max(0, int(nro_cambios or 0))

    if "entregables_planos" not in st.session_state or not isinstance(st.session_state.entregables_planos, pd.DataFrame):
        st.session_state.entregables_planos = pd.DataFrame(columns=COLS_ENTREGABLES)

    for col in COLS_ENTREGABLES:
        if col not in st.session_state.entregables_planos.columns:
            st.session_state.entregables_planos[col] = 0 if col == "Nro_Cambios" else ""

    rev_lbl = f"Cambio #{cant_cambios}" if cant_cambios > 0 else "Versión Inicial"
    nuevo_item = {
        "ID": f"ENT_{int(time.time())}_{uuid.uuid4().hex[:6]}",
        "Proyecto": proy_name,
        "Especialidad": str(tipo_entregable or "Planos").strip(),
        "Nombre_Entregable": str(nombre_entregable or "").strip(),
        "Revision": rev_lbl,
        "Nro_Cambios": cant_cambios,
        "Fecha_Cambio": fecha_str,
        "Detalle_Cambio": str(detalle_cambio or "").strip(),
        "Estado": est_norm,
        "Fecha_Limite": "",
        "Responsable": str(responsable or "").strip(),
        "Fase": str(fase_diseno or "").strip(),
        "Link": str(link or "").strip(),
    }
    n_row = pd.DataFrame([nuevo_item])
    st.session_state.entregables_planos = pd.concat(
        [st.session_state.entregables_planos, n_row[COLS_ENTREGABLES]], ignore_index=True
    )

    # Sincronizar conteo de cambios y última fecha en la etapa de diseño correspondiente
    if "fases" in st.session_state and isinstance(st.session_state.fases, pd.DataFrame) and not st.session_state.fases.empty:
        if "Cambios_Realizados" not in st.session_state.fases.columns:
            st.session_state.fases["Cambios_Realizados"] = 0
        if "Fecha_Ultimo_Cambio" not in st.session_state.fases.columns:
            st.session_state.fases["Fecha_Ultimo_Cambio"] = ""
        st.session_state.fases["Fecha_Ultimo_Cambio"] = st.session_state.fases["Fecha_Ultimo_Cambio"].astype(object)

        mask_f = (st.session_state.fases["Proyecto"] == proy_name) & (
            st.session_state.fases["Fase"] == str(fase_diseno or "").strip()
        )
        if mask_f.any() and cant_cambios > 0:
            for idx_f in st.session_state.fases[mask_f].index:
                curr_c = int(pd.to_numeric(st.session_state.fases.at[idx_f, "Cambios_Realizados"], errors="coerce") or 0)
                st.session_state.fases.at[idx_f, "Cambios_Realizados"] = curr_c + cant_cambios
                st.session_state.fases.at[idx_f, "Fecha_Ultimo_Cambio"] = fecha_str

    clear_base_dfs()
    return nuevo_item


def clear_base_dfs():
    """Limpia dataframes cacheados en sesión para forzar re-renderizado fresco."""
    for k in list(st.session_state.keys()):
        if k.startswith("base_df_"):
            del st.session_state[k]


# ==========================================
# CATÁLOGOS MAESTROS DEL ESTUDIO (BASE DE DATOS)
# ==========================================

def _init_catalogos_estudio():
    """Inicializa los catálogos maestros del estudio en st.session_state combinando valores por defecto y existentes."""
    if "catalogos_estudio" not in st.session_state or not isinstance(st.session_state.catalogos_estudio, dict):
        eq_sec = get_secret("EQUIPO", "")
        socios_init = [s.strip() for s in str(eq_sec).split(",") if s.strip()] if eq_sec else list(SOCIOS_DEFAULT)
        if not socios_init:
            socios_init = list(SOCIOS_DEFAULT)
        st.session_state.catalogos_estudio = {
            "ubicaciones": list(UBICACIONES_DEFAULT),
            "especialidades": list(ESPECIALIDADES_DEFAULT),
            "socios": socios_init,
            "tipos_proyecto": list(TIPOS_PROYECTO),
            "unidades": list(UNIDADES_MEDIDA),
        }


def obtener_catalogo_estudio(clave: str) -> list[str]:
    """
    Retorna la lista de opciones para el catálogo solicitado:
    'ubicaciones', 'especialidades', 'socios', 'tipos_proyecto', 'unidades'.
    Combina el catálogo configurado con los valores ya usados en proyectos/maestro.
    """
    _init_catalogos_estudio()
    base_list = list(st.session_state.catalogos_estudio.get(clave, []))
    eliminados = set(st.session_state.get(f"_cat_del_{clave}", []))

    extras = []
    if clave == "ubicaciones":
        df_p = st.session_state.get("proyectos", pd.DataFrame())
        if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Ubicación" in df_p.columns:
            extras.extend([str(u).strip() for u in df_p["Ubicación"].dropna().unique().tolist() if str(u).strip()])
        df_m = st.session_state.get("maestro", pd.DataFrame())
        if isinstance(df_m, pd.DataFrame) and not df_m.empty and "Ubicación_Base" in df_m.columns:
            extras.extend([str(u).strip() for u in df_m["Ubicación_Base"].dropna().unique().tolist() if str(u).strip()])
    elif clave == "especialidades":
        df_m = st.session_state.get("maestro", pd.DataFrame())
        if isinstance(df_m, pd.DataFrame) and not df_m.empty and "Especialidad" in df_m.columns:
            extras.extend([str(e).strip() for e in df_m["Especialidad"].dropna().unique().tolist() if str(e).strip()])
    elif clave == "socios":
        df_p = st.session_state.get("proyectos", pd.DataFrame())
        if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Encargado" in df_p.columns:
            extras.extend([str(s).strip() for s in df_p["Encargado"].dropna().unique().tolist() if str(s).strip()])
    elif clave == "tipos_proyecto":
        df_p = st.session_state.get("proyectos", pd.DataFrame())
        if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Tipo_Proyecto" in df_p.columns:
            extras.extend([str(t).strip() for t in df_p["Tipo_Proyecto"].dropna().unique().tolist() if str(t).strip()])

    resultado = []
    vistos = set()
    for item in base_list + extras:
        it_s = str(item).strip()
        if it_s and it_s.lower() not in ("nan", "none", "ninguna") and it_s not in vistos and it_s not in eliminados:
            vistos.add(it_s)
            resultado.append(it_s)
    return resultado


def agregar_item_catalogo_estudio(clave: str, nuevo_valor: str) -> bool:
    """Agrega un nuevo elemento al catálogo maestro especificado."""
    _init_catalogos_estudio()
    val = str(nuevo_valor or "").strip()
    if not val:
        return False
    del_key = f"_cat_del_{clave}"
    if del_key in st.session_state and val in st.session_state[del_key]:
        st.session_state[del_key].remove(val)
    actual = st.session_state.catalogos_estudio.get(clave, [])
    if val not in actual:
        actual.append(val)
        st.session_state.catalogos_estudio[clave] = actual
    return True


def eliminar_item_catalogo_estudio(clave: str, valor: str) -> bool:
    """Elimina un elemento del catálogo maestro especificado."""
    _init_catalogos_estudio()
    val = str(valor or "").strip()
    if not val:
        return False
    actual = st.session_state.catalogos_estudio.get(clave, [])
    if val in actual:
        actual.remove(val)
        st.session_state.catalogos_estudio[clave] = actual
    del_key = f"_cat_del_{clave}"
    if del_key not in st.session_state:
        st.session_state[del_key] = []
    if val not in st.session_state[del_key]:
        st.session_state[del_key].append(val)
    return True


# ==========================================
# CONTROL OPERATIVO DIARIO Y PENDIENTES SINCRONIZADOS
# ==========================================

def obtener_pendientes_operativos(proy_name: str | None = None) -> pd.DataFrame:
    """
    Retorna los pendientes diarios activos (Check == False) de `st.session_state.todo_list`,
    opcionalmente filtrados por `proy_name`, conservando los índices originales para su edición/cierre.
    """
    if "todo_list" not in st.session_state or not isinstance(st.session_state.todo_list, pd.DataFrame):
        st.session_state.todo_list = pd.DataFrame(columns=COLS_TODO)
    df_td = st.session_state.todo_list
    for col in COLS_TODO:
        if col not in df_td.columns:
            df_td[col] = False if col == "Check" else ""
    if df_td.empty:
        return df_td.copy()
    mask_act = ~df_td["Check"].apply(to_bool)
    if proy_name is not None:
        proy_clean = str(proy_name or "").strip()
        mask_act = mask_act & (df_td["Proyecto"].astype(str).str.strip() == proy_clean)
    return df_td[mask_act].copy()


def agregar_pendiente_operativo(
    proy_name: str,
    categoria: str,
    tarea: str,
    responsable: str = "",
) -> dict | None:
    """Agrega un pendiente diario a `st.session_state.todo_list` sincronizado con Control Operativo."""
    txt = str(tarea or "").strip()
    if not txt:
        return None
    if "todo_list" not in st.session_state or not isinstance(st.session_state.todo_list, pd.DataFrame):
        st.session_state.todo_list = pd.DataFrame(columns=COLS_TODO)
    for col in COLS_TODO:
        if col not in st.session_state.todo_list.columns:
            st.session_state.todo_list[col] = False if col == "Check" else ""
    nuevo = {
        "ID": datetime.datetime.now().timestamp(),
        "Proyecto": str(proy_name or "General").strip() or "General",
        "Categoria": str(categoria or "Compras / FF&E").strip() or "Compras / FF&E",
        "Tarea": txt,
        "Responsable": str(responsable or "").strip(),
        "Check": False,
    }
    st.session_state.todo_list = pd.concat(
        [st.session_state.todo_list, pd.DataFrame([nuevo])[COLS_TODO]],
        ignore_index=True,
    )
    clear_base_dfs()
    return nuevo


def completar_pendiente_operativo(row_index) -> bool:
    """Marca como listo/elimina un pendiente diario por su índice en `st.session_state.todo_list`."""
    if "todo_list" not in st.session_state or not isinstance(st.session_state.todo_list, pd.DataFrame):
        return False
    if row_index not in st.session_state.todo_list.index:
        return False
    st.session_state.todo_list = st.session_state.todo_list.drop(row_index).reset_index(drop=True)
    clear_base_dfs()
    return True


# ==========================================
# SISTEMA DE NOTAS TIPO CHAT POR SOCIO
# ==========================================

def obtener_notas_chat_proyecto(proy_name: str) -> list[dict]:
    """
    Obtiene el historial de notas del proyecto en formato lista de mensajes:
    [{"id": str, "socio": str, "fecha": str, "texto": str, "editado": bool, "reply_to": dict | None}].
    Soporta notas previas en texto plano convirtiéndolas automáticamente en el primer mensaje.
    """
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if df_p.empty or "Nombre" not in df_p.columns:
        return []
    m = df_p[df_p["Nombre"] == proy_name]
    if m.empty:
        return []
    row = m.iloc[0]
    raw_notas = str(row.get("Notas", "") or "").strip()
    if not raw_notas or raw_notas.lower() in ("nan", "none"):
        return []
    if raw_notas.startswith("["):
        try:
            parsed = json.loads(raw_notas)
            if isinstance(parsed, list):
                res = []
                for idx_it, it in enumerate(parsed):
                    if not isinstance(it, dict):
                        continue
                    txt_it = str(it.get("texto", "")).strip()
                    if not txt_it:
                        continue
                    msg_obj = {
                        "id": str(it.get("id") or f"msg_{idx_it}").strip(),
                        "socio": str(it.get("socio", "Socio")).strip() or "Socio",
                        "fecha": str(it.get("fecha", "")).strip(),
                        "texto": txt_it,
                    }
                    if it.get("editado"):
                        msg_obj["editado"] = True
                    if it.get("fecha_edicion"):
                        msg_obj["fecha_edicion"] = str(it.get("fecha_edicion")).strip()
                    rep = it.get("reply_to")
                    if isinstance(rep, dict) and str(rep.get("texto", "")).strip():
                        msg_obj["reply_to"] = {
                            "id": str(rep.get("id", "")).strip(),
                            "socio": str(rep.get("socio", "Socio")).strip() or "Socio",
                            "texto": str(rep.get("texto", "")).strip(),
                        }
                    res.append(msg_obj)
                return res
        except Exception:
            pass
    enc = str(row.get("Encargado", "Socio") or "Socio").strip()
    return [{"id": "msg_0", "socio": enc, "fecha": "Nota inicial", "texto": raw_notas}]


def _guardar_lista_notas_chat_proyecto(proy_name: str, notas_actuales: list[dict]) -> bool:
    """Persiste la lista de mensajes del chat de notas en `st.session_state.proyectos`."""
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if df_p.empty or "Nombre" not in df_p.columns:
        return False
    mask = df_p["Nombre"] == proy_name
    if not mask.any():
        return False
    idx_p = df_p[mask].index[0]
    if st.session_state.proyectos["Notas"].dtype != object:
        st.session_state.proyectos["Notas"] = st.session_state.proyectos["Notas"].astype(object)
    st.session_state.proyectos.at[idx_p, "Notas"] = (
        json.dumps(notas_actuales, ensure_ascii=False) if notas_actuales else ""
    )
    return True


def agregar_nota_chat_proyecto(
    proy_name: str,
    socio: str,
    texto: str,
    reply_to: dict | None = None,
) -> list[dict]:
    """Agrega un nuevo mensaje (o respuesta) al chat de notas del proyecto en `st.session_state.proyectos`."""
    txt = str(texto or "").strip()
    if not txt:
        return []
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if df_p.empty or "Nombre" not in df_p.columns:
        return []
    mask = df_p["Nombre"] == proy_name
    if not mask.any():
        return []
    notas_actuales = obtener_notas_chat_proyecto(proy_name)
    ahora_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    nuevo_msg = {
        "id": f"msg_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}",
        "socio": str(socio or "Socio").strip() or "Socio",
        "fecha": ahora_str,
        "texto": txt,
    }
    if isinstance(reply_to, dict) and str(reply_to.get("texto", "")).strip():
        nuevo_msg["reply_to"] = {
            "id": str(reply_to.get("id", "")).strip(),
            "socio": str(reply_to.get("socio", "Socio")).strip() or "Socio",
            "texto": str(reply_to.get("texto", "")).strip(),
        }
    notas_actuales.append(nuevo_msg)
    _guardar_lista_notas_chat_proyecto(proy_name, notas_actuales)
    return notas_actuales


def editar_nota_chat_proyecto(proy_name: str, idx_nota: int, nuevo_texto: str) -> bool:
    """Edita el texto de un mensaje existente en el chat de notas del proyecto y lo marca como editado."""
    txt = str(nuevo_texto or "").strip()
    if not txt:
        return False
    notas_actuales = obtener_notas_chat_proyecto(proy_name)
    if 0 <= idx_nota < len(notas_actuales):
        msg_id = str(notas_actuales[idx_nota].get("id", ""))
        notas_actuales[idx_nota]["texto"] = txt
        notas_actuales[idx_nota]["editado"] = True
        notas_actuales[idx_nota]["fecha_edicion"] = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
        if msg_id:
            for m in notas_actuales:
                rep = m.get("reply_to")
                if isinstance(rep, dict) and str(rep.get("id", "")) == msg_id:
                    rep["texto"] = txt
        return _guardar_lista_notas_chat_proyecto(proy_name, notas_actuales)
    return False


def eliminar_nota_chat_proyecto(proy_name: str, idx_nota: int) -> bool:
    """Elimina un mensaje específico por su índice en el chat de notas del proyecto."""
    notas_actuales = obtener_notas_chat_proyecto(proy_name)
    if 0 <= idx_nota < len(notas_actuales):
        notas_actuales.pop(idx_nota)
        return _guardar_lista_notas_chat_proyecto(proy_name, notas_actuales)
    return False


def aplicar_accion_chat_notas_proyecto(proy_name: str, payload_raw: str) -> bool:
    """
    Procesa acciones interactivas del chat de notas enviadas desde el puente JS:
    - 'send': agregar nuevo mensaje o respuesta (con `reply_to` opcional)
    - 'edit': editar el texto de un mensaje existente
    - 'delete': eliminar un mensaje
    """
    raw = str(payload_raw or "").strip()
    if not raw:
        return False
    try:
        payload = json.loads(raw)
    except Exception:
        return False
    if not isinstance(payload, dict):
        return False

    ts = payload.get("ts")
    last_ts_key = f"_last_chat_bridge_ts_{proy_name}"
    if ts is not None and st.session_state.get(last_ts_key) == ts:
        return False
    if ts is not None:
        st.session_state[last_ts_key] = ts

    action = str(payload.get("action", "")).strip()
    if action == "send":
        socio = str(payload.get("socio", "Socio")).strip() or "Socio"
        texto = str(payload.get("texto", "")).strip()
        reply_to = payload.get("reply_to")
        st.session_state["socio_activo"] = socio
        res = agregar_nota_chat_proyecto(proy_name, socio, texto, reply_to=reply_to if isinstance(reply_to, dict) else None)
        return bool(res)

    if action == "edit":
        try:
            idx = int(payload.get("idx", -1))
        except (ValueError, TypeError):
            return False
        texto = str(payload.get("texto", "")).strip()
        return editar_nota_chat_proyecto(proy_name, idx, texto)

    if action == "delete":
        try:
            idx = int(payload.get("idx", -1))
        except (ValueError, TypeError):
            return False
        return eliminar_nota_chat_proyecto(proy_name, idx)

    return False



def establecer_permitir_cruce_tarea(task_indices, permitir: bool = True) -> bool:
    """
    Activa o desactiva la bandera `Permitir_Cruce` para uno o varios índices de `st.session_state.tasks`,
    limpia cachés base y reinicia claves de editores en 05. Partidas y Tareas para reflejar el cambio en vivo.
    """
    df_t = st.session_state.get("tasks")
    if df_t is None or not isinstance(df_t, pd.DataFrame) or df_t.empty:
        return False
    if "Permitir_Cruce" not in df_t.columns:
        df_t["Permitir_Cruce"] = False

    if isinstance(task_indices, (list, tuple, set)):
        idxs = list(task_indices)
    else:
        idxs = [task_indices]

    cambiado = False
    proys_afectados = set()
    for idx in idxs:
        if idx in df_t.index:
            df_t.at[idx, "Permitir_Cruce"] = bool(permitir)
            proy_val = str(df_t.at[idx, "Proyecto"] or "").strip() if "Proyecto" in df_t.columns else ""
            if proy_val:
                proys_afectados.add(proy_val)
            cambiado = True

    if not cambiado:
        return False

    st.session_state.tasks = df_t
    clear_base_dfs()
    for k in list(st.session_state.keys()):
        k_s = str(k)
        if k_s.startswith("c_base_df_tasks_"):
            if not proys_afectados or any(f"c_base_df_tasks_{p}_" in k_s for p in proys_afectados):
                st.session_state[k] = st.session_state.get(k, 0) + 1
    return True


def on_table_edit(base_key, widget_key, master_state_key, group_cols=None, group_vals=None,
                  date_cols=None, text_cols=None, bool_cols=None, num_cols=None, id_col=None):
    """
    Manejador unificado de edición en st.data_editor con soporte para inserción,
    edición, eliminación, sanitización de tipos y generación segura de IDs únicos.
    """
    if widget_key not in st.session_state or base_key not in st.session_state:
        return

    try:
        edits = st.session_state.get(widget_key)
        if not edits or not isinstance(edits, dict):
            return
        df = st.session_state.get(base_key)
        if df is None or not isinstance(df, pd.DataFrame):
            return

        df_new = df.reset_index(drop=True).copy()

        # 1. Aplicar celdas editadas
        for idx, cols in edits.get("edited_rows", {}).items():
            row_idx = int(idx)
            for col, val in cols.items():
                if col in df_new.columns and df_new[col].dtype != object and isinstance(val, (str, datetime.date, datetime.datetime)):
                    df_new[col] = df_new[col].astype(object)
                df_new.at[row_idx, col] = val

        # 2. Aplicar eliminaciones
        deleted_indices = [int(i) for i in edits.get("deleted_rows", []) if 0 <= int(i) < len(df_new)]
        if deleted_indices:
            df_new = df_new.drop(index=deleted_indices).reset_index(drop=True)

        # 3. Aplicar inserciones
        added_rows = edits.get("added_rows", [])
        if added_rows:
            df_added = pd.DataFrame(added_rows)
            df_new = pd.concat([df_new, df_added], ignore_index=True)

        # 4. Generación de IDs únicos
        if id_col:
            if id_col not in df_new.columns:
                df_new[id_col] = ""
            df_new[id_col] = df_new[id_col].astype(object)
            for i, row in df_new.iterrows():
                val = row.get(id_col)
                if pd.isna(val) or val == "" or str(val).strip() == "" or str(val).lower() == "none":
                    prefix = id_col.split("_")[0] if "_" in id_col else id_col
                    df_new.at[i, id_col] = f"{prefix}_{int(time.time())}_{uuid.uuid4().hex[:6]}"

        # 5. Sanitización de tipos
        if date_cols:
            for c in date_cols:
                if c in df_new.columns:
                    df_new[c] = df_new[c].apply(lambda x: parse_date(x))
        if text_cols:
            for c in text_cols:
                if c in df_new.columns:
                    df_new[c] = df_new[c].fillna("").astype(str).replace('nan', '').replace('None', '')
        if bool_cols:
            for c in bool_cols:
                if c in df_new.columns:
                    df_new[c] = df_new[c].apply(to_bool)
        if num_cols:
            for c in num_cols:
                if c in df_new.columns:
                    df_new[c] = pd.to_numeric(df_new[c], errors='coerce').fillna(0.0)

        # Normalizar Avance_Pct, Estado y Cambios_Realizados en fases de diseño (0..100 editable)
        if master_state_key == 'fases':
            if 'Avance_Pct' in df_new.columns:
                df_new['Avance_Pct'] = pd.to_numeric(df_new['Avance_Pct'], errors='coerce').fillna(0).clip(0, 100).astype(int)
            if 'Cambios_Realizados' in df_new.columns:
                df_new['Cambios_Realizados'] = pd.to_numeric(df_new['Cambios_Realizados'], errors='coerce').fillna(0).clip(lower=0).astype(int)
            for idx, cols in edits.get("edited_rows", {}).items():
                r_idx = int(idx)
                if r_idx in df_new.index:
                    est_str = str(cols.get('Estado', df_new.at[r_idx, 'Estado'] if 'Estado' in df_new.columns else ''))
                    if 'Estado' in cols:
                        if 'aprob' in est_str.lower():
                            if 'Avance_Pct' not in cols and 'Avance_Pct' in df_new.columns:
                                df_new.at[r_idx, 'Avance_Pct'] = 100
                            if 'Aprobado_Cliente' in df_new.columns and 'Aprobado_Cliente' not in cols:
                                df_new.at[r_idx, 'Aprobado_Cliente'] = True
                        else:
                            if 'Aprobado_Cliente' in df_new.columns and 'Aprobado_Cliente' not in cols:
                                df_new.at[r_idx, 'Aprobado_Cliente'] = False
                            if 'pendiente' in est_str.lower() and 'Avance_Pct' not in cols and 'Avance_Pct' in df_new.columns:
                                df_new.at[r_idx, 'Avance_Pct'] = 0
                    elif cols.get('Aprobado_Cliente') is True:
                        if 'Avance_Pct' not in cols and 'Avance_Pct' in df_new.columns:
                            df_new.at[r_idx, 'Avance_Pct'] = 100
                        if 'Estado' in df_new.columns:
                            df_new['Estado'] = df_new['Estado'].astype(object)
                            df_new.at[r_idx, 'Estado'] = "🟢 Aprobado"
                    elif cols.get('Aprobado_Cliente') is False and 'aprob' in est_str.lower():
                        if 'Estado' in df_new.columns:
                            df_new['Estado'] = df_new['Estado'].astype(object)
                            df_new.at[r_idx, 'Estado'] = "🟡 En proceso"
                    if 'Cambios_Realizados' in cols and int(df_new.at[r_idx, 'Cambios_Realizados'] or 0) > 0:
                        if 'Fecha_Ultimo_Cambio' in df_new.columns and 'Fecha_Ultimo_Cambio' not in cols:
                            curr_f = parse_date(df_new.at[r_idx, 'Fecha_Ultimo_Cambio'])
                            if curr_f is None:
                                df_new['Fecha_Ultimo_Cambio'] = df_new['Fecha_Ultimo_Cambio'].astype(object)
                                df_new.at[r_idx, 'Fecha_Ultimo_Cambio'] = datetime.date.today()

        if master_state_key == 'entregables_planos':
            if 'Nro_Cambios' in df_new.columns:
                df_new['Nro_Cambios'] = pd.to_numeric(df_new['Nro_Cambios'], errors='coerce').fillna(0).clip(lower=0).astype(int)

        # Recalcular Costo_Estimado automáticamente en FF&E si cambian Cantidad o Precio Unitario
        if master_state_key == 'materiales' and 'Cantidad' in df_new.columns and 'Precio_Unit_Estimado' in df_new.columns:
            for idx, cols in edits.get("edited_rows", {}).items():
                r_idx = int(idx)
                if r_idx in df_new.index and ('Cantidad' in cols or 'Precio_Unit_Estimado' in cols) and 'Costo_Estimado' not in cols:
                    df_new.at[r_idx, 'Costo_Estimado'] = round(
                        float(df_new.at[r_idx, 'Cantidad'] or 0.0) * float(df_new.at[r_idx, 'Precio_Unit_Estimado'] or 0.0), 2
                    )
            for i, row in df_new.iterrows():
                c_est = float(row.get('Costo_Estimado') or 0.0)
                cant = float(row.get('Cantidad') or 0.0)
                p_unit = float(row.get('Precio_Unit_Estimado') or 0.0)
                if c_est == 0.0 and cant > 0 and p_unit > 0:
                    df_new.at[i, 'Costo_Estimado'] = round(cant * p_unit, 2)

        # Recalcular Presupuesto automáticamente en tasks si cambian Metrado o Valor_Unitario
        if master_state_key == 'tasks' and 'Metrado' in df_new.columns and 'Valor_Unitario' in df_new.columns and 'Presupuesto' in df_new.columns:
            for idx, cols in edits.get("edited_rows", {}).items():
                r_idx = int(idx)
                if r_idx in df_new.index and ('Metrado' in cols or 'Valor_Unitario' in cols) and 'Presupuesto' not in cols:
                    df_new.at[r_idx, 'Presupuesto'] = round(
                        float(df_new.at[r_idx, 'Metrado'] or 0.0) * float(df_new.at[r_idx, 'Valor_Unitario'] or 0.0), 2
                    )
            for i, row in df_new.iterrows():
                p_est = float(row.get('Presupuesto') or 0.0)
                met = float(row.get('Metrado') or 0.0)
                v_unit = float(row.get('Valor_Unitario') or 0.0)
                if p_est == 0.0 and met > 0 and v_unit > 0:
                    df_new.at[i, 'Presupuesto'] = round(met * v_unit, 2)

        # Normalizar Supervisado, fechas Inicio->Fin y defaults en tasks
        if master_state_key == 'tasks':
            if 'Supervisado' in df_new.columns:
                df_new['Supervisado'] = df_new['Supervisado'].apply(_normalizar_supervisado)
            if 'Permitir_Cruce' in df_new.columns:
                df_new['Permitir_Cruce'] = df_new['Permitir_Cruce'].apply(to_bool)
            if 'Moneda' in df_new.columns:
                df_new['Moneda'] = df_new['Moneda'].fillna("Soles").replace("", "Soles").replace("None", "Soles")
            if 'Unidad' in df_new.columns:
                df_new['Unidad'] = df_new['Unidad'].fillna("glb").replace("", "glb").replace("None", "glb")
            if 'Metrado' in df_new.columns:
                df_new['Metrado'] = pd.to_numeric(df_new['Metrado'], errors='coerce').fillna(1.0)
            if 'Valor_Unitario' in df_new.columns:
                df_new['Valor_Unitario'] = pd.to_numeric(df_new['Valor_Unitario'], errors='coerce').fillna(0.0)
            if 'Inicio' in df_new.columns and 'Fin' in df_new.columns:
                for i_r, r_t in df_new.iterrows():
                    d_i = parse_date(r_t.get('Inicio'))
                    d_f = parse_date(r_t.get('Fin'))
                    if d_i is not None and (d_f is None or d_f < d_i):
                        df_new.at[i_r, 'Fin'] = d_i
            if 'Orden' in df_new.columns:
                df_new['Orden'] = list(range(1, len(df_new) + 1))

        # Normalizar defaults en observaciones / punch list (pendientes_entrega)
        if master_state_key == 'pendientes_entrega':
            if 'Ambiente' in df_new.columns:
                df_new['Ambiente'] = df_new['Ambiente'].fillna("").astype(str).apply(
                    lambda v: v.strip() if v.strip() and v.strip().lower() not in ('nan', 'none') else 'General / Toda la casa'
                )
            if 'Prioridad' in df_new.columns:
                df_new['Prioridad'] = df_new['Prioridad'].fillna("").astype(str).apply(
                    lambda v: v.strip() if v.strip() and v.strip().lower() not in ('nan', 'none') else 'Media'
                )
            if 'Estado' in df_new.columns:
                df_new['Estado'] = df_new['Estado'].fillna("").astype(str).apply(
                    lambda v: v.strip() if v.strip() and v.strip().lower() not in ('nan', 'none') else '🔴 Pendiente'
                )
            if 'Fecha_Deteccion' in df_new.columns:
                hoy_p = datetime.date.today()
                df_new['Fecha_Deteccion'] = df_new['Fecha_Deteccion'].apply(
                    lambda x: parse_date(x) or hoy_p
                )

        st.session_state[base_key] = df_new

        # 6. Actualizar dataframe maestro en session state preservando el orden original de las partidas
        if master_state_key in st.session_state:
            master_df = st.session_state[master_state_key].reset_index(drop=True)
            n_t = df_new.copy()
            if group_cols and group_vals:
                for g_col, g_val in zip(group_cols, group_vals):
                    n_t[g_col] = g_val

            for c in master_df.columns:
                if c not in n_t.columns:
                    n_t[c] = "" if (master_df[c].dtype == object or c in ('Inicio', 'Fin', 'Fecha_Ultimo_Cambio', 'Fecha_Limite')) else 0

            if group_cols and group_vals and not master_df.empty:
                clean_mask = pd.Series(True, index=master_df.index)
                for g_col, g_val in zip(group_cols, group_vals):
                    clean_mask = clean_mask & (master_df[g_col] == g_val)
                if clean_mask.any():
                    first_pos = int(master_df.index[clean_mask][0])
                    df_before = master_df.iloc[:first_pos][~clean_mask.iloc[:first_pos]]
                    df_after = master_df.iloc[first_pos:][~clean_mask.iloc[first_pos:]]
                    df_hidden_group = pd.DataFrame(columns=master_df.columns)
                    if id_col and id_col in df.columns and id_col in master_df.columns:
                        master_grp = master_df[clean_mask]
                        master_ids = master_grp[id_col].fillna("").astype(str).str.strip()
                        if not master_grp.empty and master_ids.ne("").all():
                            orig_ids = {
                                str(x).strip()
                                for x in df[id_col].tolist()
                                if pd.notna(x) and str(x).strip() not in ("", "None", "nan")
                            }
                            df_hidden_group = master_grp[~master_ids.isin(orig_ids)]
                    st.session_state[master_state_key] = pd.concat(
                        [df_before, df_hidden_group, n_t[master_df.columns], df_after], ignore_index=True
                    )
                else:
                    st.session_state[master_state_key] = pd.concat(
                        [master_df, n_t[master_df.columns]], ignore_index=True
                    )
            else:
                st.session_state[master_state_key] = n_t[master_df.columns].reset_index(drop=True)

            if master_state_key == 'tasks':
                for k in list(st.session_state.keys()):
                    if str(k).startswith("base_df_ppto_"):
                        del st.session_state[k]

        # 7. Incrementar contador de widget para forzar clave nueva y evitar duplicaciones
        c_key = f"c_{base_key}"
        st.session_state[c_key] = st.session_state.get(c_key, 0) + 1
    except Exception:
        return
