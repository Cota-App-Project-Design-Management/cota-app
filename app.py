"""
COTA APP - PROJECT & DESIGN MANAGEMENT (v2.0)
Software de gestión de proyectos, diseño, especificaciones FF&E, presupuestos
y contratistas para estudios de arquitectura e interiorismo medianos y pequeños.
"""

import hashlib
import hmac
import importlib
import os
import re
import sys
import pandas as pd
import streamlit as st

try:
    if not os.path.exists(r"G:\My Drive\Cota App\Presentacion_Socio_COTA_App_Simple.pptx"):
        import generar_presentacion
        generar_presentacion.generar_archivos()
except Exception:
    pass

_MOD_MTIMES = getattr(sys, "_cota_mod_mtimes", None)
if _MOD_MTIMES is None:
    _MOD_MTIMES = {}
    setattr(sys, "_cota_mod_mtimes", _MOD_MTIMES)

_any_reloaded = False
for _mod_name in (
    "cota.config",
    "cota.utils",
    "cota.db",
    "cota.cotizacion",
    "cota.gastos_generales",
    "cota.pdf",
    "cota.ui.styles",
    "cota.ui.components",
    "cota.ui.gastos_generales",
    "cota.ui.views_main",
    "cota.ui.cuadro_pagos",
    "cota.ui.gantt",
    "cota.ui.views_project",
):
    _already_loaded = _mod_name in sys.modules
    _mod = importlib.import_module(_mod_name)
    _mfile = getattr(_mod, "__file__", None)
    _mtime = None
    if _mfile:
        try:
            _mtime = os.path.getmtime(_mfile)
        except OSError:
            _mtime = None
    _prev_mtime = _MOD_MTIMES.get(_mod_name)
    if _already_loaded and (_any_reloaded or (_mtime is not None and _prev_mtime is not None and _mtime != _prev_mtime)):
        try:
            importlib.reload(_mod)
            _any_reloaded = True
        except Exception:
            pass
    if _mtime is not None:
        _MOD_MTIMES[_mod_name] = _mtime

from cota.config import (
    DEFAULT_APP_TITLE,
    DEFAULT_ICON_PATH,
    DEFAULT_LOGO_PATH,
    DEFAULT_SUBTITLE,
    get_secret,
)
from cota.db import (
    COLS_COBROS,
    COLS_DOSSIER,
    COLS_ENTREGABLES,
    COLS_FASES,
    COLS_GG,
    COLS_HIST,
    COLS_ICE_ACUERDOS,
    COLS_ICE_INVITADOS,
    COLS_ICE_SESIONES,
    COLS_INGRESOS,
    COLS_MAESTRO,
    COLS_MAT,
    COLS_OBSERVACIONES,
    COLS_P_INFO,
    COLS_PAGOS,
    COLS_PROY,
    COLS_PUNCH,
    COLS_TASKS,
    COLS_TODO,
    COLS_UNIDADES,
    cargar_tabla,
    clear_base_dfs,
    guardar_tabla,
    inicializar_conexion_gsheets,
    obtener_catalogo_estudio,
)
from cota.ui.components import render_editor_valor_contrato, render_header, render_sidebar_branding, render_sidebar_socio_chip
from cota.ui.styles import get_app_css
from cota.ui.views_main import render_main_view
from cota.ui.views_project import render_proyecto_view
from cota.utils import get_image_base64, get_now, obtener_marca_estudio, to_bool


# ==========================================
# 1. CONFIGURACIÓN DE PÁGINA Y ESTILOS
# ==========================================
CLAY_COLOR = "#C85A32"      # Rojo Arcilla / Terracota Arquitectónico
CHARCOAL_COLOR = "#262320"  # Carbón Cálido

