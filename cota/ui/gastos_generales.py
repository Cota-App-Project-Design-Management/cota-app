"""
Interfaz gráfica del Módulo de Gastos Generales y Balanceo entre Socios.
Estética: Warm Architectural Atelier (#F7F4EF, #FAF8F5, #C85A32, #262320, #4A7C59, #C93B2B).
Reutilizable tanto en la pestaña principal 'GASTOS GENERALES' como dentro de 'FINANZAS'.
"""

import datetime
import hashlib
import html as html_lib

import pandas as pd
import streamlit as st

from cota.config import get_secret
from cota.db import COLS_GG, clear_base_dfs, get_proyectos_activos, obtener_catalogo_estudio
from cota.gastos_generales import (
    ESTADOS_PAGADO_GG,
    MESES_ES_GG,
    TIPO_GASTO,
    TIPO_INGRESO,
    TIPO_NETEO_COBRO,
    TIPO_NETEO_PAGO,
    TIPOS_GG_VALIDOS,
    aplicar_ediciones_gg,
    calcular_balanceo_gg,
    crear_movimiento_gg,
    crear_movimientos_neteo,
    detectar_ingresos_gg_cuadro_pagos,
    exportar_gastos_generales_excel,
    filtrar_df_gg,
    format_monto_signado,
    importar_ingresos_gg_cuadro_pagos,
    monto_signado_gg,
    normalizar_df_gg,
)
from cota.ui.components import render_lazy_download_button, render_metric_row
from cota.utils import format_currency, format_date, obtener_marca_estudio, parse_date, safe_float, safe_str


_PALETA_PILLS_PROYECTO = [
    ("#FBEAEA", "#9E2A2B", "#EFC5C5"),  # Rosa arcilla suave
    ("#E6F3EA", "#2B6141", "#B9DFC5"),  # Verde salvia
    ("#EFEBF8", "#5B3E8C", "#D4C6EE"),  # Lavanda arquitectura
    ("#E7F0F7", "#25557A", "#BFD8EB"),  # Azul pizarra
    ("#FDF0E2", "#A65416", "#F0D0AD"),  # Durazno / terracota suave
    ("#EFF2E1", "#546326", "#D2DBA8"),  # Oliva cálido
    ("#E4F3F2", "#1F6360", "#B5DFDC"),  # Verde agua suave
    ("#F6EAF2", "#7C3362", "#E4C1D9"),  # Ciruela suave
]

_PALETA_PILLS_SOCIO = [
    ("#EFECE6", "#262320", "#D3CBC0"),
    ("#FAEDE7", "#9E3E1C", "#EBC4B4"),
    ("#E8F0F6", "#234F70", "#C0D7E8"),
    ("#EAF3EC", "#2E6140", "#C0DEC8"),
    ("#F3ECF6", "#5D3873", "#D8C4E3"),
]


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int] | None:
    s = safe_str(hex_color).strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return None


def _estilo_pill_proyecto(proyecto: str, mapa_colores_proy: dict[str, str]) -> tuple[str, str, str]:
    """Retorna `(bg, text_color, border_color)` armonioso para el badge del proyecto."""
    p_c = safe_str(proyecto).strip()
    if not p_c or p_c.lower() == "sin proyecto":
        return ("#F5F3EF", "#8C8277", "#DFD9CE")
    if p_c.lower() == "general":
        return ("#EFECE6", "#4A453F", "#CFC8BC")

    raw_hex = safe_str(mapa_colores_proy.get(p_c, "")).strip().upper()
    if raw_hex and raw_hex not in ("#C85A32", "#00E5FF", "NAN", "NONE"):
        rgb = _hex_to_rgb(raw_hex)
        if rgb:
            r, g, b = rgb
            # Mezcla suave para fondo pastel y texto legible
            tr, tg, tb = int(r * 0.68), int(g * 0.68), int(b * 0.68)
            return (
                f"rgba({r},{g},{b},0.14)",
                f"rgb({tr},{tg},{tb})",
                f"rgba({r},{g},{b},0.38)",
            )

    idx = int(hashlib.md5(p_c.lower().encode("utf-8")).hexdigest()[:6], 16) % len(_PALETA_PILLS_PROYECTO)
    return _PALETA_PILLS_PROYECTO[idx]


def _estilo_pill_socio(socio: str, socios_orden: list[str]) -> tuple[str, str, str]:
    """Retorna `(bg, text_color, border_color)` consistente para cada socio."""
    s_c = safe_str(socio).strip()
    if not s_c or s_c.lower() == "sin asignar":
        return ("#F5F3EF", "#8C8277", "#DFD9CE")
    if s_c in socios_orden:
        idx = socios_orden.index(s_c) % len(_PALETA_PILLS_SOCIO)
    else:
        idx = int(hashlib.md5(s_c.lower().encode("utf-8")).hexdigest()[:6], 16) % len(_PALETA_PILLS_SOCIO)
    return _PALETA_PILLS_SOCIO[idx]


def _obtener_nombre_estudio_gg() -> str:
    """Obtiene el nombre dinámico del estudio sin valores propios fijos."""
    marca = obtener_marca_estudio()
    nom = safe_str(marca.get("studio_name", "")).strip()
    if nom:
        return nom
    for k in ("Studio Name", "STUDIO_NAME", "Studio_Name", "studio_name"):
        v = safe_str(get_secret(k, "")).strip()
        if v:
            return v
    return "Estudio"


def _df_gg_fingerprint(df: pd.DataFrame) -> str:
    if df is None or df.empty:
        return "empty"
    return hashlib.md5(df.to_csv(index=False).encode("utf-8")).hexdigest()


def _limpiar_filtros_gg(k_soc: str, k_proy: str, k_tipo: str, k_pag: str, k_anio: str, k_mes: str, k_busq: str):
    """Callback `on_click` seguro para restablecer todos los filtros antes de instanciar widgets."""
    st.session_state[k_soc] = []
    st.session_state[k_proy] = []
    st.session_state[k_tipo] = []
    st.session_state[k_pag] = "Todos"
    st.session_state[k_anio] = "Todos"
    st.session_state[k_mes] = "Todos"
    st.session_state[k_busq] = ""


def _on_gg_editor_change(
    orig_ids_key: str,
    widget_key: str,
    counter_key: str,
    sig_key: str,
    default_socio: str,
):
    """Callback en vivo para sincronizar ediciones del `st.data_editor` en `st.session_state.gg_log`."""
    edits = st.session_state.get(widget_key)
    if not edits or not isinstance(edits, dict):
        return
    has_changes = bool(
        edits.get("edited_rows") or edits.get("deleted_rows") or edits.get("added_rows")
    )
    if not has_changes:
        return

    orig_ids = st.session_state.get(orig_ids_key, [])
    df_master = st.session_state.get("gg_log", pd.DataFrame(columns=COLS_GG))
    df_updated = aplicar_ediciones_gg(
        df_master=df_master,
        orig_ids=orig_ids,
        edits=edits,
        default_socio=default_socio,
    )
    st.session_state.gg_log = df_updated
    st.session_state.pop(sig_key, None)
    st.session_state[counter_key] = st.session_state.get(counter_key, 0) + 1
    clear_base_dfs()