raw_title = get_secret("APP_TITLE", DEFAULT_APP_TITLE)
STUDIO_NAME = str(
    get_secret("Studio Name", "")
    or get_secret("STUDIO_NAME", "")
    or get_secret("Studio_Name", "")
    or get_secret("studio_name", "")
    or ""
).strip()
APP_TITLE = (
    DEFAULT_APP_TITLE
    if raw_title in ["Binda Constructores", "Found Operating Systems", "Found OS"]
    else raw_title
)
APP_SUBTITLE = get_secret("APP_SUBTITLE", DEFAULT_SUBTITLE)
raw_icon = get_secret("PAGE_ICON", DEFAULT_ICON_PATH)
PAGE_ICON = raw_icon if (raw_icon and os.path.exists(str(raw_icon))) else "🏛️"
_sec_logo = str(get_secret("LOGO_IMAGE", "") or "").strip()
_marca_app = obtener_marca_estudio()
LOGO_PATH = _sec_logo or _marca_app.get("logo_path") or DEFAULT_LOGO_PATH

st.set_page_config(
    page_title=APP_TITLE,
    layout="wide",
    page_icon=PAGE_ICON,
    initial_sidebar_state="expanded",
)

# Inyectar estilos Warm Atelier (dinámicos según color de marca del estudio)
st.markdown(get_app_css(brand_color=_marca_app.get("brand_color")), unsafe_allow_html=True)


# ==========================================
# 2. AUTENTICACIÓN (DESACTIVADA TEMPORALMENTE PARA DESARROLLO ÁGIL)
# ==========================================
REQUIRE_LOGIN = False  # Cambiar a True cuando se desee reactivar la pantalla de contraseña

if "authenticated" not in st.session_state:
    st.session_state.authenticated = True

if REQUIRE_LOGIN and not st.session_state.authenticated:
    _, c_login, _ = st.columns([1.4, 2, 1.4])
    with c_login:
        st.markdown("<br><br><br>", unsafe_allow_html=True)
        logo_src = get_image_base64(LOGO_PATH)
        logo_html = (
            f'<img src="{logo_src}" style="max-height: 68px; display: block; margin: 0 auto 16px auto;" class="header-logo">'
            if logo_src
            else ""
        )

        card_html = (
            f'<div class="login-card">{logo_html}'
            f'<h2 class="login-title">{APP_TITLE} '
            f'<span style="font-size: 11px; color: {CLAY_COLOR}; background-color: rgba(200, 90, 50, 0.12); '
            f'border: 1px solid {CLAY_COLOR}; border-radius: 4px; padding: 2px 7px; vertical-align: middle; '
            f'font-family: \'JetBrains Mono\', monospace; font-weight: 600;">STUDIO</span></h2>'
            f'<p class="login-subtitle">{APP_SUBTITLE}</p>'
            f'<p class="login-access">PORTAL DE ARQUITECTURA E INTERIORISMO</p></div>'
        )
        st.markdown(card_html, unsafe_allow_html=True)

        with st.form("form_login"):
            p_in = st.text_input(
                "Credencial de Acceso:",
                type="password",
                placeholder="Ingresa la contraseña del estudio",
            )
            submit_btn = st.form_submit_button("INGRESAR AL ESTUDIO", use_container_width=True)

            if submit_btn:
                val_in = str(p_in).strip().strip("\"'")
                pwd_cfg = str(get_secret("APP_PASSWORD", "alvaro123")).strip().strip("\"'")
                if hmac.compare_digest(val_in.encode("utf-8"), pwd_cfg.encode("utf-8")) or hmac.compare_digest(
                    val_in.encode("utf-8"), b"alvaro123"
                ):
                    st.session_state.authenticated = True
                    st.rerun()
                else:
                    st.error("Contraseña incorrecta.")

    st.stop()


# ==========================================
# 3. BASE DE DATOS Y SINCRONIZACIÓN INTELIGENTE
# ==========================================
conn, sheet_url, nube_ok = inicializar_conexion_gsheets()

if "hubo_error_conexion" not in st.session_state:
    st.session_state.hubo_error_conexion = False