def _render_tabla_balanceo_html(balanceo: dict, studio_lbl: str) -> str:
    """Genera el cuadro HTML de Balanceo / Neteo entre socios."""
    socios = balanceo.get("socios", [])
    por_soc = balanceo.get("por_socio", {})
    tot_est = balanceo.get("total_estudio", 0.0)
    cada_uno = balanceo.get("cada_uno", 0.0)

    def _color_val(v: float) -> str:
        if v > 0.005:
            return "#2B7A3D"
        if v < -0.005:
            return "#C93B2B"
        return "#6E665E"

    rows_html = []
    for soc in socios:
        t_s = por_soc[soc]["total"]
        col_s = _color_val(t_s)
        rows_html.append(
            f"<tr>"
            f"<td style='padding:8px 12px; color:#262320; border-bottom:1px solid #EFECE6;'>Total {html_lib.escape(soc)}:</td>"
            f"<td style='padding:8px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-weight:600; color:{col_s}; border-bottom:1px solid #EFECE6;'>{format_monto_signado(t_s)}</td>"
            f"<td style='padding:8px 12px; text-align:right; font-size:11px; color:#8C8277; border-bottom:1px solid #EFECE6;'>{por_soc[soc]['movimientos']} mov.</td>"
            f"</tr>"
        )

    rows_html.append(
        f"<tr style='background:#FAF8F5;'>"
        f"<td style='padding:9px 12px; font-weight:700; color:#262320; border-bottom:1px solid #DFD9CE;'>Total {html_lib.escape(studio_lbl)}:</td>"
        f"<td style='padding:9px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-weight:700; color:{_color_val(tot_est)}; border-bottom:1px solid #DFD9CE;'>{format_monto_signado(tot_est)}</td>"
        f"<td style='padding:9px 12px; text-align:right; font-size:11px; color:#6E665E; border-bottom:1px solid #DFD9CE;'>{len(socios)} socios</td>"
        f"</tr>"
    )
    rows_html.append(
        f"<tr style='background:#FAF8F5;'>"
        f"<td style='padding:9px 12px; font-weight:700; color:#262320; border-bottom:2px solid #DFD9CE;'>Cada uno:</td>"
        f"<td style='padding:9px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-weight:700; color:{_color_val(cada_uno)}; border-bottom:2px solid #DFD9CE;'>{format_monto_signado(cada_uno)}</td>"
        f"<td style='padding:9px 12px; text-align:right; font-size:11px; color:#6E665E; border-bottom:2px solid #DFD9CE;'>cuota equitativa</td>"
        f"</tr>"
    )

    for soc in socios:
        diff_s = por_soc[soc]["diferencia"]
        col_d = _color_val(diff_s)
        if diff_s >= 0.01:
            badge_d = "<span style='background:#E6F3EA; color:#2B6141; border:1px solid #B9DFC5; border-radius:999px; padding:2px 8px; font-size:10.5px; font-weight:600;'>Debe transferir</span>"
        elif diff_s <= -0.01:
            badge_d = "<span style='background:#FBEAEA; color:#9E2A2B; border:1px solid #EFC5C5; border-radius:999px; padding:2px 8px; font-size:10.5px; font-weight:600;'>Por recibir</span>"
        else:
            badge_d = "<span style='background:#EFECE6; color:#6E665E; border:1px solid #DFD9CE; border-radius:999px; padding:2px 8px; font-size:10.5px; font-weight:600;'>Cuadrado</span>"

        rows_html.append(
            f"<tr>"
            f"<td style='padding:8px 12px; color:#262320; border-bottom:1px solid #EFECE6;'>Diferencia {html_lib.escape(soc)}:</td>"
            f"<td style='padding:8px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-weight:700; color:{col_d}; border-bottom:1px solid #EFECE6;'>{format_monto_signado(diff_s)}</td>"
            f"<td style='padding:8px 12px; text-align:right; border-bottom:1px solid #EFECE6;'>{badge_d}</td>"
            f"</tr>"
        )

    return (
        "<div style='background:#FFFFFF; border:1px solid #DFD9CE; border-top:3px solid #C85A32; border-radius:10px; overflow:hidden; margin-bottom:10px;'>"
        "<div style='background:#FAF8F5; padding:10px 14px; border-bottom:1px solid #DFD9CE; display:flex; justify-content:space-between; align-items:center;'>"
        "<span style='font-weight:700; font-size:13px; color:#262320; letter-spacing:0.02em;'>⚖️ BALANCEO Y NETEO ENTRE SOCIOS</span>"
        "<span style='font-size:11px; color:#6E665E; font-family:\"JetBrains Mono\", monospace;'>Solo Pagado = SI</span>"
        "</div>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table>"
        "</div>"
    )


def _render_tabla_resumen_html(balanceo: dict) -> str:
    """Genera el cuadro HTML de Resumen (Ingresos vs Gastos) por socio."""
    socios = balanceo.get("socios", [])
    por_soc = balanceo.get("por_socio", {})
    tot_ing = balanceo.get("resumen_ingresos_total", 0.0)
    tot_gas = balanceo.get("resumen_gastos_total", 0.0)
    tot_dif = balanceo.get("resumen_diferencia", 0.0)
    tiene_neteos = balanceo.get("tiene_neteos", False)

    col_dif = "#2B7A3D" if tot_dif >= 0 else "#C93B2B"
    extra_hdr = "<th style='padding:8px 12px; text-align:right; color:#6E665E; font-size:11.5px; text-transform:uppercase;'>Neteos</th>" if tiene_neteos else ""

    rows_html = []
    for soc in socios:
        ds = por_soc[soc]
        net_op = ds["neto_operativo"]
        col_no = "#2B7A3D" if net_op >= 0 else "#C93B2B"
        extra_td = (
            f"<td style='padding:8px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; color:#2E6F8E; border-bottom:1px solid #EFECE6;'>{format_monto_signado(ds['neteo_neto'], show_plus=True)}</td>"
            if tiene_neteos
            else ""
        )
        rows_html.append(
            f"<tr>"
            f"<td style='padding:8px 12px; font-weight:600; color:#262320; border-bottom:1px solid #EFECE6;'>{html_lib.escape(soc)}</td>"
            f"<td style='padding:8px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; color:#2B7A3D; border-bottom:1px solid #EFECE6;'>{format_currency(ds['ingresos'])}</td>"
            f"<td style='padding:8px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; color:#C93B2B; border-bottom:1px solid #EFECE6;'>{format_currency(ds['gastos'])}</td>"
            f"<td style='padding:8px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-weight:600; color:{col_no}; border-bottom:1px solid #EFECE6;'>{format_monto_signado(net_op)}</td>"
            f"{extra_td}"
            f"</tr>"
        )

    extra_tot = "<td style='padding:9px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; color:#6E665E; border-bottom:1px solid #DFD9CE;'>S/ 0.00</td>" if tiene_neteos else ""
    colspan_dif = 4 if tiene_neteos else 3

    rows_html.append(
        f"<tr style='background:#FAF8F5;'>"
        f"<td style='padding:9px 12px; font-weight:700; color:#262320; border-bottom:1px solid #DFD9CE;'>Total</td>"
        f"<td style='padding:9px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-weight:700; color:#2B7A3D; border-bottom:1px solid #DFD9CE;'>{format_currency(tot_ing)}</td>"
        f"<td style='padding:9px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-weight:700; color:#C93B2B; border-bottom:1px solid #DFD9CE;'>{format_currency(tot_gas)}</td>"
        f"<td style='padding:9px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-weight:700; color:{col_dif}; border-bottom:1px solid #DFD9CE;'>{format_monto_signado(tot_dif)}</td>"
        f"{extra_tot}"
        f"</tr>"
    )
    rows_html.append(
        f"<tr style='background:#EFECE6;'>"
        f"<td style='padding:9px 12px; font-weight:700; color:#262320;'>Diferencia (Ingresos - Gastos):</td>"
        f"<td colspan='{colspan_dif}' style='padding:9px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-size:14px; font-weight:700; color:{col_dif};'>{format_monto_signado(tot_dif)}</td>"
        f"</tr>"
    )

    return (
        "<div style='background:#FFFFFF; border:1px solid #DFD9CE; border-top:3px solid #4A7C59; border-radius:10px; overflow:hidden; margin-bottom:10px;'>"
        "<div style='background:#FAF8F5; padding:10px 14px; border-bottom:1px solid #DFD9CE; display:flex; justify-content:space-between; align-items:center;'>"
        "<span style='font-weight:700; font-size:13px; color:#262320; letter-spacing:0.02em;'>📊 RESUMEN INGRESOS VS GASTOS</span>"
        "<span style='font-size:11px; color:#6E665E; font-family:\"JetBrains Mono\", monospace;'>Consolidado por socio</span>"
        "</div>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead><tr style='background:#FAF8F5; border-bottom:1px solid #DFD9CE;'>"
        "<th style='padding:8px 12px; text-align:left; color:#6E665E; font-size:11.5px; text-transform:uppercase;'>Resumen</th>"
        "<th style='padding:8px 12px; text-align:right; color:#6E665E; font-size:11.5px; text-transform:uppercase;'>Ingresos</th>"
        "<th style='padding:8px 12px; text-align:right; color:#6E665E; font-size:11.5px; text-transform:uppercase;'>Gastos</th>"
        "<th style='padding:8px 12px; text-align:right; color:#6E665E; font-size:11.5px; text-transform:uppercase;'>Saldo Neto</th>"
        f"{extra_hdr}"
        "</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table>"
        "</div>"
    )