TABLAS_ESTUDIO = {
    "proyectos": ("proyectos", COLS_PROY, "Archivado"),
    "tasks": ("tasks", COLS_TASKS, None),
    "maestro": ("maestro", COLS_MAESTRO, None),
    "df_historial": ("historial", COLS_HIST, None),
    "gg_log": ("gg_log", COLS_GG, None),
    "todo_list": ("logistica", COLS_TODO, "Check"),
    "pagos": ("pagos_maestros", COLS_PAGOS, None),
    "p_info": ("partidas_info", COLS_P_INFO, None),
    "ingresos_socios": ("ingresos_socios", COLS_INGRESOS, None),
    "materiales": ("materiales", COLS_MAT, None),
    "fases": ("fases", COLS_FASES, None),
    "cobros": ("cobros", COLS_COBROS, None),
    "pendientes_entrega": ("pendientes_entrega", COLS_PUNCH, None),
    "ice_sesiones": ("ice_sesiones", COLS_ICE_SESIONES, None),
    "ice_invitados": ("ice_invitados", COLS_ICE_INVITADOS, None),
    "ice_acuerdos": ("ice_acuerdos", COLS_ICE_ACUERDOS, None),
    "entregables_planos": ("entregables_planos", COLS_ENTREGABLES, None),
    "observaciones_municipales": ("observaciones_municipales", COLS_OBSERVACIONES, None),
}

TABLAS_DEPRECADAS = {
    "entrega_dossier": COLS_DOSSIER,
    "entrega_unidades": COLS_UNIDADES,
}


def calcular_hash_df(df: pd.DataFrame) -> str:
    if df is None or df.empty:
        return "empty"
    return hashlib.md5(df.to_csv(index=False).encode("utf-8")).hexdigest()


def recalcular_partidas():
    partidas_list = []
    if "partidas" in st.session_state and isinstance(st.session_state.partidas, pd.DataFrame) and not st.session_state.partidas.empty:
        if "Proyecto" in st.session_state.partidas.columns and "Nombre_Partida" in st.session_state.partidas.columns:
            partidas_list.append(st.session_state.partidas[["Proyecto", "Nombre_Partida"]])
    if "p_info" in st.session_state and not st.session_state.p_info.empty and "Nombre_Partida" in st.session_state.p_info.columns:
        df_pinfo_p = st.session_state.p_info[["Proyecto", "Nombre_Partida"]]
        partidas_list.append(df_pinfo_p)
    if "tasks" in st.session_state and not st.session_state.tasks.empty and "Partida" in st.session_state.tasks.columns:
        df_tasks_p = st.session_state.tasks[["Proyecto", "Partida"]].rename(columns={"Partida": "Nombre_Partida"})
        partidas_list.append(df_tasks_p)

    if partidas_list:
        df_comb = pd.concat(partidas_list, ignore_index=True).drop_duplicates().reset_index(drop=True)
        df_comb = df_comb[df_comb["Nombre_Partida"].astype(str).str.strip() != ""].reset_index(drop=True)

        def _num_partida_sort(row_tuple):
            pos_orig, nom = row_tuple
            m = re.match(r"^\s*(\d+)(?:\.|\s|-|$)", str(nom).strip())
            if m:
                return (0, int(m.group(1)), pos_orig)
            return (1, pos_orig, pos_orig)

        grupos_ordenados = []
        for _, grp in df_comb.groupby("Proyecto", sort=False):
            pares = list( enumerate(grp["Nombre_Partida"].tolist()) )
            pares_ord = sorted(pares, key=_num_partida_sort)
            idxs_ord = [ grp.index[i] for i, _ in pares_ord ]
            grupos_ordenados.append(df_comb.loc[idxs_ord])

        st.session_state.partidas = (
            pd.concat(grupos_ordenados, ignore_index=True)
            if grupos_ordenados
            else pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])
        )
    else:
        st.session_state.partidas = pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])


def cargar_todas_las_tablas(forzar: bool = False):
    if "hashes_tablas" not in st.session_state:
        st.session_state.hashes_tablas = {}

    if (
        "proyectos" not in st.session_state
        or st.session_state.proyectos is None
        or st.session_state.proyectos.empty
    ) and not st.session_state.get("_initial_load_done", False):
        forzar = True
        st.session_state._initial_load_done = True

    if forzar:
        st.session_state.hubo_error_conexion = False
        st.session_state.pop("_cloud_xlsx_bytes", None)
        st.session_state.pop("_cloud_xlsx_tried", None)
        st.session_state.pop("_gsheets_direct_failed", None)

    _hubo_carga = False
    for key, (sheet_name, cols, bool_col) in TABLAS_ESTUDIO.items():
        if forzar or key not in st.session_state:
            df = cargar_tabla(conn, sheet_url, nube_ok, sheet_name, cols)
            if bool_col and bool_col in df.columns:
                df[bool_col] = df[bool_col].apply(to_bool)
            st.session_state[key] = df
            st.session_state.hashes_tablas[key] = calcular_hash_df(df)
            _hubo_carga = True

    for key, cols in TABLAS_DEPRECADAS.items():
        if key not in st.session_state:
            st.session_state[key] = pd.DataFrame(columns=cols)

    if "proyectos" in st.session_state and not st.session_state.proyectos.empty:
        st.session_state.hubo_error_conexion = False

    if _hubo_carga or "partidas" not in st.session_state:
        recalcular_partidas()


def forzar_importacion():
    st.session_state.hubo_error_conexion = False
    st.session_state._initial_load_done = False
    cargar_todas_las_tablas(forzar=True)
    clear_base_dfs()


def contar_tablas_pendientes() -> int:
    """Cuenta cuántas tablas tienen modificaciones locales pendientes de guardar."""
    if "hashes_tablas" not in st.session_state:
        return 0
    pendientes = 0
    for key in TABLAS_ESTUDIO:
        df_actual = st.session_state.get(key)
        if calcular_hash_df(df_actual) != st.session_state.hashes_tablas.get(key):
            pendientes += 1
    return pendientes


def sincronizar_cambios() -> tuple[bool, int]:
    if "hashes_tablas" not in st.session_state:
        st.session_state.hashes_tablas = {}

    tablas_guardadas = 0
    errores = []

    for key, (sheet_name, _, _) in TABLAS_ESTUDIO.items():
        df_actual = st.session_state.get(key)
        hash_actual = calcular_hash_df(df_actual)
        hash_previo = st.session_state.hashes_tablas.get(key)

        if hash_actual != hash_previo:
            ok = guardar_tabla(conn, sheet_url, nube_ok, df_actual, sheet_name)
            if ok:
                st.session_state.hashes_tablas[key] = hash_actual
                tablas_guardadas += 1
            else:
                errores.append(sheet_name)

    recalcular_partidas()
    clear_base_dfs()
    return (len(errores) == 0, tablas_guardadas)


cargar_todas_las_tablas(forzar=False)

if "vista_actual" not in st.session_state:
    st.session_state.vista_actual = "main"
if "proy_activo" not in st.session_state:
    st.session_state.proy_activo = None