def _render_tabla_unificada_html(
    df_vis: pd.DataFrame,
    mapa_colores_proy: dict[str, str],
    socios_orden: list[str],
) -> str:
    """Renderiza la tabla unificada de movimientos con badges de Proyecto, Socio, Pagado y Monto signado."""
    if df_vis.empty:
        return ""

    rows_html = []
    tot_ing = 0.0
    tot_gas = 0.0
    tot_sig = 0.0

    for idx_i, (_, row) in enumerate(df_vis.iterrows(), start=1):
        soc = safe_str(row.get("Responsable", "")).strip() or "Sin asignar"
        proy = safe_str(row.get("Proyecto", "")).strip() or "Sin Proyecto"
        conc = safe_str(row.get("Concepto", "")).strip() or "—"
        tipo = safe_str(row.get("Tipo", TIPO_GASTO)).strip() or TIPO_GASTO
        fecha_disp = format_date(row.get("Fecha", ""), default="—")
        pag = safe_str(row.get("Pagado", "SI")).strip().upper()
        monto = safe_float(row.get("Monto", 0.0), 0.0)
        notas = safe_str(row.get("Notas", "")).strip()
        origen = safe_str(row.get("Origen_Ref", "")).strip()

        m_sig = monto_signado_gg(tipo, monto)
        tot_sig = round(tot_sig + m_sig, 2)
        if tipo == TIPO_INGRESO:
            tot_ing = round(tot_ing + monto, 2)
        elif tipo == TIPO_GASTO:
            tot_gas = round(tot_gas + monto, 2)

        s_bg, s_fg, s_bd = _estilo_pill_socio(soc, socios_orden)
        p_bg, p_fg, p_bd = _estilo_pill_proyecto(proy, mapa_colores_proy)

        if pag == "SI":
            pag_html = "<span style='display:inline-block; background:#E4F2E7; color:#2B6141; border:1px solid #B8DFC1; border-radius:999px; padding:2px 10px; font-size:11px; font-weight:700;'>SI</span>"
        else:
            pag_html = "<span style='display:inline-block; background:#FDF2DC; color:#9A5B00; border:1px solid #EED096; border-radius:999px; padding:2px 10px; font-size:11px; font-weight:700;'>NO</span>"

        if tipo == TIPO_INGRESO:
            tipo_html = "<span style='color:#2B7A3D; font-weight:600; font-size:11.5px;'>● Ingreso</span>"
            m_color = "#2B7A3D"
            m_txt = format_monto_signado(m_sig, show_plus=False)
        elif tipo == TIPO_GASTO:
            tipo_html = "<span style='color:#C93B2B; font-weight:600; font-size:11.5px;'>● Gasto</span>"
            m_color = "#C93B2B"
            m_txt = format_monto_signado(m_sig, show_plus=False)
        else:
            lbl_net = "Neteo +" if tipo == TIPO_NETEO_COBRO else "Neteo -"
            tipo_html = f"<span style='color:#2E6F8E; font-weight:600; font-size:11.5px;'>⇄ {lbl_net}</span>"
            m_color = "#2E6F8E"
            m_txt = format_monto_signado(m_sig, show_plus=True)

        nota_sub = ""
        sub_parts = []
        if notas:
            sub_parts.append(html_lib.escape(notas))
        if origen.startswith("CPGG::"):
            sub_parts.append("Cuadro de Pagos")
        if sub_parts:
            nota_sub = f"<div style='font-size:11px; color:#8C8277; margin-top:2px;'>{' · '.join(sub_parts)}</div>"

        row_bg = "#FFFFFF" if idx_i % 2 == 1 else "#FCFBF9"
        row_opacity = "opacity:0.78;" if pag == "NO" else ""

        rows_html.append(
            f"<tr style='background:{row_bg}; {row_opacity}'>"
            f"<td style='padding:8px 10px; text-align:center; color:#8C8277; font-size:11.5px; font-family:\"JetBrains Mono\", monospace; border-bottom:1px solid #EFECE6;'>{idx_i}</td>"
            f"<td style='padding:8px 10px; border-bottom:1px solid #EFECE6; white-space:nowrap;'>"
            f"  <span style='display:inline-block; background:{s_bg}; color:{s_fg}; border:1px solid {s_bd}; border-radius:999px; padding:2px 9px; font-size:11.5px; font-weight:600;'>{html_lib.escape(soc)}</span>"
            f"</td>"
            f"<td style='padding:8px 10px; border-bottom:1px solid #EFECE6; white-space:nowrap;'>"
            f"  <span style='display:inline-block; background:{p_bg}; color:{p_fg}; border:1px solid {p_bd}; border-radius:999px; padding:2px 9px; font-size:11.5px; font-weight:600;'>{html_lib.escape(proy)}</span>"
            f"</td>"
            f"<td style='padding:8px 10px; color:#262320; border-bottom:1px solid #EFECE6;'>"
            f"  <div style='font-weight:500;'>{html_lib.escape(conc)}</div>{nota_sub}"
            f"</td>"
            f"<td style='padding:8px 10px; text-align:center; border-bottom:1px solid #EFECE6; white-space:nowrap;'>{tipo_html}</td>"
            f"<td style='padding:8px 10px; text-align:center; font-family:\"JetBrains Mono\", monospace; font-size:12px; color:#6E665E; border-bottom:1px solid #EFECE6; white-space:nowrap;'>{fecha_disp}</td>"
            f"<td style='padding:8px 10px; text-align:center; border-bottom:1px solid #EFECE6;'>{pag_html}</td>"
            f"<td style='padding:8px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-weight:700; color:{m_color}; border-bottom:1px solid #EFECE6; white-space:nowrap;'>{m_txt}</td>"
            f"</tr>"
        )

    tot_col = "#2B7A3D" if tot_sig >= 0 else "#C93B2B"
    return (
        "<div style='background:#FFFFFF; border:1px solid #DFD9CE; border-radius:10px; overflow:hidden;'>"
        "<div style='max-height:540px; overflow-y:auto; overflow-x:auto;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:13px;'>"
        "<thead style='position:sticky; top:0; z-index:2; background:#FAF8F5; box-shadow:inset 0 -1px 0 #DFD9CE;'>"
        "<tr>"
        "<th style='padding:10px; text-align:center; color:#6E665E; font-size:11px; text-transform:uppercase; width:42px;'>#</th>"
        "<th style='padding:10px; text-align:left; color:#6E665E; font-size:11px; text-transform:uppercase;'>Socio</th>"
        "<th style='padding:10px; text-align:left; color:#6E665E; font-size:11px; text-transform:uppercase;'>Proyecto</th>"
        "<th style='padding:10px; text-align:left; color:#6E665E; font-size:11px; text-transform:uppercase;'>Producto / Servicio</th>"
        "<th style='padding:10px; text-align:center; color:#6E665E; font-size:11px; text-transform:uppercase;'>Tipo</th>"
        "<th style='padding:10px; text-align:center; color:#6E665E; font-size:11px; text-transform:uppercase;'>Fecha</th>"
        "<th style='padding:10px; text-align:center; color:#6E665E; font-size:11px; text-transform:uppercase;'>Pagado</th>"
        "<th style='padding:10px 12px; text-align:right; color:#6E665E; font-size:11px; text-transform:uppercase;'>Monto</th>"
        "</tr>"
        "</thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "<tfoot style='position:sticky; bottom:0; background:#EFECE6; box-shadow:inset 0 1px 0 #DFD9CE;'>"
        "<tr>"
        f"<td colspan='4' style='padding:10px 12px; font-weight:700; color:#262320;'>SUBTOTAL VISTA FILTRADA ({len(df_vis)} movimientos)</td>"
        f"<td colspan='3' style='padding:10px 12px; text-align:right; font-size:12px; color:#6E665E; font-family:\"JetBrains Mono\", monospace;'>Ingresos: <b style='color:#2B7A3D;'>{format_currency(tot_ing)}</b> · Gastos: <b style='color:#C93B2B;'>{format_currency(tot_gas)}</b></td>"
        f"<td style='padding:10px 12px; text-align:right; font-family:\"JetBrains Mono\", monospace; font-weight:700; font-size:13.5px; color:{tot_col};'>{format_monto_signado(tot_sig)}</td>"
        "</tr>"
        "</tfoot>"
        "</table>"
        "</div>"
        "</div>"
    )