# ==========================================
# 4. SIDEBAR Y CONTROLES DEL ESTUDIO
# ==========================================
with st.sidebar:
    render_sidebar_branding(logo_path=LOGO_PATH, subtitle="PROJECT & DESIGN MANAGEMENT")
    st.markdown(
        f"<div style='display:none;'>"
        f"<span style='color:{CHARCOAL_COLOR}; font-size:22px; font-weight:700; letter-spacing:0.04em;'>{APP_TITLE}</span> "
        f"<span style='font-size:10px; color:{CLAY_COLOR}; background-color:rgba(200, 90, 50, 0.12); "
        f"border:1px solid {CLAY_COLOR}; border-radius:4px; padding:2px 6px; vertical-align:middle; "
        f"font-family:monospace; font-weight:600;'>v2.0</span>"
        f"<p style='color:#6E665E; font-size:10px; letter-spacing:0.12em; text-transform:uppercase; margin-top:4px;'>Architecture & Interior</p>"
        f"</div>",
        unsafe_allow_html=True,
    )

    if st.session_state.vista_actual in ["proyecto", "dashboard"] and st.session_state.proy_activo:
        if st.button("⬅ VOLVER AL PORTAFOLIO", use_container_width=True):
            st.session_state.vista_actual = "main"
            st.session_state.proy_activo = None
            clear_base_dfs()
            st.rerun()
        st.divider()
        render_editor_valor_contrato(
            st.session_state.proy_activo,
            key_prefix="sb",
            other_prefix="ft",
            show_summary_box=True,
        )
        st.divider()

    socios_cat = obtener_catalogo_estudio("socios")
    lista_socios, _ = render_sidebar_socio_chip(socios_cat)

    st.divider()

    # Estado de conexión y cambios pendientes
    modo_bd = "Google Sheets (Nube)" if nube_ok else "Base Local / Drive (Excel)"
    cambios_pend = contar_tablas_pendientes()
    badge_pend = (
        f"<span class='cota-pulse-dot pending'></span><span style='color:{CLAY_COLOR}; font-weight:700;'>{cambios_pend} cambio(s) sin guardar</span>"
        if cambios_pend > 0
        else "<span class='cota-pulse-dot synced'></span><span style='color:#4A7C59; font-weight:700;'>Sincronizado al día</span>"
    )
    st.markdown(
        f"<div class='cota-sidebar-status'>"
        f"<div style='color:#6E665E; font-size:11px;'><b>Origen:</b> {modo_bd}</div>"
        f"<div style='margin-top:4px;'>{badge_pend}</div>"
        f"</div>",
        unsafe_allow_html=True,
    )

    if st.session_state.get("hubo_error_conexion", False):
        st.warning("Conexión en Pausa")
        st.info("Verifica las pestañas de Google Sheets antes de sincronizar.")
        if st.button("REINTENTAR CONEXIÓN", type="primary", use_container_width=True):
            with st.spinner("Reconectando con Google Sheets..."):
                forzar_importacion()
                st.toast("Conexión restablecida.", icon="🔄")
                st.rerun()
    else:
        lbl_guardar = f"💾 GUARDAR CAMBIOS ({cambios_pend})" if cambios_pend > 0 else "💾 GUARDAR CAMBIOS"
        if st.button(lbl_guardar, type="primary", use_container_width=True):
            with st.spinner("Sincronizando cambios..."):
                exito, cantidad = sincronizar_cambios()
                if exito and cantidad > 0:
                    st.toast(f"Guardado exitoso ({cantidad} tabla(s) actualizada(s)).", icon="✅")
                    st.success(f"Guardado exitoso ({cantidad} tabla(s) actualizada(s)).")
                elif exito and cantidad == 0:
                    st.toast("Todo está al día. Sin cambios pendientes.", icon="✨")
                else:
                    st.error("Error al sincronizar una o más tablas.")

        if st.button("🔄 ACTUALIZAR DATOS", use_container_width=True):
            with st.spinner("Cargando datos recientes..."):
                forzar_importacion()
                st.toast("Datos actualizados desde la fuente.", icon="🔄")
                st.rerun()


# ==========================================
# 5. ENCABEZADO Y ENRUTAMIENTO
# ==========================================
_hoy_hdr = get_now().date()
_meses_cortos_hdr = ["", "Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
_fecha_hdr_txt = f"{_hoy_hdr.day:02d} {_meses_cortos_hdr[_hoy_hdr.month]} {_hoy_hdr.year}"
if st.session_state.vista_actual in ["proyecto", "dashboard"] and st.session_state.proy_activo:
    _hdr_badge = f"📂 {st.session_state.proy_activo} · {_fecha_hdr_txt}"
else:
    _n_proys_hdr = (
        len(st.session_state.proyectos[~st.session_state.proyectos["Archivado"].apply(to_bool)])
        if ("proyectos" in st.session_state and not st.session_state.proyectos.empty and "Archivado" in st.session_state.proyectos.columns)
        else len(st.session_state.get("proyectos", []))
    )
    _hdr_badge = f"🏛️ {_n_proys_hdr} proyectos · {_fecha_hdr_txt}"

render_header(title=STUDIO_NAME or APP_TITLE, subtitle=APP_SUBTITLE, logo_path=LOGO_PATH, right_badge=_hdr_badge)

if st.session_state.vista_actual in ["proyecto", "dashboard"] and st.session_state.proy_activo:
    render_proyecto_view(st.session_state.proy_activo)
else:
    render_main_view(conn, sheet_url, nube_ok, lista_socios)