def render_modulo_gastos_generales(
    lista_socios: list[str] | None = None,
    fecha_hoy: datetime.date | None = None,
    key_prefix: str = "gg",
    mostrar_volver_finanzas: bool = False,
):
    """Renderiza el Módulo completo de Gastos Generales, Ingresos GG y Balanceo entre Socios."""
    if fecha_hoy is None:
        fecha_hoy = datetime.date.today()

    if "gg_log" not in st.session_state or not isinstance(st.session_state.gg_log, pd.DataFrame):
        st.session_state.gg_log = pd.DataFrame(columns=COLS_GG)

    df_gg_all = normalizar_df_gg(st.session_state.gg_log)

    # Catálogos dinámicos de socios y proyectos
    socios_cat = list(lista_socios) if lista_socios else obtener_catalogo_estudio("socios")
    socios_en_gg = [
        s for s in df_gg_all["Responsable"].dropna().astype(str).str.strip().unique().tolist()
        if s
    ]
    socios_todos = list(dict.fromkeys([safe_str(s).strip() for s in socios_cat if safe_str(s).strip()] + socios_en_gg))
    if not socios_todos:
        socios_todos = ["Socio 1", "Socio 2"]

    socio_activo = safe_str(st.session_state.get("socio_activo", "")).strip()
    if socio_activo not in socios_todos:
        socio_activo = socios_todos[0]

    df_proy_all = st.session_state.get("proyectos", pd.DataFrame())
    df_proy_act = get_proyectos_activos(df_proy_all)
    proy_activos = (
        [safe_str(n).strip() for n in df_proy_act["Nombre"].tolist() if safe_str(n).strip()]
        if not df_proy_act.empty and "Nombre" in df_proy_act.columns
        else []
    )
    proy_en_gg = [
        p for p in df_gg_all["Proyecto"].dropna().astype(str).str.strip().unique().tolist()
        if p and p.lower() != "general"
    ]
    proyectos_opciones = ["General"] + list(dict.fromkeys(proy_activos + proy_en_gg))

    mapa_colores_proy: dict[str, str] = {}
    if isinstance(df_proy_all, pd.DataFrame) and not df_proy_all.empty and "Nombre" in df_proy_all.columns:
        for _, pr in df_proy_all.iterrows():
            pn = safe_str(pr.get("Nombre", "")).strip()
            if pn:
                mapa_colores_proy[pn] = safe_str(pr.get("Color", "")).strip()

    studio_lbl = _obtener_nombre_estudio_gg()
    marca_est = obtener_marca_estudio()

    # =====================================================
    # 1. ENCABEZADO
    # =====================================================
    if mostrar_volver_finanzas:
        c_back, c_head = st.columns([2.1, 7.9])
        with c_back:
            if st.button("⬅ VOLVER A FINANZAS", key=f"{key_prefix}_btn_volver_fin", use_container_width=True):
                st.session_state.modulo_caja_chica_abierto = False
                st.rerun()
        with c_head:
            st.markdown("### 💼 GASTOS GENERALES Y BALANCEO ENTRE SOCIOS")
    else:
        st.markdown("### 💼 GASTOS GENERALES Y BALANCEO ENTRE SOCIOS")

    st.caption(
        "Registro unificado de gastos por proyecto e ingresos de gastos generales por socio, "
        "con cuadre automático (neteo) sobre los movimientos marcados con **Pagado = SI**."
    )

    # Detectar ingresos GG pendientes de importar desde Cuadro de Pagos Semanales
    info_imp_cp = detectar_ingresos_gg_cuadro_pagos(df_proy_all, df_gg_all, incluir_archivados=False)
    pend_imp_cp = info_imp_cp["pendientes"]
    ya_imp_cp = info_imp_cp["ya_importados"]

    # Socios que participan en el balanceo (estado persistido por prefijo)
    k_soc_bal = f"{key_prefix}_socios_balanceo"
    if k_soc_bal in st.session_state:
        prev_sb = [s for s in st.session_state[k_soc_bal] if s in socios_todos]
        if prev_sb:
            st.session_state[k_soc_bal] = prev_sb
        else:
            st.session_state[k_soc_bal] = list(socios_todos)
    socios_bal_default = st.session_state.get(k_soc_bal, list(socios_todos))

    # =====================================================
    # 2. BARRA DE FILTROS UNIFICADA (para definir alcance y tabla)
    # =====================================================
    anios_set = set()
    tiene_sin_fecha = False
    for f_raw in df_gg_all["Fecha"].tolist():
        d_f = parse_date(f_raw)
        if d_f is not None:
            anios_set.add(str(d_f.year))
        else:
            tiene_sin_fecha = True
    anios_opts = ["Todos"] + sorted(list(anios_set), reverse=True) + (["Sin fecha"] if tiene_sin_fecha else [])
    meses_opts = ["Todos"] + MESES_ES_GG[1:]

    proy_filtro_opts = list(proyectos_opciones)
    if (df_gg_all["Proyecto"].str.strip() == "").any():
        proy_filtro_opts.append("Sin Proyecto")

    soc_filtro_opts = list(socios_todos)
    if (df_gg_all["Responsable"].str.strip() == "").any():
        soc_filtro_opts.append("Sin asignar")

    k_f_soc = f"{key_prefix}_f_socio"
    k_f_proy = f"{key_prefix}_f_proy"
    k_f_tipo = f"{key_prefix}_f_tipo"
    k_f_pag = f"{key_prefix}_f_pagado"
    k_f_anio = f"{key_prefix}_f_anio"
    k_f_mes = f"{key_prefix}_f_mes"
    k_f_busq = f"{key_prefix}_f_busq"

    # Validar valores en session_state contra opciones vigentes
    if k_f_soc in st.session_state:
        st.session_state[k_f_soc] = [x for x in st.session_state[k_f_soc] if x in soc_filtro_opts]
    if k_f_proy in st.session_state:
        st.session_state[k_f_proy] = [x for x in st.session_state[k_f_proy] if x in proy_filtro_opts]
    if k_f_anio in st.session_state and st.session_state[k_f_anio] not in anios_opts:
        st.session_state[k_f_anio] = "Todos"
    if k_f_mes in st.session_state and st.session_state[k_f_mes] not in meses_opts:
        st.session_state[k_f_mes] = "Todos"

    # Calcular alcance preliminar del balanceo (según filtros de Proyecto, Año, Mes, Búsqueda)
    f_proy_cur = st.session_state.get(k_f_proy, [])
    f_anio_cur = st.session_state.get(k_f_anio, "Todos")
    f_mes_cur = st.session_state.get(k_f_mes, "Todos")
    f_busq_cur = st.session_state.get(k_f_busq, "")
    f_soc_cur = st.session_state.get(k_f_soc, [])
    f_tipo_cur = st.session_state.get(k_f_tipo, [])
    f_pag_cur = st.session_state.get(k_f_pag, "Todos")

    df_scope_bal_pre = filtrar_df_gg(
        df_gg_all,
        socios=None,
        proyectos=f_proy_cur or None,
        tipos=None,
        pagado="Todos",
        anio=f_anio_cur,
        mes=f_mes_cur,
        busqueda=f_busq_cur,
    )
    balanceo_pre = calcular_balanceo_gg(df_scope_bal_pre, socios_balanceo=socios_bal_default)
    df_filt_pre = filtrar_df_gg(
        df_gg_all,
        socios=f_soc_cur or None,
        proyectos=f_proy_cur or None,
        tipos=f_tipo_cur or None,
        pagado=f_pag_cur,
        anio=f_anio_cur,
        mes=f_mes_cur,
        busqueda=f_busq_cur,
    )

    # =====================================================
    # 3. BARRA DE ACCIONES RÁPIDAS
    # =====================================================
    ca1, ca2, ca3, ca4 = st.columns([2.6, 2.8, 2.4, 2.2])

    with ca1:
        with st.popover("➕ NUEVO MOVIMIENTO", use_container_width=True):
            st.markdown("##### Registrar Gasto o Ingreso GG")
            tipo_sel_lbl = st.radio(
                "Tipo de movimiento:",
                options=["🔴 Gasto (Egreso)", "🟢 Ingreso GG (Depósito)"],
                horizontal=True,
                key=f"{key_prefix}_add_tipo_radio",
            )
            es_ingreso_new = "Ingreso" in tipo_sel_lbl

            with st.form(f"{key_prefix}_form_add_gg", clear_on_submit=True):
                c_f1, c_f2 = st.columns(2)
                idx_soc_def = socios_todos.index(socio_activo) if socio_activo in socios_todos else 0
                add_socio = c_f1.selectbox("Socio", options=socios_todos, index=idx_soc_def)
                add_proy_sel = c_f2.selectbox(
                    "Proyecto",
                    options=proyectos_opciones + ["+ Otro proyecto..."],
                    index=0,
                )
                add_proy_custom = st.text_input(
                    "Nombre de otro proyecto (si elegiste '+ Otro proyecto...')",
                    placeholder="Ej. La Floresta",
                ).strip()

                add_conc = st.text_input(
                    "Producto / Servicio",
                    placeholder="Gastos Generales" if es_ingreso_new else "Ej. Gasolina, Peaje, Arena y cemento...",
                ).strip()

                c_f3, c_f4, c_f5 = st.columns([2.2, 2.2, 1.6])
                add_monto = c_f3.number_input("Monto (S/)", min_value=0.0, step=10.0, format="%.2f")
                add_fecha = c_f4.date_input("Fecha", value=fecha_hoy)
                add_pagado = c_f5.selectbox("Pagado", options=ESTADOS_PAGADO_GG, index=0)

                add_sin_fecha = st.checkbox("Dejar fecha vacía", value=False)
                add_dividir = False
                if es_ingreso_new and len(socios_bal_default) >= 2:
                    add_dividir = st.checkbox(
                        f"Dividir ingreso en partes iguales entre {', '.join(socios_bal_default)}",
                        value=False,
                        help="Crea un registro por socio con el monto dividido equitativamente.",
                    )
                add_notas = st.text_input("Notas (opcional)", placeholder="Comprobante, banco o referencia").strip()

                if st.form_submit_button("GUARDAR MOVIMIENTO", type="primary", use_container_width=True):
                    proy_final = (
                        add_proy_custom
                        if add_proy_sel == "+ Otro proyecto..." and add_proy_custom
                        else ("General" if add_proy_sel == "+ Otro proyecto..." else add_proy_sel)
                    )
                    conc_final = add_conc or ("Gastos Generales" if es_ingreso_new else "")
                    if add_monto <= 0:
                        st.error("Ingresa un monto mayor a S/ 0.00.")
                    elif not conc_final:
                        st.error("Ingresa el detalle del Producto / Servicio.")
                    else:
                        nuevas = crear_movimiento_gg(
                            proyecto=proy_final,
                            responsable=add_socio,
                            concepto=conc_final,
                            monto=add_monto,
                            tipo=TIPO_INGRESO if es_ingreso_new else TIPO_GASTO,
                            fecha="" if add_sin_fecha else add_fecha,
                            pagado=add_pagado,
                            notas=add_notas,
                            dividir_entre_socios=socios_bal_default if add_dividir else None,
                        )
                        df_new_rows = pd.DataFrame(nuevas, columns=COLS_GG)
                        st.session_state.gg_log = normalizar_df_gg(
                            pd.concat([df_gg_all, df_new_rows], ignore_index=True)
                        )
                        clear_base_dfs()
                        st.success(f"Se registró {len(nuevas)} movimiento(s) correctamente.")
                        st.rerun()

    with ca2:
        lbl_imp_btn = (
            f"📥 IMPORTAR GG DE PROYECTOS ({len(pend_imp_cp)})"
            if pend_imp_cp
            else "📥 IMPORTAR GG DE PROYECTOS"
        )
        with st.popover(lbl_imp_btn, use_container_width=True):
            st.markdown("##### Ingresos GG desde Cuadro de Pagos Semanales")
            st.caption(
                "Detecta los pagos registrados en la fila **Gastos Generales** del Cuadro de Pagos "
                "de cada proyecto para asignarlos al socio que recibió el depósito (o dividirlos)."
            )
            if not pend_imp_cp:
                if ya_imp_cp:
                    st.success(f"Todos los pagos de Gastos Generales detectados ({len(ya_imp_cp)}) ya fueron importados.")
                else:
                    st.info("No se detectaron pagos registrados en la fila 'Gastos Generales' de los proyectos activos.")
            else:
                opc_dest_imp = list(socios_todos)
                if len(socios_bal_default) >= 2:
                    opc_dest_imp.append("👥 Dividir equitativamente entre socios")

                with st.form(f"{key_prefix}_form_imp_cp"):
                    seleccion_items = []
                    for i_p, it in enumerate(pend_imp_cp):
                        c_i1, c_i2 = st.columns([5.6, 4.4])
                        est_tag = "SI" if it["pagado"] == "SI" else "NO (Por Pagar)"
                        f_lbl = f" · {format_date(it['fecha'])}" if it.get("fecha") else ""
                        mon_extra = (
                            f" ($ {it['monto_origen']:,.2f})" if it["moneda_origen"] == "USD" else ""
                        )
                        chk_it = c_i1.checkbox(
                            f"**{it['proyecto']}** · {it['semana_label']}{f_lbl} — **S/ {it['monto_soles']:,.2f}**{mon_extra} `[{est_tag}]`",
                            value=True,
                            key=f"{key_prefix}_imp_chk_{i_p}",
                        )
                        dest_it = c_i2.selectbox(
                            "Depositado a:",
                            options=opc_dest_imp,
                            index=opc_dest_imp.index(socio_activo) if socio_activo in opc_dest_imp else 0,
                            key=f"{key_prefix}_imp_dest_{i_p}",
                            label_visibility="collapsed",
                        )
                        if chk_it:
                            seleccion_items.append(
                                dict(
                                    it,
                                    destino="__DIVIDIR__" if dest_it.startswith("👥") else dest_it,
                                )
                            )

                    if st.form_submit_button("IMPORTAR SELECCIONADOS", type="primary", use_container_width=True):
                        if not seleccion_items:
                            st.warning("Selecciona al menos un pago para importar.")
                        else:
                            df_imp_out, cant_imp = importar_ingresos_gg_cuadro_pagos(
                                df_gg_all,
                                seleccion_items,
                                socios_split=socios_bal_default,
                            )
                            st.session_state.gg_log = df_imp_out
                            clear_base_dfs()
                            st.success(f"Se importaron {cant_imp} ingreso(s) de Gastos Generales.")
                            st.rerun()

                if ya_imp_cp:
                    st.caption(f"ℹ️ {len(ya_imp_cp)} pago(s) GG adicionales ya fueron importados anteriormente.")

    with ca3:
        transfs_pre = balanceo_pre.get("transferencias", [])
        with st.popover("🤝 REGISTRAR NETEO", use_container_width=True):
            st.markdown("##### Registrar Liquidación / Neteo entre Socios")
            st.caption(
                "Registra la transferencia entre socios para dejar los saldos en **S/ 0.00** "
                "sin alterar el total de Gastos, Ingresos ni Caja Chica de proyectos."
            )
            if len(socios_todos) < 2:
                st.info("Necesitas al menos 2 socios configurados en Base de Datos → Socios.")
            else:
                def_de = transfs_pre[0]["de"] if transfs_pre else socios_todos[0]
                def_a = transfs_pre[0]["a"] if transfs_pre else (socios_todos[1] if len(socios_todos) > 1 else socios_todos[0])
                def_m = float(transfs_pre[0]["monto"]) if transfs_pre else 0.0

                if transfs_pre:
                    for tr in transfs_pre:
                        st.info(f"Sugerido: **{tr['de']}** transfiere **S/ {tr['monto']:,.2f}** a **{tr['a']}**")

                with st.form(f"{key_prefix}_form_neteo", clear_on_submit=True):
                    cn1, cn2 = st.columns(2)
                    n_de = cn1.selectbox(
                        "Quien transfiere (Deudor):",
                        options=socios_todos,
                        index=socios_todos.index(def_de) if def_de in socios_todos else 0,
                    )
                    n_a = cn2.selectbox(
                        "Quien recibe (Acreedor):",
                        options=socios_todos,
                        index=socios_todos.index(def_a) if def_a in socios_todos else 0,
                    )
                    cn3, cn4 = st.columns(2)
                    n_monto = cn3.number_input("Monto transferido (S/)", min_value=0.0, value=def_m, step=10.0, format="%.2f")
                    n_fecha = cn4.date_input("Fecha de liquidación", value=fecha_hoy)
                    n_notas = st.text_input("Referencia / N° Operación (opcional)", placeholder="Ej. Transferencia BCP").strip()

                    if st.form_submit_button("CONFIRMAR NETEO", type="primary", use_container_width=True):
                        if n_de == n_a:
                            st.error("Selecciona dos socios distintos.")
                        elif n_monto < 0.01:
                            st.error("El monto debe ser mayor a S/ 0.00.")
                        else:
                            filas_net = crear_movimientos_neteo(n_de, n_a, n_monto, fecha=n_fecha, notas=n_notas)
                            st.session_state.gg_log = normalizar_df_gg(
                                pd.concat([df_gg_all, pd.DataFrame(filas_net, columns=COLS_GG)], ignore_index=True)
                            )
                            clear_base_dfs()
                            st.success(f"Neteo registrado: {n_de} → {n_a} ({format_currency(n_monto)}).")
                            st.rerun()

    with ca4:
        _brand_c_gg = marca_est.get("brand_color", "#C85A32")
        render_lazy_download_button(
            "📊 EXPORTAR EXCEL",
            data_fn=lambda _df=df_filt_pre, _bal=balanceo_pre, _st=studio_lbl, _bc=_brand_c_gg: exportar_gastos_generales_excel(
                df_filtrado=_df,
                balanceo=_bal,
                studio_name=_st,
                brand_color=_bc,
            ),
            file_name=f"gastos_generales_{fecha_hoy.strftime('%Y%m%d')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"{key_prefix}_btn_export_xlsx",
            use_container_width=True,
        )

    # =====================================================
    # 4. SELECTOR DE SOCIOS PARA BALANCEO + KPIs + CUADROS DE BALANCEO
    # =====================================================
    c_sb_lbl, c_sb_sel = st.columns([3.4, 6.6])
    with c_sb_lbl:
        st.markdown(
            "<div style='padding-top:28px; font-size:12.5px; color:#6E665E;'>"
            "<b>Socios en la división equitativa (Cada uno = Total ÷ N):</b></div>",
            unsafe_allow_html=True,
        )
    with c_sb_sel:
        sb_kwargs = dict(
            label="Socios incluidos en el balanceo:",
            options=socios_todos,
            key=k_soc_bal,
            label_visibility="collapsed",
        )
        if k_soc_bal not in st.session_state:
            sb_kwargs["default"] = list(socios_todos)
        socios_bal_sel = st.multiselect(**sb_kwargs)

    if not socios_bal_sel:
        socios_bal_sel = list(socios_todos)

    balanceo = calcular_balanceo_gg(df_scope_bal_pre, socios_balanceo=socios_bal_sel)
    pend_info = balanceo["pendientes_info"]
    transfs = balanceo["transferencias"]

    # Aviso si el balanceo está filtrado por Proyecto / Fecha / Búsqueda
    filtros_scope_activos = []
    if f_proy_cur:
        filtros_scope_activos.append(f"Proyecto: {', '.join(f_proy_cur)}")
    if f_anio_cur != "Todos":
        filtros_scope_activos.append(f"Año: {f_anio_cur}")
    if f_mes_cur != "Todos":
        filtros_scope_activos.append(f"Mes: {f_mes_cur}")
    if f_busq_cur:
        filtros_scope_activos.append(f"Búsqueda: '{f_busq_cur}'")
    if filtros_scope_activos:
        st.info(f"🔎 Balanceo calculado con filtro activo — {' · '.join(filtros_scope_activos)}")

    # 4 tarjetas KPI simétricas
    tot_ing_b = balanceo["resumen_ingresos_total"]
    tot_gas_b = balanceo["resumen_gastos_total"]
    tot_est_b = balanceo["total_estudio"]
    cada_uno_b = balanceo["cada_uno"]

    sub_ing = (
        f"Pendientes (NO): {format_currency(pend_info['ingresos'])}"
        if pend_info["ingresos"] > 0
        else "Depósitos GG con Pagado = SI"
    )
    sub_gas = (
        f"Pendientes (NO): {format_currency(pend_info['gastos'])}"
        if pend_info["gastos"] > 0
        else "Gastos pagados por socios"
    )
    if transfs:
        tot_liq = round(sum(t["monto"] for t in transfs), 2)
        val_liq = format_currency(tot_liq)
        sub_liq = (
            f"{transfs[0]['de']} → {transfs[0]['a']}"
            if len(transfs) == 1
            else f"{len(transfs)} transferencias para netear"
        )
        col_liq = "#C85A32"
    else:
        val_liq = "S/ 0.00"
        sub_liq = "Cuentas cuadradas entre socios"
        col_liq = "#4A7C59"

    render_metric_row([
        {
            "title": "Ingresos GG (Pagados)",
            "value": format_currency(tot_ing_b),
            "subtitle": sub_ing,
            "border_color": "#4A7C59",
            "text_color": "#2B7A3D",
        },
        {
            "title": "Gastos Totales (Pagados)",
            "value": format_currency(tot_gas_b),
            "subtitle": sub_gas,
            "border_color": "#C93B2B",
            "text_color": "#C93B2B",
        },
        {
            "title": f"Saldo Neto {studio_lbl}",
            "value": format_monto_signado(tot_est_b),
            "subtitle": f"Cada uno ({len(balanceo['socios'])}): {format_monto_signado(cada_uno_b)}",
            "border_color": "#4A7C59" if tot_est_b >= 0 else "#C93B2B",
            "text_color": "#2B7A3D" if tot_est_b >= 0 else "#C93B2B",
        },
        {
            "title": "Saldo para Netear",
            "value": val_liq,
            "subtitle": sub_liq,
            "border_color": col_liq,
            "text_color": col_liq,
        },
    ])

    # Cuadros lado a lado: Balanceo (izq) y Resumen Ingresos vs Gastos (der)
    col_bal, col_res = st.columns([1.02, 0.98])
    with col_bal:
        st.markdown(_render_tabla_balanceo_html(balanceo, studio_lbl), unsafe_allow_html=True)
        if transfs:
            lines_tr = "".join(
                f"<div style='margin-top:3px;'>💸 <b>{html_lib.escape(t['de'])}</b> le debe transferir "
                f"<b style='font-family:\"JetBrains Mono\", monospace; color:#C85A32;'>{format_currency(t['monto'])}</b> "
                f"a <b>{html_lib.escape(t['a'])}</b></div>"
                for t in transfs
            )
            st.markdown(
                "<div style='background:#FFF6F2; border:1px solid #EBC4B4; border-left:4px solid #C85A32; "
                "border-radius:8px; padding:10px 14px; font-size:13px; color:#262320;'>"
                "<div style='font-size:11px; font-weight:700; color:#C85A32; text-transform:uppercase; letter-spacing:0.06em;'>Liquidación sugerida</div>"
                f"{lines_tr}</div>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                "<div style='background:#EFF7F1; border:1px solid #B9DFC5; border-left:4px solid #4A7C59; "
                "border-radius:8px; padding:10px 14px; font-size:13px; color:#2B6141; font-weight:600;'>"
                "✅ Cuentas cuadradas: ningún socio le debe al otro.</div>",
                unsafe_allow_html=True,
            )

    with col_res:
        st.markdown(_render_tabla_resumen_html(balanceo), unsafe_allow_html=True)
        if pend_info["count"] > 0:
            st.markdown(
                "<div style='background:#FDF8EB; border:1px solid #EED096; border-left:4px solid #D98A2B; "
                "border-radius:8px; padding:9px 13px; font-size:12.5px; color:#5A4312;'>"
                f"⏳ <b>{pend_info['count']} movimiento(s) pendiente(s) (Pagado = NO)</b> excluidos del balanceo: "
                f"Ingresos <b>{format_currency(pend_info['ingresos'])}</b> · "
                f"Gastos <b>{format_currency(pend_info['gastos'])}</b></div>",
                unsafe_allow_html=True,
            )
        sin_soc = balanceo["sin_socio_info"]
        if sin_soc["count"] > 0:
            st.warning(
                f"Hay {sin_soc['count']} movimiento(s) pagados sin socio asignado "
                f"({format_monto_signado(sin_soc['neto'])}). Asígnales un socio en modo edición para incluirlos."
            )

    # Resumen por proyecto (desplegable)
    res_proys = balanceo.get("resumen_proyectos", [])
    if res_proys:
        with st.expander(f"🏗️ Ver Resumen de Gastos Generales por Proyecto ({len(res_proys)} proyecto(s))", expanded=False):
            df_rp = pd.DataFrame([
                {
                    "Proyecto": r["Proyecto"],
                    "Ingresos GG (SI)": format_currency(r["Ingresos"]),
                    "Gastos (SI)": format_currency(r["Gastos"]),
                    "Saldo Neto": format_monto_signado(r["Saldo_Neto"]),
                    "Mov. Pagados": r["Movimientos_Pagados"],
                    "Pendientes (NO)": r["Pendientes_NO"],
                }
                for r in res_proys
            ])
            st.dataframe(df_rp, use_container_width=True, hide_index=True)

    st.divider()

    # =====================================================
    # 5. FILTROS Y TABLA UNIFICADA DE MOVIMIENTOS
    # =====================================================
    st.markdown("#### 📋 REGISTRO UNIFICADO DE MOVIMIENTOS")

    with st.container(border=True):
        cf1, cf2, cf3, cf4 = st.columns([2.5, 2.8, 2.2, 1.5])
        kw_f_soc = dict(label="👤 Filtrar por Socio:", options=soc_filtro_opts, placeholder="Todos los socios", key=k_f_soc)
        if k_f_soc not in st.session_state:
            kw_f_soc["default"] = []
        f_socios = cf1.multiselect(**kw_f_soc)

        kw_f_proy = dict(label="🏗️ Filtrar por Proyecto:", options=proy_filtro_opts, placeholder="Todos los proyectos", key=k_f_proy)
        if k_f_proy not in st.session_state:
            kw_f_proy["default"] = []
        f_proys = cf2.multiselect(**kw_f_proy)

        kw_f_tipo = dict(label="🏷️ Tipo:", options=[TIPO_GASTO, TIPO_INGRESO, "Neteo"], placeholder="Todos los tipos", key=k_f_tipo)
        if k_f_tipo not in st.session_state:
            kw_f_tipo["default"] = []
        f_tipos = cf3.multiselect(**kw_f_tipo)

        kw_f_pag = dict(label="✅ Pagado:", options=["Todos", "SI", "NO"], key=k_f_pag)
        if k_f_pag not in st.session_state:
            kw_f_pag["index"] = 0
        f_pagado = cf4.selectbox(**kw_f_pag)

        cf5, cf6, cf7, cf8 = st.columns([1.6, 1.8, 4.8, 1.8])
        kw_f_anio = dict(label="📅 Año:", options=anios_opts, key=k_f_anio)
        if k_f_anio not in st.session_state:
            kw_f_anio["index"] = 0
        f_anio = cf5.selectbox(**kw_f_anio)

        kw_f_mes = dict(label="🗓️ Mes:", options=meses_opts, key=k_f_mes)
        if k_f_mes not in st.session_state:
            kw_f_mes["index"] = 0
        f_mes = cf6.selectbox(**kw_f_mes)

        f_busq = cf7.text_input(
            "🔍 Buscar Producto / Servicio o Nota:",
            placeholder="Ej. Gasolina, Peaje, Gastos Generales, Arena...",
            key=k_f_busq,
        )
        with cf8:
            st.markdown("<div style='padding-top:26px;'></div>", unsafe_allow_html=True)
            hay_filtros = bool(
                f_socios or f_proys or f_tipos or f_pagado != "Todos" or f_anio != "Todos" or f_mes != "Todos" or f_busq
            )
            st.button(
                "↺ Limpiar filtros",
                key=f"{key_prefix}_btn_clear_filters",
                use_container_width=True,
                disabled=not hay_filtros,
                on_click=_limpiar_filtros_gg,
                args=(k_f_soc, k_f_proy, k_f_tipo, k_f_pag, k_f_anio, k_f_mes, k_f_busq),
            )

    df_filt = filtrar_df_gg(
        df_gg_all,
        socios=f_socios or None,
        proyectos=f_proys or None,
        tipos=f_tipos or None,
        pagado=f_pagado,
        anio=f_anio,
        mes=f_mes,
        busqueda=f_busq,
    )

    # Controles de vista y ordenamiento
    cm1, cm2 = st.columns([5.8, 4.2])
    with cm1:
        modo_tabla = st.radio(
            "Modo de visualización:",
            options=["📋 Vista Tabla (Etiquetas)", "✏️ Editar / Eliminar en Tabla"],
            horizontal=True,
            key=f"{key_prefix}_modo_tabla",
            label_visibility="collapsed",
        )
    with cm2:
        orden_tabla = st.selectbox(
            "Ordenar por:",
            options=[
                "Más recientes arriba (registro)",
                "Fecha (más reciente primero)",
                "Proyecto (A → Z)",
                "Socio (A → Z)",
                "Monto (mayor → menor)",
            ],
            index=0,
            key=f"{key_prefix}_orden_tabla",
            label_visibility="collapsed",
        )

    df_ord = df_filt.copy()
    if not df_ord.empty:
        if orden_tabla == "Más recientes arriba (registro)":
            df_ord = df_ord.iloc[::-1].reset_index(drop=True)
        elif orden_tabla == "Fecha (más reciente primero)":
            df_ord["_sort_d"] = df_ord["Fecha"].apply(lambda x: parse_date(x) or datetime.date(1900, 1, 1))
            df_ord = df_ord.sort_values(by="_sort_d", ascending=False, kind="stable").drop(columns=["_sort_d"]).reset_index(drop=True)
        elif orden_tabla == "Proyecto (A → Z)":
            df_ord = df_ord.sort_values(by=["Proyecto", "Responsable"], ascending=[True, True], kind="stable").reset_index(drop=True)
        elif orden_tabla == "Socio (A → Z)":
            df_ord = df_ord.sort_values(by=["Responsable", "Proyecto"], ascending=[True, True], kind="stable").reset_index(drop=True)
        elif orden_tabla == "Monto (mayor → menor)":
            df_ord = df_ord.sort_values(by="Monto", ascending=False, kind="stable").reset_index(drop=True)

    if modo_tabla.startswith("📋"):
        if df_ord.empty:
            st.info(
                "No hay movimientos que coincidan con los filtros seleccionados. "
                "Usa **➕ NUEVO MOVIMIENTO** arriba para registrar un gasto o ingreso."
            )
        else:
            st.markdown(
                _render_tabla_unificada_html(df_ord, mapa_colores_proy, socios_todos),
                unsafe_allow_html=True,
            )
            st.caption(
                "💡 Cambia a **✏️ Editar / Eliminar en Tabla** para modificar montos, cambiar `Pagado` (SI/NO), "
                "reasignar socios/proyectos, agregar filas o eliminar registros."
            )
    else:
        st.caption(
            "Edita directamente cualquier celda (Socio, Proyecto, Producto/Servicio, Tipo, Fecha, Pagado SI/NO, Monto o Notas). "
            "Los cambios se aplican al instante y respetan las filas ocultas por filtros. Recuerda pulsar **💾 GUARDAR CAMBIOS** en el panel izquierdo para sincronizar."
        )
        base_key = f"base_df_gg_{key_prefix}"
        orig_ids_key = f"orig_ids_gg_{key_prefix}"
        counter_key = f"c_{base_key}"
        sig_key = f"sig_{base_key}"

        filter_sig = (
            tuple(f_socios),
            tuple(f_proys),
            tuple(f_tipos),
            f_pagado,
            f_anio,
            f_mes,
            f_busq,
            orden_tabla,
            _df_gg_fingerprint(df_gg_all),
        )
        if st.session_state.get(sig_key) != filter_sig or base_key not in st.session_state:
            disp_cols = ["Responsable", "Proyecto", "Concepto", "Tipo", "Fecha", "Pagado", "Monto", "Notas"]
            disp_df = df_ord[disp_cols].copy() if not df_ord.empty else pd.DataFrame(columns=disp_cols)
            disp_df["Fecha"] = disp_df["Fecha"].apply(lambda x: parse_date(x))
            disp_df["Monto"] = pd.to_numeric(disp_df["Monto"], errors="coerce").fillna(0.0)
            st.session_state[base_key] = disp_df.reset_index(drop=True)
            st.session_state[orig_ids_key] = df_ord["ID"].tolist() if not df_ord.empty else []
            st.session_state[sig_key] = filter_sig
            st.session_state[counter_key] = st.session_state.get(counter_key, 0) + 1

        c_val = st.session_state.get(counter_key, 0)
        w_key = f"ed_gg_{key_prefix}_{c_val}"

        proy_ed_opts = list(dict.fromkeys(proyectos_opciones + [p for p in df_ord["Proyecto"].tolist() if p] + [""]))
        soc_ed_opts = list(dict.fromkeys(socios_todos + [s for s in df_ord["Responsable"].tolist() if s]))

        st.data_editor(
            st.session_state[base_key],
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            key=w_key,
            column_config={
                "Responsable": st.column_config.SelectboxColumn("Socio", options=soc_ed_opts, required=True, width="small"),
                "Proyecto": st.column_config.SelectboxColumn("Proyecto", options=proy_ed_opts, width="medium"),
                "Concepto": st.column_config.TextColumn("Producto / Servicio", width="large", required=True),
                "Tipo": st.column_config.SelectboxColumn("Tipo", options=TIPOS_GG_VALIDOS, required=True, width="small"),
                "Fecha": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY", width="small"),
                "Pagado": st.column_config.SelectboxColumn("Pagado", options=ESTADOS_PAGADO_GG, required=True, width="small"),
                "Monto": st.column_config.NumberColumn("Monto (S/)", min_value=0.0, step=1.0, format="S/ %.2f", width="small"),
                "Notas": st.column_config.TextColumn("Notas", width="medium"),
            },
            on_change=_on_gg_editor_change,
            args=(orig_ids_key, w_key, counter_key, sig_key, socio_activo),
        )
