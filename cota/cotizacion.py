"""
Módulo de Presupuesto y Cotización All-in-One de COTA APP.
Permite:
1. Construir y editar el presupuesto del proyecto 100% dentro de COTA (Pestaña 03. PRESUPUESTO):
   - Definir dinámicamente la cantidad de Partidas (1, 2, 3, 4...) y sus nombres.
   - Definir dinámicamente la cantidad de Tareas por cada Partida (1.01, 1.02, 1.03...) y editar
     constantemente su Descripción, Moneda, Unidad, Metrado y Valor Unitario.
   - Configurar Tipo de Cambio (TC), % de Gastos Generales, % de Gestión y Supervisión (Utilidades)
     y casilla de IGV (18% o 0%).
2. Sincronizar automáticamente todas las Partidas, Tareas y sus Presupuestos asignados hacia
   la pestaña 05. EJECUCIÓN & PARTIDAS y hacia la Ficha Financiera del Proyecto (Presupuesto Total,
   Utilidades y Caja Chica / Gastos Generales), preservando contratistas, estados y fechas de obra.
3. Exportar el presupuesto en cualquier momento a un archivo Excel (.xlsx) profesional con fórmulas
   automáticas para compartirlo con el cliente.
"""

from __future__ import annotations

import copy
import datetime
import io
import json
import math
import os
import re
import unicodedata
import openpyxl
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd
import streamlit as st

from cota.db import COLS_P_INFO, COLS_PROY, COLS_TASKS, clear_base_dfs
import uuid
from cota.utils import safe_float, safe_str, to_bool


# ==========================================
# 1. GESTIÓN EN VIVO DEL PRESUPUESTO DENTRO DE COTA (ALL-IN-ONE)
# ==========================================

ESTRUCTURA_COTIZACION_DEFAULT = [
    {"codigo": "1", "nombre": "Partida 1", "subitems": ["1.01", "1.02", "1.03"]},
    {"codigo": "2", "nombre": "Partida 2", "subitems": ["2.01", "2.02", "2.03"]},
    {"codigo": "3", "nombre": "Partida 3", "subitems": ["3.01", "3.02", "3.03"]},
]


def limpiar_nombre_partida(nombre_raw: str, idx_fallback: int = 1) -> str:
    """Extrae el nombre limpio de una partida sin el prefijo numérico '01. '."""
    s = safe_str(nombre_raw)
    clean = re.sub(r"^\d+[\.\-\s]+", "", s).strip()
    return clean if clean else f"Partida {idx_fallback}"


def formatear_nombre_partida(idx_1based: int, nombre_limpio: str) -> str:
    """Formatea el nombre canónico de la partida con prefijo de 2 dígitos: '01. Nombre'."""
    clean = limpiar_nombre_partida(nombre_limpio, idx_1based)
    return f"{idx_1based:02d}. {clean}"


def _normalizar_texto_integracion(texto: str) -> str:
    """Normaliza descripciones/nombres de partidas y tareas para emparejar sin pérdida de avance."""
    s = safe_str(texto).strip()
    s = re.sub(r"^\s*\d+(?:\.\d+)*[\.\-\s:]+", "", s).strip()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s).strip().lower()


def _tc_proyecto_default(proy_name: str) -> float:
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Nombre" in df_p.columns:
        m = df_p[df_p["Nombre"] == proy_name]
        if not m.empty:
            tc_v = safe_float(m.iloc[0].get("TC_Presupuesto"), 0.0)
            if tc_v > 0:
                return tc_v
    return 3.42


def _leer_presupuesto_json_raw(proy_name: str) -> dict | None:
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if not isinstance(df_p, pd.DataFrame) or df_p.empty or "Nombre" not in df_p.columns or "Presupuesto_JSON" not in df_p.columns:
        return None
    m = df_p[df_p["Nombre"] == proy_name]
    if m.empty:
        return None
    raw = safe_str(m.iloc[0].get("Presupuesto_JSON", "")).strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _escribir_presupuesto_json_raw(proy_name: str, data: dict):
    if "proyectos" not in st.session_state or not isinstance(st.session_state.proyectos, pd.DataFrame) or st.session_state.proyectos.empty:
        return
    if "Presupuesto_JSON" not in st.session_state.proyectos.columns:
        st.session_state.proyectos["Presupuesto_JSON"] = ""
    if st.session_state.proyectos["Presupuesto_JSON"].dtype != object:
        st.session_state.proyectos["Presupuesto_JSON"] = (
            st.session_state.proyectos["Presupuesto_JSON"].fillna("").astype(str).replace({"nan": "", "None": ""}).astype(object)
        )
    mask = st.session_state.proyectos["Nombre"] == proy_name
    if mask.any():
        idx_p = st.session_state.proyectos[mask].index[0]
        payload = dict(data or {})
        prev_raw = _leer_presupuesto_json_raw(proy_name)
        if "presupuestos" in payload and isinstance(payload["presupuestos"], list) and payload["presupuestos"]:
            payload["partidas"] = list(payload["presupuestos"][0].get("partidas", []))
        elif isinstance(prev_raw, dict) and isinstance(prev_raw.get("presupuestos"), list) and prev_raw["presupuestos"]:
            pptos_prev = copy.deepcopy(prev_raw["presupuestos"])
            if "partidas" in payload and isinstance(payload["partidas"], list):
                pptos_prev[0]["partidas"] = list(payload["partidas"])
            payload["presupuestos"] = pptos_prev
        st.session_state.proyectos.at[idx_p, "Presupuesto_JSON"] = json.dumps(payload, ensure_ascii=False)
        st.session_state.pop(f"_ppto_runtime_cache_{proy_name}", None)


def _normalizar_partidas_presupuesto_items(partidas_raw: list[dict], tc: float = 3.42) -> list[dict]:
    """Normaliza partidas y tareas del presupuesto calculando códigos, parciales y contratistas."""
    tc_eff = tc if tc > 0 else 3.42
    norm_parts = []
    for idx_p, p in enumerate(partidas_raw or [], start=1):
        if not isinstance(p, dict):
            continue
        p_nom_comp = formatear_nombre_partida(idx_p, p.get("nombre", p.get("Nombre_Partida", f"Partida {idx_p}")))
        tareas_raw = p.get("tareas", []) if isinstance(p.get("tareas"), list) else []
        norm_tareas = []
        sub_p = 0.0
        contratistas_p = []
        for idx_t, t in enumerate(tareas_raw, start=1):
            if not isinstance(t, dict):
                continue
            cod_t = f"{idx_p}.{idx_t:02d}"
            desc_t = extraer_descripcion_tarea(t.get("descripcion", t.get("Tarea", "")), safe_str(t.get("codigo", cod_t)))
            mon_t = safe_str(t.get("moneda", "Soles")).strip() or "Soles"
            if mon_t not in ["Soles", "Dólares"]:
                mon_t = "Soles"
            und_t = safe_str(t.get("unidad", "glb")).strip() or "glb"
            met_t = safe_float(t.get("metrado", 1.0), 1.0)
            if met_t <= 0:
                met_t = 1.0
            vu_t = max(0.0, safe_float(t.get("valor_unitario", 0.0), 0.0))
            es_usd = any(d in mon_t.lower() for d in ["dolar", "dólar", "usd", "$"])
            ppto_soles = round(met_t * vu_t * (tc_eff if es_usd else 1.0), 2)
            esp_t = safe_str(t.get("especialidad", "Ninguna")).strip() or "Ninguna"
            con_t = safe_str(t.get("contratista", "")).strip()
            if con_t and con_t not in contratistas_p:
                contratistas_p.append(con_t)
            sub_p += ppto_soles
            norm_tareas.append({
                "orden": idx_t,
                "codigo": cod_t,
                "descripcion": desc_t,
                "especialidad": esp_t,
                "contratista": con_t,
                "moneda": mon_t,
                "unidad": und_t,
                "metrado": float(met_t),
                "valor_unitario": float(vu_t),
                "presupuesto": float(ppto_soles),
            })
        sub_p = round(sub_p, 2)
        monto_pact = sub_p if norm_tareas else round(max(0.0, safe_float(p.get("monto_pactado", 0.0), 0.0)), 2)
        contra_str = ", ".join(contratistas_p) if contratistas_p else safe_str(p.get("contratista", "")).strip()
        norm_parts.append({
            "nombre": p_nom_comp,
            "monto_pactado": float(monto_pact),
            "contratista": contra_str,
            "tareas": norm_tareas,
        })
    return norm_parts


def _items_default_presupuesto(n_partidas: int = 3, n_tareas: int = 3) -> list[dict]:
    n_p = max(1, int(n_partidas))
    n_t = max(1, int(n_tareas))
    return [
        {
            "nombre": formatear_nombre_partida(idx_p, f"Partida {idx_p}"),
            "monto_pactado": 0.0,
            "contratista": "",
            "tareas": [
                {
                    "orden": idx_t,
                    "codigo": f"{idx_p}.{idx_t:02d}",
                    "descripcion": "",
                    "especialidad": "Ninguna",
                    "contratista": "",
                    "moneda": "Soles",
                    "unidad": "glb",
                    "metrado": 1.0,
                    "valor_unitario": 0.0,
                    "presupuesto": 0.0,
                }
                for idx_t in range(1, n_t + 1)
            ],
        }
        for idx_p in range(1, n_p + 1)
    ]


def _snapshot_gestion_como_presupuesto(proy_name: str, tc: float | None = None) -> list[dict]:
    """Lee partidas, p_info y tasks existentes de Gestión en formato normalizado sin mutar Session State."""
    df_parts = st.session_state.get("partidas", pd.DataFrame())
    if not isinstance(df_parts, pd.DataFrame) or df_parts.empty or "Proyecto" not in df_parts.columns:
        return []
    parts_proy = df_parts[df_parts["Proyecto"] == proy_name].reset_index(drop=True)
    if parts_proy.empty:
        return []
    df_pinfo = st.session_state.get("p_info", pd.DataFrame())
    df_tasks = st.session_state.get("tasks", pd.DataFrame())
    tc_eff = tc if (tc and tc > 0) else _tc_proyecto_default(proy_name)
    raw_items = []
    for idx_p, (_, p_row) in enumerate(parts_proy.iterrows(), start=1):
        p_nom = safe_str(p_row.get("Nombre_Partida", f"Partida {idx_p}"))
        monto_pact = 0.0
        contra_p = ""
        if isinstance(df_pinfo, pd.DataFrame) and not df_pinfo.empty and "Proyecto" in df_pinfo.columns:
            m_pi = df_pinfo[(df_pinfo["Proyecto"] == proy_name) & (df_pinfo["Nombre_Partida"] == p_nom)]
            if not m_pi.empty:
                monto_pact = safe_float(m_pi["Monto_Pactado"].iloc[0], 0.0)
                contra_p = safe_str(m_pi["Contratista"].iloc[0]).strip() if "Contratista" in m_pi.columns else ""
        tareas_list = []
        if isinstance(df_tasks, pd.DataFrame) and not df_tasks.empty and "Proyecto" in df_tasks.columns:
            t_sub = df_tasks[(df_tasks["Proyecto"] == proy_name) & (df_tasks["Partida"] == p_nom)].copy()
            if not t_sub.empty and "Orden" in t_sub.columns:
                t_sub = t_sub.sort_values(by="Orden", kind="stable")
            for idx_t, (_, t_r) in enumerate(t_sub.iterrows(), start=1):
                cod_t = safe_str(t_r.get("Codigo_Item", f"{idx_p}.{idx_t:02d}")).strip() or f"{idx_p}.{idx_t:02d}"
                desc_t = extraer_descripcion_tarea(t_r.get("Tarea", ""), cod_t)
                mon_t = safe_str(t_r.get("Moneda", "Soles")).strip() or "Soles"
                und_t = safe_str(t_r.get("Unidad", "glb")).strip() or "glb"
                met_t = safe_float(t_r.get("Metrado", 1.0), 1.0)
                if met_t <= 0:
                    met_t = 1.0
                vu_t = safe_float(t_r.get("Valor_Unitario", 0.0), 0.0)
                ppto_t = safe_float(t_r.get("Presupuesto", 0.0), 0.0)
                es_usd = any(d in mon_t.lower() for d in ["dolar", "dólar", "usd", "$"])
                if vu_t <= 0 and ppto_t > 0:
                    vu_t = round(ppto_t / (met_t * tc_eff), 2) if es_usd else round(ppto_t / met_t, 2)
                tareas_list.append({
                    "codigo": cod_t,
                    "descripcion": desc_t,
                    "especialidad": safe_str(t_r.get("Especialidad", "Ninguna")).strip() or "Ninguna",
                    "contratista": safe_str(t_r.get("Contratista", "")).strip(),
                    "moneda": mon_t,
                    "unidad": und_t,
                    "metrado": met_t,
                    "valor_unitario": vu_t,
                })
        if not tareas_list and monto_pact > 0:
            tareas_list.append({
                "codigo": f"{idx_p}.01",
                "descripcion": limpiar_nombre_partida(p_nom, idx_p),
                "especialidad": "Ninguna",
                "contratista": contra_p,
                "moneda": "Soles",
                "unidad": "glb",
                "metrado": 1.0,
                "valor_unitario": monto_pact,
            })
        raw_items.append({
            "nombre": p_nom,
            "monto_pactado": monto_pact,
            "contratista": contra_p,
            "tareas": tareas_list,
        })
    return _normalizar_partidas_presupuesto_items(raw_items, tc=tc_eff)


def obtener_estado_sincronizacion_presupuesto(proy_name: str) -> bool:
    """Indica si 03. PRESUPUESTO está en modo sincronización automática hacia Gestión (05 y 06)."""
    raw = _leer_presupuesto_json_raw(proy_name)
    if isinstance(raw, dict):
        return bool(raw.get("sincronizar_gestion", False))
    return False


def _tiene_presupuesto_independiente_guardado(proy_name: str) -> bool:
    raw = _leer_presupuesto_json_raw(proy_name)
    return bool(isinstance(raw, dict) and raw.get("inicializado", False))


def _usar_almacen_presupuesto_json(
    proy_name: str,
    solo_presupuesto: bool | None = None,
    ambito: str | None = None,
    ppto_id: str | None = None,
) -> bool:
    if _es_ppto_secundario_id(proy_name, ppto_id):
        return True
    if ambito == "gestion":
        return False
    if ambito == "presupuesto" or solo_presupuesto is True:
        return True
    if solo_presupuesto is False:
        return False
    return _tiene_presupuesto_independiente_guardado(proy_name) or bool(
        st.session_state.get(f"_ppto_indep_ui_{proy_name}", False)
    )


def obtener_items_presupuesto_proyecto(proy_name: str, tc: float | None = None, ppto_id: str | None = None) -> list[dict]:
    """Retorna la lista normalizada de partidas y tareas de 03. PRESUPUESTO para `proy_name` (o para una ventana `ppto_id`)."""
    raw = _leer_presupuesto_json_raw(proy_name)
    if ppto_id and isinstance(raw, dict) and isinstance(raw.get("presupuestos"), list):
        for p_obj in raw["presupuestos"]:
            if isinstance(p_obj, dict) and str(p_obj.get("id", "")).strip() == str(ppto_id).strip():
                tc_obj = tc if (tc and tc > 0) else safe_float(p_obj.get("tc", 0.0), 0.0)
                if tc_obj <= 0:
                    tc_obj = _tc_proyecto_default(proy_name)
                return _normalizar_partidas_presupuesto_items(p_obj.get("partidas", []), tc=tc_obj)
    tc_eff = tc if (tc and tc > 0) else _tc_proyecto_default(proy_name)
    if isinstance(raw, dict) and raw.get("inicializado", False) and isinstance(raw.get("partidas"), list):
        return _normalizar_partidas_presupuesto_items(raw["partidas"], tc=tc_eff)
    cached = st.session_state.get(f"_ppto_runtime_cache_{proy_name}")
    if isinstance(cached, dict) and isinstance(cached.get("partidas"), list):
        return _normalizar_partidas_presupuesto_items(copy.deepcopy(cached["partidas"]), tc=tc_eff)
    snap = _snapshot_gestion_como_presupuesto(proy_name, tc=tc_eff)
    if snap:
        return snap
    return []


def _guardar_items_presupuesto_proyecto(
    proy_name: str,
    items: list[dict],
    solo_presupuesto: bool | None = None,
    sincronizar_si_activo: bool = True,
    ppto_id: str | None = None,
):
    es_sec = _es_ppto_secundario_id(proy_name, ppto_id)
    if es_sec:
        pptos = obtener_presupuestos_proyecto(proy_name)
        for p_obj in pptos:
            if p_obj["id"] == ppto_id:
                tc_sec = safe_float(p_obj.get("tc", 3.42), 3.42)
                p_obj["partidas"] = _normalizar_partidas_presupuesto_items(items, tc=tc_sec if tc_sec > 0 else 3.42)
                break
        _persistir_presupuestos_proyecto(proy_name, pptos)
        recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=False, _desde_presupuesto_json=True, ppto_id=ppto_id)
        return

    tc_eff = _tc_proyecto_default(proy_name)
    norm_items = _normalizar_partidas_presupuesto_items(items, tc=tc_eff)
    sync_pref = obtener_estado_sincronizacion_presupuesto(proy_name)
    _escribir_presupuesto_json_raw(
        proy_name,
        {
            "inicializado": True,
            "sincronizar_gestion": sync_pref,
            "partidas": norm_items,
        },
    )
    sync_efectivo = sync_pref if solo_presupuesto is None else (not bool(solo_presupuesto))
    recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=sync_efectivo, _desde_presupuesto_json=True)
    if sync_efectivo and sincronizar_si_activo:
        integrar_presupuesto_con_gestion(proy_name, incluir_obra=True, incluir_pagos=True, _ya_recalculado=True)


def _es_partida_placeholder_vacia(p_nom: str, df_t_p: pd.DataFrame) -> bool:
    """Detecta una partida semilla intacta ('01. Partida 1') sin avances reales ni montos."""
    if not re.match(r"^\s*\d+[\.\-\s]+Partida\s+\d+\s*$", safe_str(p_nom), flags=re.IGNORECASE):
        return False
    if df_t_p is None or df_t_p.empty:
        return True
    for _, r_t in df_t_p.iterrows():
        cod_t = safe_str(r_t.get("Codigo_Item", "")).strip()
        desc_t = extraer_descripcion_tarea(r_t.get("Tarea", ""), cod_t).strip()
        if desc_t:
            return False
        if safe_float(r_t.get("Presupuesto", 0.0), 0.0) > 0:
            return False
        if safe_str(r_t.get("Contratista", "")).strip():
            return False
        if safe_str(r_t.get("Estado", "🟡 Planificado")).strip() not in ("", "🟡 Planificado"):
            return False
    return True


def _limpiar_cache_editor_obra_proyecto(proy_name: str):
    for k in list(st.session_state.keys()):
        k_s = str(k)
        if k_s.startswith(f"base_df_tasks_{proy_name}_") or k_s.startswith(f"c_base_df_tasks_{proy_name}_"):
            if k_s.startswith("c_base_df_tasks_"):
                st.session_state[k] = st.session_state.get(k, 0) + 1
            else:
                del st.session_state[k]


def _integrar_items_presupuesto_en_obra(proy_name: str, items_ppto: list[dict]) -> dict:
    """
    Integra las partidas y tareas del Presupuesto hacia 05. PARTIDAS Y TAREAS preservando al 100%
    los estados (En Proceso / Completado), fechas, contratistas y avances existentes.
    """
    res_stats = {
        "partidas_actualizadas": 0,
        "partidas_agregadas": 0,
        "tareas_actualizadas": 0,
        "tareas_agregadas": 0,
        "avances_conservados": 0,
    }
    if not items_ppto:
        return res_stats

    if "partidas" not in st.session_state:
        st.session_state.partidas = pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])
    if "p_info" not in st.session_state:
        st.session_state.p_info = pd.DataFrame(columns=COLS_P_INFO)
    if "tasks" not in st.session_state:
        st.session_state.tasks = pd.DataFrame(columns=COLS_TASKS)
    for col in COLS_P_INFO:
        if col not in st.session_state.p_info.columns:
            st.session_state.p_info[col] = ""
    for col in COLS_TASKS:
        if col not in st.session_state.tasks.columns:
            st.session_state.tasks[col] = ""
    _sanitizar_dtypes_tasks_y_proyectos()

    # Si Gestión solo tiene las partidas semilla vacías ("01. Partida 1"...) y cero pagos, reemplazarlas limpiamente
    df_parts_g = st.session_state.partidas[st.session_state.partidas["Proyecto"] == proy_name]
    df_pagos_g = st.session_state.get("pagos", pd.DataFrame())
    tiene_pagos_man = (
        isinstance(df_pagos_g, pd.DataFrame)
        and not df_pagos_g.empty
        and "Proyecto" in df_pagos_g.columns
        and bool((df_pagos_g["Proyecto"] == proy_name).any())
    )
    if not df_parts_g.empty and not tiene_pagos_man:
        todas_placeholder = all(
            _es_partida_placeholder_vacia(
                p_r["Nombre_Partida"],
                st.session_state.tasks[
                    (st.session_state.tasks["Proyecto"] == proy_name)
                    & (st.session_state.tasks["Partida"] == p_r["Nombre_Partida"])
                ],
            )
            for _, p_r in df_parts_g.iterrows()
        )
        if todas_placeholder:
            st.session_state.partidas = st.session_state.partidas[st.session_state.partidas["Proyecto"] != proy_name].reset_index(drop=True)
            st.session_state.p_info = st.session_state.p_info[st.session_state.p_info["Proyecto"] != proy_name].reset_index(drop=True)
            st.session_state.tasks = st.session_state.tasks[st.session_state.tasks["Proyecto"] != proy_name].reset_index(drop=True)

    parts_exist_list = st.session_state.partidas[st.session_state.partidas["Proyecto"] == proy_name]["Nombre_Partida"].dropna().astype(str).tolist()
    usadas_parts_g = set()
    nuevas_partidas_rows = []
    nuevas_pinfo_rows = []
    nuevas_tasks_rows = []
    hoy_iso = datetime.date.today().strftime("%Y-%m-%d")

    for p_b in items_ppto:
        p_nom_b = safe_str(p_b.get("nombre", "")).strip()
        p_norm_b = _normalizar_texto_integracion(p_nom_b)
        monto_b = round(safe_float(p_b.get("monto_pactado", 0.0), 0.0), 2)
        contra_b = safe_str(p_b.get("contratista", "")).strip()

        nom_g = None
        for idx_cand, cand in enumerate(parts_exist_list, start=1):
            if cand in usadas_parts_g:
                continue
            if p_norm_b and _normalizar_texto_integracion(cand) == p_norm_b:
                nom_g = cand
                idx_g_1b = idx_cand
                break

        if nom_g is not None:
            usadas_parts_g.add(nom_g)
            res_stats["partidas_actualizadas"] += 1
            mask_pi = (st.session_state.p_info["Proyecto"] == proy_name) & (st.session_state.p_info["Nombre_Partida"] == nom_g)
            if mask_pi.any():
                st.session_state.p_info.loc[mask_pi, "Monto_Pactado"] = float(monto_b)
                if contra_b and "Contratista" in st.session_state.p_info.columns:
                    curr_c = safe_str(st.session_state.p_info.loc[mask_pi, "Contratista"].iloc[0]).strip()
                    if not curr_c:
                        st.session_state.p_info.loc[mask_pi, "Contratista"] = contra_b
            else:
                nuevas_pinfo_rows.append({
                    "Proyecto": proy_name,
                    "Nombre_Partida": nom_g,
                    "Monto_Pactado": float(monto_b),
                    "Nivel_Actual": "",
                    "Contratista": contra_b,
                    "Inicio": "",
                    "Fin": "",
                    "Estado": "🟡 Planificado",
                    "Etapa": "Construcción",
                    "Nivel_Inicio": "",
                    "Nivel_Fin": "",
                })
        else:
            idx_g_1b = len(parts_exist_list) + 1
            nom_g = formatear_nombre_partida(idx_g_1b, limpiar_nombre_partida(p_nom_b, idx_g_1b))
            parts_exist_list.append(nom_g)
            usadas_parts_g.add(nom_g)
            res_stats["partidas_agregadas"] += 1
            nuevas_partidas_rows.append({"Proyecto": proy_name, "Nombre_Partida": nom_g})
            nuevas_pinfo_rows.append({
                "Proyecto": proy_name,
                "Nombre_Partida": nom_g,
                "Monto_Pactado": float(monto_b),
                "Nivel_Actual": "",
                "Contratista": contra_b,
                "Inicio": "",
                "Fin": "",
                "Estado": "🟡 Planificado",
                "Etapa": "Construcción",
                "Nivel_Inicio": "",
                "Nivel_Fin": "",
            })

        mask_tg = (st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == nom_g)
        idxs_tg = st.session_state.tasks[mask_tg].index.tolist()
        usados_tg = set()
        next_ord = len(idxs_tg) + 1

        for t_b in p_b.get("tareas", []):
            desc_b = safe_str(t_b.get("descripcion", "")).strip()
            desc_b_norm = _normalizar_texto_integracion(desc_b)
            cod_b = safe_str(t_b.get("codigo", "")).strip()
            mon_b = safe_str(t_b.get("moneda", "Soles")).strip() or "Soles"
            und_b = safe_str(t_b.get("unidad", "glb")).strip() or "glb"
            met_b = safe_float(t_b.get("metrado", 1.0), 1.0)
            if met_b <= 0:
                met_b = 1.0
            vu_b = safe_float(t_b.get("valor_unitario", 0.0), 0.0)
            ppto_b = round(safe_float(t_b.get("presupuesto", 0.0), 0.0), 2)
            esp_b = safe_str(t_b.get("especialidad", "Ninguna")).strip() or "Ninguna"
            con_b = safe_str(t_b.get("contratista", "")).strip()

            match_idx = None
            if desc_b_norm:
                for i_tg in idxs_tg:
                    if i_tg in usados_tg:
                        continue
                    cod_g_cand = safe_str(st.session_state.tasks.at[i_tg, "Codigo_Item"]).strip()
                    desc_g_cand = extraer_descripcion_tarea(st.session_state.tasks.at[i_tg, "Tarea"], cod_g_cand)
                    if _normalizar_texto_integracion(desc_g_cand) == desc_b_norm:
                        match_idx = i_tg
                        break

            if match_idx is None:
                for i_tg in idxs_tg:
                    if i_tg in usados_tg:
                        continue
                    cod_g_cand = safe_str(st.session_state.tasks.at[i_tg, "Codigo_Item"]).strip()
                    desc_g_cand = extraer_descripcion_tarea(st.session_state.tasks.at[i_tg, "Tarea"], cod_g_cand).strip()
                    est_g_cand = safe_str(st.session_state.tasks.at[i_tg, "Estado"]).strip()
                    ppto_g_cand = safe_float(st.session_state.tasks.at[i_tg, "Presupuesto"], 0.0)
                    if not desc_g_cand and est_g_cand in ("", "🟡 Planificado") and ppto_g_cand <= 0 and cod_b and cod_g_cand == cod_b:
                        match_idx = i_tg
                        break

            if match_idx is not None:
                usados_tg.add(match_idx)
                res_stats["tareas_actualizadas"] += 1
                est_act = safe_str(st.session_state.tasks.at[match_idx, "Estado"]).strip()
                fin_act = safe_str(st.session_state.tasks.at[match_idx, "Fin"]).strip()
                con_act = safe_str(st.session_state.tasks.at[match_idx, "Contratista"]).strip()
                if est_act not in ("", "🟡 Planificado") or fin_act or con_act:
                    res_stats["avances_conservados"] += 1

                cod_g_keep = safe_str(st.session_state.tasks.at[match_idx, "Codigo_Item"]).strip() or cod_b
                if desc_b:
                    st.session_state.tasks.at[match_idx, "Tarea"] = f"{cod_g_keep} {desc_b}".strip()
                st.session_state.tasks.at[match_idx, "Moneda"] = mon_b
                st.session_state.tasks.at[match_idx, "Unidad"] = und_b
                st.session_state.tasks.at[match_idx, "Metrado"] = float(met_b)
                st.session_state.tasks.at[match_idx, "Valor_Unitario"] = float(vu_b)
                st.session_state.tasks.at[match_idx, "Presupuesto"] = float(ppto_b)
                if con_b and not con_act:
                    st.session_state.tasks.at[match_idx, "Contratista"] = con_b
                esp_act = safe_str(st.session_state.tasks.at[match_idx, "Especialidad"]).strip()
                if esp_b not in ("", "Ninguna") and esp_act in ("", "Ninguna"):
                    st.session_state.tasks.at[match_idx, "Especialidad"] = esp_b
            else:
                cod_new = f"{idx_g_1b}.{next_ord:02d}"
                tarea_new = f"{cod_new} {desc_b}".strip() if desc_b else cod_new
                notas_new = f"Ppto: S/ {ppto_b:,.2f} ({met_b:g} {und_b} x {vu_b:,.2f} {mon_b})" if ppto_b > 0 else ""
                nuevas_tasks_rows.append({
                    "Proyecto": proy_name,
                    "Partida": nom_g,
                    "Orden": int(next_ord),
                    "Codigo_Item": cod_new,
                    "Tarea": tarea_new,
                    "Especialidad": esp_b,
                    "Contratista": con_b,
                    "Estado": "🟡 Planificado",
                    "Supervisado": "No",
                    "Inicio": hoy_iso,
                    "Fin": "",
                    "Causa_Cumplimiento": "",
                    "Culpa_Contratista": False,
                    "Permitir_Cruce": False,
                    "Dependencia": "",
                    "Notas": notas_new,
                    "Moneda": mon_b,
                    "Unidad": und_b,
                    "Metrado": float(met_b),
                    "Valor_Unitario": float(vu_b),
                    "Presupuesto": float(ppto_b),
                })
                next_ord += 1
                res_stats["tareas_agregadas"] += 1

    if nuevas_partidas_rows:
        st.session_state.partidas = pd.concat(
            [st.session_state.partidas, pd.DataFrame(nuevas_partidas_rows)],
            ignore_index=True,
        ).drop_duplicates().reset_index(drop=True)
    if nuevas_pinfo_rows:
        st.session_state.p_info = pd.concat(
            [st.session_state.p_info, pd.DataFrame(nuevas_pinfo_rows)[COLS_P_INFO]],
            ignore_index=True,
        )
    if nuevas_tasks_rows:
        st.session_state.tasks = pd.concat(
            [st.session_state.tasks, pd.DataFrame(nuevas_tasks_rows)[COLS_TASKS]],
            ignore_index=True,
        )

    _limpiar_cache_editor_obra_proyecto(proy_name)
    clear_base_dfs()
    return res_stats


def integrar_presupuesto_con_gestion(
    proy_name: str,
    incluir_obra: bool = True,
    incluir_pagos: bool = True,
    _ya_recalculado: bool = False,
) -> dict:
    """
    Integra de forma opcional y no destructiva las partidas y montos de 03. PRESUPUESTO
    hacia Gestión (05. PARTIDAS Y TAREAS y 06. CUADRO DE PAGOS), conservando estados,
    fechas, contratistas y pagos ya registrados.
    """
    items_ppto = obtener_items_presupuesto_proyecto(proy_name)
    res = {
        "partidas_actualizadas": 0,
        "partidas_agregadas": 0,
        "tareas_actualizadas": 0,
        "tareas_agregadas": 0,
        "avances_conservados": 0,
        "cuadro_pagos_actualizado": False,
    }
    if not _ya_recalculado:
        recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=incluir_obra, _desde_presupuesto_json=bool(items_ppto))
    if incluir_obra and items_ppto:
        stats_obra = _integrar_items_presupuesto_en_obra(proy_name, items_ppto)
        res.update(stats_obra)
    if incluir_pagos:
        obtener_cuadro_pagos_semanales_proyecto(proy_name, sincronizar_partidas=True, fuente="presupuesto")
        st.session_state.pop(f"base_df_pagos_cont_{proy_name}", None)
        st.session_state.pop(f"base_df_pagos_ges_{proy_name}", None)
        res["cuadro_pagos_actualizado"] = True
    clear_base_dfs()
    return res


def establecer_estado_sincronizacion_presupuesto(
    proy_name: str,
    sincronizar: bool,
    aplicar_integracion: bool = False,
) -> dict:
    """Activa o desactiva la sincronización automática Presupuesto → Gestión para un proyecto."""
    tc_eff = _tc_proyecto_default(proy_name)
    items = obtener_items_presupuesto_proyecto(proy_name, tc=tc_eff)
    if not items:
        items = _items_default_presupuesto(3, 3)
    _escribir_presupuesto_json_raw(
        proy_name,
        {
            "inicializado": True,
            "sincronizar_gestion": bool(sincronizar),
            "partidas": items,
        },
    )
    st.session_state[f"_ppto_indep_ui_{proy_name}"] = not bool(sincronizar)
    integ_res = None
    if sincronizar and aplicar_integracion:
        integ_res = integrar_presupuesto_con_gestion(proy_name, incluir_obra=True, incluir_pagos=True)
    return {"sincronizar_gestion": bool(sincronizar), "integracion": integ_res}


# ==========================================
# 1.B MULTI-PRESUPUESTO POR PROYECTO (VENTANAS INDEPENDIENTES)
# ==========================================

def _normalizar_un_presupuesto_dict(raw: dict, idx_0b: int, params_fallback: dict) -> dict:
    es_princ = (idx_0b == 0)
    tc_v = safe_float(raw.get("tc", params_fallback.get("tc", 3.42)), params_fallback.get("tc", 3.42))
    if tc_v <= 0:
        tc_v = 3.42
    partidas_norm = _normalizar_partidas_presupuesto_items(raw.get("partidas", []), tc=tc_v)
    notas_raw = raw.get("notas", []) if isinstance(raw.get("notas"), list) else []
    notas_clean = [safe_str(n).strip() for n in notas_raw if safe_str(n).strip()]
    return {
        "id": safe_str(raw.get("id", "")).strip() or ("ppto_1" if es_princ else f"ppto_{idx_0b + 1}"),
        "nombre": safe_str(raw.get("nombre", "")).strip() or ("Presupuesto Principal" if es_princ else f"Presupuesto {idx_0b + 1}"),
        "es_principal": es_princ,
        "aprobado": bool(to_bool(raw.get("aprobado", True if es_princ else False))),
        "tc": float(tc_v),
        "gg_pct": float(safe_float(raw.get("gg_pct", params_fallback.get("gg_pct", 2.0)), 2.0)),
        "modo_gg": safe_str(raw.get("modo_gg", params_fallback.get("modo_gg", "pct"))).strip().lower() or "pct",
        "monto_fijo_gg": float(safe_float(raw.get("monto_fijo_gg", params_fallback.get("monto_fijo_gg", 0.0)), 0.0)),
        "utilidades_pct": float(safe_float(raw.get("utilidades_pct", params_fallback.get("utilidades_pct", 15.0)), 15.0)),
        "modo_util": safe_str(raw.get("modo_util", params_fallback.get("modo_util", "pct"))).strip().lower() or "pct",
        "monto_fijo_util": float(safe_float(raw.get("monto_fijo_util", params_fallback.get("monto_fijo_util", 0.0)), 0.0)),
        "incluir_igv": bool(to_bool(raw.get("incluir_igv", params_fallback.get("incluir_igv", False)))),
        "partidas": partidas_norm,
        "notas": notas_clean,
    }


def _es_ppto_secundario_id(proy_name: str, ppto_id: str | None) -> bool:
    if not ppto_id:
        return False
    pptos = obtener_presupuestos_proyecto(proy_name)
    if not pptos:
        return False
    return str(ppto_id).strip() != str(pptos[0]["id"]).strip()


def obtener_presupuestos_proyecto(proy_name: str) -> list[dict]:
    """
    Retorna la lista de presupuestos (ventanas) del proyecto `proy_name`.
    El primero (`es_principal=True`) corresponde siempre al Presupuesto Principal.
    """
    params_base = obtener_parametros_presupuesto_proyecto(proy_name)
    raw = _leer_presupuesto_json_raw(proy_name)
    if isinstance(raw, dict) and isinstance(raw.get("presupuestos"), list) and raw["presupuestos"]:
        lista = []
        for idx_b, p_raw in enumerate(raw["presupuestos"]):
            if not isinstance(p_raw, dict):
                continue
            p_norm = _normalizar_un_presupuesto_dict(p_raw, idx_b, params_base)
            if idx_b == 0:
                # Mantener parámetros del principal alineados con la fila del proyecto
                p_norm["tc"] = float(params_base["tc"])
                p_norm["gg_pct"] = float(params_base["gg_pct"])
                p_norm["modo_gg"] = str(params_base["modo_gg"])
                p_norm["monto_fijo_gg"] = float(params_base["monto_fijo_gg"])
                p_norm["utilidades_pct"] = float(params_base["utilidades_pct"])
                p_norm["modo_util"] = str(params_base["modo_util"])
                p_norm["monto_fijo_util"] = float(params_base["monto_fijo_util"])
                p_norm["incluir_igv"] = bool(params_base["incluir_igv"])
            lista.append(p_norm)
        if lista:
            return lista

    items_princ = obtener_items_presupuesto_proyecto(proy_name, tc=params_base["tc"])
    return [
        _normalizar_un_presupuesto_dict(
            {
                "id": "ppto_1",
                "nombre": "Presupuesto Principal",
                "es_principal": True,
                "aprobado": True,
                **params_base,
                "partidas": items_princ,
            },
            0,
            params_base,
        )
    ]


def _persistir_presupuestos_proyecto(proy_name: str, pptos_list: list[dict]):
    params_base = obtener_parametros_presupuesto_proyecto(proy_name)
    norm_list = [
        _normalizar_un_presupuesto_dict(p, idx_b, params_base)
        for idx_b, p in enumerate(pptos_list or [])
        if isinstance(p, dict)
    ]
    if not norm_list:
        norm_list = [
            _normalizar_un_presupuesto_dict(
                {"id": "ppto_1", "nombre": "Presupuesto Principal", "aprobado": True, **params_base, "partidas": _items_default_presupuesto(3, 3)},
                0,
                params_base,
            )
        ]
    sync_pref = obtener_estado_sincronizacion_presupuesto(proy_name)
    _escribir_presupuesto_json_raw(
        proy_name,
        {
            "inicializado": True,
            "sincronizar_gestion": sync_pref,
            "partidas": norm_list[0]["partidas"],
            "presupuestos": norm_list,
        },
    )
    return norm_list


def calcular_totales_un_presupuesto(ppto_obj: dict) -> dict:
    """Calcula Casco, GG, Utilidades, IGV y Totales para un presupuesto individual."""
    tc = safe_float(ppto_obj.get("tc", 3.42), 3.42)
    if tc <= 0:
        tc = 3.42
    items_norm = _normalizar_partidas_presupuesto_items(ppto_obj.get("partidas", []), tc=tc)
    subtotal_casco = 0.0
    subtotales_por_partida = {}
    for it in items_norm:
        sub_p = round(safe_float(it.get("monto_pactado", 0.0), 0.0), 2)
        subtotales_por_partida[it["nombre"]] = sub_p
        subtotal_casco += sub_p
    subtotal_casco = round(subtotal_casco, 2)

    modo_gg = safe_str(ppto_obj.get("modo_gg", "pct")).strip().lower() or "pct"
    gg_pct_in = safe_float(ppto_obj.get("gg_pct", 2.0), 2.0)
    if modo_gg in ("monto", "exacto"):
        gg_monto = round(max(0.0, safe_float(ppto_obj.get("monto_fijo_gg", 0.0), 0.0)), 2) if modo_gg == "exacto" else redondear_arriba_10(ppto_obj.get("monto_fijo_gg", 0.0))
        gg_pct = round((gg_monto / subtotal_casco * 100.0) if subtotal_casco > 0 else 0.0, 2)
    else:
        gg_monto = redondear_arriba_10(subtotal_casco * (gg_pct_in / 100.0))
        gg_pct = round(float(gg_pct_in), 2)

    modo_util = safe_str(ppto_obj.get("modo_util", "pct")).strip().lower() or "pct"
    util_pct_in = safe_float(ppto_obj.get("utilidades_pct", 15.0), 15.0)
    if modo_util in ("monto", "exacto"):
        util_monto = round(max(0.0, safe_float(ppto_obj.get("monto_fijo_util", 0.0), 0.0)), 2) if modo_util == "exacto" else redondear_arriba_100(ppto_obj.get("monto_fijo_util", 0.0))
        util_pct = round((util_monto / subtotal_casco * 100.0) if subtotal_casco > 0 else 0.0, 2)
    else:
        util_monto = redondear_arriba_100(subtotal_casco * (util_pct_in / 100.0))
        util_pct = round(float(util_pct_in), 2)

    incluir_igv = bool(to_bool(ppto_obj.get("incluir_igv", False)))
    base_imp = subtotal_casco + gg_monto + util_monto
    igv_monto = round(base_imp * 0.18, 2) if incluir_igv else 0.0
    total_soles = round(base_imp + igv_monto, 2)
    total_usd = round(total_soles / tc, 2) if tc > 0 else 0.0

    return {
        "tc": tc,
        "subtotal_casco": subtotal_casco,
        "gg_pct": gg_pct,
        "gg_monto": gg_monto,
        "modo_gg": modo_gg,
        "monto_fijo_gg": float(safe_float(ppto_obj.get("monto_fijo_gg", 0.0), 0.0)),
        "utilidades_pct": util_pct,
        "utilidades_monto": util_monto,
        "modo_util": modo_util,
        "monto_fijo_util": float(safe_float(ppto_obj.get("monto_fijo_util", 0.0), 0.0)),
        "incluir_igv": incluir_igv,
        "igv_pct": 18.0 if incluir_igv else 0.0,
        "igv_monto": igv_monto,
        "presupuesto_total": total_soles,
        "presupuesto_dolares": total_usd,
        "subtotales_por_partida": subtotales_por_partida,
        "aprobado": bool(ppto_obj.get("aprobado", True)),
        "es_principal": bool(ppto_obj.get("es_principal", False)),
    }


def calcular_consolidado_presupuestos_proyecto(proy_name: str) -> dict:
    """Consolida los montos de todos los presupuestos marcados como Aprobados/Activos del proyecto."""
    pptos = obtener_presupuestos_proyecto(proy_name)
    detalle = []
    tot_casco = 0.0
    tot_gg = 0.0
    tot_util = 0.0
    tot_igv = 0.0
    tot_soles = 0.0
    tot_usd = 0.0
    aprobados_nombres = []

    for p_obj in pptos:
        t_p = calcular_totales_un_presupuesto(p_obj)
        aprob = bool(p_obj.get("aprobado", False))
        detalle.append({
            "id": p_obj["id"],
            "nombre": p_obj["nombre"],
            "es_principal": bool(p_obj.get("es_principal", False)),
            "aprobado": aprob,
            "subtotal_casco": t_p["subtotal_casco"],
            "gg_monto": t_p["gg_monto"],
            "utilidades_monto": t_p["utilidades_monto"],
            "igv_monto": t_p["igv_monto"],
            "presupuesto_total": t_p["presupuesto_total"],
            "presupuesto_dolares": t_p["presupuesto_dolares"],
        })
        if aprob:
            aprobados_nombres.append(p_obj["nombre"])
            tot_casco += t_p["subtotal_casco"]
            tot_gg += t_p["gg_monto"]
            tot_util += t_p["utilidades_monto"]
            tot_igv += t_p["igv_monto"]
            tot_soles += t_p["presupuesto_total"]
            tot_usd += t_p["presupuesto_dolares"]

    return {
        "total_presupuestos": len(pptos),
        "aprobados_count": len(aprobados_nombres),
        "aprobados_nombres": aprobados_nombres,
        "subtotal_casco": round(tot_casco, 2),
        "gg_monto": round(tot_gg, 2),
        "utilidades_monto": round(tot_util, 2),
        "igv_monto": round(tot_igv, 2),
        "presupuesto_total": round(tot_soles, 2),
        "presupuesto_dolares": round(tot_usd, 2),
        "detalle": detalle,
    }


def crear_presupuesto_proyecto(
    proy_name: str,
    nombre: str = "",
    duplicar_desde_id: str | None = None,
    aprobado: bool = False,
    n_partidas_default: int = 2,
    n_tareas_default: int = 2,
) -> dict:
    """Crea una nueva ventana de presupuesto secundario (en blanco o duplicado) para `proy_name`."""
    guardar_snapshot_presupuesto(proy_name)
    pptos = obtener_presupuestos_proyecto(proy_name)
    used_ids = {p["id"] for p in pptos}
    seq = len(pptos) + 1
    while f"ppto_{seq}" in used_ids:
        seq += 1
    nuevo_id = f"ppto_{seq}"
    nom_clean = safe_str(nombre).strip() or f"Presupuesto {seq}"
    params_base = obtener_parametros_presupuesto_proyecto(proy_name)

    src_p = next((p for p in pptos if duplicar_desde_id and p["id"] == duplicar_desde_id), None)
    if src_p is not None:
        nuevo_obj = copy.deepcopy(src_p)
        nuevo_obj["id"] = nuevo_id
        nuevo_obj["nombre"] = nom_clean
        nuevo_obj["es_principal"] = False
        nuevo_obj["aprobado"] = bool(aprobado)
    else:
        nuevo_obj = {
            "id": nuevo_id,
            "nombre": nom_clean,
            "es_principal": False,
            "aprobado": bool(aprobado),
            "tc": float(params_base["tc"]),
            "gg_pct": float(params_base["gg_pct"]),
            "modo_gg": str(params_base["modo_gg"]),
            "monto_fijo_gg": float(params_base["monto_fijo_gg"]),
            "utilidades_pct": float(params_base["utilidades_pct"]),
            "modo_util": str(params_base["modo_util"]),
            "monto_fijo_util": float(params_base["monto_fijo_util"]),
            "incluir_igv": bool(params_base["incluir_igv"]),
            "partidas": _items_default_presupuesto(n_partidas_default, n_tareas_default),
            "notas": [],
        }

    pptos.append(nuevo_obj)
    norm_list = _persistir_presupuestos_proyecto(proy_name, pptos)
    recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=False, _desde_presupuesto_json=True)
    clear_base_dfs()
    return norm_list[-1]


def renombrar_presupuesto_proyecto(proy_name: str, ppto_id: str, nuevo_nombre: str) -> bool:
    """Renombra una ventana de presupuesto del proyecto."""
    nom = safe_str(nuevo_nombre).strip()
    if not nom:
        return False
    guardar_snapshot_presupuesto(proy_name)
    pptos = obtener_presupuestos_proyecto(proy_name)
    cambiado = False
    for p in pptos:
        if p["id"] == ppto_id:
            if p["nombre"] != nom:
                p["nombre"] = nom
                cambiado = True
            break
    if not cambiado:
        return False
    _persistir_presupuestos_proyecto(proy_name, pptos)
    clear_base_dfs()
    return True


def establecer_aprobado_presupuesto_proyecto(proy_name: str, ppto_id: str, aprobado: bool) -> dict:
    """Marca o desmarca un presupuesto como Aprobado/Activo y recalcula el consolidado del proyecto."""
    guardar_snapshot_presupuesto(proy_name)
    pptos = obtener_presupuestos_proyecto(proy_name)
    for p in pptos:
        if p["id"] == ppto_id:
            p["aprobado"] = bool(aprobado)
            break
    _persistir_presupuestos_proyecto(proy_name, pptos)
    recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=False, _desde_presupuesto_json=True)
    clear_base_dfs()
    return calcular_consolidado_presupuestos_proyecto(proy_name)


def eliminar_presupuesto_proyecto(proy_name: str, ppto_id: str) -> bool:
    """Elimina un presupuesto secundario del proyecto (nunca permite eliminar el Presupuesto Principal)."""
    pptos = obtener_presupuestos_proyecto(proy_name)
    if len(pptos) <= 1:
        return False
    target = next((p for p in pptos if p["id"] == ppto_id), None)
    if target is None or target.get("es_principal", False):
        return False
    guardar_snapshot_presupuesto(proy_name)
    restantes = [p for p in pptos if p["id"] != ppto_id]
    _persistir_presupuestos_proyecto(proy_name, restantes)
    recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=False, _desde_presupuesto_json=True)
    _limpiar_estado_widgets_ppto(proy_name)
    clear_base_dfs()
    return True


def extraer_descripcion_tarea(tarea_raw: str, codigo_item: str = "") -> str:
    """Extrae la descripción limpia de una tarea quitando el prefijo '1.01 ' si lo tiene."""
    s = safe_str(tarea_raw)
    if not s:
        return ""
    if codigo_item and s.startswith(codigo_item):
        s = s[len(codigo_item):].lstrip(" -:")
    else:
        s = re.sub(r"^\d+\.\d+[\s\-:]*", "", s).strip()
    return s


def redondear_arriba_10(valor: float) -> float:
    """Redondea un monto hacia arriba al múltiplo de 10 más cercano (ej. 23.4 -> 30, 20.0 -> 20)."""
    v = safe_float(valor, 0.0)
    if v <= 0:
        return 0.0
    return float(math.ceil(round(v, 4) / 10.0) * 10)


def redondear_arriba_100(valor: float) -> float:
    """Redondea un monto hacia arriba al múltiplo de 100 más cercano (ej. 1435.5 -> 1500, 1400.0 -> 1400)."""
    v = safe_float(valor, 0.0)
    if v <= 0:
        return 0.0
    return float(math.ceil(round(v, 4) / 100.0) * 100)


def obtener_parametros_presupuesto_proyecto(proy_name: str, ppto_id: str | None = None) -> dict:
    """Obtiene TC, %/monto Gastos Generales, %/monto Gestión/Supervisión e IGV del proyecto (o de una ventana `ppto_id`)."""
    if ppto_id:
        raw_j = _leer_presupuesto_json_raw(proy_name)
        if isinstance(raw_j, dict) and isinstance(raw_j.get("presupuestos"), list):
            for idx_b, p_obj in enumerate(raw_j["presupuestos"]):
                if idx_b > 0 and isinstance(p_obj, dict) and str(p_obj.get("id", "")).strip() == str(ppto_id).strip():
                    return {
                        "tc": safe_float(p_obj.get("tc", 3.42), 3.42) or 3.42,
                        "gg_pct": safe_float(p_obj.get("gg_pct", 2.0), 2.0),
                        "modo_gg": safe_str(p_obj.get("modo_gg", "pct")).strip().lower() or "pct",
                        "monto_fijo_gg": safe_float(p_obj.get("monto_fijo_gg", 0.0), 0.0),
                        "utilidades_pct": safe_float(p_obj.get("utilidades_pct", 15.0), 15.0),
                        "modo_util": safe_str(p_obj.get("modo_util", "pct")).strip().lower() or "pct",
                        "monto_fijo_util": safe_float(p_obj.get("monto_fijo_util", 0.0), 0.0),
                        "incluir_igv": bool(to_bool(p_obj.get("incluir_igv", False))),
                    }
    params = {
        "tc": 3.42,
        "gg_pct": 2.0,
        "modo_gg": "pct",
        "monto_fijo_gg": 0.0,
        "utilidades_pct": 15.0,
        "modo_util": "pct",
        "monto_fijo_util": 0.0,
        "incluir_igv": False,
    }
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if df_p is None or df_p.empty or proy_name not in df_p["Nombre"].values:
        return params

    row = df_p[df_p["Nombre"] == proy_name].iloc[0]

    tc_val = safe_float(row.get("TC_Presupuesto"), 0.0)
    if tc_val > 0:
        params["tc"] = tc_val

    gg_raw = row.get("GG_Pct")
    if gg_raw is not None and str(gg_raw).strip() not in ["", "nan", "None"]:
        params["gg_pct"] = safe_float(gg_raw, 2.0)

    modo_gg_raw = safe_str(row.get("Modo_GG", "pct")).strip().lower()
    if modo_gg_raw == "exacto":
        params["modo_gg"] = "exacto"
    elif modo_gg_raw in ["monto", "fijo"]:
        params["modo_gg"] = "monto"
    else:
        params["modo_gg"] = "pct"
    params["monto_fijo_gg"] = safe_float(row.get("Monto_Fijo_GG", 0.0), 0.0)

    util_raw = row.get("Utilidades_Pct")
    if util_raw is not None and str(util_raw).strip() not in ["", "nan", "None"]:
        params["utilidades_pct"] = safe_float(util_raw, 15.0)

    modo_util_raw = safe_str(row.get("Modo_Utilidades", "pct")).strip().lower()
    if modo_util_raw == "exacto":
        params["modo_util"] = "exacto"
    elif modo_util_raw in ["monto", "fijo"]:
        params["modo_util"] = "monto"
    else:
        params["modo_util"] = "pct"
    params["monto_fijo_util"] = safe_float(row.get("Monto_Fijo_Utilidades", 0.0), 0.0)

    igv_raw = row.get("Incluir_IGV")
    if igv_raw is not None and str(igv_raw).strip() not in ["", "nan", "None"]:
        params["incluir_igv"] = to_bool(igv_raw)

    return params


def _sanitizar_dtypes_tasks_y_proyectos():
    """Garantiza que las columnas de texto sean object y las numéricas float en tasks, p_info y proyectos."""
    if "tasks" in st.session_state and isinstance(st.session_state.tasks, pd.DataFrame):
        for c_txt in ["Proyecto", "Partida", "Codigo_Item", "Tarea", "Especialidad", "Contratista", "Estado", "Supervisado", "Inicio", "Fin", "Causa_Cumplimiento", "Dependencia", "Notas", "Moneda", "Unidad"]:
            if c_txt in st.session_state.tasks.columns and st.session_state.tasks[c_txt].dtype != object:
                st.session_state.tasks[c_txt] = st.session_state.tasks[c_txt].fillna("").astype(str).replace({"nan": "", "None": ""}).astype(object)
        for c_num in ["Metrado", "Valor_Unitario", "Presupuesto"]:
            if c_num in st.session_state.tasks.columns:
                st.session_state.tasks[c_num] = pd.to_numeric(st.session_state.tasks[c_num], errors="coerce").fillna(0.0).astype(float)
        if "Orden" in st.session_state.tasks.columns:
            st.session_state.tasks["Orden"] = pd.to_numeric(st.session_state.tasks["Orden"], errors="coerce").fillna(0).astype(int)

    if "p_info" in st.session_state and isinstance(st.session_state.p_info, pd.DataFrame):
        if "Monto_Pactado" in st.session_state.p_info.columns:
            st.session_state.p_info["Monto_Pactado"] = pd.to_numeric(st.session_state.p_info["Monto_Pactado"], errors="coerce").fillna(0.0).astype(float)
        for c_pi in ["Proyecto", "Nombre_Partida", "Contratista", "Estado", "Etapa"]:
            if c_pi in st.session_state.p_info.columns and st.session_state.p_info[c_pi].dtype != object:
                st.session_state.p_info[c_pi] = st.session_state.p_info[c_pi].fillna("").astype(str).replace({"nan": "", "None": ""}).astype(object)

    if "proyectos" in st.session_state and isinstance(st.session_state.proyectos, pd.DataFrame):
        for c_num_p in ["Presupuesto", "Utilidades", "GG_Presupuesto", "Honorarios_Diseno", "Presupuesto_FFE", "TC_Presupuesto", "GG_Pct", "Utilidades_Pct", "Monto_Fijo_GG", "Monto_Fijo_Utilidades"]:
            if c_num_p in st.session_state.proyectos.columns:
                st.session_state.proyectos[c_num_p] = pd.to_numeric(st.session_state.proyectos[c_num_p], errors="coerce").fillna(0.0).astype(float)
        for c_txt_p in ["Link_Drive", "Pagos_Semanales_JSON", "Notas", "Modo_GG", "Modo_Utilidades"]:
            if c_txt_p in st.session_state.proyectos.columns and st.session_state.proyectos[c_txt_p].dtype != object:
                st.session_state.proyectos[c_txt_p] = st.session_state.proyectos[c_txt_p].fillna("").astype(str).replace({"nan": "", "None": ""}).astype(object)


# ==========================================
# GESTIÓN DE HISTORIAL / DESHACER (UNDO / REDO) DEL PRESUPUESTO
# ==========================================

def _crear_snapshot_presupuesto(proy_name: str) -> dict:
    """Crea una copia profunda del estado actual de tareas, partidas, p_info y parámetros del presupuesto."""
    _sanitizar_dtypes_tasks_y_proyectos()
    t_sub = st.session_state.tasks[st.session_state.tasks["Proyecto"] == proy_name].copy(deep=True) if "tasks" in st.session_state else pd.DataFrame()
    p_sub = st.session_state.partidas[st.session_state.partidas["Proyecto"] == proy_name].copy(deep=True) if "partidas" in st.session_state else pd.DataFrame()
    pi_sub = st.session_state.p_info[st.session_state.p_info["Proyecto"] == proy_name].copy(deep=True) if "p_info" in st.session_state else pd.DataFrame()

    proy_fields = {}
    if "proyectos" in st.session_state and not st.session_state.proyectos.empty:
        m = st.session_state.proyectos["Nombre"] == proy_name
        if m.any():
            r = st.session_state.proyectos[m].iloc[0]
            for f in ["Presupuesto", "Utilidades", "GG_Presupuesto", "TC_Presupuesto", "GG_Pct", "Utilidades_Pct", "Incluir_IGV", "Honorarios_Diseno", "Presupuesto_JSON"]:
                if f in r:
                    proy_fields[f] = r[f]

    rt_cache = st.session_state.get(f"_ppto_runtime_cache_{proy_name}")
    return {
        "tasks": t_sub,
        "partidas": p_sub,
        "p_info": pi_sub,
        "proy_fields": proy_fields,
        "runtime_cache": copy.deepcopy(rt_cache) if isinstance(rt_cache, dict) else None,
        "timestamp": datetime.datetime.now().isoformat(),
    }


def guardar_snapshot_presupuesto(proy_name: str):
    """Guarda el estado actual en la pila de deshacer (Undo history) antes de realizar una modificación."""
    try:
        snap = _crear_snapshot_presupuesto(proy_name)
        k_undo = f"ppto_undo_{proy_name}"
        k_redo = f"ppto_redo_{proy_name}"
        if k_undo not in st.session_state or not isinstance(st.session_state[k_undo], list):
            st.session_state[k_undo] = []
        # Evitar guardar snapshots idénticos consecutivos
        if st.session_state[k_undo]:
            ult = st.session_state[k_undo][-1]
            if (
                ult["tasks"].equals(snap["tasks"])
                and ult["partidas"].equals(snap["partidas"])
                and ult["p_info"].equals(snap["p_info"])
                and ult.get("proy_fields", {}).get("Presupuesto_JSON") == snap.get("proy_fields", {}).get("Presupuesto_JSON")
                and ult.get("runtime_cache") == snap.get("runtime_cache")
            ):
                return
        st.session_state[k_undo].append(snap)
        if len(st.session_state[k_undo]) > 25:
            st.session_state[k_undo].pop(0)
        # Cada nueva acción del usuario vacía la pila de rehacer (redo)
        st.session_state[k_redo] = []
    except Exception:
        pass


def puede_deshacer_presupuesto(proy_name: str) -> bool:
    """Indica si hay estados previos en el historial para deshacer."""
    k_undo = f"ppto_undo_{proy_name}"
    return bool(st.session_state.get(k_undo))


def puede_rehacer_presupuesto(proy_name: str) -> bool:
    """Indica si hay estados posteriores en la pila de rehacer."""
    k_redo = f"ppto_redo_{proy_name}"
    return bool(st.session_state.get(k_redo))


def _limpiar_estado_widgets_ppto(proy_name: str):
    """Limpia claves efímeras de widgets de 03. PRESUPUESTO para forzar recarga limpia."""
    prefijos = (
        f"base_df_ppto_{proy_name}",
        f"c_base_df_ppto_{proy_name}",
        f"ed_ppto_{proy_name}",
        f"cfg_n_partidas_{proy_name}",
        f"ppto_ntasks_{proy_name}",
        f"ppto_pnom_{proy_name}",
        f"sel_saved_ppto_{proy_name}",
        f"sel_ver_ppto_{proy_name}",
    )
    for k in list(st.session_state.keys()):
        if str(k).startswith(prefijos):
            del st.session_state[k]


def _restaurar_snapshot_presupuesto(proy_name: str, snap: dict):
    """Restaura en session_state los datos guardados en un snapshot."""
    # 1. Restaurar tareas
    if "tasks" in st.session_state and not snap["tasks"].empty:
        st.session_state.tasks = st.session_state.tasks[st.session_state.tasks["Proyecto"] != proy_name].reset_index(drop=True)
        st.session_state.tasks = pd.concat([st.session_state.tasks, snap["tasks"]], ignore_index=True)
    elif "tasks" in st.session_state:
        st.session_state.tasks = st.session_state.tasks[st.session_state.tasks["Proyecto"] != proy_name].reset_index(drop=True)

    # 2. Restaurar partidas
    if "partidas" in st.session_state and not snap["partidas"].empty:
        st.session_state.partidas = st.session_state.partidas[st.session_state.partidas["Proyecto"] != proy_name].reset_index(drop=True)
        st.session_state.partidas = pd.concat([st.session_state.partidas, snap["partidas"]], ignore_index=True)

    # 3. Restaurar p_info
    if "p_info" in st.session_state and not snap["p_info"].empty:
        st.session_state.p_info = st.session_state.p_info[st.session_state.p_info["Proyecto"] != proy_name].reset_index(drop=True)
        st.session_state.p_info = pd.concat([st.session_state.p_info, snap["p_info"]], ignore_index=True)

    # 4. Restaurar campos del proyecto y caché efímera de presupuesto independiente
    if "proyectos" in st.session_state and not st.session_state.proyectos.empty:
        m = st.session_state.proyectos["Nombre"] == proy_name
        if m.any():
            idx_p = st.session_state.proyectos[m].index[0]
            for f, val in snap.get("proy_fields", {}).items():
                if f in st.session_state.proyectos.columns:
                    st.session_state.proyectos.at[idx_p, f] = val
    if snap.get("runtime_cache") is not None:
        st.session_state[f"_ppto_runtime_cache_{proy_name}"] = copy.deepcopy(snap["runtime_cache"])
    else:
        st.session_state.pop(f"_ppto_runtime_cache_{proy_name}", None)

    # 5. Invalidar estados de data_editor para forzar recarga limpia en la UI
    clear_base_dfs()
    _limpiar_estado_widgets_ppto(proy_name)

    recalcular_totales_presupuesto_proyecto(proy_name)


def deshacer_presupuesto(proy_name: str) -> bool:
    """Deshace el último cambio en el presupuesto volviendo al estado inmediatamente anterior."""
    k_undo = f"ppto_undo_{proy_name}"
    k_redo = f"ppto_redo_{proy_name}"
    if not puede_deshacer_presupuesto(proy_name):
        return False
    try:
        # Guardar estado actual en la pila de rehacer
        actual = _crear_snapshot_presupuesto(proy_name)
        if k_redo not in st.session_state or not isinstance(st.session_state[k_redo], list):
            st.session_state[k_redo] = []
        st.session_state[k_redo].append(actual)

        # Recuperar estado anterior
        prev_snap = st.session_state[k_undo].pop()
        _restaurar_snapshot_presupuesto(proy_name, prev_snap)
        return True
    except Exception:
        return False


def rehacer_presupuesto(proy_name: str) -> bool:
    """Rehace el cambio que fue deshecho previamente."""
    k_undo = f"ppto_undo_{proy_name}"
    k_redo = f"ppto_redo_{proy_name}"
    if not puede_rehacer_presupuesto(proy_name):
        return False
    try:
        # Guardar estado actual en la pila de deshacer
        actual = _crear_snapshot_presupuesto(proy_name)
        st.session_state[k_undo].append(actual)

        # Recuperar estado posterior
        next_snap = st.session_state[k_redo].pop()
        _restaurar_snapshot_presupuesto(proy_name, next_snap)
        return True
    except Exception:
        return False


def guardar_parametros_presupuesto_proyecto(
    proy_name: str,
    tc: float = 3.42,
    gg_pct: float = 2.0,
    utilidades_pct: float = 15.0,
    incluir_igv: bool = False,
    modo_gg: str = "pct",
    monto_fijo_gg: float = 0.0,
    modo_util: str = "pct",
    monto_fijo_util: float = 0.0,
    ppto_id: str | None = None,
):
    """Guarda los parámetros globales del presupuesto (Principal o ventana secundaria `ppto_id`) y recalcula montos."""
    if "proyectos" not in st.session_state or st.session_state.proyectos.empty:
        return
    if _es_ppto_secundario_id(proy_name, ppto_id):
        guardar_snapshot_presupuesto(proy_name)
        pptos = obtener_presupuestos_proyecto(proy_name)
        for p_obj in pptos:
            if p_obj["id"] == ppto_id:
                p_obj["tc"] = float(tc)
                p_obj["gg_pct"] = float(gg_pct)
                p_obj["utilidades_pct"] = float(utilidades_pct)
                p_obj["modo_gg"] = str(modo_gg)
                p_obj["monto_fijo_gg"] = float(monto_fijo_gg)
                p_obj["modo_util"] = str(modo_util)
                p_obj["monto_fijo_util"] = float(monto_fijo_util)
                p_obj["incluir_igv"] = bool(incluir_igv)
                break
        _persistir_presupuestos_proyecto(proy_name, pptos)
        recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=False, _desde_presupuesto_json=True, ppto_id=ppto_id)
        return
    guardar_snapshot_presupuesto(proy_name)
    for col in COLS_PROY:
        if col not in st.session_state.proyectos.columns:
            st.session_state.proyectos[col] = ""
    _sanitizar_dtypes_tasks_y_proyectos()

    mask = st.session_state.proyectos["Nombre"] == proy_name
    if mask.any():
        idx = st.session_state.proyectos[mask].index[0]
        st.session_state.proyectos.at[idx, "TC_Presupuesto"] = float(tc)
        st.session_state.proyectos.at[idx, "GG_Pct"] = float(gg_pct)
        st.session_state.proyectos.at[idx, "Utilidades_Pct"] = float(utilidades_pct)
        st.session_state.proyectos.at[idx, "Modo_GG"] = str(modo_gg)
        st.session_state.proyectos.at[idx, "Monto_Fijo_GG"] = float(monto_fijo_gg)
        st.session_state.proyectos.at[idx, "Modo_Utilidades"] = str(modo_util)
        st.session_state.proyectos.at[idx, "Monto_Fijo_Utilidades"] = float(monto_fijo_util)
        if st.session_state.proyectos["Incluir_IGV"].dtype != bool:
            st.session_state.proyectos["Incluir_IGV"] = st.session_state.proyectos["Incluir_IGV"].apply(to_bool).astype(bool)
        st.session_state.proyectos.at[idx, "Incluir_IGV"] = bool(incluir_igv)

    recalcular_totales_presupuesto_proyecto(proy_name)


def asegurar_estructura_presupuesto_proyecto(
    proy_name: str,
    n_partidas_default: int = 3,
    n_tareas_default: int = 3,
    solo_presupuesto: bool | None = None,
):
    """
    Garantiza que el proyecto tenga una estructura de Partidas y Tareas lista para editarse
    en '03. PRESUPUESTO'. Cuando el presupuesto está en modo independiente, no modifica
    las tablas operativas de Gestión ('05. PARTIDAS Y TAREAS').
    """
    if _usar_almacen_presupuesto_json(proy_name, solo_presupuesto=solo_presupuesto):
        tc_eff = _tc_proyecto_default(proy_name)
        raw_j = _leer_presupuesto_json_raw(proy_name)
        if isinstance(raw_j, dict) and raw_j.get("inicializado", False):
            items_norm = _normalizar_partidas_presupuesto_items(raw_j.get("partidas", []), tc=tc_eff)
            if not items_norm:
                items_norm = _items_default_presupuesto(n_partidas_default, n_tareas_default)
                _escribir_presupuesto_json_raw(
                    proy_name,
                    {
                        "inicializado": True,
                        "sincronizar_gestion": bool(raw_j.get("sincronizar_gestion", False)),
                        "partidas": items_norm,
                    },
                )
            return
        k_rt = f"_ppto_runtime_cache_{proy_name}"
        if isinstance(st.session_state.get(k_rt), dict) and st.session_state[k_rt].get("partidas"):
            return
        snap = _snapshot_gestion_como_presupuesto(proy_name, tc=tc_eff)
        items_init = snap if snap else _items_default_presupuesto(n_partidas_default, n_tareas_default)
        st.session_state[k_rt] = {"inicializado": False, "partidas": items_init}
        return
    if "partidas" not in st.session_state:
        st.session_state.partidas = pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])
    if "p_info" not in st.session_state:
        st.session_state.p_info = pd.DataFrame(columns=COLS_P_INFO)
    if "tasks" not in st.session_state:
        st.session_state.tasks = pd.DataFrame(columns=COLS_TASKS)

    for col in COLS_P_INFO:
        if col not in st.session_state.p_info.columns:
            st.session_state.p_info[col] = ""
    for col in COLS_TASKS:
        if col not in st.session_state.tasks.columns:
            st.session_state.tasks[col] = ""
    _sanitizar_dtypes_tasks_y_proyectos()

    parts_proy = st.session_state.partidas[st.session_state.partidas["Proyecto"] == proy_name]

    # Si el proyecto aún no tiene ninguna partida, inicializar con n_partidas_default (ej. Partida 1, 2, 3)
    if parts_proy.empty:
        ajustar_cantidad_partidas_proyecto(proy_name, n_partidas_default, n_tareas_default)
        return

    # Si ya tiene partidas, asegurar que cada partida tenga al menos 1 tarea en tasks
    nuevas_tasks = []
    for idx_p, (_, p_row) in enumerate(parts_proy.reset_index(drop=True).iterrows(), start=1):
        p_nom = safe_str(p_row["Nombre_Partida"])
        mask_t = (st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == p_nom)
        df_t_p = st.session_state.tasks[mask_t]

        if df_t_p.empty:
            # Verificar si tenía un Monto_Pactado previo en p_info
            mask_pi = (st.session_state.p_info["Proyecto"] == proy_name) & (st.session_state.p_info["Nombre_Partida"] == p_nom)
            monto_prev = safe_float(st.session_state.p_info.loc[mask_pi, "Monto_Pactado"].iloc[0], 0.0) if mask_pi.any() else 0.0

            for idx_t in range(1, n_tareas_default + 1):
                cod_t = f"{idx_p}.{idx_t:02d}"
                vu_init = monto_prev if (idx_t == 1 and monto_prev > 0) else 0.0
                desc_init = limpiar_nombre_partida(p_nom, idx_p) if (idx_t == 1 and monto_prev > 0) else ""
                tarea_txt = f"{cod_t} {desc_init}".strip() if desc_init else cod_t
                nuevas_tasks.append({
                    "Proyecto": proy_name,
                    "Partida": p_nom,
                    "Orden": idx_t,
                    "Codigo_Item": cod_t,
                    "Tarea": tarea_txt,
                    "Especialidad": "Ninguna",
                    "Contratista": "",
                    "Estado": "🟡 Planificado",
                    "Supervisado": "No",
                    "Inicio": datetime.date.today().strftime("%Y-%m-%d"),
                    "Fin": "",
                    "Causa_Cumplimiento": "",
                    "Culpa_Contratista": False,
                    "Permitir_Cruce": False,
                    "Dependencia": "",
                    "Notas": "",
                    "Moneda": "Soles",
                    "Unidad": "glb",
                    "Metrado": 1.0,
                    "Valor_Unitario": vu_init,
                    "Presupuesto": vu_init,
                })
        else:
            # Asegurar numeración Codigo_Item en tareas existentes
            for idx_t, r_idx in enumerate(df_t_p.index, start=1):
                cod_t = f"{idx_p}.{idx_t:02d}"
                st.session_state.tasks.at[r_idx, "Orden"] = idx_t
                st.session_state.tasks.at[r_idx, "Codigo_Item"] = cod_t
                if not safe_str(st.session_state.tasks.at[r_idx, "Moneda"]):
                    st.session_state.tasks.at[r_idx, "Moneda"] = "Soles"
                if not safe_str(st.session_state.tasks.at[r_idx, "Unidad"]):
                    st.session_state.tasks.at[r_idx, "Unidad"] = "glb"
                if safe_float(st.session_state.tasks.at[r_idx, "Metrado"], 0.0) <= 0:
                    st.session_state.tasks.at[r_idx, "Metrado"] = 1.0

    if nuevas_tasks:
        st.session_state.tasks = pd.concat(
            [st.session_state.tasks, pd.DataFrame(nuevas_tasks)[COLS_TASKS]],
            ignore_index=True,
        )
        clear_base_dfs()


def recalcular_totales_presupuesto_proyecto(
    proy_name: str,
    sincronizar_pactado: bool = True,
    _desde_presupuesto_json: bool = False,
    ppto_id: str | None = None,
) -> dict:
    """
    Recalcula en cascada el Sub Total (Casco), Gastos Generales, Gestión/Supervisión (Utilidades),
    IGV y TOTAL del presupuesto indicado (`ppto_id` o Principal) y actualiza la fila del proyecto
    con la suma consolidada de todos los presupuestos marcados como Aprobados/Activos.
    """
    _sanitizar_dtypes_tasks_y_proyectos()
    if _es_ppto_secundario_id(proy_name, ppto_id):
        pptos = obtener_presupuestos_proyecto(proy_name)
        p_obj = next((p for p in pptos if p["id"] == ppto_id), None)
        tot_sec = calcular_totales_un_presupuesto(p_obj) if p_obj else calcular_totales_un_presupuesto({})
        cons = calcular_consolidado_presupuestos_proyecto(proy_name)
        if "proyectos" in st.session_state and not st.session_state.proyectos.empty:
            mask_p = st.session_state.proyectos["Nombre"] == proy_name
            if mask_p.any():
                idx_p = st.session_state.proyectos[mask_p].index[0]
                presupuesto_actual = round(safe_float(st.session_state.proyectos.at[idx_p, "Presupuesto"], 0.0), 2)
                contrato_manual_activo = _es_contrato_manual_proyecto(proy_name)
                preservar_manual = bool(contrato_manual_activo and presupuesto_actual > 0.0)
                st.session_state.proyectos.at[idx_p, "Presupuesto"] = float(presupuesto_actual if preservar_manual else cons["presupuesto_total"])
                st.session_state.proyectos.at[idx_p, "GG_Presupuesto"] = float(cons["gg_monto"])
                st.session_state.proyectos.at[idx_p, "Utilidades"] = float(cons["utilidades_monto"])
        tot_sec["contrato_manual"] = _es_contrato_manual_proyecto(proy_name)
        tot_sec["total_calculado_partidas"] = cons["presupuesto_total"]
        tot_sec["consolidado"] = cons
        return tot_sec

    params = obtener_parametros_presupuesto_proyecto(proy_name)
    tc = params["tc"] if params["tc"] > 0 else 3.42
    gg_pct = params["gg_pct"]
    util_pct = params["utilidades_pct"]
    incluir_igv = params["incluir_igv"]

    subtotal_casco = 0.0
    subtotales_por_partida = {}

    raw_j = _leer_presupuesto_json_raw(proy_name)
    has_json = isinstance(raw_j, dict) and raw_j.get("inicializado", False) and isinstance(raw_j.get("partidas"), list)
    rt_cache = st.session_state.get(f"_ppto_runtime_cache_{proy_name}")
    has_rt = isinstance(rt_cache, dict) and isinstance(rt_cache.get("partidas"), list)

    if _desde_presupuesto_json or has_json or has_rt:
        items_raw = raw_j.get("partidas", []) if has_json else (rt_cache.get("partidas", []) if has_rt else [])
        items_norm = _normalizar_partidas_presupuesto_items(items_raw, tc=tc)
        for it in items_norm:
            sub_p = round(safe_float(it.get("monto_pactado", 0.0), 0.0), 2)
            subtotales_por_partida[it["nombre"]] = sub_p
            subtotal_casco += sub_p
        if has_json and items_norm != raw_j.get("partidas"):
            _escribir_presupuesto_json_raw(
                proy_name,
                {
                    "inicializado": True,
                    "sincronizar_gestion": bool(raw_j.get("sincronizar_gestion", False)),
                    "partidas": items_norm,
                },
            )
        elif has_rt:
            rt_cache["partidas"] = items_norm
        if sincronizar_pactado and obtener_estado_sincronizacion_presupuesto(proy_name):
            df_pi = st.session_state.get("p_info", pd.DataFrame())
            if isinstance(df_pi, pd.DataFrame) and not df_pi.empty and "Proyecto" in df_pi.columns:
                m_proy_pi = df_pi["Proyecto"] == proy_name
                if m_proy_pi.any():
                    for it in items_norm:
                        p_norm_it = _normalizar_texto_integracion(it["nombre"])
                        for idx_pi_r in df_pi[m_proy_pi].index:
                            if _normalizar_texto_integracion(df_pi.at[idx_pi_r, "Nombre_Partida"]) == p_norm_it:
                                st.session_state.p_info.at[idx_pi_r, "Monto_Pactado"] = float(it["monto_pactado"])
                                break
    else:
        parts_proy = st.session_state.partidas[st.session_state.partidas["Proyecto"] == proy_name] if ("partidas" in st.session_state and isinstance(st.session_state.partidas, pd.DataFrame) and "Proyecto" in st.session_state.partidas.columns) else pd.DataFrame()
        df_tasks_ss = st.session_state.get("tasks")
        has_tasks_cols = (
            isinstance(df_tasks_ss, pd.DataFrame)
            and not df_tasks_ss.empty
            and "Proyecto" in df_tasks_ss.columns
            and "Partida" in df_tasks_ss.columns
        )
        df_pinfo_ss = st.session_state.get("p_info")
        has_pinfo_cols = (
            isinstance(df_pinfo_ss, pd.DataFrame)
            and "Proyecto" in df_pinfo_ss.columns
            and "Nombre_Partida" in df_pinfo_ss.columns
        )
        for _, p_row in parts_proy.iterrows():
            p_nom = safe_str(p_row["Nombre_Partida"])
            if has_tasks_cols:
                mask_t = (st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == p_nom)
                df_t_p = st.session_state.tasks[mask_t]
            else:
                df_t_p = pd.DataFrame()

            sub_p = 0.0
            contratistas_p = []
            for r_idx, t_row in df_t_p.iterrows():
                mon = safe_str(t_row.get("Moneda", "Soles")) or "Soles"
                met = safe_float(t_row.get("Metrado", 1.0), 1.0)
                if met <= 0:
                    met = 1.0
                vu = safe_float(t_row.get("Valor_Unitario", 0.0), 0.0)
                es_usd = any(d in mon.lower() for d in ["dolar", "dólar", "usd", "$"])
                factor_tc = tc if es_usd else 1.0
                parcial_soles = round(met * vu * factor_tc, 2)
                st.session_state.tasks.at[r_idx, "Presupuesto"] = float(parcial_soles)
                sub_p += parcial_soles
                c_t = safe_str(t_row.get("Contratista", "")).strip()
                if c_t and c_t not in contratistas_p:
                    contratistas_p.append(c_t)

            sub_p = round(sub_p, 2)
            subtotales_por_partida[p_nom] = sub_p
            subtotal_casco += sub_p

            if has_pinfo_cols:
                mask_pi = (st.session_state.p_info["Proyecto"] == proy_name) & (st.session_state.p_info["Nombre_Partida"] == p_nom)
                contra_str = ", ".join(contratistas_p)
                if mask_pi.any():
                    if sincronizar_pactado:
                        st.session_state.p_info.loc[mask_pi, "Monto_Pactado"] = float(sub_p)
                    if contra_str:
                        st.session_state.p_info.loc[mask_pi, "Contratista"] = contra_str
                elif sincronizar_pactado:
                    nueva_pi = pd.DataFrame([{
                        "Proyecto": proy_name,
                        "Nombre_Partida": p_nom,
                        "Monto_Pactado": float(sub_p),
                        "Nivel_Actual": "",
                        "Contratista": contra_str,
                        "Inicio": "",
                        "Fin": "",
                        "Estado": "🟡 Planificado",
                        "Etapa": "Construcción",
                        "Nivel_Inicio": "",
                        "Nivel_Fin": "",
                    }])
                    st.session_state.p_info = pd.concat([st.session_state.p_info, nueva_pi[COLS_P_INFO]], ignore_index=True)

    subtotal_casco = round(subtotal_casco, 2)

    modo_gg = params.get("modo_gg", "pct")
    if modo_gg in ("monto", "exacto"):
        gg_monto = round(max(0.0, safe_float(params.get("monto_fijo_gg", 0.0), 0.0)), 2) if modo_gg == "exacto" else redondear_arriba_10(params.get("monto_fijo_gg", 0.0))
        gg_pct = round((gg_monto / subtotal_casco * 100.0) if subtotal_casco > 0 else 0.0, 2)
    else:
        calc_gg = subtotal_casco * (gg_pct / 100.0)
        gg_monto = redondear_arriba_10(calc_gg)
        # Recalcular % efectivo tras redondeo hacia arriba al 10
        gg_pct = round(float(gg_pct), 2)

    modo_util = params.get("modo_util", "pct")
    if modo_util in ("monto", "exacto"):
        util_monto = round(max(0.0, safe_float(params.get("monto_fijo_util", 0.0), 0.0)), 2) if modo_util == "exacto" else redondear_arriba_100(params.get("monto_fijo_util", 0.0))
        util_pct = round((util_monto / subtotal_casco * 100.0) if subtotal_casco > 0 else 0.0, 2)
    else:
        calc_util = subtotal_casco * (util_pct / 100.0)
        util_monto = redondear_arriba_100(calc_util)
        # Recalcular % efectivo tras redondeo hacia arriba al 100
        util_pct = round(float(util_pct), 2)

    base_imp = subtotal_casco + gg_monto + util_monto
    igv_monto = round(base_imp * 0.18, 2) if incluir_igv else 0.0
    total_calculado_soles = round(base_imp + igv_monto, 2)
    presupuesto_actual = 0.0
    if "proyectos" in st.session_state and not st.session_state.proyectos.empty:
        mask_p_curr = st.session_state.proyectos["Nombre"] == proy_name
        if mask_p_curr.any() and "Presupuesto" in st.session_state.proyectos.columns:
            presupuesto_actual = round(
                safe_float(st.session_state.proyectos.loc[mask_p_curr, "Presupuesto"].iloc[0], 0.0), 2
            )
    contrato_manual_activo = _es_contrato_manual_proyecto(proy_name)
    preservar_contrato_manual = bool(
        (contrato_manual_activo and presupuesto_actual > 0.0)
        or (subtotal_casco == 0.0 and total_calculado_soles == 0.0 and presupuesto_actual > 0.0)
    )
    total_soles = presupuesto_actual if preservar_contrato_manual else total_calculado_soles
    total_usd = round(total_soles / tc, 2) if tc > 0 else 0.0

    # Actualizar fila del proyecto en st.session_state.proyectos
    cons_multi = None
    if isinstance(raw_j, dict) and isinstance(raw_j.get("presupuestos"), list) and raw_j["presupuestos"]:
        cons_multi = calcular_consolidado_presupuestos_proyecto(proy_name)
        total_cons_soles = cons_multi["presupuesto_total"]
        preservar_manual_cons = bool(
            (contrato_manual_activo and presupuesto_actual > 0.0)
            or (cons_multi["subtotal_casco"] == 0.0 and total_cons_soles == 0.0 and presupuesto_actual > 0.0 and cons_multi["aprobados_count"] > 0)
        )
        total_proy_escribir = presupuesto_actual if preservar_manual_cons else total_cons_soles
        gg_proy_escribir = cons_multi["gg_monto"]
        util_proy_escribir = cons_multi["utilidades_monto"]
        total_calc_ref = total_cons_soles
    else:
        total_proy_escribir = total_soles
        gg_proy_escribir = gg_monto
        util_proy_escribir = util_monto
        total_calc_ref = total_calculado_soles

    if "proyectos" in st.session_state and not st.session_state.proyectos.empty:
        mask_p = st.session_state.proyectos["Nombre"] == proy_name
        if mask_p.any():
            idx_p = st.session_state.proyectos[mask_p].index[0]
            st.session_state.proyectos.at[idx_p, "Presupuesto"] = float(total_proy_escribir)
            st.session_state.proyectos.at[idx_p, "GG_Presupuesto"] = float(gg_proy_escribir)
            st.session_state.proyectos.at[idx_p, "Utilidades"] = float(util_proy_escribir)
            st.session_state.proyectos.at[idx_p, "GG_Pct"] = float(gg_pct)
            st.session_state.proyectos.at[idx_p, "Utilidades_Pct"] = float(util_pct)

    return {
        "tc": tc,
        "subtotal_casco": subtotal_casco,
        "gg_pct": gg_pct,
        "gg_monto": gg_monto,
        "modo_gg": modo_gg,
        "monto_fijo_gg": params.get("monto_fijo_gg", 0.0),
        "utilidades_pct": util_pct,
        "utilidades_monto": util_monto,
        "modo_util": modo_util,
        "monto_fijo_util": params.get("monto_fijo_util", 0.0),
        "incluir_igv": incluir_igv,
        "igv_pct": 18.0 if incluir_igv else 0.0,
        "igv_monto": igv_monto,
        "presupuesto_total": total_soles if cons_multi is None else total_calculado_soles,
        "presupuesto_dolares": total_usd if cons_multi is None else (round(total_calculado_soles / tc, 2) if tc > 0 else 0.0),
        "subtotales_por_partida": subtotales_por_partida,
        "contrato_manual": contrato_manual_activo,
        "total_calculado_partidas": total_calc_ref,
        "consolidado": cons_multi,
    }


def _es_contrato_manual_proyecto(proy_name: str) -> bool:
    """Indica si el valor del contrato (`Presupuesto`) fue fijado manualmente para este proyecto."""
    if not proy_name:
        return False
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if not isinstance(df_p, pd.DataFrame) or df_p.empty or "Nombre" not in df_p.columns:
        return False
    m = df_p[df_p["Nombre"] == proy_name]
    if m.empty:
        return False
    raw_json = safe_str(m.iloc[0].get("Pagos_Semanales_JSON", "")).strip()
    if not raw_json:
        return False
    try:
        d = json.loads(raw_json)
        return isinstance(d, dict) and bool(d.get("contrato_manual", False))
    except Exception:
        return False


def obtener_valor_contrato_proyecto(proy_name: str) -> tuple[float, bool]:
    """Retorna `(valor_contrato_soles, es_manual)` desde `st.session_state.proyectos`."""
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if not isinstance(df_p, pd.DataFrame) or df_p.empty or "Nombre" not in df_p.columns:
        return 0.0, False
    m = df_p[df_p["Nombre"] == proy_name]
    if m.empty:
        return 0.0, False
    val = round(max(0.0, safe_float(m.iloc[0].get("Presupuesto", 0.0), 0.0)), 2)
    return val, _es_contrato_manual_proyecto(proy_name)


def guardar_valor_contrato_proyecto(proy_name: str, valor_contrato: float, manual: bool = True) -> float:
    """
    Guarda el valor del contrato (`Presupuesto`) directamente sin requerir partidas en 03. PRESUPUESTO,
    marcando `contrato_manual` para conservar el monto ingresado y sincronizarlo con Finanzas y Resumen.
    """
    val_clean = round(max(0.0, safe_float(valor_contrato, 0.0)), 2)
    if not proy_name or "proyectos" not in st.session_state:
        return val_clean
    df_p = st.session_state.proyectos
    if df_p.empty or "Nombre" not in df_p.columns:
        return val_clean
    mask_p = df_p["Nombre"] == proy_name
    if not mask_p.any():
        return val_clean
    idx_p = df_p[mask_p].index[0]

    if "Presupuesto" not in df_p.columns:
        df_p["Presupuesto"] = 0.0
    elif df_p["Presupuesto"].dtype == object or not pd.api.types.is_numeric_dtype(df_p["Presupuesto"]):
        df_p["Presupuesto"] = pd.to_numeric(df_p["Presupuesto"], errors="coerce").fillna(0.0).astype(float)

    es_manual = bool(manual)
    data_c = obtener_cuadro_pagos_semanales_proyecto(proy_name)
    data_c["contrato_manual"] = es_manual
    guardar_cuadro_pagos_semanales_proyecto(proy_name, data_c)
    st.session_state.proyectos.at[idx_p, "Presupuesto"] = float(val_clean)
    clear_base_dfs()
    return val_clean


def _nueva_tarea_json_ppto(cod_t: str) -> dict:
    return {
        "orden": int(cod_t.split(".")[-1]) if "." in cod_t else 1,
        "codigo": cod_t,
        "descripcion": "",
        "especialidad": "Ninguna",
        "contratista": "",
        "moneda": "Soles",
        "unidad": "glb",
        "metrado": 1.0,
        "valor_unitario": 0.0,
        "presupuesto": 0.0,
    }


def _resolver_idx_partida_items(items: list[dict], idx_partida_1based: int, nombre_partida_completo: str = None) -> int:
    c_pos = int(idx_partida_1based) - 1
    if nombre_partida_completo and (not (0 <= c_pos < len(items)) or items[c_pos]["nombre"] != nombre_partida_completo):
        c_pos = next((i for i, x in enumerate(items) if x["nombre"] == nombre_partida_completo), c_pos)
    return c_pos


def _mutar_items_presupuesto_json(proy_name: str, mutator, *, limpiar_widgets: bool = True, ppto_id: str | None = None):
    """Ejecuta `mutator(items)` sobre el presupuesto en Presupuesto_JSON (Principal o `ppto_id`) con Undo y sync opcional."""
    guardar_snapshot_presupuesto(proy_name)
    params_p = obtener_parametros_presupuesto_proyecto(proy_name, ppto_id=ppto_id)
    tc_eff = params_p.get("tc", 3.42) or 3.42
    items = obtener_items_presupuesto_proyecto(proy_name, tc=tc_eff, ppto_id=ppto_id)
    if not items:
        items = _items_default_presupuesto(3, 3)
    res = mutator(items)
    if res is False:
        return res
    _guardar_items_presupuesto_proyecto(proy_name, items, ppto_id=ppto_id)
    if limpiar_widgets:
        _limpiar_estado_widgets_ppto(proy_name)
    clear_base_dfs()
    return res


def ajustar_cantidad_partidas_proyecto(
    proy_name: str,
    nueva_cantidad: int,
    n_tareas_default: int = 3,
    ambito: str | None = None,
    ppto_id: str | None = None,
):
    """
    Ajusta dinámicamente el número de Partidas del proyecto (ej. de 3 a 4 partidas -> crea Partida 4
    con sus tareas iniciales; si disminuye, conserva las primeras `nueva_cantidad` partidas).
    """
    nueva_cantidad = max(1, int(nueva_cantidad))
    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        def _mut_cant_p(items):
            actual_c = len(items)
            if nueva_cantidad > actual_c:
                for idx_p in range(actual_c + 1, nueva_cantidad + 1):
                    items.append({
                        "nombre": formatear_nombre_partida(idx_p, f"Partida {idx_p}"),
                        "monto_pactado": 0.0,
                        "contratista": "",
                        "tareas": [_nueva_tarea_json_ppto(f"{idx_p}.{t_i:02d}") for t_i in range(1, n_tareas_default + 1)],
                    })
            elif nueva_cantidad < actual_c:
                del items[nueva_cantidad:]
            return True

        _mutar_items_presupuesto_json(proy_name, _mut_cant_p, ppto_id=ppto_id)
        return

    guardar_snapshot_presupuesto(proy_name)
    parts_proy = st.session_state.partidas[st.session_state.partidas["Proyecto"] == proy_name].reset_index(drop=True)
    actual_cant = len(parts_proy)

    if nueva_cantidad > actual_cant:
        nuevas_p = []
        nuevas_pi = []
        nuevas_t = []
        for idx_p in range(actual_cant + 1, nueva_cantidad + 1):
            p_nom = formatear_nombre_partida(idx_p, f"Partida {idx_p}")
            nuevas_p.append({"Proyecto": proy_name, "Nombre_Partida": p_nom})
            nuevas_pi.append({
                "Proyecto": proy_name,
                "Nombre_Partida": p_nom,
                "Monto_Pactado": 0.0,
                "Nivel_Actual": "",
                "Contratista": "",
                "Inicio": "",
                "Fin": "",
                "Estado": "🟡 Planificado",
                "Etapa": "Construcción",
                "Nivel_Inicio": "",
                "Nivel_Fin": "",
            })
            for idx_t in range(1, n_tareas_default + 1):
                cod_t = f"{idx_p}.{idx_t:02d}"
                nuevas_t.append({
                    "Proyecto": proy_name,
                    "Partida": p_nom,
                    "Orden": idx_t,
                    "Codigo_Item": cod_t,
                    "Tarea": cod_t,
                    "Especialidad": "Ninguna",
                    "Contratista": "",
                    "Estado": "🟡 Planificado",
                    "Supervisado": "No",
                    "Inicio": datetime.date.today().strftime("%Y-%m-%d"),
                    "Fin": "",
                    "Causa_Cumplimiento": "",
                    "Culpa_Contratista": False,
                    "Permitir_Cruce": False,
                    "Dependencia": "",
                    "Notas": "",
                    "Moneda": "Soles",
                    "Unidad": "glb",
                    "Metrado": 1.0,
                    "Valor_Unitario": 0.0,
                    "Presupuesto": 0.0,
                })
        st.session_state.partidas = pd.concat([st.session_state.partidas, pd.DataFrame(nuevas_p)], ignore_index=True)
        st.session_state.p_info = pd.concat([st.session_state.p_info, pd.DataFrame(nuevas_pi)[COLS_P_INFO]], ignore_index=True)
        st.session_state.tasks = pd.concat([st.session_state.tasks, pd.DataFrame(nuevas_t)[COLS_TASKS]], ignore_index=True)

    elif nueva_cantidad < actual_cant:
        partidas_a_eliminar = parts_proy.iloc[nueva_cantidad:]["Nombre_Partida"].tolist()
        st.session_state.partidas = st.session_state.partidas[
            ~((st.session_state.partidas["Proyecto"] == proy_name) & (st.session_state.partidas["Nombre_Partida"].isin(partidas_a_eliminar)))
        ].reset_index(drop=True)
        st.session_state.p_info = st.session_state.p_info[
            ~((st.session_state.p_info["Proyecto"] == proy_name) & (st.session_state.p_info["Nombre_Partida"].isin(partidas_a_eliminar)))
        ].reset_index(drop=True)
        st.session_state.tasks = st.session_state.tasks[
            ~((st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"].isin(partidas_a_eliminar)))
        ].reset_index(drop=True)

    clear_base_dfs()
    recalcular_totales_presupuesto_proyecto(proy_name)


def agregar_partida_presupuesto(proy_name: str, n_tareas_default: int = 3, ambito: str | None = None, ppto_id: str | None = None) -> int:
    """Agrega una nueva Partida al final del presupuesto del proyecto con sus tareas iniciales."""
    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        items = obtener_items_presupuesto_proyecto(proy_name, ppto_id=ppto_id)
        nueva_cant = len(items) + 1
        ajustar_cantidad_partidas_proyecto(proy_name, nueva_cant, n_tareas_default=n_tareas_default, ambito=ambito, ppto_id=ppto_id)
        return nueva_cant
    parts_proy = (
        st.session_state.partidas[st.session_state.partidas["Proyecto"] == proy_name]
        if "partidas" in st.session_state and not st.session_state.partidas.empty
        else pd.DataFrame()
    )
    nueva_cant = len(parts_proy) + 1
    ajustar_cantidad_partidas_proyecto(proy_name, nueva_cant, n_tareas_default=n_tareas_default, ambito=ambito)
    return nueva_cant


def _crear_fila_tarea_ppto(
    proy_name: str,
    nombre_partida_completo: str,
    idx_partida_1based: int,
    pos_tarea_1based: int,
) -> dict:
    """Construye el diccionario base de una nueva tarea en el presupuesto."""
    cod_t = f"{idx_partida_1based}.{pos_tarea_1based:02d}"
    hoy = datetime.date.today().strftime("%Y-%m-%d")
    return {
        "Proyecto": proy_name,
        "Partida": nombre_partida_completo,
        "Orden": pos_tarea_1based,
        "Codigo_Item": cod_t,
        "Tarea": cod_t,
        "Especialidad": "Ninguna",
        "Contratista": "",
        "Estado": "🟡 Planificado",
        "Supervisado": "No",
        "Inicio": hoy,
        "Fin": hoy,
        "Causa_Cumplimiento": "",
        "Culpa_Contratista": False,
        "Permitir_Cruce": False,
        "Dependencia": "",
        "Notas": "",
        "Moneda": "Soles",
        "Unidad": "glb",
        "Metrado": 1.0,
        "Valor_Unitario": 0.0,
        "Presupuesto": 0.0,
    }


def _renumerar_df_tareas_partida(df_t_p: pd.DataFrame, idx_partida_1based: int) -> pd.DataFrame:
    """Renumera Orden, Codigo_Item y el prefijo numérico de Tarea de una Partida conservando descripciones."""
    df_out = df_t_p.copy().reset_index(drop=True)
    n = len(df_out)
    descs = [
        extraer_descripcion_tarea(
            df_out.at[i, "Tarea"],
            safe_str(df_out.at[i, "Codigo_Item"]) or f"{idx_partida_1based}.{i + 1:02d}",
        )
        for i in range(n)
    ]
    for i_new in range(n):
        cod_new = f"{idx_partida_1based}.{i_new + 1:02d}"
        d_limp = descs[i_new]
        df_out.at[i_new, "Orden"] = i_new + 1
        df_out.at[i_new, "Codigo_Item"] = cod_new
        df_out.at[i_new, "Tarea"] = f"{cod_new} {d_limp}".strip() if d_limp else cod_new
    return df_out


def eliminar_partida_presupuesto(
    proy_name: str,
    idx_partida_1based: int,
    nombre_partida_completo: str = None,
    ambito: str | None = None,
    ppto_id: str | None = None,
) -> bool:
    """
    Elimina una Partida específica (conservando al menos 1 partida en el proyecto) y renumera
    las Partidas restantes junto con sus tareas (1.01, 2.01...).
    """
    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        def _mut_del_p(items):
            n_it = len(items)
            if n_it <= 1:
                return False
            c_pos = int(idx_partida_1based) - 1
            if nombre_partida_completo and (not (0 <= c_pos < n_it) or items[c_pos]["nombre"] != nombre_partida_completo):
                c_pos = next((i for i, x in enumerate(items) if x["nombre"] == nombre_partida_completo), c_pos)
            if not (0 <= c_pos < n_it):
                return False
            items.pop(c_pos)
            return True

        return bool(_mutar_items_presupuesto_json(proy_name, _mut_del_p, ppto_id=ppto_id))

    if "partidas" not in st.session_state or st.session_state.partidas.empty:
        return False

    parts_proy = st.session_state.partidas[st.session_state.partidas["Proyecto"] == proy_name].reset_index(drop=True)
    n = len(parts_proy)
    if n <= 1:
        return False

    curr_pos = int(idx_partida_1based) - 1
    if nombre_partida_completo and (
        not (0 <= curr_pos < n) or parts_proy.at[curr_pos, "Nombre_Partida"] != nombre_partida_completo
    ):
        matches = parts_proy[parts_proy["Nombre_Partida"] == nombre_partida_completo].index.tolist()
        if matches:
            curr_pos = int(matches[0])

    if not (0 <= curr_pos < n):
        return False

    guardar_snapshot_presupuesto(proy_name)
    _sanitizar_dtypes_tasks_y_proyectos()

    p_lista = parts_proy["Nombre_Partida"].tolist()
    partida_a_eliminar = p_lista[curr_pos]
    p_restantes = [p for i, p in enumerate(p_lista) if i != curr_pos]

    map_renombre = {}
    for i_new, old_p_name in enumerate(p_restantes, start=1):
        limp = limpiar_nombre_partida(old_p_name, i_new)
        nuevo_nom = formatear_nombre_partida(i_new, limp)
        map_renombre[old_p_name] = (i_new, nuevo_nom)

    nuevas_partidas_proy = [
        {"Proyecto": proy_name, "Nombre_Partida": map_renombre[old_p][1]}
        for old_p in p_restantes
    ]
    st.session_state.partidas = st.session_state.partidas[st.session_state.partidas["Proyecto"] != proy_name].reset_index(drop=True)
    st.session_state.partidas = pd.concat([st.session_state.partidas, pd.DataFrame(nuevas_partidas_proy)], ignore_index=True)

    if "p_info" in st.session_state and not st.session_state.p_info.empty:
        st.session_state.p_info = st.session_state.p_info[
            ~((st.session_state.p_info["Proyecto"] == proy_name) & (st.session_state.p_info["Nombre_Partida"] == partida_a_eliminar))
        ].reset_index(drop=True)
        mask_pi = st.session_state.p_info["Proyecto"] == proy_name
        for old_p, (_, nuevo_nom) in map_renombre.items():
            st.session_state.p_info.loc[mask_pi & (st.session_state.p_info["Nombre_Partida"] == old_p), "Nombre_Partida"] = nuevo_nom

    if "tasks" in st.session_state and not st.session_state.tasks.empty:
        mask_t = st.session_state.tasks["Proyecto"] == proy_name
        df_proy_t = st.session_state.tasks[mask_t & (st.session_state.tasks["Partida"] != partida_a_eliminar)].copy()
        for old_p, (i_new, nuevo_nom) in map_renombre.items():
            m_tp = df_proy_t["Partida"] == old_p
            if m_tp.any():
                df_sub = _renumerar_df_tareas_partida(df_proy_t[m_tp], i_new)
                df_sub["Partida"] = nuevo_nom
                indices_sub = df_proy_t[m_tp].index.tolist()
                for pos_s, idx_orig in enumerate(indices_sub):
                    for col_r in ("Partida", "Orden", "Codigo_Item", "Tarea"):
                        df_proy_t.at[idx_orig, col_r] = df_sub.at[pos_s, col_r]

        st.session_state.tasks = st.session_state.tasks[~mask_t].reset_index(drop=True)
        st.session_state.tasks = pd.concat([st.session_state.tasks, df_proy_t], ignore_index=True)

    if "pagos" in st.session_state and not st.session_state.pagos.empty:
        mask_pag = st.session_state.pagos["Proyecto"] == proy_name
        for old_p, (_, nuevo_nom) in map_renombre.items():
            st.session_state.pagos.loc[mask_pag & (st.session_state.pagos["Partida"] == old_p), "Partida"] = nuevo_nom

    clear_base_dfs()
    _limpiar_estado_widgets_ppto(proy_name)
    recalcular_totales_presupuesto_proyecto(proy_name)
    return True


def renombrar_partida_presupuesto(
    proy_name: str,
    idx_partida_1based,
    nombre_actual_completo: str,
    nuevo_nombre_limpio: str = None,
    ambito: str | None = None,
    ppto_id: str | None = None,
):
    """
    Renombra una Partida en el presupuesto y propaga el nuevo nombre según el ámbito activo.
    Soporta llamada con 4 argumentos (proy_name, idx_p, nombre_actual, nuevo_limpio)
    o 3 argumentos (proy_name, nombre_actual, nuevo_nombre).
    """
    if nuevo_nombre_limpio is None:
        # Llamada con 3 argumentos: (proy_name, nombre_actual_completo, nuevo_nombre)
        nuevo_nombre_limpio = str(nombre_actual_completo)
        nombre_actual_completo = str(idx_partida_1based)
        m_idx = re.match(r"^\s*(\d+)", nombre_actual_completo)
        idx_partida_1based = int(m_idx.group(1)) if m_idx else 1

    nuevo_completo = formatear_nombre_partida(int(idx_partida_1based), nuevo_nombre_limpio)
    if nuevo_completo == nombre_actual_completo:
        return nuevo_completo

    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        def _mut_ren_p(items):
            c_pos = int(idx_partida_1based) - 1
            if not (0 <= c_pos < len(items)) or items[c_pos]["nombre"] != nombre_actual_completo:
                c_pos = next((i for i, x in enumerate(items) if x["nombre"] == nombre_actual_completo), c_pos)
            if not (0 <= c_pos < len(items)):
                return False
            items[c_pos]["nombre"] = nuevo_completo
            return True

        _mutar_items_presupuesto_json(proy_name, _mut_ren_p, limpiar_widgets=False, ppto_id=ppto_id)
        return nuevo_completo

    guardar_snapshot_presupuesto(proy_name)

    st.session_state.partidas.loc[
        (st.session_state.partidas["Proyecto"] == proy_name) & (st.session_state.partidas["Nombre_Partida"] == nombre_actual_completo),
        "Nombre_Partida",
    ] = nuevo_completo

    st.session_state.p_info.loc[
        (st.session_state.p_info["Proyecto"] == proy_name) & (st.session_state.p_info["Nombre_Partida"] == nombre_actual_completo),
        "Nombre_Partida",
    ] = nuevo_completo

    st.session_state.tasks.loc[
        (st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == nombre_actual_completo),
        "Partida",
    ] = nuevo_completo

    if "pagos" in st.session_state and not st.session_state.pagos.empty:
        st.session_state.pagos.loc[
            (st.session_state.pagos["Proyecto"] == proy_name) & (st.session_state.pagos["Partida"] == nombre_actual_completo),
            "Partida",
        ] = nuevo_completo

    clear_base_dfs()
    return nuevo_completo


def _reemplazar_tareas_partida_in_place(proy_name: str, nombre_partida_completo: str, df_nuevas_partida: pd.DataFrame):
    """Reemplaza las tareas de una partida conservando la posición exacta de la partida dentro de st.session_state.tasks."""
    master_df = st.session_state.tasks.reset_index(drop=True)
    for c in master_df.columns:
        if c not in df_nuevas_partida.columns:
            df_nuevas_partida[c] = "" if master_df[c].dtype == object else 0
    df_nuevas_partida = df_nuevas_partida[master_df.columns].copy()

    mask_t = (master_df["Proyecto"] == proy_name) & (master_df["Partida"] == nombre_partida_completo)
    if mask_t.any():
        first_pos = int(master_df.index[mask_t][0])
        df_before = master_df.iloc[:first_pos][~mask_t.iloc[:first_pos]]
        df_after = master_df.iloc[first_pos:][~mask_t.iloc[first_pos:]]
        st.session_state.tasks = pd.concat([df_before, df_nuevas_partida, df_after], ignore_index=True)
    else:
        st.session_state.tasks = pd.concat([master_df, df_nuevas_partida], ignore_index=True)


def ajustar_cantidad_tareas_partida(
    proy_name: str,
    idx_partida_1based: int,
    nombre_partida_completo: str,
    nueva_cant_tareas: int,
    ambito: str | None = None,
    ppto_id: str | None = None,
):
    """
    Ajusta dinámicamente la cantidad de tareas (1.01, 1.02, 1.03...) dentro de una Partida,
    preservando las tareas existentes y su posición sin alterar el orden de las partidas.
    """
    nueva_cant_tareas = max(1, int(nueva_cant_tareas))
    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        def _mut_cnt_t(items):
            c_pos = int(idx_partida_1based) - 1
            if not (0 <= c_pos < len(items)) or items[c_pos]["nombre"] != nombre_partida_completo:
                c_pos = next((i for i, x in enumerate(items) if x["nombre"] == nombre_partida_completo), c_pos)
            if not (0 <= c_pos < len(items)):
                return False
            t_list = items[c_pos]["tareas"]
            actual_t = len(t_list)
            if nueva_cant_tareas > actual_t:
                for i_new in range(actual_t + 1, nueva_cant_tareas + 1):
                    t_list.append(_nueva_tarea_json_ppto(f"{c_pos + 1}.{i_new:02d}"))
            elif nueva_cant_tareas < actual_t:
                del t_list[nueva_cant_tareas:]
            return True

        _mutar_items_presupuesto_json(proy_name, _mut_cnt_t, limpiar_widgets=False, ppto_id=ppto_id)
        return

    guardar_snapshot_presupuesto(proy_name)
    _sanitizar_dtypes_tasks_y_proyectos()
    mask_t = (st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == nombre_partida_completo)
    df_t_p = st.session_state.tasks[mask_t].copy().reset_index(drop=True)
    actual_cant = len(df_t_p)

    if nueva_cant_tareas > actual_cant:
        nuevas_filas = []
        for idx_t in range(actual_cant + 1, nueva_cant_tareas + 1):
            cod_t = f"{idx_partida_1based}.{idx_t:02d}"
            nuevas_filas.append({
                "Proyecto": proy_name,
                "Partida": nombre_partida_completo,
                "Orden": idx_t,
                "Codigo_Item": cod_t,
                "Tarea": cod_t,
                "Especialidad": "Ninguna",
                "Contratista": "",
                "Estado": "🟡 Planificado",
                "Supervisado": "No",
                "Inicio": datetime.date.today().strftime("%Y-%m-%d"),
                "Fin": datetime.date.today().strftime("%Y-%m-%d"),
                "Causa_Cumplimiento": "",
                "Culpa_Contratista": False,
                "Permitir_Cruce": False,
                "Dependencia": "",
                "Notas": "",
                "Moneda": "Soles",
                "Unidad": "glb",
                "Metrado": 1.0,
                "Valor_Unitario": 0.0,
                "Presupuesto": 0.0,
            })
        df_res_p = pd.concat([df_t_p, pd.DataFrame(nuevas_filas)[COLS_TASKS]], ignore_index=True)
        _reemplazar_tareas_partida_in_place(proy_name, nombre_partida_completo, df_res_p)
    elif nueva_cant_tareas < actual_cant:
        df_keep = df_t_p.iloc[:nueva_cant_tareas].copy()
        for i_k in range(len(df_keep)):
            cod_k = f"{idx_partida_1based}.{i_k + 1:02d}"
            desc_k = extraer_descripcion_tarea(df_keep.at[i_k, "Tarea"], safe_str(df_keep.at[i_k, "Codigo_Item"]))
            df_keep.at[i_k, "Orden"] = i_k + 1
            df_keep.at[i_k, "Codigo_Item"] = cod_k
            df_keep.at[i_k, "Tarea"] = f"{cod_k} {desc_k}".strip() if desc_k else cod_k
        _reemplazar_tareas_partida_in_place(proy_name, nombre_partida_completo, df_keep)

    clear_base_dfs()
    recalcular_totales_presupuesto_proyecto(proy_name)


def agregar_tarea_presupuesto(
    proy_name: str,
    idx_partida_1based: int,
    nombre_partida_completo: str,
    ambito: str | None = None,
    ppto_id: str | None = None,
) -> int:
    """Agrega una nueva tarea al final de una Partida del presupuesto y retorna la nueva cantidad."""
    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        items = obtener_items_presupuesto_proyecto(proy_name, ppto_id=ppto_id)
        c_pos = int(idx_partida_1based) - 1
        if not (0 <= c_pos < len(items)) or items[c_pos]["nombre"] != nombre_partida_completo:
            c_pos = next((i for i, x in enumerate(items) if x["nombre"] == nombre_partida_completo), c_pos)
        actual_cant = len(items[c_pos]["tareas"]) if 0 <= c_pos < len(items) else 0
        nueva_cant = actual_cant + 1
        ajustar_cantidad_tareas_partida(proy_name, idx_partida_1based, nombre_partida_completo, nueva_cant, ambito=ambito, ppto_id=ppto_id)
        return nueva_cant
    mask_t = (
        (st.session_state.tasks["Proyecto"] == proy_name)
        & (st.session_state.tasks["Partida"] == nombre_partida_completo)
        if "tasks" in st.session_state and not st.session_state.tasks.empty
        else pd.Series(dtype=bool)
    )
    actual_cant = int(mask_t.sum()) if len(mask_t) else 0
    nueva_cant = actual_cant + 1
    ajustar_cantidad_tareas_partida(proy_name, idx_partida_1based, nombre_partida_completo, nueva_cant, ambito=ambito)
    return nueva_cant


def mover_tarea_presupuesto(
    proy_name: str,
    idx_partida_1based: int,
    nombre_partida_completo: str,
    pos_tarea_0based: int,
    direccion: str,
    ambito: str | None = None,
    ppto_id: str | None = None,
) -> bool:
    """
    Mueve verticalmente una tarea ('subir' o 'bajar') dentro de su Partida,
    renumerando automáticamente Codigo_Item (1.01, 1.02...) y Orden sin perder datos.
    """
    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        def _mut_mv_t(items):
            c_pos = _resolver_idx_partida_items(items, idx_partida_1based, nombre_partida_completo)
            if not (0 <= c_pos < len(items)):
                return False
            t_list = items[c_pos]["tareas"]
            n_t = len(t_list)
            tgt = pos_tarea_0based - 1 if direccion == "subir" else pos_tarea_0based + 1
            if n_t <= 1 or not (0 <= pos_tarea_0based < n_t and 0 <= tgt < n_t):
                return False
            t_list[pos_tarea_0based], t_list[tgt] = t_list[tgt], t_list[pos_tarea_0based]
            return True

        return bool(_mutar_items_presupuesto_json(proy_name, _mut_mv_t, limpiar_widgets=False, ppto_id=ppto_id))

    guardar_snapshot_presupuesto(proy_name)
    _sanitizar_dtypes_tasks_y_proyectos()
    mask_t = (st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == nombre_partida_completo)
    df_t_p = st.session_state.tasks[mask_t].copy().reset_index(drop=True)
    n = len(df_t_p)
    if n <= 1:
        return False

    target_pos = pos_tarea_0based - 1 if direccion == "subir" else pos_tarea_0based + 1
    if not (0 <= pos_tarea_0based < n and 0 <= target_pos < n):
        return False

    # Extraer descripciones limpias antes de intercambiar filas
    descs = [
        extraer_descripcion_tarea(df_t_p.at[i, "Tarea"], f"{idx_partida_1based}.{i + 1:02d}")
        for i in range(n)
    ]

    # Intercambiar posiciones
    orden_idx = list(range(n))
    orden_idx[pos_tarea_0based], orden_idx[target_pos] = orden_idx[target_pos], orden_idx[pos_tarea_0based]
    descs[pos_tarea_0based], descs[target_pos] = descs[target_pos], descs[pos_tarea_0based]

    df_reord = df_t_p.iloc[orden_idx].copy().reset_index(drop=True)
    for i_new in range(n):
        cod_new = f"{idx_partida_1based}.{i_new + 1:02d}"
        d_limp = descs[i_new]
        df_reord.at[i_new, "Orden"] = i_new + 1
        df_reord.at[i_new, "Codigo_Item"] = cod_new
        df_reord.at[i_new, "Tarea"] = f"{cod_new} {d_limp}".strip() if d_limp else cod_new

    _reemplazar_tareas_partida_in_place(proy_name, nombre_partida_completo, df_reord)
    clear_base_dfs()
    recalcular_totales_presupuesto_proyecto(proy_name)
    return True


def reordenar_tareas_partida_por_indices(
    proy_name: str,
    idx_partida_1based: int,
    nombre_partida_completo: str,
    nuevos_indices_0based: list[int],
    ambito: str | None = None,
    ppto_id: str | None = None,
) -> bool:
    """
    Reordena las tareas de una Partida según la permutación `nuevos_indices_0based`
    (proveniente de arrastrar y soltar / drag-and-drop), renumerando automáticamente
    Orden (1, 2, 3...) y Codigo_Item (1.01, 1.02, 1.03...).
    """
    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        def _mut_reord_t(items):
            c_pos = _resolver_idx_partida_items(items, idx_partida_1based, nombre_partida_completo)
            if not (0 <= c_pos < len(items)):
                return False
            t_list = items[c_pos]["tareas"]
            n_t = len(t_list)
            if n_t <= 1:
                return False
            valid_i = [int(i) for i in nuevos_indices_0based if 0 <= int(i) < n_t]
            for i_f in range(n_t):
                if i_f not in valid_i:
                    valid_i.append(i_f)
            if valid_i == list(range(n_t)):
                return False
            items[c_pos]["tareas"] = [t_list[i] for i in valid_i]
            return True

        return bool(_mutar_items_presupuesto_json(proy_name, _mut_reord_t, limpiar_widgets=False, ppto_id=ppto_id))

    guardar_snapshot_presupuesto(proy_name)
    _sanitizar_dtypes_tasks_y_proyectos()
    mask_t = (st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == nombre_partida_completo)
    df_t_p = st.session_state.tasks[mask_t].copy().reset_index(drop=True)
    n = len(df_t_p)
    if n <= 1:
        return False

    valid_idx = [int(i) for i in nuevos_indices_0based if 0 <= int(i) < n]
    # Completar cualquier índice faltante por seguridad
    for i_f in range(n):
        if i_f not in valid_idx:
            valid_idx.append(i_f)
    if valid_idx == list(range(n)):
        return False

    descs = [
        extraer_descripcion_tarea(df_t_p.at[i, "Tarea"], f"{idx_partida_1based}.{i + 1:02d}")
        for i in range(n)
    ]

    df_reord = df_t_p.iloc[valid_idx].copy().reset_index(drop=True)
    descs_reord = [descs[i] for i in valid_idx]
    for i_new in range(n):
        cod_new = f"{idx_partida_1based}.{i_new + 1:02d}"
        d_limp = descs_reord[i_new]
        df_reord.at[i_new, "Orden"] = i_new + 1
        df_reord.at[i_new, "Codigo_Item"] = cod_new
        df_reord.at[i_new, "Tarea"] = f"{cod_new} {d_limp}".strip() if d_limp else cod_new

    _reemplazar_tareas_partida_in_place(proy_name, nombre_partida_completo, df_reord)
    clear_base_dfs()
    recalcular_totales_presupuesto_proyecto(proy_name)
    return True


def mover_tareas_seleccionadas_presupuesto(
    proy_name: str,
    idx_partida_1based: int,
    nombre_partida_completo: str,
    selected_indices_0based: list[int],
    direccion: str,
    ambito: str | None = None,
    ppto_id: str | None = None,
) -> tuple[bool, list[int]]:
    """
    Mueve verticalmente una o varias tareas seleccionadas ('subir' o 'bajar') dentro de su Partida,
    preservando su orden relativo, renumerando Codigo_Item y Orden, y devolviendo (movido, nuevos_indices).
    """
    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        items = obtener_items_presupuesto_proyecto(proy_name, ppto_id=ppto_id)
        c_pos = _resolver_idx_partida_items(items, idx_partida_1based, nombre_partida_completo)
        if not (0 <= c_pos < len(items)):
            return False, []
        t_list = items[c_pos]["tareas"]
        n_t = len(t_list)
        valid_sel = sorted({int(i) for i in (selected_indices_0based or []) if 0 <= int(i) < n_t})
        if n_t <= 1 or not valid_sel:
            return False, valid_sel
        sel_set = set(valid_sel)
        perm = list(range(n_t))
        if direccion == "subir":
            for i in range(1, n_t):
                if perm[i] in sel_set and perm[i - 1] not in sel_set:
                    perm[i], perm[i - 1] = perm[i - 1], perm[i]
        elif direccion == "bajar":
            for i in range(n_t - 2, -1, -1):
                if perm[i] in sel_set and perm[i + 1] not in sel_set:
                    perm[i], perm[i + 1] = perm[i + 1], perm[i]
        else:
            return False, valid_sel
        if perm == list(range(n_t)):
            return False, valid_sel

        def _mut_mvs(its):
            its[c_pos]["tareas"] = [its[c_pos]["tareas"][i] for i in perm]
            return True

        _mutar_items_presupuesto_json(proy_name, _mut_mvs, limpiar_widgets=False, ppto_id=ppto_id)
        nuevos_indices = [pos for pos, orig_idx in enumerate(perm) if orig_idx in sel_set]
        return True, nuevos_indices

    if "tasks" not in st.session_state or st.session_state.tasks.empty:
        return False, []
    mask_t = (st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == nombre_partida_completo)
    df_t_p = st.session_state.tasks[mask_t].copy().reset_index(drop=True)
    n = len(df_t_p)
    valid_sel = sorted({int(i) for i in (selected_indices_0based or []) if 0 <= int(i) < n})
    if n <= 1 or not valid_sel:
        return False, valid_sel

    sel_set = set(valid_sel)
    perm = list(range(n))
    if direccion == "subir":
        for i in range(1, n):
            if perm[i] in sel_set and perm[i - 1] not in sel_set:
                perm[i], perm[i - 1] = perm[i - 1], perm[i]
    elif direccion == "bajar":
        for i in range(n - 2, -1, -1):
            if perm[i] in sel_set and perm[i + 1] not in sel_set:
                perm[i], perm[i + 1] = perm[i + 1], perm[i]
    else:
        return False, valid_sel

    if perm == list(range(n)):
        return False, valid_sel

    guardar_snapshot_presupuesto(proy_name)
    _sanitizar_dtypes_tasks_y_proyectos()
    df_reord = _renumerar_df_tareas_partida(df_t_p.iloc[perm], idx_partida_1based)
    _reemplazar_tareas_partida_in_place(proy_name, nombre_partida_completo, df_reord)
    clear_base_dfs()
    recalcular_totales_presupuesto_proyecto(proy_name)
    nuevos_indices = [pos for pos, orig_idx in enumerate(perm) if orig_idx in sel_set]
    return True, nuevos_indices


def eliminar_tareas_seleccionadas_presupuesto(
    proy_name: str,
    idx_partida_1based: int,
    nombre_partida_completo: str,
    selected_indices_0based: list[int],
    ambito: str | None = None,
    ppto_id: str | None = None,
) -> bool:
    """
    Elimina las tareas seleccionadas dentro de una Partida y renumera las restantes.
    Si se seleccionan todas las tareas de la Partida, deja 1 tarea base vacía ({idx_p}.01).
    """
    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        def _mut_del_t(items):
            c_pos = _resolver_idx_partida_items(items, idx_partida_1based, nombre_partida_completo)
            if not (0 <= c_pos < len(items)):
                return False
            t_list = items[c_pos]["tareas"]
            n_t = len(t_list)
            valid_sel = sorted({int(i) for i in (selected_indices_0based or []) if 0 <= int(i) < n_t})
            if n_t == 0 or not valid_sel:
                return False
            sel_set = set(valid_sel)
            keep = [t_list[i] for i in range(n_t) if i not in sel_set]
            items[c_pos]["tareas"] = keep if keep else [_nueva_tarea_json_ppto(f"{c_pos + 1}.01")]
            return True

        return bool(_mutar_items_presupuesto_json(proy_name, _mut_del_t, limpiar_widgets=False, ppto_id=ppto_id))

    if "tasks" not in st.session_state or st.session_state.tasks.empty:
        return False
    mask_t = (st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == nombre_partida_completo)
    df_t_p = st.session_state.tasks[mask_t].copy().reset_index(drop=True)
    n = len(df_t_p)
    valid_sel = sorted({int(i) for i in (selected_indices_0based or []) if 0 <= int(i) < n})
    if n == 0 or not valid_sel:
        return False

    guardar_snapshot_presupuesto(proy_name)
    _sanitizar_dtypes_tasks_y_proyectos()

    sel_set = set(valid_sel)
    keep_idx = [i for i in range(n) if i not in sel_set]
    if keep_idx:
        df_keep = _renumerar_df_tareas_partida(df_t_p.iloc[keep_idx], idx_partida_1based)
    else:
        fila_base = _crear_fila_tarea_ppto(proy_name, nombre_partida_completo, idx_partida_1based, 1)
        df_keep = pd.DataFrame([fila_base])[COLS_TASKS]

    _reemplazar_tareas_partida_in_place(proy_name, nombre_partida_completo, df_keep)
    clear_base_dfs()
    recalcular_totales_presupuesto_proyecto(proy_name)
    return True


def mover_partida_presupuesto(
    proy_name: str,
    idx_partida_1based: int,
    direccion: str,
    ambito: str | None = None,
    ppto_id: str | None = None,
) -> bool:
    """
    Intercambia la posición de una Partida completa con la anterior ('subir') o posterior ('bajar'),
    o la traslada a una posición específica (`direccion`), renumerando partidas y tareas.
    """
    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        def _mut_mv_p(items):
            n_it = len(items)
            c_pos = int(idx_partida_1based) - 1
            if isinstance(direccion, int) or (isinstance(direccion, str) and direccion.strip().isdigit()):
                t_pos = int(direccion) - 1
            elif direccion == "subir":
                t_pos = c_pos - 1
            elif direccion == "bajar":
                t_pos = c_pos + 1
            else:
                return False
            if t_pos == c_pos or not (0 <= c_pos < n_it and 0 <= t_pos < n_it):
                return False
            mov = items.pop(c_pos)
            items.insert(t_pos, mov)
            return True

        return bool(_mutar_items_presupuesto_json(proy_name, _mut_mv_p, ppto_id=ppto_id))

    guardar_snapshot_presupuesto(proy_name)
    _sanitizar_dtypes_tasks_y_proyectos()

    if "partidas" not in st.session_state or st.session_state.partidas.empty:
        return False

    parts_proy = st.session_state.partidas[st.session_state.partidas["Proyecto"] == proy_name].reset_index(drop=True)
    n = len(parts_proy)
    curr_pos = int(idx_partida_1based) - 1
    if isinstance(direccion, int) or (isinstance(direccion, str) and direccion.strip().isdigit()):
        target_pos = int(direccion) - 1
    elif direccion == "subir":
        target_pos = curr_pos - 1
    elif direccion == "bajar":
        target_pos = curr_pos + 1
    else:
        return False
    if target_pos == curr_pos:
        return False

    if not (0 <= curr_pos < n and 0 <= target_pos < n):
        return False

    p_actuales = parts_proy["Nombre_Partida"].tolist()
    p_movida = p_actuales.pop(curr_pos)
    p_actuales.insert(target_pos, p_movida)

    map_renombre = {}
    for i_new, old_p_name in enumerate(p_actuales, start=1):
        limp = limpiar_nombre_partida(old_p_name, i_new)
        nuevo_nom = formatear_nombre_partida(i_new, limp)
        map_renombre[old_p_name] = (i_new, nuevo_nom)

    nuevas_partidas_proy = []
    for old_p_name in p_actuales:
        _, nuevo_nom = map_renombre[old_p_name]
        nuevas_partidas_proy.append({"Proyecto": proy_name, "Nombre_Partida": nuevo_nom})

    st.session_state.partidas = st.session_state.partidas[st.session_state.partidas["Proyecto"] != proy_name].reset_index(drop=True)
    st.session_state.partidas = pd.concat([st.session_state.partidas, pd.DataFrame(nuevas_partidas_proy)], ignore_index=True)

    if "p_info" in st.session_state and not st.session_state.p_info.empty:
        mask_pi = st.session_state.p_info["Proyecto"] == proy_name
        for old_p, (i_new, nuevo_nom) in map_renombre.items():
            st.session_state.p_info.loc[mask_pi & (st.session_state.p_info["Nombre_Partida"] == old_p), "Nombre_Partida"] = nuevo_nom

    if "tasks" in st.session_state and not st.session_state.tasks.empty:
        mask_t = st.session_state.tasks["Proyecto"] == proy_name
        df_proy_t = st.session_state.tasks[mask_t].copy()
        for old_p, (i_new, nuevo_nom) in map_renombre.items():
            m_tp = df_proy_t["Partida"] == old_p
            df_proy_t.loc[m_tp, "Partida"] = nuevo_nom
            indices_sub = df_proy_t[m_tp].index.tolist()
            for pos_sub, idx_sub in enumerate(indices_sub, start=1):
                cod_sub = f"{i_new}.{pos_sub:02d}"
                desc_sub = extraer_descripcion_tarea(df_proy_t.at[idx_sub, "Tarea"], cod_sub)
                df_proy_t.at[idx_sub, "Orden"] = pos_sub
                df_proy_t.at[idx_sub, "Codigo_Item"] = cod_sub
                df_proy_t.at[idx_sub, "Tarea"] = f"{cod_sub} {desc_sub}".strip() if desc_sub else cod_sub

        st.session_state.tasks = st.session_state.tasks[~mask_t].reset_index(drop=True)
        st.session_state.tasks = pd.concat([st.session_state.tasks, df_proy_t], ignore_index=True)

    if "pagos" in st.session_state and not st.session_state.pagos.empty:
        mask_pag = st.session_state.pagos["Proyecto"] == proy_name
        for old_p, (i_new, nuevo_nom) in map_renombre.items():
            st.session_state.pagos.loc[mask_pag & (st.session_state.pagos["Partida"] == old_p), "Partida"] = nuevo_nom

    clear_base_dfs()
    _limpiar_estado_widgets_ppto(proy_name)
    recalcular_totales_presupuesto_proyecto(proy_name)
    return True


def mover_partida_a_posicion_presupuesto(
    proy_name: str,
    idx_partida_1based: int,
    nueva_pos_1based: int,
    ambito: str | None = None,
) -> bool:
    """Mueve una Partida directamente al número de orden `nueva_pos_1based` (1..N) y renumera todas las partidas y tareas."""
    return mover_partida_presupuesto(proy_name, idx_partida_1based, int(nueva_pos_1based), ambito=ambito)


def aplicar_edicion_tabla_presupuesto_partida(
    base_key: str,
    widget_key: str,
    proy_name: str,
    idx_partida_1based: int,
    nombre_partida_completo: str,
    ambito: str | None = None,
    ppto_id: str | None = None,
):
    """
    Callback on_change para el st.data_editor de cada Partida en '03. PRESUPUESTO'.
    Actualiza Descripción, Especialidad, Contratista, Moneda, Unidad, Metrado, Valor Unitario y Presupuesto;
    sincroniza hacia '05. PARTIDAS Y TAREAS' y '06. COBROS & FINANZAS' únicamente si está activado.
    """
    if widget_key not in st.session_state or base_key not in st.session_state:
        return

    edits = st.session_state[widget_key]
    edited_rows = edits.get("edited_rows", {})
    if not edited_rows:
        return

    # Ignorar ediciones que solo marcan/desmarcan casillas 'Sel' para no recargar la tabla ni ensuciar Undo
    has_non_sel_edit = any(
        any(col_k != "Sel" for col_k in changes.keys())
        for changes in edited_rows.values()
        if isinstance(changes, dict)
    )
    if not has_non_sel_edit:
        return

    # Si el usuario hizo click en ⠿ y seleccionó Subir o Bajar, mover la fila inmediatamente
    for r_str, changes in edited_rows.items():
        if "⠿" in changes:
            accion_mv = str(changes["⠿"]).strip()
            r_idx_pos = int(r_str)
            c_key = f"c_{base_key}"
            if base_key in st.session_state:
                del st.session_state[base_key]
            if accion_mv in ("⬆ Subir", "subir", "⬆"):
                mover_tarea_presupuesto(proy_name, idx_partida_1based, nombre_partida_completo, r_idx_pos, "subir", ambito=ambito)
                st.session_state[c_key] = st.session_state.get(c_key, 0) + 1
                return
            elif accion_mv in ("⬇ Bajar", "bajar", "⬇"):
                mover_tarea_presupuesto(proy_name, idx_partida_1based, nombre_partida_completo, r_idx_pos, "bajar", ambito=ambito)
                st.session_state[c_key] = st.session_state.get(c_key, 0) + 1
                return

    guardar_snapshot_presupuesto(proy_name)

    df_base = st.session_state[base_key].copy()
    for c_num_b in ["Metrado", "Valor_Unitario", "Valor_Parcial"]:
        if c_num_b in df_base.columns:
            df_base[c_num_b] = pd.to_numeric(df_base[c_num_b], errors="coerce").fillna(0.0).astype(float)
    for c_txt_b in ["⠿", "Item", "Descripcion", "Especialidad", "Contratista", "Moneda", "Unidad"]:
        if c_txt_b in df_base.columns and df_base[c_txt_b].dtype != object:
            df_base[c_txt_b] = df_base[c_txt_b].fillna("").astype(str).astype(object)
    if "Sel" in df_base.columns:
        df_base["Sel"] = df_base["Sel"].map(to_bool).astype(bool)

    for r_str, changes in edited_rows.items():
        r_i = int(r_str)
        if r_i in df_base.index:
            for col_k, val in changes.items():
                if col_k == "Sel":
                    df_base.at[r_i, col_k] = to_bool(val)
                elif col_k in ("Metrado", "Valor_Unitario", "Valor_Parcial"):
                    df_base.at[r_i, col_k] = safe_float(val, 0.0)
                else:
                    if col_k in df_base.columns and df_base[col_k].dtype != object:
                        df_base[col_k] = df_base[col_k].astype(object)
                    df_base.at[r_i, col_k] = safe_str(val)

    params = obtener_parametros_presupuesto_proyecto(proy_name, ppto_id=ppto_id)
    tc = params["tc"] if params["tc"] > 0 else 3.42

    if _usar_almacen_presupuesto_json(proy_name, ambito=ambito, ppto_id=ppto_id):
        items = obtener_items_presupuesto_proyecto(proy_name, tc=tc, ppto_id=ppto_id)
        c_pos = _resolver_idx_partida_items(items, idx_partida_1based, nombre_partida_completo)
        if 0 <= c_pos < len(items):
            t_list = items[c_pos]["tareas"]
            for pos_i, (_, row_ed) in enumerate(df_base.iterrows()):
                if pos_i >= len(t_list):
                    break
                moneda = safe_str(row_ed.get("Moneda", "Soles")) or "Soles"
                unidad = safe_str(row_ed.get("Unidad", "glb")) or "glb"
                metrado = safe_float(row_ed.get("Metrado", 1.0), 1.0)
                if metrado <= 0:
                    metrado = 1.0
                v_unit = safe_float(row_ed.get("Valor_Unitario", 0.0), 0.0)
                es_usd = any(d in moneda.lower() for d in ["dolar", "dólar", "usd", "$"])
                ppto_soles = round(metrado * v_unit * (tc if es_usd else 1.0), 2)
                t_list[pos_i]["orden"] = int(pos_i + 1)
                t_list[pos_i]["codigo"] = f"{c_pos + 1}.{pos_i + 1:02d}"
                t_list[pos_i]["descripcion"] = safe_str(row_ed.get("Descripcion", "")).strip()
                t_list[pos_i]["moneda"] = moneda
                t_list[pos_i]["unidad"] = unidad
                t_list[pos_i]["metrado"] = float(metrado)
                t_list[pos_i]["valor_unitario"] = float(v_unit)
                t_list[pos_i]["presupuesto"] = float(ppto_soles)
                if "Especialidad" in row_ed:
                    t_list[pos_i]["especialidad"] = safe_str(row_ed.get("Especialidad", "Ninguna")).strip() or "Ninguna"
                if "Contratista" in row_ed:
                    t_list[pos_i]["contratista"] = safe_str(row_ed.get("Contratista", "")).strip()

            sel_scope = f"{proy_name}__{ppto_id}" if _es_ppto_secundario_id(proy_name, ppto_id) else proy_name
            if "Sel" in df_base.columns:
                st.session_state[f"sel_saved_ppto_{sel_scope}_{idx_partida_1based}"] = [
                    int(pos_s)
                    for pos_s, (_, r_s) in enumerate(df_base.iterrows())
                    if to_bool(r_s.get("Sel", False))
                ]
            if base_key in st.session_state:
                del st.session_state[base_key]
            c_key = f"c_{base_key}"
            st.session_state[c_key] = st.session_state.get(c_key, 0) + 1
            _guardar_items_presupuesto_proyecto(proy_name, items, ppto_id=ppto_id)
        return

    _sanitizar_dtypes_tasks_y_proyectos()
    mask_t = (st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == nombre_partida_completo)
    indices_tasks = st.session_state.tasks[mask_t].index.tolist()

    for pos_i, (_, row_ed) in enumerate(df_base.iterrows()):
        if pos_i >= len(indices_tasks):
            break
        t_idx_global = indices_tasks[pos_i]
        cod_t = f"{idx_partida_1based}.{pos_i + 1:02d}"
        desc_limpia = safe_str(row_ed.get("Descripcion", "")).strip()
        tarea_completa = f"{cod_t} {desc_limpia}".strip() if desc_limpia else cod_t
        moneda = safe_str(row_ed.get("Moneda", "Soles")) or "Soles"
        unidad = safe_str(row_ed.get("Unidad", "glb")) or "glb"
        metrado = safe_float(row_ed.get("Metrado", 1.0), 1.0)
        if metrado <= 0:
            metrado = 1.0
        v_unit = safe_float(row_ed.get("Valor_Unitario", 0.0), 0.0)
        es_usd = any(d in moneda.lower() for d in ["dolar", "dólar", "usd", "$"])
        ppto_soles = round(metrado * v_unit * (tc if es_usd else 1.0), 2)

        st.session_state.tasks.at[t_idx_global, "Orden"] = int(pos_i + 1)
        st.session_state.tasks.at[t_idx_global, "Codigo_Item"] = cod_t
        st.session_state.tasks.at[t_idx_global, "Tarea"] = tarea_completa
        st.session_state.tasks.at[t_idx_global, "Moneda"] = moneda
        st.session_state.tasks.at[t_idx_global, "Unidad"] = unidad
        st.session_state.tasks.at[t_idx_global, "Metrado"] = float(metrado)
        st.session_state.tasks.at[t_idx_global, "Valor_Unitario"] = float(v_unit)
        st.session_state.tasks.at[t_idx_global, "Presupuesto"] = float(ppto_soles)
        if "Especialidad" in row_ed:
            esp_v = safe_str(row_ed.get("Especialidad", "Ninguna")).strip() or "Ninguna"
            st.session_state.tasks.at[t_idx_global, "Especialidad"] = esp_v
        if "Contratista" in row_ed:
            con_v = safe_str(row_ed.get("Contratista", "")).strip()
            st.session_state.tasks.at[t_idx_global, "Contratista"] = con_v

    if "Sel" in df_base.columns:
        st.session_state[f"sel_saved_ppto_{proy_name}_{idx_partida_1based}"] = [
            int(pos_s)
            for pos_s, (_, r_s) in enumerate(df_base.iterrows())
            if to_bool(r_s.get("Sel", False))
        ]

    if base_key in st.session_state:
        del st.session_state[base_key]
    c_key = f"c_{base_key}"
    st.session_state[c_key] = st.session_state.get(c_key, 0) + 1

    recalcular_totales_presupuesto_proyecto(proy_name)


# ==========================================
# 2. GENERADOR Y EXPORTADOR A EXCEL (.XLSX) PARA CLIENTES
# ==========================================

def generar_plantilla_cotizacion_venti(
    proyecto: str = "",
    cliente: str = "",
    tc: float = 3.42,
    fecha: str = None,
    partidas_precargadas: list = None,
    gg_pct: float = 0.02,
    gestion_pct: float = 0.15,
    incluir_igv: bool = False,
    brand_color: str = None,
    studio_name: str = None,
    logo_bytes: bytes = None,
    gg_monto_fijo: float = None,
    gestion_monto_fijo: float = None,
    notas_presupuesto: list = None,
) -> bytes:
    """
    Construye un archivo Excel (.xlsx) con el Formato Oficial de Cotización COTA.
    Incluye:
    - Encabezado ordenado e integrado (Marca + Logo del Estudio, Proyecto, Cliente, Fecha y TC).
    - Formato de moneda explícito ("S/ "#,##0.00 o "$ "#,##0.00) en cada valor según su moneda.
    - Hoja 1 ('Presupuesto'): Partidas (1, 2, 3...), Tareas (1.01, 1.02...), fórmulas de Valor Parcial,
      Sub Total (S/.), Mix (%), SUB TOTAL (Casco), Gastos generales, Gestión y supervisión de obras,
      IGV (18% si incluir_igv=True o 0% si False) y TOTAL integrado en Soles y Dólares.
    - Hoja 2 ('Control de Pagos'): Cronograma de desembolsos por semanas integrado simétricamente.
    """
    from openpyxl.drawing.image import Image as XLImage
    from cota.utils import (
        aclarar_hex_color,
        hex_a_rgb,
        normalizar_hex_color,
        obtener_marca_estudio,
        oscurecer_hex_color,
        preparar_logo_png_bytes,
    )

    if not fecha:
        fecha = datetime.date.today().strftime("%Y-%m-%d")

    marca = obtener_marca_estudio()
    brand_hex_full = normalizar_hex_color(brand_color or marca.get("brand_color", "#C85A32"))
    brand_hex = brand_hex_full.lstrip("#")
    brand_dark_hex = oscurecer_hex_color(brand_hex_full, 0.82).lstrip("#")
    brand_soft_hex = aclarar_hex_color(brand_hex_full, 0.88).lstrip("#")
    nom_estudio = (studio_name if studio_name is not None else marca.get("studio_name", "")).strip()

    b_r, b_g, b_b = hex_a_rgb(brand_hex_full)
    lum_brand = 0.299 * b_r + 0.587 * b_g + 0.114 * b_b
    brand_txt_hex = "262320" if lum_brand > 185 else "FFFFFF"

    if logo_bytes is not None:
        logo_png, logo_dims = preparar_logo_png_bytes(logo_bytes)
    else:
        logo_png = marca.get("logo_png_bytes")
        logo_dims = marca.get("logo_size")

    def _fit_xl_logo(max_w: float, max_h: float):
        xl_img = XLImage(io.BytesIO(logo_png))
        if logo_dims and logo_dims[0] > 0 and logo_dims[1] > 0:
            ratio = min(max_w / float(logo_dims[0]), max_h / float(logo_dims[1]))
            xl_img.width = max(18, int(round(logo_dims[0] * ratio)))
            xl_img.height = max(14, int(round(logo_dims[1] * ratio)))
        return xl_img

    FMT_SOLES = '"S/ "#,##0.00'
    FMT_USD = '"$ "#,##0.00'
    FMT_PCT_DASH = '0.0%;-0.0%;"-%"'
    FMT_INT_PCT_DASH = '0%;-0%;"-%"'

    gg_dec = float(gg_pct) / 100.0 if float(gg_pct) > 1.0 else float(gg_pct)
    ges_dec = float(gestion_pct) / 100.0 if float(gestion_pct) > 1.0 else float(gestion_pct)

    wb = openpyxl.Workbook()

    font_family = "Calibri"
    f_banner = Font(name=font_family, size=10, bold=True, color=brand_txt_hex)
    f_banner_sub = Font(name=font_family, size=8, bold=True, color=brand_hex)
    f_meta_lbl = Font(name=font_family, size=10, bold=True, color="262320")
    f_title = Font(name=font_family, size=10, bold=True, color="262320")
    f_header = Font(name=font_family, size=10, bold=True, color=brand_txt_hex)
    f_partida = Font(name=font_family, size=10, bold=True, color="262320")
    f_task = Font(name=font_family, size=10, bold=False, color="262320")
    f_footer = Font(name=font_family, size=10, bold=True, color="262320")
    f_total = Font(name=font_family, size=10, bold=True, color=brand_txt_hex)
    f_usd = Font(name=font_family, size=10, bold=True, color="262320")

    fill_brand = PatternFill(start_color=brand_hex, end_color=brand_hex, fill_type="solid")
    fill_brand_soft = PatternFill(start_color=brand_soft_hex, end_color=brand_soft_hex, fill_type="solid")
    fill_logo_box = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    fill_header = fill_brand
    fill_meta_lbl = PatternFill(start_color="EFECE6", end_color="EFECE6", fill_type="solid")
    fill_meta_val = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    fill_partida = fill_brand_soft
    fill_subtotal = PatternFill(start_color="EFECE6", end_color="EFECE6", fill_type="solid")
    fill_total = fill_brand
    fill_usd = fill_brand_soft
    fill_input = PatternFill(start_color="FAF8F5", end_color="FAF8F5", fill_type="solid")

    thin_side = Side(border_style="thin", color="D0C9BD")
    brand_med_side = Side(border_style="medium", color=brand_hex)
    med_bottom = Side(border_style="medium", color="262320")
    border_cell = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    border_header_col = Border(left=thin_side, right=thin_side, top=brand_med_side, bottom=brand_med_side)
    border_partida = Border(left=thin_side, right=thin_side, top=thin_side, bottom=med_bottom)
    border_closing = Border(left=thin_side, right=thin_side, top=thin_side, bottom=med_bottom)

    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    align_right = Alignment(horizontal="right", vertical="center", wrap_text=True)

    # ==========================================
    # HOJA 1: PRESUPUESTO (FORMATO VENTI + MARCA DEL ESTUDIO)
    # ==========================================
    ws1 = wb.active
    ws1.title = "Presupuesto"
    ws1.views.sheetView[0].showGridLines = True
    ws1.page_setup.orientation = ws1.ORIENTATION_LANDSCAPE
    ws1.page_setup.paperSize = ws1.PAPERSIZE_A4
    ws1.sheet_properties.pageSetUpPr.fitToPage = True
    ws1.page_setup.fitToWidth = 1
    ws1.page_setup.fitToHeight = 0
    if nom_estudio:
        ws1.oddHeader.center.text = f"&B{nom_estudio.upper()} — PRESUPUESTO"

    # --- ENCABEZADO FORMATO VENTI (Fila 1 vacía, Fila 2 Logo + Proyecto + Fecha, Fila 3 espacio, Fila 4 Cliente + TC) ---
    ws1.row_dimensions[1].height = 8
    ws1.row_dimensions[2].height = 22
    ws1.row_dimensions[3].height = 10
    ws1.row_dimensions[4].height = 22

    # Celda izquierda de Logo [logo] en B2:B4
    ws1.merge_cells("B2:B4")
    ws1["B2"] = nom_estudio.upper() if nom_estudio else ""
    ws1["B2"].font = f_banner_sub
    ws1["B2"].alignment = align_center
    for r_l in (2, 3, 4):
        ws1[f"B{r_l}"].fill = fill_logo_box
        ws1[f"B{r_l}"].border = border_cell

    if logo_png:
        try:
            ws1.add_image(_fit_xl_logo(88, 50), "B2")
            ws1["B2"] = ""
        except Exception:
            pass

    # Fila 2: Proyecto (C2:H2) y Fecha (I2:J2)
    ws1["C2"] = "Proyecto:"
    ws1["C2"].font = f_meta_lbl
    ws1["C2"].fill = fill_meta_lbl
    ws1["C2"].alignment = align_left

    ws1.merge_cells("D2:H2")
    ws1["D2"] = proyecto
    ws1["D2"].font = f_title
    ws1["D2"].alignment = align_left

    ws1.merge_cells("I2:J2")
    ws1["I2"] = fecha
    ws1["I2"].font = f_meta_lbl
    ws1["I2"].fill = fill_meta_val
    ws1["I2"].alignment = align_center

    for c_idx in range(3, 11):
        c_let = get_column_letter(c_idx)
        if c_idx in range(4, 9):
            ws1[f"{c_let}2"].fill = fill_meta_val
        ws1[f"{c_let}2"].border = border_cell

    # Fila 4: Cliente (C4:H4) y TC (I4:J4)
    ws1["C4"] = "Cliente:"
    ws1["C4"].font = f_meta_lbl
    ws1["C4"].fill = fill_meta_lbl
    ws1["C4"].alignment = align_left

    ws1.merge_cells("D4:H4")
    ws1["D4"] = cliente
    ws1["D4"].font = f_title
    ws1["D4"].alignment = align_left

    ws1["I4"] = "TC:"
    ws1["I4"].font = f_meta_lbl
    ws1["I4"].fill = fill_meta_lbl
    ws1["I4"].alignment = align_right

    ws1["J4"] = float(tc)
    ws1["J4"].font = f_title
    ws1["J4"].fill = fill_meta_val
    ws1["J4"].number_format = "0.00"
    ws1["J4"].alignment = align_center

    for c_idx in range(3, 11):
        c_let = get_column_letter(c_idx)
        if c_idx in range(4, 9):
            ws1[f"{c_let}4"].fill = fill_meta_val
        ws1[f"{c_let}4"].border = border_cell

    headers_h1 = [
        ("B", ""),
        ("C", "Descripción"),
        ("D", "Moneda"),
        ("E", "Unidad"),
        ("F", "Metrado"),
        ("G", "Valor\nUnitario"),
        ("H", "Valor\nParcial"),
        ("I", "Sub Total (S/.)"),
        ("J", "Mix"),
    ]
    ws1.row_dimensions[5].height = 28
    for col_let, text in headers_h1:
        cell = ws1[f"{col_let}5"]
        cell.value = text
        cell.font = f_header
        cell.fill = fill_header
        cell.alignment = align_center
        cell.border = border_header_col

    estructura = partidas_precargadas if partidas_precargadas else ESTRUCTURA_COTIZACION_DEFAULT

    curr_row = 6
    partida_rows = []

    for part in estructura:
        p_row = curr_row
        partida_rows.append(p_row)
        p_cod = part.get("codigo", str(len(partida_rows)))
        p_nom = part.get("nombre", "")
        subitems = part.get("subitems", [])

        first_task_row = p_row + 1
        last_task_row = p_row + len(subitems)

        ws1[f"B{p_row}"] = int(p_cod) if str(p_cod).isdigit() else p_cod
        ws1[f"B{p_row}"].alignment = align_center
        ws1[f"C{p_row}"] = p_nom
        ws1[f"C{p_row}"].alignment = align_left

        if last_task_row >= first_task_row:
            ws1[f"I{p_row}"] = (
                f'=SUMIF(D{first_task_row}:D{last_task_row},"<>Dólares",H{first_task_row}:H{last_task_row})'
                f'+SUMIF(D{first_task_row}:D{last_task_row},"Dólares",H{first_task_row}:H{last_task_row})*$J$4'
            )
        else:
            ws1[f"I{p_row}"] = float(part.get("monto_pactado", 0.0))

        ws1[f"I{p_row}"].number_format = FMT_SOLES
        ws1[f"I{p_row}"].alignment = align_right
        ws1[f"J{p_row}"].number_format = "0.0%"
        ws1[f"J{p_row}"].alignment = align_center

        for c_idx in range(2, 11):
            c_let = get_column_letter(c_idx)
            ws1[f"{c_let}{p_row}"].font = f_partida
            ws1[f"{c_let}{p_row}"].fill = fill_partida
            ws1[f"{c_let}{p_row}"].border = border_partida

        curr_row += 1

        for sub in subitems:
            t_row = curr_row
            if isinstance(sub, dict):
                t_cod = sub.get("codigo", "")
                t_desc = sub.get("descripcion", "")
                t_mon = sub.get("moneda", "Soles")
                t_und = sub.get("unidad", "glb")
                t_met = safe_float(sub.get("metrado", 1), 1.0)
                t_vu = sub.get("valor_unitario", None)
            else:
                t_cod = str(sub)
                t_desc = ""
                t_mon = "Soles"
                t_und = "glb"
                t_met = 1
                t_vu = None

            es_usd_t = any(d in str(t_mon).lower() for d in ["dolar", "dólar", "usd", "$"])
            fmt_mon_t = FMT_USD if es_usd_t else FMT_SOLES

            try:
                ws1[f"B{t_row}"] = float(t_cod)
                ws1[f"B{t_row}"].number_format = "0.00"
            except ValueError:
                ws1[f"B{t_row}"] = t_cod
            ws1[f"B{t_row}"].alignment = align_center

            ws1[f"C{t_row}"] = t_desc
            ws1[f"C{t_row}"].alignment = align_left
            ws1[f"C{t_row}"].fill = fill_input

            ws1[f"D{t_row}"] = t_mon
            ws1[f"D{t_row}"].alignment = align_center

            ws1[f"E{t_row}"] = t_und
            ws1[f"E{t_row}"].alignment = align_center

            ws1[f"F{t_row}"] = t_met
            ws1[f"F{t_row}"].alignment = align_center
            ws1[f"F{t_row}"].number_format = "#,##0.00"
            ws1[f"F{t_row}"].fill = fill_input

            if t_vu is not None and safe_float(t_vu, 0.0) > 0:
                ws1[f"G{t_row}"] = safe_float(t_vu, 0.0)
            ws1[f"G{t_row}"].alignment = align_right
            ws1[f"G{t_row}"].number_format = fmt_mon_t
            ws1[f"G{t_row}"].fill = fill_input

            ws1[f"H{t_row}"] = f"=F{t_row}*G{t_row}"
            ws1[f"H{t_row}"].alignment = align_right
            ws1[f"H{t_row}"].number_format = fmt_mon_t

            for c_idx in range(2, 11):
                c_let = get_column_letter(c_idx)
                ws1[f"{c_let}{t_row}"].font = f_task
                ws1[f"{c_let}{t_row}"].border = border_cell

            curr_row += 1

    # Fila de SUB TOTAL (Casco)
    row_subtotal_casco = curr_row
    for p_r in partida_rows:
        ws1[f"J{p_r}"] = f"=IFERROR(I{p_r}/$I${row_subtotal_casco},0)"

    sum_parts_expr = "+".join([f"I{r}" for r in partida_rows]) if partida_rows else "0"
    ws1[f"C{row_subtotal_casco}"] = "SUB TOTAL (Casco)"
    ws1[f"D{row_subtotal_casco}"] = "Soles"
    ws1[f"D{row_subtotal_casco}"].alignment = align_center
    ws1[f"I{row_subtotal_casco}"] = f"={sum_parts_expr}"
    ws1[f"I{row_subtotal_casco}"].number_format = FMT_SOLES
    ws1[f"I{row_subtotal_casco}"].alignment = align_right
    ws1[f"J{row_subtotal_casco}"] = f"=IFERROR(I{row_subtotal_casco}/I{row_subtotal_casco},0)"
    ws1[f"J{row_subtotal_casco}"].number_format = "0.0%"
    ws1[f"J{row_subtotal_casco}"].alignment = align_center

    for c_idx in range(2, 11):
        c_let = get_column_letter(c_idx)
        ws1[f"{c_let}{row_subtotal_casco}"].font = f_footer
        ws1[f"{c_let}{row_subtotal_casco}"].fill = fill_subtotal
        ws1[f"{c_let}{row_subtotal_casco}"].border = border_cell

    # Fila de Gastos generales
    row_gg = row_subtotal_casco + 1
    ws1[f"C{row_gg}"] = "Gastos generales"
    ws1[f"D{row_gg}"] = "Soles"
    ws1[f"D{row_gg}"].alignment = align_center
    ws1[f"F{row_gg}"] = gg_dec
    ws1[f"F{row_gg}"].number_format = FMT_PCT_DASH
    ws1[f"F{row_gg}"].alignment = align_center
    if gg_monto_fijo is not None and float(gg_monto_fijo) > 0:
        ws1[f"H{row_gg}"] = float(gg_monto_fijo)
    else:
        ws1[f"H{row_gg}"] = f"=ROUNDUP(I{row_subtotal_casco}*F{row_gg},-1)"
    ws1[f"H{row_gg}"].number_format = FMT_SOLES
    ws1[f"H{row_gg}"].alignment = align_right
    for c_idx in range(2, 11):
        c_let = get_column_letter(c_idx)
        ws1[f"{c_let}{row_gg}"].font = f_footer
        ws1[f"{c_let}{row_gg}"].border = border_cell

    # Fila de Gestión y supervisión de obras (Utilidades)
    row_gestion = row_gg + 1
    ws1[f"C{row_gestion}"] = "Gestión y supervisión de obras"
    ws1[f"D{row_gestion}"] = "Soles"
    ws1[f"D{row_gestion}"].alignment = align_center
    ws1[f"F{row_gestion}"] = ges_dec
    ws1[f"F{row_gestion}"].number_format = FMT_PCT_DASH
    ws1[f"F{row_gestion}"].alignment = align_center
    if gestion_monto_fijo is not None and float(gestion_monto_fijo) > 0:
        ws1[f"H{row_gestion}"] = float(gestion_monto_fijo)
    else:
        ws1[f"H{row_gestion}"] = f"=ROUNDUP(I{row_subtotal_casco}*F{row_gestion},-2)"
    ws1[f"H{row_gestion}"].number_format = FMT_SOLES
    ws1[f"H{row_gestion}"].alignment = align_right
    for c_idx in range(2, 11):
        c_let = get_column_letter(c_idx)
        ws1[f"{c_let}{row_gestion}"].font = f_footer
        ws1[f"{c_let}{row_gestion}"].border = border_cell

    # Fila de IGV
    row_igv = row_gestion + 1
    ws1[f"C{row_igv}"] = "IGV"
    ws1[f"D{row_igv}"] = "Soles"
    ws1[f"D{row_igv}"].alignment = align_center
    ws1[f"F{row_igv}"] = 0.18 if incluir_igv else 0.0
    ws1[f"F{row_igv}"].number_format = FMT_INT_PCT_DASH
    ws1[f"F{row_igv}"].alignment = align_center
    ws1[f"H{row_igv}"] = f"=IF(ISNUMBER(F{row_igv}),(I{row_subtotal_casco}+H{row_gg}+H{row_gestion})*F{row_igv},0)"
    ws1[f"H{row_igv}"].number_format = FMT_SOLES
    ws1[f"H{row_igv}"].alignment = align_right
    for c_idx in range(2, 11):
        c_let = get_column_letter(c_idx)
        ws1[f"{c_let}{row_igv}"].font = f_footer
        ws1[f"{c_let}{row_igv}"].border = border_cell

    # Fila TOTAL Soles + Logo inferior en B[row_total]:B[row_usd] (Formato Venti)
    row_total = row_igv + 1
    row_usd = row_total + 1
    ws1.row_dimensions[row_total].height = 22
    ws1.row_dimensions[row_usd].height = 22

    ws1.merge_cells(f"B{row_total}:B{row_usd}")
    ws1[f"B{row_total}"] = nom_estudio.upper() if nom_estudio else ""
    ws1[f"B{row_total}"].font = f_banner_sub
    ws1[f"B{row_total}"].alignment = align_center
    ws1[f"B{row_total}"].fill = fill_logo_box
    ws1[f"B{row_total}"].border = border_cell
    ws1[f"B{row_usd}"].fill = fill_logo_box
    ws1[f"B{row_usd}"].border = border_closing

    if logo_png:
        try:
            ws1.add_image(_fit_xl_logo(88, 38), f"B{row_total}")
            ws1[f"B{row_total}"] = ""
        except Exception:
            pass

    ws1[f"C{row_total}"] = "TOTAL"
    ws1[f"C{row_total}"].alignment = align_left
    ws1[f"D{row_total}"] = "Soles"
    ws1[f"D{row_total}"].alignment = align_center
    ws1[f"I{row_total}"] = f"=I{row_subtotal_casco}+H{row_gg}+H{row_gestion}+H{row_igv}"
    ws1[f"I{row_total}"].number_format = FMT_SOLES
    ws1[f"I{row_total}"].alignment = align_right
    ws1[f"J{row_total}"] = f"=IFERROR(I{row_total}/I{row_subtotal_casco},0)"
    ws1[f"J{row_total}"].number_format = "0.0%"
    ws1[f"J{row_total}"].alignment = align_center
    for c_idx in range(3, 11):
        c_let = get_column_letter(c_idx)
        ws1[f"{c_let}{row_total}"].font = f_total
        ws1[f"{c_let}{row_total}"].fill = fill_total
        ws1[f"{c_let}{row_total}"].border = border_cell

    # Fila Dólares (Formato Venti: Col C vacía, Col D = "Dólares", Col I = USD)
    ws1[f"C{row_usd}"] = ""
    ws1[f"D{row_usd}"] = "Dólares"
    ws1[f"D{row_usd}"].alignment = align_center
    ws1[f"I{row_usd}"] = f"=IFERROR(I{row_total}/J4,0)"
    ws1[f"I{row_usd}"].number_format = FMT_USD
    ws1[f"I{row_usd}"].alignment = align_right
    for c_idx in range(3, 11):
        c_let = get_column_letter(c_idx)
        ws1[f"{c_let}{row_usd}"].font = f_usd
        ws1[f"{c_let}{row_usd}"].fill = fill_usd
        ws1[f"{c_let}{row_usd}"].border = border_closing

    notas_xl = [str(n).strip() for n in (notas_presupuesto or []) if str(n or "").strip()]
    if notas_xl:
        row_n_hdr = row_usd + 2
        ws1.row_dimensions[row_n_hdr].height = 20
        ws1.merge_cells(f"C{row_n_hdr}:J{row_n_hdr}")
        ws1[f"C{row_n_hdr}"] = "NOTAS Y CONDICIONES DEL PRESUPUESTO:"
        ws1[f"C{row_n_hdr}"].font = f_partida
        ws1[f"C{row_n_hdr}"].alignment = align_left
        for c_idx in range(3, 11):
            c_let = get_column_letter(c_idx)
            ws1[f"{c_let}{row_n_hdr}"].fill = fill_partida
            ws1[f"{c_let}{row_n_hdr}"].border = border_cell
        for i_n, txt_n in enumerate(notas_xl, start=1):
            r_n = row_n_hdr + i_n
            ws1.row_dimensions[r_n].height = max(19, min(54, 18 * ((len(txt_n) // 85) + 1)))
            ws1.merge_cells(f"C{r_n}:J{r_n}")
            ws1[f"C{r_n}"] = f"• {txt_n}"
            ws1[f"C{r_n}"].font = f_task
            ws1[f"C{r_n}"].alignment = align_left
            for c_idx in range(3, 11):
                c_let = get_column_letter(c_idx)
                ws1[f"{c_let}{r_n}"].fill = fill_meta_val
                ws1[f"{c_let}{r_n}"].border = border_cell

    col_widths_h1 = {
        "A": 3,
        "B": 14,
        "C": 44,
        "D": 12,
        "E": 10,
        "F": 12,
        "G": 15,
        "H": 15,
        "I": 16,
        "J": 13,
    }
    for col_l, w in col_widths_h1.items():
        ws1.column_dimensions[col_l].width = w

    # ==========================================
    # HOJA 2: CONTROL DE PAGOS
    # ==========================================
    ws2 = wb.create_sheet(title="Control de Pagos")
    ws2.views.sheetView[0].showGridLines = True
    ws2.page_setup.orientation = ws2.ORIENTATION_LANDSCAPE
    ws2.page_setup.paperSize = ws2.PAPERSIZE_A4
    ws2.sheet_properties.pageSetUpPr.fitToPage = True
    ws2.page_setup.fitToWidth = 1
    ws2.page_setup.fitToHeight = 0

    ws2.row_dimensions[1].height = 24
    ws2.row_dimensions[2].height = 24
    for r_b2 in (1, 2):
        for c_i2 in range(2, 13):
            c_l2 = get_column_letter(c_i2)
            ws2[f"{c_l2}{r_b2}"].fill = fill_logo_box if c_i2 in (11, 12) else fill_brand
            ws2[f"{c_l2}{r_b2}"].font = f_banner
            ws2[f"{c_l2}{r_b2}"].border = border_cell

    ws2["B1"] = "Proyecto:"
    ws2["B1"].alignment = align_right
    ws2["C1"] = "=Presupuesto!D2"
    ws2["I1"] = "Fecha:"
    ws2["I1"].alignment = align_right
    ws2["J1"] = "=Presupuesto!I2"
    ws2["J1"].alignment = align_center

    ws2["B2"] = "Cliente:"
    ws2["B2"].alignment = align_right
    ws2["C2"] = "=Presupuesto!D4"
    ws2["I2"] = "TC:"
    ws2["I2"].alignment = align_right
    ws2["J2"] = "=Presupuesto!J4"
    ws2["J2"].number_format = '"S/ "0.00'
    ws2["J2"].alignment = align_center

    ws2.merge_cells("K1:L2")
    ws2["K1"] = nom_estudio.upper() if nom_estudio else "COTA"
    ws2["K1"].font = f_banner_sub
    ws2["K1"].alignment = align_center

    if logo_png:
        try:
            xl_img2 = XLImage(io.BytesIO(logo_png))
            if logo_dims and logo_dims[1] > 0:
                target_h2 = 30
                target_w2 = min(145, max(28, int(round(logo_dims[0] * (target_h2 / float(logo_dims[1]))))))
                xl_img2.width = target_w2
                xl_img2.height = target_h2
            ws2.add_image(xl_img2, "K1")
            ws2["K1"] = ""
        except Exception:
            pass

    headers_h2 = [
        ("B", "Descripción"),
        ("C", "Moneda"),
        ("D", "TOTAL"),
        ("E", "ADELANTO 1"),
        ("F", "SEMANA 1"),
        ("G", "SEMANA 2"),
        ("H", "SEMANA 3"),
        ("I", "SEMANA 4"),
        ("J", "SEMANA 5"),
        ("K", "PAGADO"),
        ("L", "SALDO"),
    ]
    ws2.row_dimensions[4].height = 24
    for col_let, text in headers_h2:
        cell = ws2[f"{col_let}4"]
        cell.value = text
        cell.font = f_header
        cell.fill = fill_header
        cell.alignment = align_center
        cell.border = border_header_col

    ws2["B6"] = "TRABAJOS CONTRATISTAS"
    ws2["B6"].font = f_partida

    r_c = 7
    first_c_row = r_c
    for idx_p, p_r in enumerate(partida_rows, start=1):
        ws2[f"B{r_c}"] = f'=IF(Presupuesto!C{p_r}="","Partida {idx_p}",Presupuesto!C{p_r})'
        ws2[f"C{r_c}"] = "Soles"
        ws2[f"C{r_c}"].alignment = align_center
        ws2[f"D{r_c}"] = f"=Presupuesto!I{p_r}"
        ws2[f"D{r_c}"].number_format = FMT_SOLES
        for c_pay in range(5, 11):
            ws2[f"{get_column_letter(c_pay)}{r_c}"].number_format = FMT_SOLES
        ws2[f"K{r_c}"] = f"=SUM(E{r_c}:J{r_c})"
        ws2[f"K{r_c}"].number_format = FMT_SOLES
        ws2[f"L{r_c}"] = f"=D{r_c}-K{r_c}"
        ws2[f"L{r_c}"].number_format = FMT_SOLES
        for c_i in range(2, 13):
            c_l = get_column_letter(c_i)
            ws2[f"{c_l}{r_c}"].font = f_task
            ws2[f"{c_l}{r_c}"].border = border_cell
        r_c += 1
    last_c_row = r_c - 1

    row_sub_h2 = r_c
    ws2[f"B{row_sub_h2}"] = "SUB TOTAL"
    ws2[f"C{row_sub_h2}"] = "Soles"
    ws2[f"C{row_sub_h2}"].alignment = align_center
    for c_i in range(4, 13):
        c_l = get_column_letter(c_i)
        ws2[f"{c_l}{row_sub_h2}"] = f"=SUM({c_l}{first_c_row}:{c_l}{last_c_row})"
        ws2[f"{c_l}{row_sub_h2}"].number_format = FMT_SOLES
    for c_i in range(2, 13):
        c_l = get_column_letter(c_i)
        ws2[f"{c_l}{row_sub_h2}"].font = f_footer
        ws2[f"{c_l}{row_sub_h2}"].fill = fill_subtotal
        ws2[f"{c_l}{row_sub_h2}"].border = border_cell

    row_ges_h2 = row_sub_h2 + 1
    ws2[f"B{row_ges_h2}"] = "Gestión y supervisión de obras"
    ws2[f"C{row_ges_h2}"] = "Soles"
    ws2[f"C{row_ges_h2}"].alignment = align_center
    ws2[f"D{row_ges_h2}"] = f"=Presupuesto!H{row_gestion}"
    ws2[f"D{row_ges_h2}"].number_format = FMT_SOLES
    for c_pay in range(5, 11):
        ws2[f"{get_column_letter(c_pay)}{row_ges_h2}"].number_format = FMT_SOLES
    ws2[f"K{row_ges_h2}"] = f"=SUM(E{row_ges_h2}:J{row_ges_h2})"
    ws2[f"K{row_ges_h2}"].number_format = FMT_SOLES
    ws2[f"L{row_ges_h2}"] = f"=D{row_ges_h2}-K{row_ges_h2}"
    ws2[f"L{row_ges_h2}"].number_format = FMT_SOLES
    for c_i in range(2, 13):
        c_l = get_column_letter(c_i)
        ws2[f"{c_l}{row_ges_h2}"].font = f_task
        ws2[f"{c_l}{row_ges_h2}"].border = border_cell

    row_gg_h2 = row_ges_h2 + 1
    ws2[f"B{row_gg_h2}"] = "Gastos Generales"
    ws2[f"C{row_gg_h2}"] = "Soles"
    ws2[f"C{row_gg_h2}"].alignment = align_center
    ws2[f"D{row_gg_h2}"] = f"=Presupuesto!H{row_gg}"
    ws2[f"D{row_gg_h2}"].number_format = FMT_SOLES
    for c_pay in range(5, 11):
        ws2[f"{get_column_letter(c_pay)}{row_gg_h2}"].number_format = FMT_SOLES
    ws2[f"K{row_gg_h2}"] = f"=SUM(E{row_gg_h2}:J{row_gg_h2})"
    ws2[f"K{row_gg_h2}"].number_format = FMT_SOLES
    ws2[f"L{row_gg_h2}"] = f"=D{row_gg_h2}-K{row_gg_h2}"
    ws2[f"L{row_gg_h2}"].number_format = FMT_SOLES
    for c_i in range(2, 13):
        c_l = get_column_letter(c_i)
        ws2[f"{c_l}{row_gg_h2}"].font = f_task
        ws2[f"{c_l}{row_gg_h2}"].border = border_cell

    row_tot_h2 = row_gg_h2 + 1
    ws2[f"B{row_tot_h2}"] = "TOTAL"
    ws2[f"C{row_tot_h2}"] = "Soles"
    ws2[f"C{row_tot_h2}"].alignment = align_center
    for c_i in range(4, 13):
        c_l = get_column_letter(c_i)
        ws2[f"{c_l}{row_tot_h2}"] = f"={c_l}{row_sub_h2}+{c_l}{row_ges_h2}+{c_l}{row_gg_h2}"
        ws2[f"{c_l}{row_tot_h2}"].number_format = FMT_SOLES
    for c_i in range(2, 13):
        c_l = get_column_letter(c_i)
        ws2[f"{c_l}{row_tot_h2}"].font = f_total
        ws2[f"{c_l}{row_tot_h2}"].fill = fill_total
        ws2[f"{c_l}{row_tot_h2}"].border = border_cell

    row_usd_h2 = row_tot_h2 + 1
    ws2[f"B{row_usd_h2}"] = "TOTAL (USD)"
    ws2[f"C{row_usd_h2}"] = "Dólares"
    ws2[f"C{row_usd_h2}"].alignment = align_center
    for c_i in range(4, 13):
        c_l = get_column_letter(c_i)
        ws2[f"{c_l}{row_usd_h2}"] = f"=IFERROR({c_l}{row_tot_h2}/Presupuesto!$J$4,0)"
        ws2[f"{c_l}{row_usd_h2}"].number_format = FMT_USD
    for c_i in range(2, 13):
        c_l = get_column_letter(c_i)
        ws2[f"{c_l}{row_usd_h2}"].font = f_usd
        ws2[f"{c_l}{row_usd_h2}"].fill = fill_usd
        ws2[f"{c_l}{row_usd_h2}"].border = border_closing

    col_widths_h2 = {
        "A": 3,
        "B": 32,
        "C": 14,
        "D": 15,
        "E": 15,
        "F": 14,
        "G": 14,
        "H": 14,
        "I": 14,
        "J": 14,
        "K": 15,
        "L": 15,
    }
    for col_l, w in col_widths_h2.items():
        ws2.column_dimensions[col_l].width = w

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _construir_payload_presupuesto_export(
    proy_name: str,
    tc: float = None,
    gg_pct_override: float = None,
    gestion_pct_override: float = None,
    incluir_igv: bool = None,
    ppto_id: str | None = None,
) -> dict:
    """Recopila partidas, tareas y totales actualizados del proyecto (o de la ventana `ppto_id`) para exportar a Excel o PDF."""
    es_sec = _es_ppto_secundario_id(proy_name, ppto_id)
    totales = recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=False, ppto_id=ppto_id)
    params = obtener_parametros_presupuesto_proyecto(proy_name, ppto_id=ppto_id)
    tc_final = tc if tc is not None else params["tc"]
    if tc_final <= 0:
        tc_final = 3.42

    gg_final = gg_pct_override if gg_pct_override is not None else (totales["gg_pct"] / 100.0)
    ges_final = gestion_pct_override if gestion_pct_override is not None else (totales["utilidades_pct"] / 100.0)
    igv_final = incluir_igv if incluir_igv is not None else params["incluir_igv"]
    gg_fijo = totales["gg_monto"] if (gg_pct_override is None and params.get("modo_gg") == "monto") else None
    ges_fijo = totales["utilidades_monto"] if (gestion_pct_override is None and params.get("modo_util") == "monto") else None

    df_p = st.session_state.get("proyectos", pd.DataFrame())
    proy_row = df_p[df_p["Nombre"] == proy_name].iloc[0] if not df_p.empty and proy_name in df_p["Nombre"].values else {}

    cliente = safe_str(proy_row.get("Cliente", ""))
    fecha = datetime.date.today().strftime("%Y-%m-%d")

    df_parts = st.session_state.get("partidas", pd.DataFrame())
    parts_proy = df_parts[df_parts["Proyecto"] == proy_name] if not df_parts.empty and "Proyecto" in df_parts.columns else pd.DataFrame()

    df_pinfo = st.session_state.get("p_info", pd.DataFrame())
    df_tasks = st.session_state.get("tasks", pd.DataFrame())

    partidas_precargadas = []
    subtotal_casco = 0.0

    usar_items_ppto = es_sec or _tiene_presupuesto_independiente_guardado(proy_name) or (
        isinstance(st.session_state.get(f"_ppto_runtime_cache_{proy_name}"), dict)
    )
    items_exp = obtener_items_presupuesto_proyecto(proy_name, tc=tc_final, ppto_id=ppto_id) if usar_items_ppto else []

    if items_exp:
        for idx_p, p_item in enumerate(items_exp, start=1):
            p_nom_clean = limpiar_nombre_partida(p_item.get("nombre", f"Partida {idx_p}"), idx_p)
            monto_pact = safe_float(p_item.get("monto_pactado", 0.0), 0.0)
            tareas_it = p_item.get("tareas", []) or []
            subitems = []
            subtot_p_calc = 0.0
            if tareas_it:
                for idx_t, t_r in enumerate(tareas_it, start=1):
                    cod_item = f"{idx_p}.{idx_t:02d}"
                    t_desc_clean = extraer_descripcion_tarea(t_r.get("descripcion", ""), cod_item)
                    t_mon = safe_str(t_r.get("moneda", "Soles")) or "Soles"
                    t_und = safe_str(t_r.get("unidad", "glb")) or "glb"
                    t_met = safe_float(t_r.get("metrado", 1.0), 1.0)
                    if t_met <= 0:
                        t_met = 1.0
                    t_ppto = safe_float(t_r.get("presupuesto", 0.0), 0.0)
                    t_vu = safe_float(t_r.get("valor_unitario", 0.0), 0.0)
                    es_usd_t = any(d in t_mon.lower() for d in ["dolar", "dólar", "usd", "$"])
                    if t_vu <= 0 and t_ppto > 0:
                        t_vu = round(t_ppto / (t_met * tc_final), 2) if es_usd_t else round(t_ppto / t_met, 2)
                    vp_moneda = round(t_met * t_vu, 2)
                    vp_soles = round(vp_moneda * (tc_final if es_usd_t else 1.0), 2)
                    subtot_p_calc += vp_soles
                    subitems.append({
                        "codigo": cod_item,
                        "descripcion": t_desc_clean,
                        "moneda": t_mon,
                        "unidad": t_und,
                        "metrado": t_met,
                        "valor_unitario": t_vu,
                        "valor_parcial": vp_moneda,
                        "parcial_soles": vp_soles,
                    })
            else:
                subtot_p_calc = monto_pact
                subitems.append({
                    "codigo": f"{idx_p}.01",
                    "descripcion": p_nom_clean if monto_pact > 0 else "",
                    "moneda": "Soles",
                    "unidad": "glb",
                    "metrado": 1.0,
                    "valor_unitario": monto_pact if monto_pact > 0 else None,
                    "valor_parcial": monto_pact,
                    "parcial_soles": monto_pact,
                })
            subtot_p_round = round(subtot_p_calc, 2)
            subtotal_casco += subtot_p_round
            partidas_precargadas.append({
                "codigo": str(idx_p),
                "nombre": p_nom_clean,
                "monto_pactado": subtot_p_round,
                "subitems": subitems,
            })
    elif not parts_proy.empty:
        for idx_p, (_, p_r) in enumerate(parts_proy.iterrows(), start=1):
            p_nom_raw = safe_str(p_r.get("Nombre_Partida", f"Partida {idx_p}"))
            p_nom_clean = limpiar_nombre_partida(p_nom_raw, idx_p)

            pinfo_m = df_pinfo[(df_pinfo["Proyecto"] == proy_name) & (df_pinfo["Nombre_Partida"] == p_nom_raw)] if not df_pinfo.empty else pd.DataFrame()
            monto_pact = safe_float(pinfo_m["Monto_Pactado"].iloc[0], 0.0) if not pinfo_m.empty else 0.0

            tasks_m = df_tasks[(df_tasks["Proyecto"] == proy_name) & (df_tasks["Partida"] == p_nom_raw)] if not df_tasks.empty else pd.DataFrame()
            if not tasks_m.empty and "Orden" in tasks_m.columns:
                tasks_m = tasks_m.sort_values(by="Orden", kind="stable")

            subitems = []
            subtot_p_calc = 0.0
            if not tasks_m.empty:
                for idx_t, (_, t_r) in enumerate(tasks_m.iterrows(), start=1):
                    cod_item = f"{idx_p}.{idx_t:02d}"
                    t_nom_raw = safe_str(t_r.get("Tarea", ""))
                    t_desc_clean = extraer_descripcion_tarea(t_nom_raw, cod_item)
                    t_mon = safe_str(t_r.get("Moneda", "Soles")) or "Soles"
                    t_und = safe_str(t_r.get("Unidad", "glb")) or "glb"
                    t_met = safe_float(t_r.get("Metrado", 1.0), 1.0)
                    if t_met <= 0:
                        t_met = 1.0
                    t_ppto = safe_float(t_r.get("Presupuesto", 0.0), 0.0)
                    t_vu = safe_float(t_r.get("Valor_Unitario", 0.0), 0.0)
                    es_usd_t = any(d in t_mon.lower() for d in ["dolar", "dólar", "usd", "$"])
                    if t_vu <= 0 and t_ppto > 0:
                        t_vu = round(t_ppto / (t_met * tc_final), 2) if es_usd_t else round(t_ppto / t_met, 2)
                    vp_moneda = round(t_met * t_vu, 2)
                    vp_soles = round(vp_moneda * (tc_final if es_usd_t else 1.0), 2)
                    subtot_p_calc += vp_soles

                    subitems.append({
                        "codigo": cod_item,
                        "descripcion": t_desc_clean,
                        "moneda": t_mon,
                        "unidad": t_und,
                        "metrado": t_met,
                        "valor_unitario": t_vu,
                        "valor_parcial": vp_moneda,
                        "parcial_soles": vp_soles,
                    })
            else:
                subtot_p_calc = monto_pact
                subitems.append({
                    "codigo": f"{idx_p}.01",
                    "descripcion": p_nom_clean if monto_pact > 0 else "",
                    "moneda": "Soles",
                    "unidad": "glb",
                    "metrado": 1.0,
                    "valor_unitario": monto_pact if monto_pact > 0 else None,
                    "valor_parcial": monto_pact,
                    "parcial_soles": monto_pact,
                })

            subtot_p_round = round(subtot_p_calc, 2)
            subtotal_casco += subtot_p_round
            partidas_precargadas.append({
                "codigo": str(idx_p),
                "nombre": p_nom_clean,
                "monto_pactado": subtot_p_round,
                "subitems": subitems,
            })

    subtotal_casco = round(subtotal_casco, 2)
    for part in partidas_precargadas:
        part["mix_pct"] = round((part["monto_pactado"] / subtotal_casco * 100.0), 1) if subtotal_casco > 0 else 0.0

    gg_dec = float(gg_final) / 100.0 if float(gg_final) > 1.0 else float(gg_final)
    ges_dec = float(ges_final) / 100.0 if float(ges_final) > 1.0 else float(ges_final)
    gg_monto = float(gg_fijo) if (gg_fijo is not None and float(gg_fijo) > 0) else redondear_arriba_10(subtotal_casco * gg_dec)
    util_monto = float(ges_fijo) if (ges_fijo is not None and float(ges_fijo) > 0) else redondear_arriba_100(subtotal_casco * ges_dec)
    gg_pct_eff = round((gg_monto / subtotal_casco * 100.0), 1) if (gg_fijo is not None and subtotal_casco > 0) else round(gg_dec * 100.0, 1)
    util_pct_eff = round((util_monto / subtotal_casco * 100.0), 1) if (ges_fijo is not None and subtotal_casco > 0) else round(ges_dec * 100.0, 1)

    base_imp = subtotal_casco + gg_monto + util_monto
    igv_monto = round(base_imp * 0.18, 2) if igv_final else 0.0
    total_soles = round(base_imp + igv_monto, 2)
    total_usd = round(total_soles / tc_final, 2) if tc_final > 0 else 0.0

    titulo_proy_exp = proy_name
    if es_sec:
        p_match = next((p for p in obtener_presupuestos_proyecto(proy_name) if p["id"] == ppto_id), None)
        if p_match and p_match.get("nombre"):
            titulo_proy_exp = f"{proy_name} — {p_match['nombre']}"

    return {
        "proyecto": titulo_proy_exp,
        "cliente": cliente,
        "fecha": fecha,
        "tc": tc_final,
        "gg_final": gg_final,
        "ges_final": ges_final,
        "igv_final": igv_final,
        "gg_fijo": gg_fijo,
        "ges_fijo": ges_fijo,
        "partidas_precargadas": partidas_precargadas,
        "subtotal_casco": subtotal_casco,
        "gg_pct_eff": gg_pct_eff,
        "notas_presupuesto": obtener_notas_presupuesto_proyecto(proy_name, ppto_id=ppto_id),
        "gg_monto": gg_monto,
        "util_pct_eff": util_pct_eff,
        "util_monto": util_monto,
        "igv_monto": igv_monto,
        "presupuesto_total": total_soles,
        "presupuesto_dolares": total_usd,
    }


def exportar_proyecto_a_formato_venti(
    proy_name: str,
    tc: float = None,
    gg_pct_override: float = None,
    gestion_pct_override: float = None,
    incluir_igv: bool = None,
    brand_color: str = None,
    studio_name: str = None,
    logo_bytes: bytes = None,
    ppto_id: str | None = None,
) -> bytes:
    """
    Exporta el presupuesto actual del proyecto (o de la ventana `ppto_id`) en COTA a un archivo Excel (.xlsx)
    siguiendo el formato de Venti con el color y logo del Estudio.
    """
    payload = _construir_payload_presupuesto_export(
        proy_name=proy_name,
        tc=tc,
        gg_pct_override=gg_pct_override,
        gestion_pct_override=gestion_pct_override,
        incluir_igv=incluir_igv,
        ppto_id=ppto_id,
    )
    partidas = payload["partidas_precargadas"]
    return generar_plantilla_cotizacion_venti(
        proyecto=payload["proyecto"],
        cliente=payload["cliente"],
        tc=payload["tc"],
        fecha=payload["fecha"],
        partidas_precargadas=partidas if partidas else None,
        gg_pct=payload["gg_final"],
        gestion_pct=payload["ges_final"],
        incluir_igv=payload["igv_final"],
        brand_color=brand_color,
        studio_name=studio_name,
        logo_bytes=logo_bytes,
        gg_monto_fijo=payload["gg_fijo"],
        gestion_monto_fijo=payload["ges_fijo"],
        notas_presupuesto=payload.get("notas_presupuesto", []),
    )


def exportar_presupuesto_pdf(
    proy_name: str,
    tc: float = None,
    gg_pct_override: float = None,
    gestion_pct_override: float = None,
    incluir_igv: bool = None,
    brand_color: str = None,
    studio_name: str = None,
    logo_bytes: bytes = None,
    ppto_id: str | None = None,
) -> bytes:
    """
    Exporta el presupuesto del proyecto (o de la ventana `ppto_id`) a PDF horizontal (Landscape A4) replicando
    el mismo formato de Venti con el color y logo del Estudio.
    """
    from fpdf import FPDF
    from cota.pdf import safe_pdf_str
    from cota.utils import aclarar_hex_color, hex_a_rgb, normalizar_hex_color, obtener_marca_estudio, preparar_logo_png_bytes

    payload = _construir_payload_presupuesto_export(
        proy_name=proy_name,
        tc=tc,
        gg_pct_override=gg_pct_override,
        gestion_pct_override=gestion_pct_override,
        incluir_igv=incluir_igv,
        ppto_id=ppto_id,
    )

    marca = obtener_marca_estudio()
    brand_hex_full = normalizar_hex_color(brand_color or marca.get("brand_color", "#C85A32"))
    b_r, b_g, b_b = hex_a_rgb(brand_hex_full)
    s_r, s_g, s_b = hex_a_rgb(aclarar_hex_color(brand_hex_full, 0.88))
    lum = 0.299 * b_r + 0.587 * b_g + 0.114 * b_b
    txt_on_brand = (38, 35, 32) if lum > 185 else (255, 255, 255)
    nom_estudio = (studio_name if studio_name is not None else marca.get("studio_name", "")).strip()

    if logo_bytes is not None:
        logo_png, logo_dims = preparar_logo_png_bytes(logo_bytes)
    else:
        logo_png = marca.get("logo_png_bytes")
        logo_dims = marca.get("logo_size")

    class VentiBudgetPDF(FPDF):
        def footer(self):
            self.set_y(-11)
            self.set_font("Helvetica", "I", 7.5)
            self.set_text_color(110, 102, 94)
            brand_lbl = safe_pdf_str(nom_estudio) if nom_estudio else "COTA"
            self.cell(0, 6, f"Pagina {self.page_no()}/{{nb}}  -  {brand_lbl}", align="C")

    pdf = VentiBudgetPDF(orientation="L", unit="mm", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=False)
    pdf.set_margins(10, 10, 10)
    pdf.add_page()
    pdf.set_y(10)

    margin_x = 10.0
    page_bottom = 194.0
    w_item = 20.0
    w_desc = 115.0
    w_mon = 18.0
    w_und = 14.0
    w_met = 18.0
    w_vu = 26.0
    w_vp = 26.0
    w_sub = 26.0
    w_mix = 14.0
    widths_all = [w_item, w_desc, w_mon, w_und, w_met, w_vu, w_vp, w_sub, w_mix]

    def _draw_logo_box(x: float, y: float, w: float, h: float):
        pdf.set_fill_color(255, 255, 255)
        pdf.set_draw_color(208, 201, 189)
        pdf.rect(x, y, w, h, style="DF")
        if logo_png:
            try:
                if logo_dims and logo_dims[0] > 0 and logo_dims[1] > 0:
                    ratio = min((w - 2.4) / float(logo_dims[0]), (h - 2.0) / float(logo_dims[1]))
                    draw_w = float(logo_dims[0]) * ratio
                    draw_h = float(logo_dims[1]) * ratio
                else:
                    draw_h = h - 2.4
                    draw_w = draw_h * 2.0
                    if draw_w > w - 2.4:
                        draw_w = w - 2.4
                img_x = x + (w - draw_w) / 2.0
                img_y = y + (h - draw_h) / 2.0
                pdf.image(io.BytesIO(logo_png), x=img_x, y=img_y, w=draw_w, h=draw_h)
                return
            except Exception:
                pass
        if nom_estudio:
            pdf.set_font("Helvetica", "B", 7.5)
            pdf.set_text_color(b_r, b_g, b_b)
            pdf.set_xy(x, y + (h - 4.0) / 2.0)
            pdf.cell(w, 4.0, safe_pdf_str(nom_estudio.upper())[:12], align="C")

    def _wrap_lines(txt: str, max_w: float) -> list[str]:
        clean = " ".join(str(txt or "").split())
        if not clean:
            return [""]
        words = clean.split(" ")
        lines = []
        cur = words[0]
        for w_tok in words[1:]:
            cand = f"{cur} {w_tok}"
            if pdf.get_string_width(cand) <= max_w:
                cur = cand
            else:
                lines.append(cur)
                cur = w_tok
        lines.append(cur)
        return lines

    def _draw_table_header():
        y_hdr = pdf.get_y()
        hdr_h = 9.0
        pdf.set_fill_color(b_r, b_g, b_b)
        pdf.set_text_color(*txt_on_brand)
        pdf.set_draw_color(208, 201, 189)
        pdf.set_font("Helvetica", "B", 7.8)

        headers_spec = [
            (w_item, ""),
            (w_desc, "Descripción"),
            (w_mon, "Moneda"),
            (w_und, "Unidad"),
            (w_met, "Metrado"),
            (w_vu, "Valor\nUnitario"),
            (w_vp, "Valor\nParcial"),
            (w_sub, "Sub Total (S/.)"),
            (w_mix, "Mix"),
        ]
        cx = margin_x
        for cw, htxt in headers_spec:
            pdf.rect(cx, y_hdr, cw, hdr_h, style="DF")
            if "\n" in htxt:
                parts_h = htxt.split("\n", 1)
                pdf.set_xy(cx, y_hdr + 1.0)
                pdf.cell(cw, 3.5, safe_pdf_str(parts_h[0]), align="C")
                pdf.set_xy(cx, y_hdr + 4.5)
                pdf.cell(cw, 3.5, safe_pdf_str(parts_h[1]), align="C")
            else:
                pdf.set_xy(cx, y_hdr + 2.5)
                pdf.cell(cw, 4.0, safe_pdf_str(htxt), align="C")
            cx += cw
        pdf.set_xy(margin_x, y_hdr + hdr_h)

    # 1. Encabezado Venti (Filas 2..4: Logo izquierda, Proyecto/Fecha arriba, Cliente/TC abajo)
    y_top = 10.0
    _draw_logo_box(margin_x, y_top, w_item, 15.0)

    x_meta = margin_x + w_item
    w_lbl_meta = 24.0
    w_val_meta = w_desc + w_mon + w_und + w_met + w_vu + w_vp - w_lbl_meta

    pdf.set_draw_color(208, 201, 189)
    # Fila Proyecto + Fecha
    pdf.set_xy(x_meta, y_top)
    pdf.set_fill_color(239, 236, 230)
    pdf.set_text_color(38, 35, 32)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(w_lbl_meta, 6.2, safe_pdf_str("Proyecto:"), border=1, align="L", fill=True)
    pdf.set_fill_color(255, 255, 255)
    pdf.cell(w_val_meta, 6.2, safe_pdf_str(payload["proyecto"])[:85], border=1, align="L", fill=True)
    pdf.set_font("Helvetica", "B", 8.0)
    pdf.cell(w_sub + w_mix, 6.2, safe_pdf_str(payload["fecha"]), border=1, align="C", fill=True)

    # Fila Cliente + TC (tras espacio 2.6mm)
    y_cli = y_top + 8.8
    pdf.set_xy(x_meta, y_cli)
    pdf.set_fill_color(239, 236, 230)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(w_lbl_meta, 6.2, safe_pdf_str("Cliente:"), border=1, align="L", fill=True)
    pdf.set_fill_color(255, 255, 255)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(w_val_meta, 6.2, safe_pdf_str(payload["cliente"])[:85], border=1, align="L", fill=True)
    pdf.set_fill_color(239, 236, 230)
    pdf.set_font("Helvetica", "B", 8.0)
    pdf.cell(w_sub, 6.2, safe_pdf_str("TC:"), border=1, align="R", fill=True)
    pdf.set_fill_color(255, 255, 255)
    pdf.cell(w_mix, 6.2, f"{payload['tc']:.2f}", border=1, align="C", fill=True)

    pdf.set_xy(margin_x, y_top + 15.0)
    _draw_table_header()

    def _draw_row_cells(vals: list[str], aligns: list[str], fill_rgb: tuple, text_rgb: tuple, bold: bool, desc_text: str):
        pdf.set_font("Helvetica", "B" if bold else "", 7.6)
        desc_lines = _wrap_lines(safe_pdf_str(desc_text), w_desc - 3.0)
        row_h = max(5.6, len(desc_lines) * 4.1 + 1.5)
        if pdf.get_y() + row_h > page_bottom:
            pdf.add_page()
            _draw_table_header()
            pdf.set_font("Helvetica", "B" if bold else "", 7.6)

        y0 = pdf.get_y()
        cx = margin_x
        pdf.set_fill_color(*fill_rgb)
        pdf.set_text_color(*text_rgb)
        pdf.set_draw_color(208, 201, 189)
        for idx_c, (cw, val_s, al) in enumerate(zip(widths_all, vals, aligns)):
            pdf.rect(cx, y0, cw, row_h, style="DF")
            if idx_c == 1:
                pdf.set_xy(cx + 1.5, y0 + 0.8)
                pdf.multi_cell(cw - 3.0, 4.1, "\n".join(desc_lines), border=0, align="L")
            elif val_s:
                pdf.set_xy(cx + 1.0, y0 + (row_h - 4.0) / 2.0)
                pdf.cell(cw - 2.0, 4.0, safe_pdf_str(val_s), border=0, align=al)
            cx += cw
        pdf.set_xy(margin_x, y0 + row_h)

    # 2. Filas de Partidas y Tareas
    for part in payload["partidas_precargadas"]:
        sub_p_str = f"S/ {part['monto_pactado']:,.2f}"
        mix_p_str = f"{part.get('mix_pct', 0.0):.1f}%"
        _draw_row_cells(
            vals=[str(part["codigo"]), "", "", "", "", "", "", sub_p_str, mix_p_str],
            aligns=["C", "L", "C", "C", "C", "R", "R", "R", "C"],
            fill_rgb=(s_r, s_g, s_b),
            text_rgb=(38, 35, 32),
            bold=True,
            desc_text=part["nombre"],
        )
        for sub in part["subitems"]:
            t_mon = safe_str(sub.get("moneda", "Soles")) or "Soles"
            es_usd = any(d in t_mon.lower() for d in ["dolar", "dólar", "usd", "$"])
            pref_m = "$ " if es_usd else "S/ "
            t_met = safe_float(sub.get("metrado", 1.0), 1.0)
            t_vu = sub.get("valor_unitario", None)
            vu_str = f"{pref_m}{safe_float(t_vu, 0.0):,.2f}" if (t_vu is not None and safe_float(t_vu, 0.0) > 0) else ""
            vp_val = safe_float(sub.get("valor_parcial", 0.0), 0.0)
            vp_str = f"{pref_m}{vp_val:,.2f}"
            _draw_row_cells(
                vals=[
                    str(sub.get("codigo", "")),
                    "",
                    t_mon,
                    safe_str(sub.get("unidad", "glb")),
                    f"{t_met:,.2f}",
                    vu_str,
                    vp_str,
                    "",
                    "",
                ],
                aligns=["C", "L", "C", "C", "C", "R", "R", "R", "C"],
                fill_rgb=(255, 255, 255),
                text_rgb=(38, 35, 32),
                bold=False,
                desc_text=sub.get("descripcion", ""),
            )

    # 3. Bloque de Cierre Venti (Subtotal Casco, GG, Gestión, IGV, [logo]+TOTAL, Dólares)
    if pdf.get_y() + 38.0 > page_bottom:
        pdf.add_page()
        _draw_table_header()

    sub_casco = payload["subtotal_casco"]
    mix_casco_str = "100.0%" if sub_casco > 0 else "0.0%"
    _draw_row_cells(
        vals=["", "", "Soles", "", "", "", "", f"S/ {sub_casco:,.2f}", mix_casco_str],
        aligns=["C", "L", "C", "C", "C", "R", "R", "R", "C"],
        fill_rgb=(239, 236, 230),
        text_rgb=(38, 35, 32),
        bold=True,
        desc_text="SUB TOTAL (Casco)",
    )

    gg_f_str = f"{payload['gg_pct_eff']:g}%" if payload["gg_pct_eff"] > 0 else "-%"
    _draw_row_cells(
        vals=["", "", "Soles", "", gg_f_str, "", f"S/ {payload['gg_monto']:,.2f}", "", ""],
        aligns=["C", "L", "C", "C", "C", "R", "R", "R", "C"],
        fill_rgb=(255, 255, 255),
        text_rgb=(38, 35, 32),
        bold=True,
        desc_text="Gastos generales",
    )

    ges_f_str = f"{payload['util_pct_eff']:g}%" if payload["util_pct_eff"] > 0 else "-%"
    _draw_row_cells(
        vals=["", "", "Soles", "", ges_f_str, "", f"S/ {payload['util_monto']:,.2f}", "", ""],
        aligns=["C", "L", "C", "C", "C", "R", "R", "R", "C"],
        fill_rgb=(255, 255, 255),
        text_rgb=(38, 35, 32),
        bold=True,
        desc_text="Gestión y supervisión de obras",
    )

    igv_f_str = "18%" if payload["igv_final"] else "-%"
    _draw_row_cells(
        vals=["", "", "Soles", "", igv_f_str, "", f"S/ {payload['igv_monto']:,.2f}", "", ""],
        aligns=["C", "L", "C", "C", "C", "R", "R", "R", "C"],
        fill_rgb=(255, 255, 255),
        text_rgb=(38, 35, 32),
        bold=True,
        desc_text="IGV",
    )

    # Fila TOTAL (Soles) + Dólares con [logo] en Col B a la izquierda
    y_tot = pdf.get_y()
    h_tot = 6.8
    _draw_logo_box(margin_x, y_tot, w_item, h_tot * 2.0)

    # Fila TOTAL Soles en Color de Marca del Estudio
    pdf.set_xy(x_meta, y_tot)
    pdf.set_fill_color(b_r, b_g, b_b)
    pdf.set_text_color(*txt_on_brand)
    pdf.set_draw_color(208, 201, 189)
    pdf.set_font("Helvetica", "B", 8.0)
    tot_mix_str = f"{(payload['presupuesto_total'] / sub_casco * 100.0):.1f}%" if sub_casco > 0 else "0.0%"
    pdf.cell(w_desc, h_tot, safe_pdf_str("TOTAL"), border=1, align="L", fill=True)
    pdf.cell(w_mon, h_tot, "Soles", border=1, align="C", fill=True)
    pdf.cell(w_und + w_met + w_vu + w_vp, h_tot, "", border=1, align="C", fill=True)
    pdf.cell(w_sub, h_tot, f"S/ {payload['presupuesto_total']:,.2f}", border=1, align="R", fill=True)
    pdf.cell(w_mix, h_tot, tot_mix_str, border=1, align="C", fill=True)

    # Fila Dólares (Col C vacía, Col D = Dólares, Col I = USD) en tinta suave del Estudio
    pdf.set_xy(x_meta, y_tot + h_tot)
    pdf.set_fill_color(s_r, s_g, s_b)
    pdf.set_text_color(38, 35, 32)
    pdf.set_font("Helvetica", "B", 8.0)
    pdf.cell(w_desc, h_tot, "", border=1, align="L", fill=True)
    pdf.cell(w_mon, h_tot, safe_pdf_str("Dólares"), border=1, align="C", fill=True)
    pdf.cell(w_und + w_met + w_vu + w_vp, h_tot, "", border=1, align="C", fill=True)
    pdf.cell(w_sub, h_tot, f"$ {payload['presupuesto_dolares']:,.2f}", border=1, align="R", fill=True)
    pdf.cell(w_mix, h_tot, "", border=1, align="C", fill=True)

    notas_pdf = [str(n).strip() for n in payload.get("notas_presupuesto", []) if str(n or "").strip()]
    if notas_pdf:
        w_total_table = sum(widths_all)
        y_n = y_tot + h_tot * 2.0 + 4.0
        if y_n + 14.0 > page_bottom:
            pdf.add_page()
            y_n = 12.0
        pdf.set_xy(margin_x, y_n)
        pdf.set_fill_color(s_r, s_g, s_b)
        pdf.set_text_color(38, 35, 32)
        pdf.set_draw_color(208, 201, 189)
        pdf.set_font("Helvetica", "B", 8.0)
        pdf.cell(w_total_table, 6.0, safe_pdf_str("  NOTAS Y CONDICIONES DEL PRESUPUESTO:"), border=1, align="L", fill=True)
        pdf.set_xy(margin_x, y_n + 6.0)
        pdf.set_font("Helvetica", "", 7.8)
        for txt_n in notas_pdf:
            n_lines = _wrap_lines(safe_pdf_str(f"- {txt_n}"), w_total_table - 5.0)
            h_n = max(5.2, len(n_lines) * 4.0 + 1.4)
            if pdf.get_y() + h_n > page_bottom:
                pdf.add_page()
                pdf.set_y(12.0)
            y_cur_n = pdf.get_y()
            pdf.set_fill_color(255, 255, 255)
            pdf.rect(margin_x, y_cur_n, w_total_table, h_n, style="DF")
            pdf.set_xy(margin_x + 2.5, y_cur_n + 0.7)
            pdf.multi_cell(w_total_table - 5.0, 4.0, "\n".join(n_lines), border=0, align="L")
            pdf.set_xy(margin_x, y_cur_n + h_n)

    return bytes(pdf.output())


# ==========================================
# 3. LECTOR E INTERPRETADOR INTELIGENTE DE PRESUPUESTO EXTERNO
# ==========================================

def _clean_cell_str(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    if s.lower() in ["nan", "none", "null", "<na>"]:
        return ""
    if s.startswith("#") and any(err in s.upper() for err in ["#DIV/0", "#VALUE", "#REF", "#NAME", "#N/A", "#NUM"]):
        return ""
    return s


def _parse_number_or_pct(val, default=0.0):
    s = _clean_cell_str(val)
    if not s or s in ["-%", "-", "—"]:
        return default, False

    is_pct = "%" in s
    s_clean = re.sub(r"[S/\$\s%USDsolesdólares]", "", s, flags=re.IGNORECASE).strip()
    if not s_clean or s_clean in ["-", "."]:
        return default, is_pct

    num = safe_float(s_clean, default=default)
    if is_pct and abs(num) > 1.0:
        num = num / 100.0
    return num, is_pct


def _classify_item_code(raw_val) -> tuple:
    if raw_val is None or (isinstance(raw_val, float) and pd.isna(raw_val)):
        return None, None, None

    if isinstance(raw_val, int):
        if 1 <= raw_val <= 999:
            return "partida", str(raw_val), None
        return None, None, None

    if isinstance(raw_val, float):
        if raw_val <= 0 or raw_val >= 1000:
            return None, None, None
        if abs(raw_val - round(raw_val)) < 1e-6:
            return "partida", str(int(round(raw_val))), None
        else:
            p_code = str(int(raw_val))
            t_code = f"{raw_val:.2f}"
            return "tarea", p_code, t_code

    s = _clean_cell_str(raw_val)
    if not s:
        return None, None, None

    if re.match(r"^\d+,\d+$", s):
        s = s.replace(",", ".")

    m_part = re.match(r"^0*(\d+)\.?$", s)
    if m_part:
        return "partida", m_part.group(1), None

    m_task = re.match(r"^0*(\d+)\.(\d+(?:\.\d+)?)$", s)
    if m_task:
        p_code = m_task.group(1)
        sub_part = m_task.group(2)
        if len(sub_part) == 1:
            sub_part = f"0{sub_part}"
        return "tarea", p_code, f"{p_code}.{sub_part}"

    return None, None, None


_UNIDADES_PDF_VALIDAS = {
    "glb", "global", "und", "u", "unid", "unidad", "m", "m2", "m²", "m3", "m³",
    "ml", "kg", "pto", "ptos", "pza", "juego", "jgo", "paq", "rollo", "bolsa",
    "est", "mes", "dia", "día", "dias", "días", "hr", "hrs", "lt", "l", "gln",
    "caja", "pl", "p2",
}


def _parsear_cola_numerica_linea_pdf(texto: str) -> dict:
    """Extrae desde la derecha moneda, unidad, metrado, valor unitario y valor parcial de una línea PDF."""
    rest = re.sub(r"\s+", " ", safe_str(texto)).strip()
    mix_str = ""
    m_mix = re.search(r"\s+(\d+(?:[.,]\d+)?%)\s*$", rest)
    if m_mix:
        mix_str = m_mix.group(1)
        rest = rest[:m_mix.start()].strip()

    nums_rev = []
    moneda_detectada = ""
    re_num_tail = re.compile(
        r"(?:^|\s)(?P<curr>S/\.?|US\$|USD|PEN|\$)?\s*(?P<num>\d{1,3}(?:[.,]\d{3})*(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\s*$",
        flags=re.IGNORECASE,
    )
    for _ in range(4):
        m_n = re_num_tail.search(rest)
        if not m_n:
            break
        curr_tok = safe_str(m_n.group("curr")).strip().upper()
        num_tok = safe_str(m_n.group("num")).strip()
        if curr_tok:
            if any(k in curr_tok for k in ["$", "USD"]):
                moneda_detectada = "Dólares"
            elif not moneda_detectada:
                moneda_detectada = "Soles"
        val_f, _ = _parse_number_or_pct(num_tok, 0.0)
        nums_rev.append((val_f, bool(curr_tok)))
        rest = rest[:m_n.start()].strip()
        if len(nums_rev) >= 3:
            break

    nums = list(reversed(nums_rev))
    unidad = ""
    for _ in range(2):
        toks = rest.rsplit(" ", 1)
        if len(toks) < 2:
            break
        last_w = toks[1].strip().rstrip(".").lower()
        if not unidad and last_w in _UNIDADES_PDF_VALIDAS:
            unidad = toks[1].strip().rstrip(".")
            rest = toks[0].strip()
            continue
        if last_w in ("soles", "pen", "s/", "s/.", "dólares", "dolares", "usd", "us$", "$"):
            moneda_detectada = "Dólares" if any(k in last_w for k in ["dolar", "dólar", "usd", "$"]) else "Soles"
            rest = toks[0].strip()
            continue
        break

    met = ""
    vu = ""
    vp = ""
    vals = [v for v, _ in nums]
    if len(vals) >= 3:
        met, vu, vp = vals[-3], vals[-2], vals[-1]
    elif len(vals) == 2:
        v1, v2 = vals[0], vals[1]
        if abs(v1 - v2) < 1e-6 or nums[0][1]:
            met, vu, vp = 1.0, v1, v2
        else:
            met = v1 if v1 > 0 else 1.0
            vp = v2
            vu = round(v2 / met, 2) if met > 0 else v2
    elif len(vals) == 1:
        met, vu, vp = 1.0, vals[0], vals[0]

    return {
        "descripcion": rest.strip(),
        "moneda": moneda_detectada or "Soles",
        "unidad": unidad or "glb",
        "metrado": met,
        "valor_unitario": vu,
        "valor_parcial": vp,
        "mix": mix_str,
        "tiene_montos": bool(vals),
    }


def _parsear_texto_presupuesto_pdf(texto_completo: str) -> tuple[list, int]:
    """Convierte texto extraído de un PDF de presupuesto a filas tabulares compatibles con COTA."""
    if not texto_completo or not texto_completo.strip():
        return [], 0

    meta_rows = []
    body_rows = []
    footer_rows = []
    in_footer = False
    n_tareas = 0

    raw_lines = [ln.strip() for ln in texto_completo.splitlines() if ln and ln.strip()]
    for ln in raw_lines:
        ln_norm = re.sub(r"\s+", " ", ln).strip()
        ln_low = ln_norm.lower()

        # Ignorar cabeceras de tabla repetidas y numeración de página
        if re.match(r"^p[aá]gina\s+\d+", ln_low):
            continue
        if ("descrip" in ln_low and any(k in ln_low for k in ["unidad", "metrado", "unitario", "parcial", "moneda"])):
            continue
        if ln_low.startswith("notas") and ("presupuesto" in ln_low or "condiciones" in ln_low or in_footer):
            if in_footer:
                break
            continue

        # Metadatos del encabezado (Proyecto, Cliente, Fecha, TC)
        if not body_rows:
            m_proy = re.match(r"^proyecto\s*:\s*(.+)$", ln_norm, flags=re.IGNORECASE)
            if m_proy:
                val_p = re.split(r"\s+(?:fecha|tc)\s*:", m_proy.group(1), flags=re.IGNORECASE)[0].strip()
                if val_p:
                    meta_rows.append(["", "Proyecto:", val_p])
            m_cli = re.match(r"^cliente\s*:\s*(.+)$", ln_norm, flags=re.IGNORECASE)
            if m_cli:
                val_c = re.split(r"\s+(?:fecha|tc)\s*:", m_cli.group(1), flags=re.IGNORECASE)[0].strip()
                if val_c:
                    meta_rows.append(["", "Cliente:", val_c])
            m_tc = re.search(r"(?:^|\s)(?:t\.?c\.?|tipo\s+de\s+cambio)\s*:\s*(?:S/\.?\s*)?(\d+(?:[.,]\d+)?)", ln_norm, flags=re.IGNORECASE)
            if m_tc:
                meta_rows.append(["", "TC:", m_tc.group(1)])
            if m_proy or m_cli or re.match(r"^(?:fecha|t\.?c\.?|tipo\s+de\s+cambio)\s*:", ln_norm, flags=re.IGNORECASE):
                continue

        # Filas de cierre / totales
        es_footer_kw = (
            any(
                kw in ln_low
                for kw in [
                    "sub total (casco)", "subtotal (casco)", "sub total casco",
                    "gastos generales", "gestión y supervisión", "gestion y supervision",
                    "supervisión de obra", "supervision de obra", "utilidades", "utilidad",
                    "total presupuesto", "total general",
                ]
            )
            or re.match(r"^(?:sub\s*total|igv|total)\b", ln_low) is not None
        )
        if es_footer_kw:
            in_footer = True
            m_pct = re.search(r"(\d+(?:[.,]\d+)?)\s*%", ln_norm)
            pct_str = f"{m_pct.group(1)}%" if m_pct else ""
            # Extraer el último monto numérico (sin %) de la línea
            ln_sin_pct = re.sub(r"\d+(?:[.,]\d+)?\s*%", "", ln_norm)
            montos = re.findall(r"(?:S/\.?|US\$|USD|\$)?\s*(\d{1,3}(?:[.,]\d{3})*(?:[.,]\d+)?|\d+(?:[.,]\d+)?)", ln_sin_pct)
            monto_str = montos[-1] if montos else ""
            etiqueta = "SUB TOTAL (Casco)"
            if "gastos generales" in ln_low:
                etiqueta = "Gastos generales"
            elif any(k in ln_low for k in ["gestión", "gestion", "supervisión", "supervision", "utilidad"]):
                etiqueta = "Gestión y supervisión de obras"
            elif ln_low.startswith("igv") or " igv" in ln_low:
                etiqueta = "IGV"
            elif re.match(r"^total\b", ln_low) or "total presupuesto" in ln_low or "total general" in ln_low:
                etiqueta = "TOTAL"
            mon_f = "Dólares" if any(k in ln_low for k in ["dólar", "dolar", "usd", "us$"]) else "Soles"
            footer_rows.append(["", "", etiqueta, mon_f, "", pct_str, "", monto_str, monto_str, ""])
            continue

        if in_footer:
            continue

        # Fila de Tarea con código numérico (ej. 1.01, 01.02, 2.01.1)
        m_task = re.match(r"^0*(\d+\.\d+(?:\.\d+)?)\.?\s+(.+)$", ln_norm)
        if m_task:
            cod_t = m_task.group(1)
            cola = _parsear_cola_numerica_linea_pdf(m_task.group(2))
            body_rows.append([
                "",
                cod_t,
                cola["descripcion"],
                cola["moneda"],
                cola["unidad"],
                cola["metrado"],
                cola["valor_unitario"],
                cola["valor_parcial"],
                "",
                cola["mix"],
            ])
            n_tareas += 1
            continue

        # Fila de Partida principal (ej. "1  OBRAS CIVILES  S/ 6,000.00  30.0%" o "01. OBRAS CIVILES")
        m_part = re.match(r"^0*(\d{1,2})\.?\s+([A-Za-zÁÉÍÓÚÑáéíóúñ].+)$", ln_norm)
        if m_part:
            p_cod = m_part.group(1)
            cola_p = _parsear_cola_numerica_linea_pdf(m_part.group(2))
            sub_p = cola_p["valor_parcial"] if cola_p["tiene_montos"] else ""
            body_rows.append([
                "",
                p_cod,
                cola_p["descripcion"] or m_part.group(2).strip(),
                "",
                "",
                "",
                "",
                "",
                sub_p,
                cola_p["mix"],
            ])
            continue

        # Continuación de línea de la tarea/partida anterior (descripción multilínea o montos en la línea siguiente)
        if body_rows:
            prev = body_rows[-1]
            prev_is_task = "." in safe_str(prev[1])
            cola_c = _parsear_cola_numerica_linea_pdf(ln_norm)
            if prev_is_task and cola_c["tiene_montos"] and prev[6] == "" and prev[7] == "":
                if cola_c["descripcion"]:
                    prev[2] = f"{prev[2]} {cola_c['descripcion']}".strip()
                prev[3] = cola_c["moneda"]
                prev[4] = cola_c["unidad"]
                prev[5] = cola_c["metrado"]
                prev[6] = cola_c["valor_unitario"]
                prev[7] = cola_c["valor_parcial"]
            elif not cola_c["tiene_montos"] and len(ln_norm) <= 180 and not re.match(r"^(?:pág|pag|tel|ruc|www\.|http)", ln_low):
                prev[2] = f"{prev[2]} {ln_norm}".strip()

    if n_tareas == 0:
        return [], 0

    header_row = ["", "Ítem", "Descripción", "Moneda", "Unidad", "Metrado", "Valor Unitario", "Valor Parcial", "Sub Total (S/.)", "Mix"]
    return meta_rows + [header_row] + body_rows + footer_rows, n_tareas


def _extraer_filas_presupuesto_desde_pdf_bytes(raw_bytes: bytes) -> list:
    """Extrae texto tabular de un archivo PDF (.pdf) usando pypdf para importarlo al presupuesto."""
    try:
        from pypdf import PdfReader
    except Exception:
        return []

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception:
        return []

    layout_chunks = []
    plain_chunks = []
    for page in reader.pages:
        try:
            txt_l = page.extract_text(extraction_mode="layout") or ""
        except TypeError:
            txt_l = ""
        except Exception:
            txt_l = ""
        if txt_l:
            layout_chunks.append(txt_l)
        try:
            txt_p = page.extract_text() or ""
        except Exception:
            txt_p = ""
        if txt_p:
            plain_chunks.append(txt_p)

    text_layout = "\n".join(layout_chunks)
    text_plain = "\n".join(plain_chunks)

    rows_l, nt_l = _parsear_texto_presupuesto_pdf(text_layout)
    rows_p, nt_p = _parsear_texto_presupuesto_pdf(text_plain)
    if nt_l > 0 or nt_p > 0:
        return rows_l if nt_l >= nt_p else rows_p

    # Fallback genérico para PDFs con tablas sin códigos numéricos (1.01) usando columnas por espacios múltiples
    best_txt = text_layout if text_layout.strip() else text_plain
    if not best_txt.strip():
        return []
    fallback_rows = []
    for ln in best_txt.splitlines():
        s_ln = ln.strip()
        if not s_ln:
            continue
        cols = [c.strip() for c in re.split(r"\s{2,}|\t+", s_ln) if c.strip()]
        if len(cols) >= 2:
            fallback_rows.append([""] + cols)
    return fallback_rows


def _rows_from_input(file_or_df) -> list:
    if isinstance(file_or_df, pd.DataFrame):
        return file_or_df.values.tolist()

    raw_bytes = None
    filename = ""

    if hasattr(file_or_df, "getvalue"):
        raw_bytes = file_or_df.getvalue()
        filename = getattr(file_or_df, "name", "").lower()
    elif hasattr(file_or_df, "read"):
        raw_bytes = file_or_df.read()
        if hasattr(file_or_df, "seek"):
            file_or_df.seek(0)
        filename = getattr(file_or_df, "name", "").lower()
    elif isinstance(file_or_df, (bytes, bytearray)):
        raw_bytes = bytes(file_or_df)
    elif isinstance(file_or_df, str):
        s_in = file_or_df.strip()
        if "\n" in s_in or "|" in s_in or "\t" in s_in or ("," in s_in and not s_in.lower().endswith((".xlsx", ".xls", ".csv", ".pdf"))):
            # Soportar tablas Markdown de Gemini Spark (| col1 | col2 | ...)
            lines_md = [ln.strip() for ln in s_in.splitlines() if ln.strip()]
            pipe_lines = [ln for ln in lines_md if "|" in ln]
            if len(pipe_lines) >= 2:
                md_rows = []
                for ln in pipe_lines:
                    # Ignorar separadores markdown como |---|---|
                    if re.match(r"^\|?[\s\-\:\|]+\|?$", ln):
                        continue
                    parts = [p.strip() for p in ln.strip("|").split("|")]
                    md_rows.append([""] + parts)  # Offset col 0 vacía para compatibilidad con col 1..N
                if md_rows:
                    return md_rows
            if "\t" in s_in:
                df_tsv = pd.read_csv(io.StringIO(s_in), sep="\t", header=None, dtype=object)
                return df_tsv.values.tolist()
            df_csv = pd.read_csv(io.StringIO(s_in), header=None, dtype=object)
            return df_csv.values.tolist()
        else:
            filename = s_in.lower()
            with open(file_or_df, "rb") as f:
                raw_bytes = f.read()

    if raw_bytes is None:
        return []
    if isinstance(raw_bytes, str):
        raw_bytes = raw_bytes.encode("utf-8")

    if filename.endswith(".pdf") or raw_bytes[:4] == b"%PDF":
        return _extraer_filas_presupuesto_desde_pdf_bytes(raw_bytes)

    if filename.endswith((".xlsx", ".xlsm")) or raw_bytes[:4] == b"PK\x03\x04":
        wb_val = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
        wb_f = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=False)
        sheet_name = wb_val.sheetnames[0]
        for sn in wb_val.sheetnames:
            if "presupuesto" in sn.lower() or "cotiz" in sn.lower():
                sheet_name = sn
                break
        ws_v = wb_val[sheet_name]
        ws_f = wb_f[sheet_name]

        rows = []
        for r_idx in range(1, ws_v.max_row + 1):
            row_vals = []
            for c_idx in range(1, ws_v.max_column + 1):
                v = ws_v.cell(r_idx, c_idx).value
                f_val = ws_f.cell(r_idx, c_idx).value
                if v is None and f_val is not None and not str(f_val).startswith("="):
                    v = f_val
                row_vals.append(v)
            rows.append(row_vals)
        return rows

    for enc in ["utf-8-sig", "utf-8", "latin-1", "cp1252"]:
        try:
            text = raw_bytes.decode(enc)
            df_csv = pd.read_csv(io.StringIO(text), header=None, dtype=object)
            return df_csv.values.tolist()
        except Exception:
            continue

    return []


def parsear_cotizacion_venti(file_or_df) -> dict:
    """
    Lee e interpreta un archivo Excel (.xlsx) o CSV con el formato de presupuesto de COTA.
    """
    rows = _rows_from_input(file_or_df)

    resultado = {
        "proyecto": "",
        "cliente": "",
        "fecha": "",
        "tc": 3.42,
        "partidas": [],
        "subtotal_casco": 0.0,
        "gg_pct": 0.0,
        "gg_monto": 0.0,
        "utilidades_pct": 0.0,
        "utilidades_monto": 0.0,
        "igv_pct": 0.0,
        "igv_monto": 0.0,
        "presupuesto_total": 0.0,
        "presupuesto_dolares": 0.0,
    }

    if not rows:
        return resultado

    header_row_idx = None
    col_map = {
        "codigo": 1,
        "descripcion": 2,
        "moneda": 3,
        "unidad": 4,
        "metrado": 5,
        "valor_unitario": 6,
        "valor_parcial": 7,
        "subtotal": 8,
        "mix": 9,
    }

    for r_i, row in enumerate(rows[:25]):
        row_strs = [_clean_cell_str(c).lower() for c in row]
        has_desc = any("descrip" in s for s in row_strs)
        has_mon_or_und = any(("moneda" in s or "unidad" in s or "metrado" in s) for s in row_strs)
        if has_desc and has_mon_or_und:
            header_row_idx = r_i
            for c_i, s in enumerate(row_strs):
                if "descrip" in s:
                    col_map["descripcion"] = c_i
                    if c_i > 0:
                        col_map["codigo"] = c_i - 1
                elif "moneda" in s:
                    col_map["moneda"] = c_i
                elif "unidad" in s:
                    col_map["unidad"] = c_i
                elif "metrado" in s or "cant" in s:
                    col_map["metrado"] = c_i
                elif "unitario" in s:
                    col_map["valor_unitario"] = c_i
                elif "parcial" in s:
                    col_map["valor_parcial"] = c_i
                elif "sub total" in s or "subtotal" in s:
                    col_map["subtotal"] = c_i
                elif "mix" in s:
                    col_map["mix"] = c_i
            break

    if header_row_idx is None:
        header_row_idx = 4

    for r_i in range(0, min(header_row_idx + 1, len(rows))):
        row = rows[r_i]
        for c_i, cell in enumerate(row):
            s = _clean_cell_str(cell)
            if not s:
                continue
            s_low = s.lower()

            if s_low.startswith("proyecto") and not resultado["proyecto"]:
                inline_val = re.sub(r"^proyecto\s*:?\s*", "", s, flags=re.IGNORECASE).strip()
                if inline_val:
                    resultado["proyecto"] = inline_val
                else:
                    for next_c in range(c_i + 1, len(row)):
                        cand = _clean_cell_str(row[next_c])
                        if not cand:
                            continue
                        if re.match(r"^\d{4}-\d{2}-\d{2}", cand) or re.match(r"^\d{2}/\d{2}/\d{4}", cand):
                            resultado["fecha"] = cand.split(" ")[0]
                        elif (
                            not cand.lower().startswith("tc")
                            and not cand.lower().startswith("fecha")
                            and not resultado["proyecto"]
                        ):
                            resultado["proyecto"] = cand

            if re.match(r"^\d{4}-\d{2}-\d{2}", s) or re.match(r"^\d{2}/\d{2}/\d{4}", s):
                if not resultado["fecha"]:
                    resultado["fecha"] = s.split(" ")[0]

            if s_low.startswith("cliente") and not resultado["cliente"]:
                inline_cli = re.sub(r"^cliente\s*:?\s*", "", s, flags=re.IGNORECASE).strip()
                if inline_cli:
                    resultado["cliente"] = inline_cli
                else:
                    for next_c in range(c_i + 1, len(row)):
                        cand = _clean_cell_str(row[next_c])
                        if not cand:
                            continue
                        if cand.lower().startswith("tc"):
                            break
                        if not resultado["cliente"]:
                            resultado["cliente"] = cand
                            break

            if s_low in ["tc", "tc:", "t.c.", "t.c:", "tipo de cambio", "tipo de cambio:"]:
                for next_c in range(c_i + 1, len(row)):
                    tc_val, _ = _parse_number_or_pct(row[next_c], default=0.0)
                    if tc_val > 0:
                        resultado["tc"] = tc_val
                        break

    tc = resultado["tc"] if resultado["tc"] > 0 else 3.42

    partidas_dict = {}
    partidas_order = []
    in_footer = False

    raw_subtotal_casco = 0.0
    raw_gg_factor_or_val = None
    raw_gg_is_pct = False
    raw_gg_amount = 0.0

    raw_util_factor_or_val = None
    raw_util_is_pct = False
    raw_util_amount = 0.0

    raw_igv_factor_or_val = None
    raw_igv_is_pct = False
    raw_igv_amount = 0.0

    raw_total_soles = 0.0

    def _get_col(row_list, key):
        idx = col_map.get(key)
        if idx is not None and 0 <= idx < len(row_list):
            return row_list[idx]
        return None

    for r_i in range(header_row_idx + 1, len(rows)):
        row = rows[r_i]
        if not any(_clean_cell_str(x) for x in row):
            continue

        row_joined = " ".join(_clean_cell_str(x) for x in row).lower()
        if "numeros de cuenta" in row_joined or "números de cuenta" in row_joined:
            break
        if "adelanto 1" in row_joined and "semana 1" in row_joined:
            break
        if "trabajos contratistas" in row_joined:
            break

        raw_code = _get_col(row, "codigo")
        desc = _clean_cell_str(_get_col(row, "descripcion"))
        moneda = _clean_cell_str(_get_col(row, "moneda")) or "Soles"
        unidad = _clean_cell_str(_get_col(row, "unidad")) or "glb"

        desc_low = desc.lower()

        if any(
            kw in desc_low
            for kw in [
                "sub total",
                "subtotal",
                "gastos generales",
                "gestión y supervisión",
                "gestion y supervision",
                "supervisión de obra",
                "supervision de obra",
                "utilidad",
                "honorario",
                "igv",
                "total (usd)",
            ]
        ) or desc_low == "total":
            in_footer = True
            val_met, met_is_pct = _parse_number_or_pct(_get_col(row, "metrado"), 0.0)
            val_vu, vu_is_pct = _parse_number_or_pct(_get_col(row, "valor_unitario"), 0.0)
            val_vp, _ = _parse_number_or_pct(_get_col(row, "valor_parcial"), 0.0)
            val_st, _ = _parse_number_or_pct(_get_col(row, "subtotal"), 0.0)

            best_amount = val_st if val_st > 0 else val_vp
            factor_cand = val_met if val_met > 0 else val_vu
            is_pct_cand = met_is_pct or vu_is_pct or (0 < factor_cand <= 1.0)

            if "sub total" in desc_low or "subtotal" in desc_low:
                if raw_subtotal_casco == 0.0 and best_amount > 0:
                    raw_subtotal_casco = best_amount
            elif "gastos generales" in desc_low:
                if best_amount > 0:
                    raw_gg_amount = best_amount
                if factor_cand > 0:
                    raw_gg_factor_or_val = factor_cand
                    raw_gg_is_pct = is_pct_cand
            elif any(k in desc_low for k in ["gestión", "gestion", "supervisión", "supervision", "utilidad", "honorario"]):
                if best_amount > 0:
                    raw_util_amount = best_amount
                if factor_cand > 0:
                    raw_util_factor_or_val = factor_cand
                    raw_util_is_pct = is_pct_cand
            elif desc_low == "igv" or desc_low.startswith("igv "):
                if best_amount > 0:
                    raw_igv_amount = best_amount
                if factor_cand > 0:
                    raw_igv_factor_or_val = factor_cand
                    raw_igv_is_pct = is_pct_cand
            elif desc_low == "total" and not any(d in moneda.lower() for d in ["dolar", "dólar", "usd"]):
                if raw_total_soles == 0.0 and best_amount > 0:
                    raw_total_soles = best_amount
            continue

        if in_footer:
            continue

        item_type, p_code, t_code = _classify_item_code(raw_code)

        if item_type == "partida":
            st_val, _ = _parse_number_or_pct(_get_col(row, "subtotal"), 0.0)
            vp_val, _ = _parse_number_or_pct(_get_col(row, "valor_parcial"), 0.0)
            sub_directo = st_val if st_val > 0 else vp_val

            if p_code not in partidas_dict:
                partidas_dict[p_code] = {
                    "codigo": p_code,
                    "nombre": desc,
                    "subtotal_celda": sub_directo,
                    "tareas": [],
                }
                partidas_order.append(p_code)
            else:
                if desc and not partidas_dict[p_code]["nombre"]:
                    partidas_dict[p_code]["nombre"] = desc
                if sub_directo > 0:
                    partidas_dict[p_code]["subtotal_celda"] = sub_directo

        elif item_type == "tarea":
            if p_code not in partidas_dict:
                partidas_dict[p_code] = {
                    "codigo": p_code,
                    "nombre": "",
                    "subtotal_celda": 0.0,
                    "tareas": [],
                }
                partidas_order.append(p_code)

            met_val, _ = _parse_number_or_pct(_get_col(row, "metrado"), 0.0)
            vu_val, _ = _parse_number_or_pct(_get_col(row, "valor_unitario"), 0.0)
            vp_val, _ = _parse_number_or_pct(_get_col(row, "valor_parcial"), 0.0)
            st_val, _ = _parse_number_or_pct(_get_col(row, "subtotal"), 0.0)

            has_content = bool(desc) or vu_val > 0 or vp_val > 0 or st_val > 0
            if not has_content:
                continue

            if met_val <= 0:
                met_val = 1.0

            if vp_val > 0:
                parcial_calc = vp_val
            elif vu_val > 0:
                parcial_calc = round(met_val * vu_val, 2)
            elif st_val > 0:
                parcial_calc = st_val
            else:
                parcial_calc = 0.0

            if vu_val <= 0 and parcial_calc > 0 and met_val > 0:
                vu_val = round(parcial_calc / met_val, 2)

            es_dolares = any(d in moneda.lower() for d in ["dolar", "dólar", "usd", "$"])
            factor_moneda = tc if es_dolares else 1.0
            presupuesto_soles = round(parcial_calc * factor_moneda, 2)
            vu_soles = round(vu_val * factor_moneda, 2)

            partidas_dict[p_code]["tareas"].append({
                "codigo": t_code,
                "descripcion": desc if desc else f"Tarea {t_code}",
                "moneda": moneda,
                "unidad": unidad,
                "metrado": met_val,
                "valor_unitario": vu_val,
                "valor_unitario_soles": vu_soles,
                "valor_parcial": parcial_calc,
                "presupuesto_soles": presupuesto_soles,
            })

    partidas_final = []
    suma_partidas = 0.0

    for p_code in partidas_order:
        p_info = partidas_dict[p_code]
        suma_tareas = round(sum(t["presupuesto_soles"] for t in p_info["tareas"]), 2)
        monto_pactado = suma_tareas if suma_tareas > 0 else round(p_info["subtotal_celda"], 2)

        nombre_base = p_info["nombre"].strip()
        if not nombre_base:
            nombre_base = f"Partida {p_code}"

        p_num_fmt = f"{int(p_code):02d}" if p_code.isdigit() else p_code
        if re.match(r"^\d+[\.\-\s]", nombre_base):
            nombre_completo = nombre_base
        else:
            nombre_completo = f"{p_num_fmt}. {nombre_base}"

        partidas_final.append({
            "codigo": p_code,
            "nombre": nombre_base,
            "nombre_completo": nombre_completo,
            "monto_pactado": monto_pactado,
            "mix_pct": 0.0,
            "tareas": p_info["tareas"],
        })
        suma_partidas += monto_pactado

    subtotal_casco = round(suma_partidas if suma_partidas > 0 else raw_subtotal_casco, 2)
    resultado["subtotal_casco"] = subtotal_casco

    for p_item in partidas_final:
        if subtotal_casco > 0:
            p_item["mix_pct"] = round((p_item["monto_pactado"] / subtotal_casco) * 100.0, 2)
    resultado["partidas"] = partidas_final

    if raw_gg_amount > 0:
        gg_monto = redondear_arriba_10(raw_gg_amount)
        gg_pct = round((raw_gg_factor_or_val * 100.0) if (raw_gg_factor_or_val and raw_gg_is_pct) else ((gg_monto / subtotal_casco * 100.0) if subtotal_casco > 0 else 0.0), 2)
    elif raw_gg_factor_or_val is not None and raw_gg_factor_or_val > 0:
        if raw_gg_is_pct:
            gg_pct = round(raw_gg_factor_or_val * 100.0, 2)
            gg_monto = redondear_arriba_10(subtotal_casco * raw_gg_factor_or_val)
        else:
            gg_monto = redondear_arriba_10(raw_gg_factor_or_val)
            gg_pct = round((gg_monto / subtotal_casco * 100.0) if subtotal_casco > 0 else 0.0, 2)
    else:
        gg_pct = 0.0
        gg_monto = 0.0

    resultado["gg_pct"] = gg_pct
    resultado["gg_monto"] = gg_monto

    if raw_util_amount > 0:
        util_monto = redondear_arriba_100(raw_util_amount)
        util_pct = round((raw_util_factor_or_val * 100.0) if (raw_util_factor_or_val and raw_util_is_pct) else ((util_monto / subtotal_casco * 100.0) if subtotal_casco > 0 else 0.0), 2)
    elif raw_util_factor_or_val is not None and raw_util_factor_or_val > 0:
        if raw_util_is_pct:
            util_pct = round(raw_util_factor_or_val * 100.0, 2)
            util_monto = redondear_arriba_100(subtotal_casco * raw_util_factor_or_val)
        else:
            util_monto = redondear_arriba_100(raw_util_factor_or_val)
            util_pct = round((util_monto / subtotal_casco * 100.0) if subtotal_casco > 0 else 0.0, 2)
    else:
        util_pct = 0.0
        util_monto = 0.0

    resultado["utilidades_pct"] = util_pct
    resultado["utilidades_monto"] = util_monto

    base_imponible = subtotal_casco + gg_monto + util_monto
    if raw_igv_amount > 0:
        igv_monto = round(raw_igv_amount, 2)
        igv_pct = round((raw_igv_factor_or_val * 100.0) if (raw_igv_factor_or_val and raw_igv_is_pct) else ((igv_monto / base_imponible * 100.0) if base_imponible > 0 else 0.0), 2)
    elif raw_igv_factor_or_val is not None and raw_igv_factor_or_val > 0:
        if raw_igv_is_pct:
            igv_pct = round(raw_igv_factor_or_val * 100.0, 2)
            igv_monto = round(base_imponible * raw_igv_factor_or_val, 2)
        else:
            igv_monto = round(raw_igv_factor_or_val, 2)
            igv_pct = round((igv_monto / base_imponible * 100.0) if base_imponible > 0 else 0.0, 2)
    else:
        igv_pct = 0.0
        igv_monto = 0.0

    resultado["igv_pct"] = igv_pct
    resultado["igv_monto"] = igv_monto

    total_calc = round(subtotal_casco + gg_monto + util_monto + igv_monto, 2)
    presupuesto_total = total_calc if total_calc > 0 else round(raw_total_soles, 2)
    resultado["presupuesto_total"] = presupuesto_total
    resultado["presupuesto_dolares"] = round(presupuesto_total / tc, 2) if tc > 0 else 0.0

    # Si el parser estándar no encontró tareas (ej. tabla flexible de Gemini Spark / Excel con columnas Partida, Tarea, Metraje, P.U.), usar parser flexible
    total_tareas_std = sum(len(p.get("tareas", [])) for p in resultado.get("partidas", []))
    if total_tareas_std == 0 and subtotal_casco == 0.0:
        flex_res = parsear_presupuesto_flexible(rows, tc_default=tc)
        if flex_res and (flex_res.get("partidas") or flex_res.get("subtotal_casco", 0.0) > 0):
            return flex_res

    return resultado


def parsear_presupuesto_flexible(rows_or_input, tc_default: float = 3.42) -> dict:
    """
    Parser flexible para importar presupuestos generados en Gemini Spark, Excel o CSV
    que contengan columnas equivalentes a Partida, Ítem, Tarea/Sub-partida/Descripción,
    Unidad, Metrado/Metraje/Cantidad, Valor Unitario/P.U., Valor Parcial/Subtotal,
    Moneda, Especialidad y Contratista.
    """
    rows = rows_or_input if isinstance(rows_or_input, list) else _rows_from_input(rows_or_input)
    resultado = {
        "proyecto": "",
        "cliente": "",
        "fecha": "",
        "tc": tc_default,
        "partidas": [],
        "subtotal_casco": 0.0,
        "gg_pct": 2.0,
        "gg_monto": 0.0,
        "utilidades_pct": 15.0,
        "utilidades_monto": 0.0,
        "igv_pct": 0.0,
        "igv_monto": 0.0,
        "presupuesto_total": 0.0,
        "presupuesto_dolares": 0.0,
    }
    if not rows:
        return resultado

    header_idx = None
    cmap = {}
    for r_i, row in enumerate(rows[:25]):
        r_low = [_clean_cell_str(c).lower() for c in row]
        score = sum(
            1
            for s in r_low
            if any(
                k in s
                for k in [
                    "partida", "categor", "capítulo", "capitulo", "item", "ítem", "cod", "cód",
                    "tarea", "subpartida", "sub-partida", "descrip", "actividad",
                    "unidad", "und", "u.m", "metrado", "metraje", "cant",
                    "unitario", "p.u", "precio", "costo", "parcial", "total", "importe",
                ]
            )
        )
        if score >= 2:
            header_idx = r_i
            for c_i, s in enumerate(r_low):
                if not s:
                    continue
                if any(k in s for k in ["subpartida", "sub-partida", "tarea", "descrip", "actividad", "concepto"]) and "descripcion" not in cmap:
                    cmap["descripcion"] = c_i
                elif any(k in s for k in ["partida", "categor", "capítulo", "capitulo", "fase"]) and "partida" not in cmap:
                    cmap["partida"] = c_i
                elif any(k in s for k in ["item", "ítem", "cod", "cód", "n°", "nro"]) and "codigo" not in cmap:
                    cmap["codigo"] = c_i
                elif any(k in s for k in ["moneda", "divisa"]) and "moneda" not in cmap:
                    cmap["moneda"] = c_i
                elif any(k in s for k in ["unidad", "und", "u.m", "medida"]) and "unidad" not in cmap:
                    cmap["unidad"] = c_i
                elif any(k in s for k in ["metrado", "metraje", "cantidad", "cant"]) and "metrado" not in cmap:
                    cmap["metrado"] = c_i
                elif any(k in s for k in ["unitario", "p.u", "pu", "precio unit", "v. unit", "v unit"]) and "valor_unitario" not in cmap:
                    cmap["valor_unitario"] = c_i
                elif any(k in s for k in ["parcial", "subtotal", "sub total", "importe", "total", "monto"]) and "valor_parcial" not in cmap:
                    cmap["valor_parcial"] = c_i
                elif "especialidad" in s and "especialidad" not in cmap:
                    cmap["especialidad"] = c_i
                elif any(k in s for k in ["contratista", "proveedor", "responsable"]) and "contratista" not in cmap:
                    cmap["contratista"] = c_i
            break

    if header_idx is None:
        return resultado

    # Si no hay columna "descripcion" pero sí "partida", usar "partida" como descripción jerárquica
    if "descripcion" not in cmap and "partida" in cmap:
        cmap["descripcion"] = cmap.pop("partida")

    def _cell(r, k):
        idx = cmap.get(k)
        return r[idx] if (idx is not None and 0 <= idx < len(r)) else None

    partidas_map = {}
    partidas_order = []
    current_p_code = "1"
    current_p_name = "Partida General"

    def _ensure_partida(p_key: str, p_nom: str):
        if p_key not in partidas_map:
            partidas_map[p_key] = {
                "codigo": str(len(partidas_order) + 1),
                "nombre": limpiar_nombre_partida(p_nom, len(partidas_order) + 1),
                "tareas": [],
            }
            partidas_order.append(p_key)

    for r_i in range(header_idx + 1, len(rows)):
        row = rows[r_i]
        if not any(_clean_cell_str(x) for x in row):
            continue

        raw_cod = _clean_cell_str(_cell(row, "codigo"))
        raw_part = _clean_cell_str(_cell(row, "partida"))
        raw_desc = _clean_cell_str(_cell(row, "descripcion"))
        raw_mon = _clean_cell_str(_cell(row, "moneda")) or "Soles"
        raw_und = _clean_cell_str(_cell(row, "unidad")) or "glb"
        raw_esp = _clean_cell_str(_cell(row, "especialidad")) or "Ninguna"
        raw_con = _clean_cell_str(_cell(row, "contratista"))

        met_v, _ = _parse_number_or_pct(_cell(row, "metrado"), 0.0)
        vu_v, _ = _parse_number_or_pct(_cell(row, "valor_unitario"), 0.0)
        vp_v, _ = _parse_number_or_pct(_cell(row, "valor_parcial"), 0.0)

        texto_comb = f"{raw_part} {raw_desc}".strip().lower()
        if any(
            kw in texto_comb
            for kw in [
                "sub total", "subtotal", "gastos generales", "gestión y supervisión",
                "gestion y supervision", "utilidad", "igv", "total general", "total presupuesto",
            ]
        ) or raw_desc.lower() == "total":
            if "gastos generales" in texto_comb and vp_v > 0:
                resultado["gg_monto"] = vp_v
            elif any(k in texto_comb for k in ["gestión", "gestion", "supervisión", "supervision", "utilidad"]) and vp_v > 0:
                resultado["utilidades_monto"] = vp_v
            elif "igv" in texto_comb and vp_v > 0:
                resultado["igv_monto"] = vp_v
                resultado["igv_pct"] = 18.0
            continue

        # Caso 1: Existe columna explícita de Partida en cada fila
        if raw_part and raw_desc:
            p_key = raw_part.upper()
            _ensure_partida(p_key, raw_part)
            current_p_code = p_key
        else:
            # Caso 2: Tabla jerárquica donde una fila sin metrado ni precio unitario es cabecera de Partida
            it_type, p_c, _ = _classify_item_code(raw_cod)
            es_cabecera_partida = (
                it_type == "partida"
                or (bool(raw_desc) and met_v == 0.0 and vu_v == 0.0 and (vp_v == 0.0 or not _clean_cell_str(_cell(row, "unidad"))))
            )
            if es_cabecera_partida and raw_desc:
                p_key = raw_desc.upper()
                _ensure_partida(p_key, raw_desc)
                current_p_code = p_key
                continue

        if not raw_desc and vu_v == 0.0 and vp_v == 0.0:
            continue

        _ensure_partida(current_p_code, current_p_name)
        p_obj = partidas_map[current_p_code]
        p_num_str = p_obj["codigo"]
        t_idx = len(p_obj["tareas"]) + 1
        t_code = f"{p_num_str}.{t_idx:02d}"

        if met_v <= 0:
            met_v = 1.0
        if vp_v > 0 and vu_v <= 0:
            vu_v = round(vp_v / met_v, 2)
        parcial_calc = round(met_v * vu_v, 2) if vu_v > 0 else round(vp_v, 2)

        es_usd = any(d in raw_mon.lower() for d in ["dolar", "dólar", "usd", "$"])
        factor_tc = tc_default if es_usd else 1.0
        ppto_soles = round(parcial_calc * factor_tc, 2)

        p_obj["tareas"].append({
            "codigo": t_code,
            "descripcion": extraer_descripcion_tarea(raw_desc, t_code) or f"Tarea {t_code}",
            "moneda": "Dólares" if es_usd else "Soles",
            "unidad": raw_und,
            "metrado": met_v,
            "valor_unitario": vu_v,
            "valor_unitario_soles": round(vu_v * factor_tc, 2),
            "valor_parcial": parcial_calc,
            "presupuesto_soles": ppto_soles,
            "especialidad": raw_esp,
            "contratista": raw_con,
        })

    partidas_final = []
    subtotal_casco = 0.0
    for idx_p, p_key in enumerate(partidas_order, start=1):
        p_obj = partidas_map[p_key]
        if not p_obj["tareas"]:
            continue
        p_code_str = str(idx_p)
        for idx_t, t_it in enumerate(p_obj["tareas"], start=1):
            t_it["codigo"] = f"{p_code_str}.{idx_t:02d}"
        monto_p = round(sum(t["presupuesto_soles"] for t in p_obj["tareas"]), 2)
        nom_limpio = limpiar_nombre_partida(p_obj["nombre"], idx_p)
        nom_comp = formatear_nombre_partida(idx_p, nom_limpio)
        partidas_final.append({
            "codigo": p_code_str,
            "nombre": nom_limpio,
            "nombre_completo": nom_comp,
            "monto_pactado": monto_p,
            "mix_pct": 0.0,
            "tareas": p_obj["tareas"],
        })
        subtotal_casco += monto_p

    subtotal_casco = round(subtotal_casco, 2)
    for p_it in partidas_final:
        p_it["mix_pct"] = round((p_it["monto_pactado"] / subtotal_casco) * 100.0, 2) if subtotal_casco > 0 else 0.0

    resultado["partidas"] = partidas_final
    resultado["subtotal_casco"] = subtotal_casco
    if resultado["gg_monto"] <= 0:
        calc_gg_flex = subtotal_casco * (resultado["gg_pct"] / 100.0)
        resultado["gg_monto"] = redondear_arriba_10(calc_gg_flex)
        resultado["gg_pct"] = round(float(resultado["gg_pct"]), 2)
    else:
        resultado["gg_monto"] = redondear_arriba_10(resultado["gg_monto"])
        resultado["gg_pct"] = round((resultado["gg_monto"] / subtotal_casco * 100.0) if subtotal_casco > 0 else 2.0, 2)

    if resultado["utilidades_monto"] <= 0:
        calc_util_flex = subtotal_casco * (resultado["utilidades_pct"] / 100.0)
        resultado["utilidades_monto"] = redondear_arriba_100(calc_util_flex)
        resultado["utilidades_pct"] = round(float(resultado["utilidades_pct"]), 2)
    else:
        resultado["utilidades_monto"] = redondear_arriba_100(resultado["utilidades_monto"])
        resultado["utilidades_pct"] = round((resultado["utilidades_monto"] / subtotal_casco * 100.0) if subtotal_casco > 0 else 15.0, 2)

    tot_soles = round(subtotal_casco + resultado["gg_monto"] + resultado["utilidades_monto"] + resultado["igv_monto"], 2)
    resultado["presupuesto_total"] = tot_soles
    resultado["presupuesto_dolares"] = round(tot_soles / tc_default, 2) if tc_default > 0 else 0.0
    return resultado


def aplicar_cotizacion_a_proyecto(
    proy_name: str,
    parsed_data: dict,
    modo: str = "reemplazar",
    actualizar_ficha: bool = True,
    nombres_partidas_override: dict = None,
    incluir_partidas_vacias: bool = False,
    solo_presupuesto: bool | None = None,
    ppto_id: str | None = None,
) -> dict:
    """
    Importa los datos leídos por `parsear_cotizacion_venti` o `parsear_presupuesto_flexible` para `proy_name`.
    Si `solo_presupuesto` es True (o el proyecto usa Presupuesto independiente con sync desactivado),
    actualiza únicamente 03. PRESUPUESTO y sus totales financieros sin alterar lo avanzado en 05 ni 06.
    """
    guardar_snapshot_presupuesto(proy_name)
    if "proyectos" not in st.session_state:
        st.session_state.proyectos = pd.DataFrame(columns=COLS_PROY)
    if "p_info" not in st.session_state:
        st.session_state.p_info = pd.DataFrame(columns=COLS_P_INFO)
    if "tasks" not in st.session_state:
        st.session_state.tasks = pd.DataFrame(columns=COLS_TASKS)
    if "partidas" not in st.session_state:
        st.session_state.partidas = pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])

    for col in COLS_PROY:
        if col not in st.session_state.proyectos.columns:
            st.session_state.proyectos[col] = pd.Series([None] * len(st.session_state.proyectos), index=st.session_state.proyectos.index, dtype=object)
    for col in COLS_TASKS:
        if col not in st.session_state.tasks.columns:
            st.session_state.tasks[col] = pd.Series([None] * len(st.session_state.tasks), index=st.session_state.tasks.index, dtype=object)
    for col in COLS_P_INFO:
        if col not in st.session_state.p_info.columns:
            st.session_state.p_info[col] = pd.Series([None] * len(st.session_state.p_info), index=st.session_state.p_info.index, dtype=object)

    es_sec = _es_ppto_secundario_id(proy_name, ppto_id)
    mask_proy = st.session_state.proyectos["Nombre"] == proy_name
    if actualizar_ficha and modo == "reemplazar" and es_sec:
        pptos_s = obtener_presupuestos_proyecto(proy_name)
        for p_o in pptos_s:
            if p_o["id"] == ppto_id:
                if parsed_data.get("tc", 0.0) > 0:
                    p_o["tc"] = float(parsed_data["tc"])
                if parsed_data.get("gg_pct", 0.0) >= 0:
                    p_o["gg_pct"] = float(parsed_data["gg_pct"])
                if parsed_data.get("utilidades_pct", 0.0) >= 0:
                    p_o["utilidades_pct"] = float(parsed_data["utilidades_pct"])
                if "modo_gg" in parsed_data:
                    p_o["modo_gg"] = str(parsed_data["modo_gg"])
                if "monto_fijo_gg" in parsed_data:
                    p_o["monto_fijo_gg"] = float(parsed_data["monto_fijo_gg"])
                if "modo_util" in parsed_data:
                    p_o["modo_util"] = str(parsed_data["modo_util"])
                if "monto_fijo_util" in parsed_data:
                    p_o["monto_fijo_util"] = float(parsed_data["monto_fijo_util"])
                p_o["incluir_igv"] = bool(parsed_data.get("igv_pct", 0.0) > 0)
                break
        _persistir_presupuestos_proyecto(proy_name, pptos_s)
    elif actualizar_ficha and modo == "reemplazar" and mask_proy.any():
        idx_p = st.session_state.proyectos[mask_proy].index[0]
        if parsed_data.get("presupuesto_total", 0.0) > 0:
            if _es_contrato_manual_proyecto(proy_name):
                guardar_valor_contrato_proyecto(proy_name, float(parsed_data["presupuesto_total"]), manual=False)
            st.session_state.proyectos.at[idx_p, "Presupuesto"] = float(parsed_data["presupuesto_total"])
        if parsed_data.get("utilidades_monto", 0.0) >= 0:
            st.session_state.proyectos.at[idx_p, "Utilidades"] = float(parsed_data["utilidades_monto"])
        if parsed_data.get("gg_monto", 0.0) >= 0:
            st.session_state.proyectos.at[idx_p, "GG_Presupuesto"] = float(parsed_data["gg_monto"])
        if parsed_data.get("tc", 0.0) > 0:
            st.session_state.proyectos.at[idx_p, "TC_Presupuesto"] = float(parsed_data["tc"])
        if parsed_data.get("gg_pct", 0.0) >= 0:
            st.session_state.proyectos.at[idx_p, "GG_Pct"] = float(parsed_data["gg_pct"])
        if parsed_data.get("utilidades_pct", 0.0) >= 0:
            st.session_state.proyectos.at[idx_p, "Utilidades_Pct"] = float(parsed_data["utilidades_pct"])
        if "modo_gg" in parsed_data:
            st.session_state.proyectos.at[idx_p, "Modo_GG"] = str(parsed_data["modo_gg"])
        if "monto_fijo_gg" in parsed_data:
            st.session_state.proyectos.at[idx_p, "Monto_Fijo_GG"] = float(parsed_data["monto_fijo_gg"])
        if "modo_util" in parsed_data:
            st.session_state.proyectos.at[idx_p, "Modo_Utilidades"] = str(parsed_data["modo_util"])
        if "monto_fijo_util" in parsed_data:
            st.session_state.proyectos.at[idx_p, "Monto_Fijo_Utilidades"] = float(parsed_data["monto_fijo_util"])
        st.session_state.proyectos.at[idx_p, "Incluir_IGV"] = bool(parsed_data.get("igv_pct", 0.0) > 0)

        cli_parsed = safe_str(parsed_data.get("cliente", ""))
        if cli_parsed and not safe_str(st.session_state.proyectos.at[idx_p, "Cliente"]):
            st.session_state.proyectos.at[idx_p, "Cliente"] = cli_parsed

    if es_sec or solo_presupuesto is not None or _usar_almacen_presupuesto_json(proy_name, ppto_id=ppto_id):
        eff_solo = True if es_sec else (bool(solo_presupuesto) if solo_presupuesto is not None else (not obtener_estado_sincronizacion_presupuesto(proy_name)))
        params_p_imp = obtener_parametros_presupuesto_proyecto(proy_name, ppto_id=ppto_id)
        tc_eff = safe_float(parsed_data.get("tc", 0.0), 0.0) if modo == "reemplazar" else float(params_p_imp.get("tc", 3.42))
        if tc_eff <= 0:
            tc_eff = float(params_p_imp.get("tc", 3.42)) or 3.42

        items_act = [] if modo == "reemplazar" else obtener_items_presupuesto_proyecto(proy_name, tc=tc_eff, ppto_id=ppto_id)
        partidas_importadas = 0
        tareas_importadas = 0

        for p in parsed_data.get("partidas", []):
            p_code = p["codigo"]
            tiene_contenido = bool(p.get("tareas")) or p.get("monto_pactado", 0.0) > 0 or bool(p.get("nombre", "").strip())
            if not incluir_partidas_vacias and not tiene_contenido:
                continue
            p_nom_final = (
                nombres_partidas_override.get(p_code, p["nombre_completo"]).strip()
                if nombres_partidas_override and p_code in nombres_partidas_override
                else p["nombre_completo"]
            )
            tareas_new = []
            for t in p.get("tareas", []):
                t_desc = safe_str(t.get("descripcion", "")).strip()
                t_cod = safe_str(t.get("codigo", "")).strip()
                if t_cod and not t_desc:
                    t_desc = ""
                else:
                    t_desc = extraer_descripcion_tarea(t_desc, t_cod)
                tareas_new.append({
                    "descripcion": t_desc,
                    "especialidad": safe_str(t.get("especialidad", "Ninguna")).strip() or "Ninguna",
                    "contratista": safe_str(t.get("contratista", "")).strip(),
                    "moneda": safe_str(t.get("moneda", "Soles")).strip() or "Soles",
                    "unidad": safe_str(t.get("unidad", "glb")).strip() or "glb",
                    "metrado": float(safe_float(t.get("metrado", 1.0), 1.0)),
                    "valor_unitario": float(safe_float(t.get("valor_unitario", 0.0), 0.0)),
                })
                tareas_importadas += 1

            partidas_importadas += 1
            if modo != "reemplazar" and not (nombres_partidas_override and p_code in nombres_partidas_override):
                limp_new = limpiar_nombre_partida(p.get("nombre", "") or p_nom_final).strip().lower()
                match_idx = next(
                    (
                        i_ex for i_ex, it_ex in enumerate(items_act, start=1)
                        if limpiar_nombre_partida(it_ex.get("nombre", ""), i_ex).strip().lower() == limp_new
                    ),
                    None,
                )
                if match_idx is not None:
                    items_act[match_idx - 1]["tareas"].extend(tareas_new)
                    continue

            items_act.append({
                "nombre": p_nom_final,
                "monto_pactado": float(p.get("monto_pactado", 0.0)),
                "contratista": "",
                "tareas": tareas_new,
            })

        _guardar_items_presupuesto_proyecto(
            proy_name,
            items_act,
            solo_presupuesto=eff_solo,
            sincronizar_si_activo=not eff_solo,
            ppto_id=ppto_id,
        )
        _limpiar_estado_widgets_ppto(proy_name)
        clear_base_dfs()
        tot_act = recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=not eff_solo, _desde_presupuesto_json=True, ppto_id=ppto_id)
        return {
            "partidas_importadas": partidas_importadas,
            "tareas_importadas": tareas_importadas,
            "presupuesto_total": float(tot_act.get("presupuesto_total", 0.0)),
            "utilidades_monto": float(tot_act.get("utilidades_monto", 0.0)),
            "gg_monto": float(tot_act.get("gg_monto", 0.0)),
            "solo_presupuesto": eff_solo,
        }

    if modo == "reemplazar":
        st.session_state.partidas = st.session_state.partidas[st.session_state.partidas["Proyecto"] != proy_name].reset_index(drop=True)
        st.session_state.p_info = st.session_state.p_info[st.session_state.p_info["Proyecto"] != proy_name].reset_index(drop=True)
        st.session_state.tasks = st.session_state.tasks[st.session_state.tasks["Proyecto"] != proy_name].reset_index(drop=True)

    nuevas_partidas_rows = []
    nuevas_pinfo_rows = []
    nuevas_tasks_rows = []

    partidas_importadas = 0
    tareas_importadas = 0

    for p in parsed_data.get("partidas", []):
        p_code = p["codigo"]
        tiene_contenido = bool(p.get("tareas")) or p.get("monto_pactado", 0.0) > 0 or bool(p.get("nombre", "").strip())
        if not incluir_partidas_vacias and not tiene_contenido:
            continue

        p_nom_final = (
            nombres_partidas_override.get(p_code, p["nombre_completo"]).strip()
            if nombres_partidas_override and p_code in nombres_partidas_override
            else p["nombre_completo"]
        )
        monto_pactado = float(p.get("monto_pactado", 0.0))
        if modo != "reemplazar" and not (nombres_partidas_override and p_code in nombres_partidas_override):
            partidas_exist_proy = st.session_state.partidas[st.session_state.partidas["Proyecto"] == proy_name]["Nombre_Partida"].tolist()
            limp_new = limpiar_nombre_partida(p.get("nombre", "") or p_nom_final).strip().lower()
            match_exist = next(
                (
                    (idx_e, nom_e)
                    for idx_e, nom_e in enumerate(partidas_exist_proy, start=1)
                    if limpiar_nombre_partida(nom_e, idx_e).strip().lower() == limp_new
                ),
                None,
            )
            if match_exist is not None:
                p_code = str(match_exist[0])
                p_nom_final = match_exist[1]
            else:
                next_p_idx = len(partidas_exist_proy) + len(nuevas_partidas_rows) + 1
                p_code = str(next_p_idx)
                p_nom_final = formatear_nombre_partida(next_p_idx, limpiar_nombre_partida(p.get("nombre", "") or p_nom_final))

        mask_pi_exist = (st.session_state.p_info["Proyecto"] == proy_name) & (st.session_state.p_info["Nombre_Partida"] == p_nom_final)
        if mask_pi_exist.any():
            st.session_state.p_info.loc[mask_pi_exist, "Monto_Pactado"] = monto_pactado
        else:
            nuevas_pinfo_rows.append({
                "Proyecto": proy_name,
                "Nombre_Partida": p_nom_final,
                "Monto_Pactado": monto_pactado,
                "Nivel_Actual": "",
                "Contratista": "",
                "Inicio": "",
                "Fin": "",
                "Estado": "🟡 Planificado",
                "Etapa": "Construcción",
                "Nivel_Inicio": "",
                "Nivel_Fin": "",
            })

        mask_pa_exist = (st.session_state.partidas["Proyecto"] == proy_name) & (st.session_state.partidas["Nombre_Partida"] == p_nom_final)
        if not mask_pa_exist.any():
            nuevas_partidas_rows.append({
                "Proyecto": proy_name,
                "Nombre_Partida": p_nom_final,
            })

        partidas_importadas += 1

        for idx_t, t in enumerate(p.get("tareas", []), start=1):
            if modo != "reemplazar":
                existing_t_cnt = int(((st.session_state.tasks["Proyecto"] == proy_name) & (st.session_state.tasks["Partida"] == p_nom_final)).sum())
                ord_t = existing_t_cnt + idx_t
                t_cod = f"{p_code}.{ord_t:02d}"
                idx_t = ord_t
            else:
                ord_t = idx_t
                t_cod = safe_str(t.get("codigo", "")) or f"{p_code}.{idx_t:02d}"
            t_desc = safe_str(t.get("descripcion", ""))
            if t_cod and not t_desc.startswith(t_cod):
                nombre_tarea = f"{t_cod} {t_desc}".strip()
            else:
                nombre_tarea = t_desc or f"Tarea {t_cod}"

            moneda_t = safe_str(t.get("moneda", "Soles")) or "Soles"
            unidad_t = safe_str(t.get("unidad", "glb")) or "glb"
            metrado_t = float(safe_float(t.get("metrado", 1.0), 1.0))
            vu_orig_t = float(safe_float(t.get("valor_unitario", 0.0), 0.0))
            ppto_soles_t = float(safe_float(t.get("presupuesto_soles", 0.0), 0.0))

            notas_t = f"Ppto: S/ {ppto_soles_t:,.2f} ({metrado_t:g} {unidad_t} x {vu_orig_t:,.2f} {moneda_t})"

            nuevas_tasks_rows.append({
                "Proyecto": proy_name,
                "Partida": p_nom_final,
                "Orden": idx_t,
                "Codigo_Item": t_cod,
                "Tarea": nombre_tarea,
                "Especialidad": safe_str(t.get("especialidad", "Ninguna")).strip() or "Ninguna",
                "Contratista": safe_str(t.get("contratista", "")).strip(),
                "Estado": "🟡 Planificado",
                "Supervisado": "No",
                "Inicio": parsed_data.get("fecha") or datetime.date.today().strftime("%Y-%m-%d"),
                "Fin": "",
                "Causa_Cumplimiento": "",
                "Culpa_Contratista": False,
                "Permitir_Cruce": False,
                "Dependencia": "",
                "Notas": notas_t,
                "Moneda": moneda_t,
                "Unidad": unidad_t,
                "Metrado": metrado_t,
                "Valor_Unitario": vu_orig_t,
                "Presupuesto": ppto_soles_t,
            })
            tareas_importadas += 1

    if nuevas_partidas_rows:
        st.session_state.partidas = pd.concat(
            [st.session_state.partidas, pd.DataFrame(nuevas_partidas_rows)],
            ignore_index=True,
        ).drop_duplicates().reset_index(drop=True)

    if nuevas_pinfo_rows:
        df_new_pi = pd.DataFrame(nuevas_pinfo_rows)
        st.session_state.p_info = pd.concat(
            [st.session_state.p_info, df_new_pi[COLS_P_INFO]],
            ignore_index=True,
        )

    if nuevas_tasks_rows:
        df_new_t = pd.DataFrame(nuevas_tasks_rows)
        st.session_state.tasks = pd.concat(
            [st.session_state.tasks, df_new_t[COLS_TASKS]],
            ignore_index=True,
        )

    clear_base_dfs()

    return {
        "partidas_importadas": partidas_importadas,
        **({"_recalc": recalcular_totales_presupuesto_proyecto(proy_name)} if modo != "reemplazar" else {}),
        "tareas_importadas": tareas_importadas,
        "presupuesto_total": float(parsed_data.get("presupuesto_total", 0.0)),
        "utilidades_monto": float(parsed_data.get("utilidades_monto", 0.0)),
        "gg_monto": float(parsed_data.get("gg_monto", 0.0)),
    }


# ==========================================
# 4. CUADRO DE PAGOS SEMANALES POR PARTIDA / CONTRATISTA (06. COBROS & FINANZAS)
# ==========================================

TIPOS_PAGO_CUADRO = ["Adelanto", "Valorización", "Liquidación"]
BENEFICIARIO_CAJA_VENTI = "Venti"


def _normalizar_tipo_pago_cuadro(tipo_raw: str, col_name: str = "") -> str:
    """Normaliza el tipo de pago del cuadro a Adelanto, Valorización o Liquidación."""
    s = safe_str(tipo_raw).strip().lower()
    if "adelant" in s:
        return "Adelanto"
    if "liquid" in s:
        return "Liquidación"
    if "valoriz" in s:
        return "Valorización"
    if "adelanto" in safe_str(col_name).lower():
        return "Adelanto"
    return "Valorización"


def _normalizar_fecha_pago_iso(fecha_raw) -> str:
    """Convierte una fecha a formato ISO YYYY-MM-DD (o fecha de hoy si está vacía)."""
    if isinstance(fecha_raw, datetime.datetime):
        return fecha_raw.date().strftime("%Y-%m-%d")
    if isinstance(fecha_raw, datetime.date):
        return fecha_raw.strftime("%Y-%m-%d")
    s = safe_str(fecha_raw).strip()
    if s:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
            return s
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%Y-%m-%d"):
            try:
                return datetime.datetime.strptime(s, fmt).date().strftime("%Y-%m-%d")
            except Exception:
                pass
    return datetime.date.today().strftime("%Y-%m-%d")


def _formatear_fecha_ddmmyyyy(fecha_raw) -> str:
    """Formatea una fecha a DD/MM/YYYY."""
    iso_s = _normalizar_fecha_pago_iso(fecha_raw)
    try:
        return datetime.datetime.strptime(iso_s, "%Y-%m-%d").strftime("%d/%m/%Y")
    except Exception:
        return iso_s


def _normalizar_col_pago_name(col_raw: str, cols_pago: list[str] | None = None) -> str:
    """Normaliza nombres de columnas semanales ('S1'/'Semana 1' -> 'SEMANA 1', 'ADELANTO 1' -> 'ADELANTO 1')."""
    s = safe_str(col_raw).strip()
    if not s:
        return ""
    s_up = s.upper()
    if cols_pago and s_up in cols_pago:
        return s_up
    if "adelanto" in s.lower():
        m_a = re.search(r"(\d+)", s)
        return f"ADELANTO {int(m_a.group(1))}" if m_a else "ADELANTO 1"
    m = re.match(r"^(?:SEMANA|SEM\.?|S)\s*(\d+)$", s, flags=re.IGNORECASE)
    if m:
        return f"SEMANA {int(m.group(1))}"
    if cols_pago:
        for c in cols_pago:
            if c.upper() == s_up:
                return c
    return s_up


def _normalizar_detalle_pagos_celda(raw_list, col_name: str = "") -> list[dict]:
    """Normaliza la lista de pagos registrados en una celda (contratista, tipo, fecha, monto, nota)."""
    if not isinstance(raw_list, list):
        return []
    out = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        monto_v = round(max(0.0, safe_float(item.get("monto", item.get("Monto", 0.0)), 0.0)), 2)
        contra_v = safe_str(item.get("contratista", item.get("Contratista", ""))).strip()
        if monto_v <= 0.0 and not contra_v:
            continue
        pid = safe_str(item.get("id", "")).strip() or f"pg_{uuid.uuid4().hex[:8]}"
        tipo_v = _normalizar_tipo_pago_cuadro(item.get("tipo", item.get("Tipo", "")), col_name)
        fecha_v = _normalizar_fecha_pago_iso(item.get("fecha", item.get("Fecha", "")))
        nota_v = safe_str(item.get("nota", item.get("Nota", ""))).strip()
        out.append({
            "id": pid,
            "contratista": contra_v,
            "tipo": tipo_v,
            "fecha": fecha_v,
            "monto": monto_v,
            "nota": nota_v,
        })
    return out


def _extraer_contratista_de_notas(notas_txt: str) -> str:
    """Extrae el contratista sugerido desde notas tipo 'Contratista: Nombre'."""
    s = safe_str(notas_txt).strip()
    m = re.search(r"Contratista\s*:\s*([^|\n]+)", s, flags=re.IGNORECASE)
    return m.group(1).strip() if m else ""


def obtener_contratistas_disponibles_proyecto(proy_name: str, data_cuadro: dict | None = None) -> list[str]:
    """Retorna la lista ordenada y sin duplicados de contratistas disponibles para el proyecto."""
    candidatos = []
    df_m = st.session_state.get("maestro", pd.DataFrame())
    if df_m is not None and not df_m.empty and "ID_Contratista" in df_m.columns:
        candidatos.extend(df_m["ID_Contratista"].dropna().astype(str).tolist())

    df_t = st.session_state.get("tasks", pd.DataFrame())
    if df_t is not None and not df_t.empty and "Proyecto" in df_t.columns and "Contratista" in df_t.columns:
        candidatos.extend(df_t[df_t["Proyecto"] == proy_name]["Contratista"].dropna().astype(str).tolist())

    df_pi = st.session_state.get("p_info", pd.DataFrame())
    if df_pi is not None and not df_pi.empty and "Proyecto" in df_pi.columns and "Contratista" in df_pi.columns:
        candidatos.extend(df_pi[df_pi["Proyecto"] == proy_name]["Contratista"].dropna().astype(str).tolist())

    if isinstance(data_cuadro, dict):
        for f_d in list(data_cuadro.get("filas_contratistas", [])):
            if not isinstance(f_d, dict):
                continue
            c_not = _extraer_contratista_de_notas(f_d.get("Notas", ""))
            if c_not:
                candidatos.append(c_not)
            pd_map = f_d.get("Pagos_Detalle", {})
            if isinstance(pd_map, dict):
                for lst_p in pd_map.values():
                    if isinstance(lst_p, list):
                        for p in lst_p:
                            if isinstance(p, dict) and safe_str(p.get("contratista", "")).strip():
                                candidatos.append(safe_str(p.get("contratista", "")).strip())

    vistos = set()
    resultado = []
    for raw_c in candidatos:
        c_s = safe_str(raw_c).strip()
        if not c_s or c_s.lower() in ("none", "nan", "ninguno", "ninguna", "sin contratistas"):
            continue
        k = c_s.lower()
        if k not in vistos:
            vistos.add(k)
            resultado.append(c_s)
    return resultado


def obtener_pagos_semana(data_cuadro: dict, col_semana: str | None = None) -> list[dict]:
    """
    Retorna la lista plana de pagos registrados en el Cuadro de Pagos para una semana específica
    o para todas las semanas si `col_semana` es None o 'ALL'.
    """
    if not isinstance(data_cuadro, dict):
        return []
    num_sem = max(1, min(30, int(data_cuadro.get("num_semanas", 5) or 5)))
    cols_pago = obtener_columnas_pago_semanal(num_sem)

    if col_semana and str(col_semana).strip().upper() != "ALL":
        c_norm = _normalizar_col_pago_name(col_semana, cols_pago)
        target_cols = [c_norm] if c_norm else []
    else:
        target_cols = list(cols_pago)

    filas_iter = []
    for idx_f, f_c in enumerate(data_cuadro.get("filas_contratistas", [])):
        if isinstance(f_c, dict):
            part_s = safe_str(f_c.get("Partida", "")).strip()
            desc_s = safe_str(f_c.get("Descripcion", "")).strip()
            lbl = (
                f"{part_s} — {desc_s}"
                if (part_s and desc_s and part_s.upper() not in desc_s.upper())
                else (desc_s or part_s or f"Partida {idx_f + 1}")
            )
            filas_iter.append(("contratista", idx_f, lbl, f_c))
    if isinstance(data_cuadro.get("fila_gestion"), dict):
        filas_iter.append(("gestion", 0, "Gestión y supervisión de obras", data_cuadro["fila_gestion"]))
    if isinstance(data_cuadro.get("fila_gg"), dict):
        filas_iter.append(("gg", 0, "Gastos Generales", data_cuadro["fila_gg"]))

    pagos_out = []
    for r_type, r_idx, lbl_row, f_d in filas_iter:
        mon_s = safe_str(f_d.get("Moneda", "Soles")) or "Soles"
        es_usd = any(d in mon_s.lower() for d in ("dolar", "dólar", "usd", "$"))
        mon_canon = "Dólares" if es_usd else "Soles"
        pref = "$ " if es_usd else "S/ "
        pd_map = f_d.get("Pagos_Detalle", {})
        if not isinstance(pd_map, dict):
            continue
        for c_k in target_cols:
            lst = _normalizar_detalle_pagos_celda(pd_map.get(c_k, []), c_k)
            for p in lst:
                contra_p = BENEFICIARIO_CAJA_VENTI if r_type in ("gestion", "gg") else p["contratista"]
                pagos_out.append({
                    "row_type": r_type,
                    "row_idx": r_idx,
                    "partida": lbl_row,
                    "semana": c_k,
                    "semana_label": etiqueta_export_columna_pago(c_k),
                    "semana_short": etiqueta_corta_columna_pago(c_k),
                    "moneda": mon_canon,
                    "pref": pref,
                    "id": p["id"],
                    "contratista": contra_p,
                    "tipo": p["tipo"],
                    "fecha": p["fecha"],
                    "fecha_fmt": _formatear_fecha_ddmmyyyy(p["fecha"]),
                    "monto": float(p["monto"]),
                    "nota": p["nota"],
                })
    return pagos_out


def resumen_contratistas_semana(data_cuadro: dict, col_semana: str | None = None) -> list[dict]:
    """
    Agrupa los pagos de la semana (o de todas las semanas) por contratista y moneda
    para el resumen 'a quién hacer los pagos' (solo contratista y monto).
    """
    pagos = obtener_pagos_semana(data_cuadro, col_semana)
    if not pagos:
        return []

    monedas_por_contratista: dict[str, set[str]] = {}
    agrupado: dict[tuple[str, str], float] = {}
    orden: list[tuple[str, str]] = []

    for p in pagos:
        c_nom = safe_str(p.get("contratista", "")).strip() or "Sin contratista asignado"
        mon = p.get("moneda", "Soles")
        key = (c_nom, mon)
        monedas_por_contratista.setdefault(c_nom, set()).add(mon)
        if key not in agrupado:
            agrupado[key] = 0.0
            orden.append(key)
        agrupado[key] = round(agrupado[key] + safe_float(p.get("monto", 0.0), 0.0), 2)

    res = []
    for c_nom, mon in orden:
        m_val = agrupado[(c_nom, mon)]
        if m_val <= 0:
            continue
        pref = "$ " if mon == "Dólares" else "S/ "
        etq_con = f"{c_nom} ({'USD' if mon == 'Dólares' else 'S/'})" if len(monedas_por_contratista.get(c_nom, set())) > 1 else c_nom
        res.append({
            "contratista": etq_con,
            "moneda": mon,
            "pref": pref,
            "monto": m_val,
        })
    return res


def _resolver_semanas_resumen_export(data_cuadro: dict, semana_resumen: str | None = None) -> list[str]:
    """Determina qué semana(s) mostrar en el bloque de resumen al exportar a Excel/PDF."""
    num_sem = max(1, min(30, int(data_cuadro.get("num_semanas", 5) or 5)))
    cols_pago = obtener_columnas_pago_semanal(num_sem)
    semanas_con_pagos = [c for c in cols_pago if obtener_pagos_semana(data_cuadro, c)]

    sem_req = semana_resumen if semana_resumen is not None else safe_str(data_cuadro.get("semana_resumen", "")).strip()
    if sem_req:
        if sem_req.upper() == "ALL":
            return semanas_con_pagos
        c_norm = _normalizar_col_pago_name(sem_req, cols_pago)
        if c_norm in cols_pago:
            return [c_norm]

    sem_act = safe_str(data_cuadro.get("semana_activa", "")).strip()
    if sem_act:
        if sem_act.upper() == "ALL":
            return semanas_con_pagos
        c_norm = _normalizar_col_pago_name(sem_act, cols_pago)
        if c_norm in semanas_con_pagos:
            return [c_norm]

    return semanas_con_pagos


def _resolver_fila_target_cuadro(
    filas_c: list[dict], fila_ges: dict, fila_gg: dict, r_type: str, r_idx: int
) -> dict | None:
    """Retorna el diccionario de la fila destino en el Cuadro de Pagos."""
    if r_type == "contratista":
        if 0 <= r_idx < len(filas_c):
            return filas_c[r_idx]
        return None
    if r_type == "gestion":
        return fila_ges
    if r_type == "gg":
        return fila_gg
    return None


def registrar_pago_en_fila_dict(
    target: dict,
    col_w: str,
    contratista: str,
    tipo: str,
    fecha,
    monto: float,
    nota: str = "",
    preserve_legacy: bool = True,
    replace_all: bool = False,
    payment_id: str = "",
    default_legacy_contratista: str = "",
) -> dict | None:
    """Agrega un pago detallado en una celda de fila del cuadro y actualiza la suma de esa celda."""
    monto_v = round(max(0.0, safe_float(monto, 0.0)), 2)
    if target is None or not col_w or monto_v <= 0:
        return None
    pago_new = {
        "id": safe_str(payment_id).strip() or f"pg_{uuid.uuid4().hex[:8]}",
        "contratista": safe_str(contratista).strip(),
        "tipo": _normalizar_tipo_pago_cuadro(tipo, col_w),
        "fecha": _normalizar_fecha_pago_iso(fecha),
        "monto": monto_v,
        "nota": safe_str(nota).strip(),
    }
    pd_map = dict(target.get("Pagos_Detalle", {}) if isinstance(target.get("Pagos_Detalle"), dict) else {})
    cur_list = _normalizar_detalle_pagos_celda(pd_map.get(col_w, []), col_w)
    prev_val = round(safe_float(target.get(col_w, 0.0), 0.0), 2)
    if not replace_all and not cur_list and prev_val > 0 and preserve_legacy:
        cur_list.append({
            "id": f"pg_{uuid.uuid4().hex[:8]}",
            "contratista": safe_str(default_legacy_contratista).strip() or _extraer_contratista_de_notas(target.get("Notas", "")) or "Registro previo",
            "tipo": _normalizar_tipo_pago_cuadro("", col_w),
            "fecha": _normalizar_fecha_pago_iso(""),
            "monto": prev_val,
            "nota": "",
        })
    if replace_all:
        cur_list = [pago_new]
    else:
        existing_idx = next((i for i, p in enumerate(cur_list) if safe_str(p.get("id", "")).strip() == pago_new["id"]), -1)
        if existing_idx >= 0:
            cur_list[existing_idx] = pago_new
        else:
            cur_list.append(pago_new)
    pd_map[col_w] = cur_list
    target["Pagos_Detalle"] = pd_map
    target[col_w] = round(sum(p["monto"] for p in cur_list), 2)
    return pago_new


def _agregar_resumen_pagos_semanal_excel(
    ws,
    row_usd: int,
    data_cuadro: dict,
    fill_header,
    fill_subhdr,
    f_header,
    f_subhdr,
    f_row,
    f_total,
    border_cell,
    border_closing,
    align_left,
    align_right,
    align_center,
    fmt_soles: str,
    fmt_usd: str,
    semana_resumen: str | None = None,
):
    """Agrega al Excel exportado la tabla resumen semanal por contratista (solo Contratista y Monto)."""
    semanas_target = _resolver_semanas_resumen_export(data_cuadro, semana_resumen=semana_resumen)
    if not semanas_target:
        return

    explicit_sem = bool(semana_resumen or safe_str(data_cuadro.get("semana_resumen", "")).strip())
    curr_r = row_usd + 2
    for col_w in semanas_target:
        items = resumen_contratistas_semana(data_cuadro, col_w)
        if not items and not explicit_sem:
            continue

        lbl_w = etiqueta_export_columna_pago(col_w).upper()
        ws.merge_cells(f"B{curr_r}:C{curr_r}")
        ws.row_dimensions[curr_r].height = 22
        ws[f"B{curr_r}"] = f"RESUMEN DE PAGOS — {lbl_w}"
        for c_i in (2, 3):
            c_let = get_column_letter(c_i)
            ws[f"{c_let}{curr_r}"].fill = fill_header
            ws[f"{c_let}{curr_r}"].font = f_header
            ws[f"{c_let}{curr_r}"].alignment = align_center
            ws[f"{c_let}{curr_r}"].border = border_cell

        curr_r += 1
        ws.row_dimensions[curr_r].height = 20
        ws[f"B{curr_r}"] = "Contratista"
        ws[f"C{curr_r}"] = "Monto"
        for c_i, aln in ((2, align_left), (3, align_right)):
            c_let = get_column_letter(c_i)
            ws[f"{c_let}{curr_r}"].fill = fill_subhdr
            ws[f"{c_let}{curr_r}"].font = f_subhdr
            ws[f"{c_let}{curr_r}"].alignment = aln
            ws[f"{c_let}{curr_r}"].border = border_cell

        if not items:
            curr_r += 1
            ws.merge_cells(f"B{curr_r}:C{curr_r}")
            ws[f"B{curr_r}"] = "Sin pagos registrados en esta semana"
            ws[f"B{curr_r}"].font = f_row
            ws[f"B{curr_r}"].alignment = align_center
            ws[f"B{curr_r}"].border = border_closing
            ws[f"C{curr_r}"].border = border_closing
            curr_r += 2
            continue

        first_item_r = curr_r + 1
        monedas_set = set()
        for it in items:
            curr_r += 1
            mon_i = it.get("moneda", "Soles")
            monedas_set.add(mon_i)
            fmt_i = fmt_usd if mon_i == "Dólares" else fmt_soles
            ws[f"B{curr_r}"] = it["contratista"]
            ws[f"B{curr_r}"].font = f_row
            ws[f"B{curr_r}"].alignment = align_left
            ws[f"B{curr_r}"].border = border_cell

            ws[f"C{curr_r}"] = float(it["monto"])
            ws[f"C{curr_r}"].font = f_row
            ws[f"C{curr_r}"].alignment = align_right
            ws[f"C{curr_r}"].number_format = fmt_i
            ws[f"C{curr_r}"].border = border_cell

        last_item_r = curr_r
        if len(monedas_set) == 1:
            curr_r += 1
            only_mon = next(iter(monedas_set))
            fmt_tot = fmt_usd if only_mon == "Dólares" else fmt_soles
            ws[f"B{curr_r}"] = "TOTAL SEMANA"
            ws[f"B{curr_r}"].font = f_header
            ws[f"B{curr_r}"].fill = fill_header
            ws[f"B{curr_r}"].alignment = align_left
            ws[f"B{curr_r}"].border = border_closing

            ws[f"C{curr_r}"] = f"=SUM(C{first_item_r}:C{last_item_r})"
            ws[f"C{curr_r}"].font = f_total
            ws[f"C{curr_r}"].fill = fill_header
            ws[f"C{curr_r}"].alignment = align_right
            ws[f"C{curr_r}"].number_format = fmt_tot
            ws[f"C{curr_r}"].border = border_closing

        curr_r += 2


def _agregar_resumen_pagos_semanal_pdf(
    pdf,
    data_cuadro: dict,
    brand_rgb: tuple[int, int, int],
    dark_rgb: tuple[int, int, int],
    semana_resumen: str | None = None,
    soft_rgb: tuple[int, int, int] | None = None,
    txt_on_brand: tuple[int, int, int] = (255, 255, 255),
    margin_x: float = 10.0,
):
    """Agrega al PDF exportado el resumen semanal por contratista (solo Contratista y Monto) con estética limpia tipo Presupuesto."""
    from cota.pdf import safe_pdf_str

    semanas_target = _resolver_semanas_resumen_export(data_cuadro, semana_resumen=semana_resumen)
    if not semanas_target:
        return

    explicit_sem = bool(semana_resumen or safe_str(data_cuadro.get("semana_resumen", "")).strip())
    b_r, b_g, b_b = brand_rgb
    w_con = 86.0
    w_mto = 38.0
    w_tot_blk = w_con + w_mto

    for col_w in semanas_target:
        items = resumen_contratistas_semana(data_cuadro, col_w)
        if not items and not explicit_sem:
            continue

        need_h = 20.0 + max(1, len(items)) * 6.0
        if pdf.get_y() + need_h > 194.0:
            pdf.add_page()
            pdf.set_y(12.0)
        else:
            pdf.ln(5.5)

        lbl_w = etiqueta_export_columna_pago(col_w).upper()
        pdf.set_draw_color(208, 201, 189)

        # Cabecera del bloque en Color de Marca (igual al Presupuesto)
        pdf.set_x(margin_x)
        pdf.set_fill_color(b_r, b_g, b_b)
        pdf.set_text_color(*txt_on_brand)
        pdf.set_font("Helvetica", "B", 8.0)
        pdf.cell(w_tot_blk, 6.4, safe_pdf_str(f"RESUMEN DE PAGOS  -  {lbl_w}"), border=1, align="C", fill=True, new_x="LMARGIN", new_y="NEXT")

        # Sub-cabecera en gris piedra cálido (#EFECE6) como el Presupuesto (sin barra negra)
        pdf.set_x(margin_x)
        pdf.set_fill_color(239, 236, 230)
        pdf.set_text_color(38, 35, 32)
        pdf.set_font("Helvetica", "B", 7.8)
        pdf.cell(w_con, 5.8, safe_pdf_str("  Contratista"), border=1, align="L", fill=True)
        pdf.cell(w_mto, 5.8, safe_pdf_str("Monto  "), border=1, align="R", fill=True, new_x="LMARGIN", new_y="NEXT")

        if not items:
            pdf.set_x(margin_x)
            pdf.set_fill_color(255, 255, 255)
            pdf.set_text_color(110, 102, 94)
            pdf.set_font("Helvetica", "I", 7.8)
            pdf.cell(w_tot_blk, 5.8, safe_pdf_str("Sin pagos registrados en esta semana"), border=1, align="C", fill=True, new_x="LMARGIN", new_y="NEXT")
            continue

        pdf.set_fill_color(255, 255, 255)
        pdf.set_text_color(38, 35, 32)
        pdf.set_font("Helvetica", "", 7.8)
        monedas_set = set()
        sum_uniq = 0.0
        for it in items:
            mon_i = it.get("moneda", "Soles")
            monedas_set.add(mon_i)
            sum_uniq += float(it["monto"])
            pdf.set_x(margin_x)
            pdf.cell(w_con, 5.8, safe_pdf_str(f"  {it['contratista']}")[:54], border=1, align="L", fill=True)
            pdf.cell(w_mto, 5.8, safe_pdf_str(f"{it['pref']}{it['monto']:,.2f}  "), border=1, align="R", fill=True, new_x="LMARGIN", new_y="NEXT")

        if len(monedas_set) == 1:
            pref_u = "$ " if next(iter(monedas_set)) == "Dólares" else "S/ "
            pdf.set_x(margin_x)
            pdf.set_fill_color(b_r, b_g, b_b)
            pdf.set_text_color(*txt_on_brand)
            pdf.set_font("Helvetica", "B", 8.0)
            pdf.cell(w_con, 6.2, safe_pdf_str("  TOTAL SEMANA"), border=1, align="L", fill=True)
            pdf.cell(w_mto, 6.2, safe_pdf_str(f"{pref_u}{sum_uniq:,.2f}  "), border=1, align="R", fill=True, new_x="LMARGIN", new_y="NEXT")

PARTIDAS_PAGOS_DEFAULT = [
    "OBRAS CIVILES",
    "INSTALACIONES E&S",
    "CARPINTERÍA Y MOBILIARIO",
    "TABLERO DE PIEDRA",
    "PINTURA",
    "TRABAJOS PRELIMINARES",
    "VIDRIOS",
]


def obtener_columnas_pago_semanal(num_semanas: int = 5) -> list[str]:
    """Retorna la lista de columnas de desembolso: ['ADELANTO 1', 'SEMANA 1', ..., 'SEMANA N']."""
    n = max(1, min(30, int(num_semanas or 5)))
    return ["ADELANTO 1"] + [f"SEMANA {i}" for i in range(1, n + 1)]


def etiqueta_corta_columna_pago(col_name: str) -> str:
    """Convierte 'SEMANA 1' -> 'S1', 'SEMANA 2' -> 'S2', manteniendo 'ADELANTO 1' para visualización compacta en la app."""
    s = safe_str(col_name).strip()
    m = re.match(r"^SEMANA\s*(\d+)$", s, flags=re.IGNORECASE)
    if m:
        return f"S{int(m.group(1))}"
    return s


def etiqueta_export_columna_pago(col_name: str) -> str:
    """Garantiza que al exportar a Excel o PDF las columnas de semanas salgan como 'Semana 1', 'Semana 2', etc."""
    s = safe_str(col_name).strip()
    m = re.match(r"^(?:SEMANA|SEM\.?|S)\s*(\d+)$", s, flags=re.IGNORECASE)
    if m:
        return f"Semana {int(m.group(1))}"
    return s


def _normalizar_fila_pago(fila: dict, cols_pago: list[str], desc_default: str = "", partida_default: str = "") -> dict:
    """Garantiza que una fila del cuadro de pagos tenga todas las columnas numéricas, de texto y vínculo de Partida."""
    desc_val = safe_str(fila.get("Descripcion", desc_default)).strip() or desc_default
    part_val = safe_str(fila.get("Partida", partida_default)).strip() or partida_default or desc_val
    res = {
        "Partida": part_val,
        "Descripcion": desc_val,
        "Moneda": safe_str(fila.get("Moneda", "Soles")).strip() or "Soles",
        "TOTAL": round(safe_float(fila.get("TOTAL", 0.0), 0.0), 2),
    }
    for c in cols_pago:
        res[c] = round(safe_float(fila.get(c, 0.0), 0.0), 2)
    res["Notas"] = safe_str(fila.get("Notas", "")).strip()
    raw_pd = fila.get("Pagos_Detalle", {})
    pagos_detalle = {}
    if isinstance(raw_pd, dict):
        for k_raw, lst_raw in raw_pd.items():
            k_norm = _normalizar_col_pago_name(k_raw, cols_pago)
            if not k_norm:
                continue
            lst_norm = _normalizar_detalle_pagos_celda(lst_raw, k_norm)
            if lst_norm:
                pagos_detalle[k_norm] = lst_norm
    res["Pagos_Detalle"] = pagos_detalle
    for c in cols_pago:
        if c in pagos_detalle and pagos_detalle[c]:
            res[c] = round(sum(safe_float(p.get("monto", 0.0), 0.0) for p in pagos_detalle[c]), 2)
    raw_np = fila.get("Notas_Pagos", {})
    if isinstance(raw_np, dict):
        res["Notas_Pagos"] = {safe_str(k).strip(): safe_str(v).strip() for k, v in raw_np.items() if safe_str(v).strip()}
    else:
        res["Notas_Pagos"] = {}
    return res


def _fila_pertenece_a_partida(fila: dict, p_raw: str, p_clean: str, idx_p: int) -> bool:
    """Verifica si una fila del cuadro de pagos corresponde a la partida dada."""
    p_raw_u = safe_str(p_raw).strip().upper()
    p_clean_u = safe_str(p_clean).strip().upper()
    f_part_u = safe_str(fila.get("Partida", "")).strip().upper()
    f_desc_u = safe_str(fila.get("Descripcion", "")).strip().upper()

    if f_part_u and (
        f_part_u == p_raw_u
        or f_part_u == p_clean_u
        or limpiar_nombre_partida(f_part_u, idx_p).strip().upper() == p_clean_u
    ):
        return True
    if not f_part_u or f_part_u == f_desc_u:
        if (
            f_desc_u == p_raw_u
            or f_desc_u == p_clean_u
            or limpiar_nombre_partida(f_desc_u, idx_p).strip().upper() == p_clean_u
            or (p_clean_u and (f_desc_u.startswith(p_clean_u + " -") or f_desc_u.startswith(p_clean_u + " (") or f_desc_u.startswith(p_clean_u + " /")))
        ):
            return True
    return False


def obtener_cuadro_pagos_semanales_proyecto(proy_name: str, sincronizar_partidas: bool = False, fuente: str = "auto") -> dict:
    """
    Obtiene o inicializa la estructura del Cuadro de Pagos Semanales para el proyecto `proy_name`.
    La sincronización desde 03. PRESUPUESTO es opcional cuando el proyecto usa presupuesto independiente;
    conserva todos los pagos semanales ya registrados y permite múltiples filas por partida.
    """
    usa_ppto_indep = _tiene_presupuesto_independiente_guardado(proy_name) or (
        isinstance(st.session_state.get(f"_ppto_runtime_cache_{proy_name}"), dict)
    )
    df_parts = st.session_state.get("partidas", pd.DataFrame())
    if usa_ppto_indep or (not df_parts.empty and "Proyecto" in df_parts.columns and not df_parts[df_parts["Proyecto"] == proy_name].empty):
        recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=False)

    df_p = st.session_state.get("proyectos", pd.DataFrame())
    proy_row = {}
    if not df_p.empty and "Nombre" in df_p.columns:
        m = df_p[df_p["Nombre"] == proy_name]
        if not m.empty:
            proy_row = m.iloc[0].to_dict()

    tc_proy = safe_float(proy_row.get("TC_Presupuesto", 3.60), 3.60)
    if tc_proy <= 0:
        tc_proy = 3.60
    util_proy = round(safe_float(proy_row.get("Utilidades", 0.0), 0.0), 2)
    gg_proy = round(safe_float(proy_row.get("GG_Presupuesto", 0.0), 0.0), 2)

    raw_json = safe_str(proy_row.get("Pagos_Semanales_JSON", "")).strip()
    data_guardada = None
    if raw_json:
        try:
            data_guardada = json.loads(raw_json)
        except Exception:
            data_guardada = None

    # Extraer partidas, montos pactados y contratistas actuales del proyecto
    df_pinfo = st.session_state.get("p_info", pd.DataFrame())
    df_tasks = st.session_state.get("tasks", pd.DataFrame())

    partidas_proy = []
    if fuente == "presupuesto" or (fuente == "auto" and usa_ppto_indep):
        items_ppto = obtener_items_presupuesto_proyecto(proy_name, tc=tc_proy)
        for idx_p, it_p in enumerate(items_ppto, start=1):
            p_raw = safe_str(it_p.get("nombre", f"Partida {idx_p}"))
            p_clean = limpiar_nombre_partida(p_raw, idx_p).upper()
            monto_p = round(safe_float(it_p.get("monto_pactado", 0.0), 0.0), 2)
            contra_p = safe_str(it_p.get("contratista", "")).strip()
            partidas_proy.append((idx_p, p_raw, p_clean, monto_p, contra_p))

    if not partidas_proy and not df_parts.empty and "Proyecto" in df_parts.columns:
        p_sub = df_parts[df_parts["Proyecto"] == proy_name]
        for idx_p, (_, r_p) in enumerate(p_sub.iterrows(), start=1):
            p_raw = safe_str(r_p.get("Nombre_Partida", f"Partida {idx_p}"))
            p_clean = limpiar_nombre_partida(p_raw, idx_p).upper()
            monto_p = 0.0
            contra_p = ""
            if not df_pinfo.empty and "Proyecto" in df_pinfo.columns:
                pi_m = df_pinfo[(df_pinfo["Proyecto"] == proy_name) & (df_pinfo["Nombre_Partida"] == p_raw)]
                if not pi_m.empty:
                    monto_p = safe_float(pi_m["Monto_Pactado"].iloc[0], 0.0)
                    contra_p = safe_str(pi_m["Contratista"].iloc[0]).strip() if "Contratista" in pi_m.columns else ""
            if not df_tasks.empty and "Proyecto" in df_tasks.columns:
                t_m = df_tasks[(df_tasks["Proyecto"] == proy_name) & (df_tasks["Partida"] == p_raw)]
                if not t_m.empty:
                    if monto_p <= 0 and "Presupuesto" in t_m.columns:
                        monto_p = float(pd.to_numeric(t_m["Presupuesto"], errors="coerce").fillna(0.0).sum())
                    if not contra_p and "Contratista" in t_m.columns:
                        cs = [safe_str(x).strip() for x in t_m["Contratista"].dropna().unique().tolist() if safe_str(x).strip()]
                        contra_p = ", ".join(cs)
            partidas_proy.append((idx_p, p_raw, p_clean, round(monto_p, 2), contra_p))

    tiene_ppto_activo = any(m > 0 for _, _, _, m, _ in partidas_proy)
    sync_auto_habilitado = obtener_estado_sincronizacion_presupuesto(proy_name) or (not usa_ppto_indep)

    if data_guardada and isinstance(data_guardada, dict):
        num_sem = max(1, min(30, int(data_guardada.get("num_semanas", 5) or 5)))
        tc_val = safe_float(data_guardada.get("tc", tc_proy), tc_proy)
        if tc_val <= 0:
            tc_val = tc_proy
        cols_pago = obtener_columnas_pago_semanal(num_sem)
        cols_por_pagar = [c for c in data_guardada.get("cols_por_pagar", []) if c in cols_pago]

        filas_c = [
            _normalizar_fila_pago(f, cols_pago, f"Partida {i+1}")
            for i, f in enumerate(data_guardada.get("filas_contratistas", []))
        ]
        fila_ges = _normalizar_fila_pago(
            data_guardada.get("fila_gestion", {"TOTAL": util_proy}),
            cols_pago,
            "Gestión y supervisión de obras",
        )
        fila_gg = _normalizar_fila_pago(
            data_guardada.get("fila_gg", {"TOTAL": gg_proy}),
            cols_pago,
            "Gastos Generales",
        )

        if (sincronizar_partidas or (sync_auto_habilitado and tiene_ppto_activo)) and partidas_proy:
            nuevas_filas_c = []
            indices_usados = set()

            for idx_pos, (idx_p, p_raw, p_nom_u, p_monto, p_contra) in enumerate(partidas_proy):
                match_idxs = [
                    i_f for i_f, f_cand in enumerate(filas_c)
                    if i_f not in indices_usados and _fila_pertenece_a_partida(f_cand, p_raw, p_nom_u, idx_p)
                ]
                if not match_idxs and idx_pos < len(filas_c) and idx_pos not in indices_usados:
                    cand_d = filas_c[idx_pos]["Descripcion"].strip().upper()
                    if cand_d.startswith("PARTIDA "):
                        match_idxs = [idx_pos]

                if len(match_idxs) == 1:
                    i_m = match_idxs[0]
                    indices_usados.add(i_m)
                    f_ex = dict(filas_c[i_m])
                    f_ex["Partida"] = p_nom_u
                    if f_ex["Descripcion"].strip().upper().startswith("PARTIDA "):
                        f_ex["Descripcion"] = p_nom_u
                    if p_monto > 0 and (sincronizar_partidas or safe_float(f_ex.get("TOTAL", 0.0), 0.0) == 0.0):
                        f_ex["TOTAL"] = p_monto
                    if p_contra and not safe_str(f_ex.get("Notas", "")).strip():
                        f_ex["Notas"] = f"Contratista: {p_contra}"
                    nuevas_filas_c.append(_normalizar_fila_pago(f_ex, cols_pago, p_nom_u, p_nom_u))
                elif len(match_idxs) > 1:
                    # Múltiples filas para la misma partida (ej. Eléctricas y Sanitarias dentro de Instalaciones)
                    for i_m in match_idxs:
                        indices_usados.add(i_m)
                        f_ex = dict(filas_c[i_m])
                        f_ex["Partida"] = p_nom_u
                        nuevas_filas_c.append(_normalizar_fila_pago(f_ex, cols_pago, f_ex.get("Descripcion", p_nom_u), p_nom_u))
                else:
                    nota_init = f"Contratista: {p_contra}" if p_contra else ""
                    nuevas_filas_c.append(
                        _normalizar_fila_pago(
                            {"Partida": p_nom_u, "Descripcion": p_nom_u, "TOTAL": p_monto, "Notas": nota_init},
                            cols_pago,
                            p_nom_u,
                            p_nom_u,
                        )
                    )

            # Conservar cualquier fila adicional creada por el usuario
            for i_old, f_old in enumerate(filas_c):
                if i_old not in indices_usados:
                    nuevas_filas_c.append(_normalizar_fila_pago(f_old, cols_pago, f_old.get("Descripcion", ""), f_old.get("Partida", "")))

            filas_c = nuevas_filas_c
            modo_util_row = safe_str(proy_row.get("Modo_Utilidades", "")).strip().lower()
            if util_proy > 0 or sincronizar_partidas or modo_util_row == "exacto":
                fila_ges["TOTAL"] = _monto_fila_cuadro_desde_soles(util_proy, fila_ges, tc_val)
            modo_gg_row = safe_str(proy_row.get("Modo_GG", "")).strip().lower()
            if gg_proy > 0 or sincronizar_partidas or modo_gg_row == "exacto":
                fila_gg["TOTAL"] = _monto_fila_cuadro_desde_soles(gg_proy, fila_gg, tc_val)

        res_data = {
            "num_semanas": num_sem,
            "tc": tc_val,
            "cols_por_pagar": cols_por_pagar,
            "filas_contratistas": filas_c,
            "fila_gestion": fila_ges,
            "fila_gg": fila_gg,
            "semana_activa": safe_str(data_guardada.get("semana_activa", "")).strip(),
            "estado_diseno_general": safe_str(data_guardada.get("estado_diseno_general", "")).strip(),
            "contrato_manual": bool(data_guardada.get("contrato_manual", False)),
            "planificacion_presupuesto": list(data_guardada.get("planificacion_presupuesto", [])) if isinstance(data_guardada.get("planificacion_presupuesto"), list) else [],
            "notas_presupuesto": [
                str(n).strip()
                for n in (data_guardada.get("notas_presupuesto", []) if isinstance(data_guardada.get("notas_presupuesto"), list) else [])
                if str(n or "").strip()
            ],
        }
        if sincronizar_partidas:
            guardar_cuadro_pagos_semanales_proyecto(proy_name, res_data)
        return res_data

    # Inicialización por primera vez para este proyecto
    num_sem = 5
    cols_pago = obtener_columnas_pago_semanal(num_sem)
    if partidas_proy:
        filas_c = [
            _normalizar_fila_pago(
                {"Partida": p_n, "Descripcion": p_n, "TOTAL": p_m, "Notas": f"Contratista: {p_c}" if p_c else ""},
                cols_pago,
                p_n,
                p_n,
            )
            for _, _, p_n, p_m, p_c in partidas_proy
        ]
    else:
        filas_c = [
            _normalizar_fila_pago({"Partida": p_def, "Descripcion": p_def, "TOTAL": 0.0}, cols_pago, p_def, p_def)
            for p_def in PARTIDAS_PAGOS_DEFAULT
        ]

    res_init = {
        "num_semanas": num_sem,
        "tc": tc_proy,
        "cols_por_pagar": [],
        "filas_contratistas": filas_c,
        "fila_gestion": _normalizar_fila_pago({"TOTAL": util_proy}, cols_pago, "Gestión y supervisión de obras"),
        "fila_gg": _normalizar_fila_pago({"TOTAL": gg_proy}, cols_pago, "Gastos Generales"),
        "semana_activa": "",
    }
    return res_init


def obtener_pagado_por_partida_proyecto(proy_name: str) -> dict[str, float]:
    """
    Calcula el monto total PAGADO de cada Partida del proyecto sumando:
    1. Los pagos registrados en el Cuadro de Pagos Semanales (06. COBROS & FINANZAS) para esa Partida
       (incluyendo cuando una Partida tiene múltiples filas de contratistas, ej. Eléctricas y Sanitarias).
    2. Los pagos manuales registrados en `st.session_state.pagos` para esa Partida.
    Retorna un diccionario `{Nombre_Partida_Completo: monto_pagado_total}`.
    """
    resultado_pagado = {}
    df_parts = st.session_state.get("partidas", pd.DataFrame())
    if df_parts.empty or "Proyecto" not in df_parts.columns:
        return resultado_pagado


    p_sub = df_parts[df_parts["Proyecto"] == proy_name]
    if p_sub.empty:
        return resultado_pagado


    data_cuadro = obtener_cuadro_pagos_semanales_proyecto(proy_name)
    res_calc = calcular_resumen_cuadro_pagos_semanales(data_cuadro)
    filas_c_calc = res_calc.get("filas_contratistas", [])
    tc = safe_float(res_calc.get("tc", 3.60), 3.60)
    if tc <= 0:
        tc = 3.60

    df_pagos_man = st.session_state.get("pagos", pd.DataFrame())

    for idx_p, (_, r_p) in enumerate(p_sub.iterrows(), start=1):
        p_raw = safe_str(r_p.get("Nombre_Partida", f"Partida {idx_p}"))
        p_clean = limpiar_nombre_partida(p_raw, idx_p).upper()

        pagado_cuadro = 0.0
        for f_c in filas_c_calc:
            if _fila_pertenece_a_partida(f_c, p_raw, p_clean, idx_p):
                monto_f = safe_float(f_c.get("PAGADO", 0.0), 0.0)
                es_usd = "dólar" in safe_str(f_c.get("Moneda", "")).lower() or "dolar" in safe_str(f_c.get("Moneda", "")).lower()
                pagado_cuadro += monto_f * (tc if es_usd else 1.0)

        pagado_manual = 0.0
        if not df_pagos_man.empty and "Proyecto" in df_pagos_man.columns and "Partida" in df_pagos_man.columns:
            m_man = df_pagos_man[(df_pagos_man["Proyecto"] == proy_name) & (df_pagos_man["Partida"] == p_raw)]
            if not m_man.empty:
                pagado_manual = float(pd.to_numeric(m_man.get("Monto", 0.0), errors="coerce").fillna(0.0).sum())

        resultado_pagado[p_raw] = round(pagado_cuadro + pagado_manual, 2)

    return resultado_pagado



def _leer_cuadro_pagos_json_rapido(proy_name: str, proy_row: dict | None = None) -> dict | None:
    """
    Lee `Pagos_Semanales_JSON` de un proyecto directamente sin recalcular presupuesto ni sanitizar `tasks`.
    Retorna un dict ligero con `cols_pago`, `cols_por_pagar`, `tc`, `fila_gestion` y `fila_gg`, o None si no hay JSON.
    """
    if not proy_name:
        return None
    if proy_row is None:
        df_p = st.session_state.get("proyectos", pd.DataFrame())
        if not isinstance(df_p, pd.DataFrame) or df_p.empty or "Nombre" not in df_p.columns:
            return None
        m = df_p[df_p["Nombre"] == proy_name]
        if m.empty:
            return None
        proy_row = m.iloc[0].to_dict()

    raw_json = safe_str(proy_row.get("Pagos_Semanales_JSON", "")).strip()
    if not raw_json or raw_json[0] != "{":
        return None
    try:
        data_g = json.loads(raw_json)
    except Exception:
        return None
    if not isinstance(data_g, dict):
        return None

    tc_proy = safe_float(proy_row.get("TC_Presupuesto", 3.60), 3.60)
    if tc_proy <= 0:
        tc_proy = 3.60
    tc_val = safe_float(data_g.get("tc", tc_proy), tc_proy)
    if tc_val <= 0:
        tc_val = tc_proy

    num_sem = max(1, min(30, int(data_g.get("num_semanas", 5) or 5)))
    cols_pago = obtener_columnas_pago_semanal(num_sem)
    cols_por_pagar = [c for c in data_g.get("cols_por_pagar", []) if c in cols_pago]

    f_ges_raw = data_g.get("fila_gestion")
    f_gg_raw = data_g.get("fila_gg")
    f_ges = _normalizar_fila_pago(f_ges_raw, cols_pago, "Gestión y supervisión de obras") if isinstance(f_ges_raw, dict) else {}
    f_gg = _normalizar_fila_pago(f_gg_raw, cols_pago, "Gastos Generales") if isinstance(f_gg_raw, dict) else {}

    return {
        "num_semanas": num_sem,
        "tc": tc_val,
        "cols_pago": cols_pago,
        "cols_por_pagar": cols_por_pagar,
        "fila_gestion": f_ges,
        "fila_gg": f_gg,
    }


def _sumar_pagado_soles_fila_rapido(fila: dict, cols_pago: list[str], cols_pp_set: set[str], tc: float) -> float:
    """Suma las columnas pagadas (excluyendo `Por Pagar`) de una fila de Gestión o GG en Soles."""
    if not isinstance(fila, dict) or not fila:
        return 0.0
    pagado_val = 0.0
    for c in cols_pago:
        if c not in cols_pp_set:
            pagado_val += safe_float(fila.get(c, 0.0), 0.0)
    if pagado_val <= 0:
        return 0.0
    mon = safe_str(fila.get("Moneda", "Soles")).lower()
    es_usd = any(tok in mon for tok in ("dolar", "dólar", "usd", "$"))
    return round(pagado_val * (tc if es_usd else 1.0), 2)


def obtener_utilidades_gestion_pagadas_proyecto(proy_name: str) -> float:
    """
    Retorna el monto total PAGADO en Soles de la fila 'Gestión y supervisión de obras'
    en el Cuadro de Pagos Semanales del proyecto `proy_name`
    (excluye columnas marcadas como 'Por Pagar').
    """
    if not proy_name:
        return 0.0
    fast = _leer_cuadro_pagos_json_rapido(proy_name)
    if fast is None:
        return 0.0
    return _sumar_pagado_soles_fila_rapido(
        fast["fila_gestion"], fast["cols_pago"], set(fast["cols_por_pagar"]), fast["tc"]
    )


def obtener_gg_pagados_proyecto(proy_name: str) -> float:
    """
    Retorna el monto total PAGADO en Soles de la fila 'Gastos Generales'
    en el Cuadro de Pagos Semanales del proyecto `proy_name`
    (excluye columnas marcadas como 'Por Pagar').
    """
    if not proy_name:
        return 0.0
    fast = _leer_cuadro_pagos_json_rapido(proy_name)
    if fast is None:
        return 0.0
    return _sumar_pagado_soles_fila_rapido(
        fast["fila_gg"], fast["cols_pago"], set(fast["cols_por_pagar"]), fast["tc"]
    )


def obtener_utilidades_recibidas_estudio(nombres_proyectos: list[str] | None = None) -> dict:
    """
    Calcula las utilidades y gastos generales recibidos en la caja de Venti y su desglose por proyecto,
    sumando directamente los pagos registrados en las filas 'Gestión y supervisión de obras' y
    'Gastos Generales' del Cuadro de Pagos Semanales más los ingresos registrados en `ingresos_socios`.
    """
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    proy_rows_map: dict[str, dict] = {}
    if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Nombre" in df_p.columns:
        for _, r_p in df_p.iterrows():
            nm = safe_str(r_p.get("Nombre", "")).strip()
            if nm and nm not in proy_rows_map:
                proy_rows_map[nm] = r_p.to_dict()

    if nombres_proyectos is None:
        if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Nombre" in df_p.columns:
            mask_act = ~df_p["Archivado"].apply(to_bool) if "Archivado" in df_p.columns else pd.Series(True, index=df_p.index)
            nombres_proyectos = df_p.loc[mask_act, "Nombre"].dropna().astype(str).tolist()
        else:
            nombres_proyectos = []

    por_proyecto: dict[str, dict[str, float]] = {}
    tot_gestion_pagado = 0.0
    tot_gg_pagado = 0.0
    for p_nom in nombres_proyectos:
        p_row = proy_rows_map.get(p_nom)
        fast = _leer_cuadro_pagos_json_rapido(p_nom, proy_row=p_row) if p_row is not None else None
        if fast is not None:
            cols_pp_set = set(fast["cols_por_pagar"])
            g_pag = _sumar_pagado_soles_fila_rapido(fast["fila_gestion"], fast["cols_pago"], cols_pp_set, fast["tc"])
            gg_pag = _sumar_pagado_soles_fila_rapido(fast["fila_gg"], fast["cols_pago"], cols_pp_set, fast["tc"])
        else:
            g_pag = 0.0
            gg_pag = 0.0
        por_proyecto[p_nom] = {
            "gestion_pagado": g_pag,
            "gg_pagado": gg_pag,
            "ingresos_util": 0.0,
            "ingresos_gg": 0.0,
            "total_recibidas": g_pag,
            "total_gg_cobrados": gg_pag,
        }
        tot_gestion_pagado = round(tot_gestion_pagado + g_pag, 2)
        tot_gg_pagado = round(tot_gg_pagado + gg_pag, 2)

    tot_ing_util = 0.0
    tot_ing_gg = 0.0
    df_ing = st.session_state.get("ingresos_socios", pd.DataFrame())
    if isinstance(df_ing, pd.DataFrame) and not df_ing.empty and "Monto" in df_ing.columns:
        valid_proys = set(nombres_proyectos) | {"General"}
        df_sub = df_ing[df_ing["Proyecto"].isin(valid_proys)].copy() if "Proyecto" in df_ing.columns else df_ing.copy()
        if not df_sub.empty:
            cat_col = df_sub["Categoria"].astype(str) if "Categoria" in df_sub.columns else pd.Series("", index=df_sub.index)
            montos = pd.to_numeric(df_sub["Monto"], errors="coerce").fillna(0.0)
            mask_util = cat_col.str.contains("Utilidad|Honorario", case=False, na=False)
            mask_gg = cat_col.str.contains("Gasto|Caja|GG", case=False, na=False)
            tot_ing_util = round(float(montos.loc[mask_util].sum()), 2)
            tot_ing_gg = round(float(montos.loc[mask_gg].sum()), 2)
            if "Proyecto" in df_sub.columns:
                for p_nom in nombres_proyectos:
                    m_p = df_sub["Proyecto"] == p_nom
                    u_p = round(float(montos.loc[m_p & mask_util].sum()), 2)
                    gg_p = round(float(montos.loc[m_p & mask_gg].sum()), 2)
                    otros_p = round(float(montos.loc[m_p & (~mask_util) & (~mask_gg)].sum()), 2)
                    por_proyecto[p_nom]["ingresos_util"] = round(u_p + otros_p, 2)
                    por_proyecto[p_nom]["ingresos_gg"] = gg_p
                    por_proyecto[p_nom]["total_recibidas"] = round(
                        por_proyecto[p_nom]["gestion_pagado"] + u_p + otros_p, 2
                    )
                    por_proyecto[p_nom]["total_gg_cobrados"] = round(
                        por_proyecto[p_nom]["gg_pagado"] + gg_p, 2
                    )

    total_util_recibidas = round(tot_gestion_pagado + tot_ing_util, 2)
    total_gg_cobrados = round(tot_gg_pagado + tot_ing_gg, 2)
    return {
        "total_utilidades_recibidas": total_util_recibidas,
        "gestion_pagado_total": tot_gestion_pagado,
        "gg_pagado_total": tot_gg_pagado,
        "ingresos_util_total": tot_ing_util,
        "ingresos_gg_total": tot_ing_gg,
        "gg_cobrados_total": total_gg_cobrados,
        "total_recibidas_mas_gg": round(total_util_recibidas + total_gg_cobrados, 2),
        "por_proyecto": por_proyecto,
    }


NOTAS_PRESUPUESTO_PREDETERMINADAS_DEFAULT = [
    "El metraje se ajustará al real en obra.",
    "El presupuesto tiene una validez de 15 días calendario.",
    "No incluye trámites ni pagos de licencias municipales o permisos ante la junta de propietarios.",
    "Cualquier partida adicional o modificación solicitada en obra será cotizada y aprobada previamente.",
    "El tipo de cambio referencial se ajustará al vigente en la fecha de cada pago.",
]


def _limpiar_linea_nota_ppto(txt: str) -> str:
    s = str(txt or "").strip()
    s = re.sub(r"^[\•\-\*\u2022]+\s*", "", s).strip()
    return s


def _ruta_presets_notas_ppto() -> str:
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, "brand_assets", "notas_presupuesto_presets.json")


def obtener_notas_predeterminadas_presupuesto() -> list[str]:
    """Retorna la lista de notas predeterminadas del estudio para presupuestos."""
    if "notas_ppto_presets" not in st.session_state or not isinstance(st.session_state.get("notas_ppto_presets"), list):
        cargadas = None
        try:
            ruta = _ruta_presets_notas_ppto()
            if os.path.exists(ruta):
                with open(ruta, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, list):
                    cargadas = [_limpiar_linea_nota_ppto(x) for x in raw if _limpiar_linea_nota_ppto(x)]
        except Exception:
            cargadas = None
        st.session_state["notas_ppto_presets"] = (
            cargadas if cargadas is not None else list(NOTAS_PRESUPUESTO_PREDETERMINADAS_DEFAULT)
        )
    return list(st.session_state["notas_ppto_presets"])


def _persistir_presets_notas_ppto(lista: list[str]):
    st.session_state["notas_ppto_presets"] = list(lista)
    try:
        ruta = _ruta_presets_notas_ppto()
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(lista, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def guardar_nota_predeterminada_presupuesto(texto_nota: str) -> bool:
    """Guarda una nueva nota predeterminada en la biblioteca del estudio."""
    limp = _limpiar_linea_nota_ppto(texto_nota)
    if not limp:
        return False
    actual = obtener_notas_predeterminadas_presupuesto()
    if all(x.lower() != limp.lower() for x in actual):
        actual.append(limp)
        _persistir_presets_notas_ppto(actual)
    return True


def eliminar_nota_predeterminada_presupuesto(texto_nota: str) -> bool:
    """Elimina una nota predeterminada de la biblioteca del estudio."""
    limp = _limpiar_linea_nota_ppto(texto_nota)
    if not limp:
        return False
    actual = obtener_notas_predeterminadas_presupuesto()
    nueva = [x for x in actual if x.lower() != limp.lower()]
    if len(nueva) != len(actual):
        _persistir_presets_notas_ppto(nueva)
        return True
    return False


def obtener_notas_presupuesto_proyecto(proy_name: str, ppto_id: str | None = None) -> list[str]:
    """Obtiene la lista de notas personalizadas que aparecen debajo del presupuesto del proyecto (o de `ppto_id`)."""
    if not proy_name:
        return []
    if _es_ppto_secundario_id(proy_name, ppto_id):
        p_obj = next((p for p in obtener_presupuestos_proyecto(proy_name) if p["id"] == ppto_id), None)
        if p_obj and isinstance(p_obj.get("notas"), list):
            return [_limpiar_linea_nota_ppto(x) for x in p_obj["notas"] if _limpiar_linea_nota_ppto(x)]
        return []
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Nombre" in df_p.columns:
        m = df_p[df_p["Nombre"] == proy_name]
        if not m.empty:
            raw_json = safe_str(m.iloc[0].get("Pagos_Semanales_JSON", "")).strip()
            if raw_json:
                try:
                    d = json.loads(raw_json)
                    if isinstance(d, dict) and isinstance(d.get("notas_presupuesto"), list):
                        return [_limpiar_linea_nota_ppto(x) for x in d["notas_presupuesto"] if _limpiar_linea_nota_ppto(x)]
                except Exception:
                    pass
    mem = st.session_state.get(f"notas_ppto_proy_{proy_name}")
    if isinstance(mem, list):
        return [_limpiar_linea_nota_ppto(x) for x in mem if _limpiar_linea_nota_ppto(x)]
    return []


def guardar_notas_presupuesto_proyecto(proy_name: str, notas, ppto_id: str | None = None) -> list[str]:
    """Guarda las notas personalizadas del presupuesto del proyecto (o de la ventana secundaria `ppto_id`)."""
    if isinstance(notas, str):
        lineas_raw = notas.splitlines()
    elif isinstance(notas, list):
        lineas_raw = [str(x) for x in notas]
    else:
        lineas_raw = []
    limpias = []
    for ln in lineas_raw:
        c = _limpiar_linea_nota_ppto(ln)
        if c and c not in limpias:
            limpias.append(c)
    if _es_ppto_secundario_id(proy_name, ppto_id):
        pptos = obtener_presupuestos_proyecto(proy_name)
        for p_obj in pptos:
            if p_obj["id"] == ppto_id:
                p_obj["notas"] = list(limpias)
                break
        _persistir_presupuestos_proyecto(proy_name, pptos)
        return limpias
    st.session_state[f"notas_ppto_proy_{proy_name}"] = list(limpias)
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Nombre" in df_p.columns:
        m = df_p["Nombre"] == proy_name
        if m.any():
            data_c = obtener_cuadro_pagos_semanales_proyecto(proy_name)
            data_c["notas_presupuesto"] = list(limpias)
            guardar_cuadro_pagos_semanales_proyecto(proy_name, data_c)
    return limpias


def agregar_nota_presupuesto_proyecto(
    proy_name: str,
    texto_nota: str,
    guardar_como_predeterminado: bool = False,
    ppto_id: str | None = None,
) -> list[str]:
    """Agrega una nota al presupuesto del proyecto (o de `ppto_id`) y opcionalmente la guarda como predeterminado."""
    limp = _limpiar_linea_nota_ppto(texto_nota)
    actual = obtener_notas_presupuesto_proyecto(proy_name, ppto_id=ppto_id)
    if limp and all(x.lower() != limp.lower() for x in actual):
        actual.append(limp)
        guardar_notas_presupuesto_proyecto(proy_name, actual, ppto_id=ppto_id)
    if limp and guardar_como_predeterminado:
        guardar_nota_predeterminada_presupuesto(limp)
    return actual


def eliminar_nota_presupuesto_proyecto(proy_name: str, idx_o_texto, ppto_id: str | None = None) -> list[str]:
    """Elimina una nota del presupuesto del proyecto (o de `ppto_id`) por índice (0-based) o por texto."""
    actual = obtener_notas_presupuesto_proyecto(proy_name, ppto_id=ppto_id)
    if isinstance(idx_o_texto, int):
        if 0 <= idx_o_texto < len(actual):
            actual.pop(idx_o_texto)
    else:
        limp = _limpiar_linea_nota_ppto(str(idx_o_texto or ""))
        actual = [x for x in actual if x.lower() != limp.lower()]
    return guardar_notas_presupuesto_proyecto(proy_name, actual, ppto_id=ppto_id)


def _normalizar_item_planificacion_ppto(raw: dict, idx_1b: int) -> dict:
    nom_raw = safe_str(raw.get("partida", raw.get("Partida", f"Partida {idx_1b}"))).strip() or f"Partida {idx_1b}"
    nom_limp = limpiar_nombre_partida(nom_raw, idx_1b) or f"Partida {idx_1b}"
    nom_comp = formatear_nombre_partida(idx_1b, nom_limp)
    n_cots = max(1, min(15, int(safe_float(raw.get("num_cotizaciones", 2), 2) or 1)))
    cots_raw = raw.get("cotizaciones", []) if isinstance(raw.get("cotizaciones"), list) else []
    cots_norm = []
    for i_c in range(n_cots):
        c_it = cots_raw[i_c] if (i_c < len(cots_raw) and isinstance(cots_raw[i_c], dict)) else {}
        cots_norm.append({
            "contratista": safe_str(c_it.get("contratista", c_it.get("Contratista", ""))).strip(),
            "monto": round(max(0.0, safe_float(c_it.get("monto", c_it.get("Monto", 0.0)), 0.0)), 2),
            "entregado": bool(to_bool(c_it.get("entregado", c_it.get("Entregado", False)))),
            "notas": safe_str(c_it.get("notas", c_it.get("Notas", ""))).strip(),
        })
    elegida = int(safe_float(raw.get("cotizacion_elegida", -1), -1))
    if not (0 <= elegida < n_cots):
        elegida = -1
    return {
        "id": safe_str(raw.get("id", "")).strip() or f"pp_{idx_1b}",
        "partida": nom_comp,
        "nombre_limpio": nom_limp,
        "num_cotizaciones": n_cots,
        "cotizacion_elegida": elegida,
        "cotizaciones": cots_norm,
    }


def obtener_estado_diseno_proyecto(proy_name: str) -> str:
    """Obtiene el estado general del diseño del proyecto."""
    if not proy_name:
        return "⚪ Pendiente"
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Nombre" in df_p.columns:
        m = df_p[df_p["Nombre"] == proy_name]
        if not m.empty:
            raw_json = safe_str(m.iloc[0].get("Pagos_Semanales_JSON", "")).strip()
            if raw_json:
                try:
                    d = json.loads(raw_json)
                    if isinstance(d, dict) and safe_str(d.get("estado_diseno_general", "")).strip():
                        return safe_str(d["estado_diseno_general"]).strip()
                except Exception:
                    pass
    mem = safe_str(st.session_state.get(f"est_diseno_gen_{proy_name}", "")).strip()
    if mem:
        return mem
    df_f = st.session_state.get("fases", pd.DataFrame())
    if isinstance(df_f, pd.DataFrame) and not df_f.empty and "Proyecto" in df_f.columns:
        f_p = df_f[df_f["Proyecto"] == proy_name]
        if not f_p.empty:
            aprob_cnt = int((f_p["Aprobado_Cliente"].apply(to_bool) | f_p["Estado"].astype(str).str.contains("Aprob", case=False, na=False)).sum())
            if aprob_cnt >= len(f_p):
                return "🟢 Aprobado"
            if aprob_cnt > 0:
                return "🟡 En proceso"
    return "⚪ Pendiente"


def guardar_estado_diseno_proyecto(proy_name: str, nuevo_estado: str) -> str:
    """Guarda el estado general del diseño del proyecto."""
    est = safe_str(nuevo_estado).strip() or "⚪ Pendiente"
    st.session_state[f"est_diseno_gen_{proy_name}"] = est
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Nombre" in df_p.columns:
        if (df_p["Nombre"] == proy_name).any():
            data_c = obtener_cuadro_pagos_semanales_proyecto(proy_name)
            data_c["estado_diseno_general"] = est
            guardar_cuadro_pagos_semanales_proyecto(proy_name, data_c)
    return est


def obtener_planificacion_presupuesto_proyecto(proy_name: str) -> list[dict]:
    """
    Obtiene la lista de partidas planificadas para el presupuesto del proyecto junto con sus cotizaciones
    por contratista, monto y estado (Entregado / Pendiente), sincronizada con las partidas del proyecto.
    """
    if not proy_name:
        return []
    guardados = []
    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Nombre" in df_p.columns:
        m = df_p[df_p["Nombre"] == proy_name]
        if not m.empty:
            raw_json = safe_str(m.iloc[0].get("Pagos_Semanales_JSON", "")).strip()
            if raw_json:
                try:
                    d = json.loads(raw_json)
                    if isinstance(d, dict) and isinstance(d.get("planificacion_presupuesto"), list):
                        guardados = [x for x in d["planificacion_presupuesto"] if isinstance(x, dict)]
                except Exception:
                    pass
    if not guardados:
        mem = st.session_state.get(f"plan_ppto_{proy_name}")
        if isinstance(mem, list):
            guardados = [x for x in mem if isinstance(x, dict)]

    df_parts = st.session_state.get("partidas", pd.DataFrame())
    partidas_actuales = (
        df_parts[df_parts["Proyecto"] == proy_name]["Nombre_Partida"].dropna().astype(str).tolist()
        if isinstance(df_parts, pd.DataFrame) and not df_parts.empty and "Proyecto" in df_parts.columns
        else []
    )

    if guardados:
        return [_normalizar_item_planificacion_ppto(it, i + 1) for i, it in enumerate(guardados)]

    return [
        _normalizar_item_planificacion_ppto({"partida": f"0{i}. Partida {i}", "num_cotizaciones": 2}, i)
        for i in range(1, 4)
    ]


def guardar_planificacion_presupuesto_proyecto(
    proy_name: str,
    items: list[dict],
    sincronizar_partidas_ppto: bool = False,
) -> list[dict]:
    """Guarda el borrador de planificación de presupuesto (partidas y cotizaciones) de forma independiente al Presupuesto."""
    norm_list = [
        _normalizar_item_planificacion_ppto(it, i + 1)
        for i, it in enumerate(items or [])
        if isinstance(it, dict)
    ]
    if not norm_list:
        norm_list = [_normalizar_item_planificacion_ppto({"partida": "01. Partida 1", "num_cotizaciones": 2}, 1)]

    st.session_state[f"plan_ppto_{proy_name}"] = list(norm_list)

    df_p = st.session_state.get("proyectos", pd.DataFrame())
    if isinstance(df_p, pd.DataFrame) and not df_p.empty and "Nombre" in df_p.columns:
        if (df_p["Nombre"] == proy_name).any():
            data_c = obtener_cuadro_pagos_semanales_proyecto(proy_name)
            data_c["planificacion_presupuesto"] = list(norm_list)
            guardar_cuadro_pagos_semanales_proyecto(proy_name, data_c)
    return norm_list


def resumen_planificacion_presupuesto(items: list[dict]) -> dict:
    """Calcula métricas comparativas de las cotizaciones por partida (entregadas, pendientes y monto óptimo estimado)."""
    tot_partidas = len(items or [])
    tot_cots = 0
    entregadas = 0
    pendientes = 0
    partidas_con_entrega = 0
    monto_estimado = 0.0

    for it in (items or []):
        cots = it.get("cotizaciones", []) if isinstance(it, dict) else []
        elegida = int(it.get("cotizacion_elegida", -1)) if isinstance(it, dict) else -1
        tiene_ent = False
        montos_entregados = []
        montos_todos = []
        for idx_c, c in enumerate(cots):
            tot_cots += 1
            m_c = round(safe_float(c.get("monto", 0.0), 0.0), 2)
            is_ent = bool(c.get("entregado", False))
            if is_ent:
                entregadas += 1
                tiene_ent = True
                if m_c > 0:
                    montos_entregados.append((idx_c, m_c, safe_str(c.get("contratista", ""))))
            else:
                pendientes += 1
            if m_c > 0:
                montos_todos.append((idx_c, m_c, safe_str(c.get("contratista", ""))))

        if tiene_ent:
            partidas_con_entrega += 1

        if 0 <= elegida < len(cots) and safe_float(cots[elegida].get("monto", 0.0), 0.0) > 0:
            monto_estimado += safe_float(cots[elegida].get("monto", 0.0), 0.0)
        elif montos_entregados:
            monto_estimado += min(x[1] for x in montos_entregados)
        elif montos_todos:
            monto_estimado += min(x[1] for x in montos_todos)

    return {
        "total_partidas": tot_partidas,
        "total_cotizaciones": tot_cots,
        "cotizaciones_entregadas": entregadas,
        "cotizaciones_pendientes": pendientes,
        "partidas_con_entrega": partidas_con_entrega,
        "partidas_sin_entrega": max(0, tot_partidas - partidas_con_entrega),
        "monto_estimado_optimo": round(monto_estimado, 2),
    }


def aplicar_cotizacion_planificada_a_presupuesto(
    proy_name: str,
    idx_partida_0b: int,
    idx_cotizacion_0b: int,
    elegida: bool = True,
) -> bool:
    """
    Marca o desmarca la cotización `idx_cotizacion_0b` como la elegida para la partida `idx_partida_0b`
    en el borrador de planificación (sin alterar las partidas de 03. PRESUPUESTO).
    """
    items = obtener_planificacion_presupuesto_proyecto(proy_name)
    if not (0 <= idx_partida_0b < len(items)):
        return False
    it = items[idx_partida_0b]
    cots = it.get("cotizaciones", [])
    if not (0 <= idx_cotizacion_0b < len(cots)):
        return False
    if elegida:
        it["cotizacion_elegida"] = int(idx_cotizacion_0b)
    elif int(it.get("cotizacion_elegida", -1)) == int(idx_cotizacion_0b):
        it["cotizacion_elegida"] = -1
    guardar_planificacion_presupuesto_proyecto(proy_name, items, sincronizar_partidas_ppto=False)
    return True


def guardar_cuadro_pagos_semanales_proyecto(proy_name: str, data_cuadro: dict):
    """Guarda el estado del Cuadro de Pagos Semanales en `st.session_state.proyectos`."""
    if isinstance(data_cuadro, dict) and "notas_presupuesto" not in data_cuadro:
        notas_exist = obtener_notas_presupuesto_proyecto(proy_name)
        if notas_exist:
            data_cuadro = {**data_cuadro, "notas_presupuesto": notas_exist}
    if isinstance(data_cuadro, dict):
        df_p_prev = st.session_state.get("proyectos", pd.DataFrame())
        if isinstance(df_p_prev, pd.DataFrame) and not df_p_prev.empty and "Nombre" in df_p_prev.columns:
            m_prev = df_p_prev[df_p_prev["Nombre"] == proy_name]
            if not m_prev.empty:
                raw_prev = safe_str(m_prev.iloc[0].get("Pagos_Semanales_JSON", "")).strip()
                if raw_prev:
                    try:
                        d_prev = json.loads(raw_prev)
                        if isinstance(d_prev, dict):
                            for k_pres in ("planificacion_presupuesto", "estado_diseno_general", "notas_presupuesto", "contrato_manual"):
                                if k_pres not in data_cuadro and k_pres in d_prev:
                                    data_cuadro = {**data_cuadro, k_pres: d_prev[k_pres]}
                    except Exception:
                        pass

    if "proyectos" not in st.session_state or st.session_state.proyectos.empty:
        return
    if "Pagos_Semanales_JSON" not in st.session_state.proyectos.columns:
        st.session_state.proyectos["Pagos_Semanales_JSON"] = ""
    if st.session_state.proyectos["Pagos_Semanales_JSON"].dtype != object:
        st.session_state.proyectos["Pagos_Semanales_JSON"] = (
            st.session_state.proyectos["Pagos_Semanales_JSON"].fillna("").astype(str).replace({"nan": "", "None": ""}).astype(object)
        )

    mask = st.session_state.proyectos["Nombre"] == proy_name
    if mask.any():
        idx_p = st.session_state.proyectos[mask].index[0]
        st.session_state.proyectos.at[idx_p, "Pagos_Semanales_JSON"] = json.dumps(data_cuadro, ensure_ascii=False)


def _monto_soles_desde_fila_cuadro(fila: dict, tc_cuadro: float) -> float:
    """Convierte el campo TOTAL de una fila del Cuadro de Pagos a Soles usando `tc_cuadro`."""
    tot_val = max(0.0, safe_float((fila or {}).get("TOTAL", 0.0), 0.0))
    moneda_f = safe_str((fila or {}).get("Moneda", "Soles")).lower()
    if ("dolar" in moneda_f or "dólar" in moneda_f or "usd" in moneda_f) and tc_cuadro > 0:
        return round(tot_val * tc_cuadro, 2)
    return round(tot_val, 2)


def _monto_fila_cuadro_desde_soles(monto_soles: float, fila: dict, tc_cuadro: float) -> float:
    """Convierte un monto en Soles a la moneda de `fila` ('Soles' o 'Dólares') usando `tc_cuadro`."""
    soles_val = round(max(0.0, safe_float(monto_soles, 0.0)), 2)
    moneda_f = safe_str((fila or {}).get("Moneda", "Soles")).lower()
    if ("dolar" in moneda_f or "dólar" in moneda_f or "usd" in moneda_f) and tc_cuadro > 0:
        return round(soles_val / tc_cuadro, 2)
    return soles_val


def _aplicar_widget_cfg_ppto_seguro(proy_name: str, tipo: str, monto_soles: float):
    """Actualiza las claves de sesión de 03. PRESUPUESTO sin fallar si los widgets ya se renderizaron."""
    suf = "util" if tipo == "util" else "gg"
    pend_key = f"_pending_sync_ppto_cfg_{proy_name}"
    pend_map = dict(st.session_state.get(pend_key, {}) if isinstance(st.session_state.get(pend_key), dict) else {})
    pend_map[suf] = round(max(0.0, safe_float(monto_soles, 0.0)), 2)
    st.session_state[pend_key] = pend_map
    try:
        st.session_state[f"cfg_modo_{suf}_{proy_name}"] = "monto"
        st.session_state[f"cfg_{suf}_monto_{proy_name}"] = float(pend_map[suf])
        st.session_state.pop(f"cfg_{suf}_pct_{proy_name}", None)
    except Exception:
        pass


def _sincronizar_gestion_gg_cuadro_a_proyecto(
    proy_name: str,
    tc_cuadro: float,
    fila_ges=None,
    fila_gg=None,
):
    """
    Sincroniza los montos TOTAL editados en Gestión y/o Gastos Generales del Cuadro de Pagos
    hacia Utilidades, GG_Presupuesto y Presupuesto del proyecto en modo 'exacto'.
    """
    if (fila_ges is None and fila_gg is None) or "proyectos" not in st.session_state:
        return
    df_p = st.session_state.proyectos
    if df_p.empty or "Nombre" not in df_p.columns:
        return
    mask = df_p["Nombre"] == proy_name
    if not mask.any():
        return
    idx_p = df_p[mask].index[0]
    tc_eff = safe_float(tc_cuadro, 3.60)
    if tc_eff <= 0:
        tc_eff = 3.60

    for col_txt in ("Modo_GG", "Modo_Utilidades"):
        if col_txt not in df_p.columns:
            df_p[col_txt] = ""
        elif df_p[col_txt].dtype != object:
            df_p[col_txt] = df_p[col_txt].fillna("").astype(str).replace({"nan": "", "None": ""}).astype(object)
    for col_num in ("Monto_Fijo_GG", "Monto_Fijo_Utilidades", "GG_Presupuesto", "Utilidades"):
        if col_num not in df_p.columns:
            df_p[col_num] = 0.0
        else:
            df_p[col_num] = pd.to_numeric(df_p[col_num], errors="coerce").fillna(0.0).astype(float)

    if fila_ges is not None:
        soles_ges = _monto_soles_desde_fila_cuadro(fila_ges, tc_eff)
        df_p.at[idx_p, "Modo_Utilidades"] = "exacto"
        df_p.at[idx_p, "Monto_Fijo_Utilidades"] = float(soles_ges)
        df_p.at[idx_p, "Utilidades"] = float(soles_ges)
        _aplicar_widget_cfg_ppto_seguro(proy_name, "util", soles_ges)

    if fila_gg is not None:
        soles_gg = _monto_soles_desde_fila_cuadro(fila_gg, tc_eff)
        df_p.at[idx_p, "Modo_GG"] = "exacto"
        df_p.at[idx_p, "Monto_Fijo_GG"] = float(soles_gg)
        df_p.at[idx_p, "GG_Presupuesto"] = float(soles_gg)
        _aplicar_widget_cfg_ppto_seguro(proy_name, "gg", soles_gg)

    df_parts = st.session_state.get("partidas", pd.DataFrame())
    if not df_parts.empty and "Proyecto" in df_parts.columns and not df_parts[df_parts["Proyecto"] == proy_name].empty:
        recalcular_totales_presupuesto_proyecto(proy_name, sincronizar_pactado=False)


def aplicar_edicion_inline_cuadro_pagos(proy_name: str, payload_raw) -> bool:
    """
    Aplica ediciones realizadas directamente sobre el Cuadro de Pagos principal (tanto en vista normal
    como en modo Pantalla Completa): edición de montos, totales, descripción, moneda, notas de pago,
    estado 'Por Pagar' y agregado/eliminación de filas de contratistas.
    """
    if not payload_raw:
        return False
    if isinstance(payload_raw, str):
        s_clean = payload_raw.strip()
        if not s_clean:
            return False
        try:
            payload = json.loads(s_clean)
        except Exception:
            return False
    elif isinstance(payload_raw, dict):
        payload = payload_raw
    else:
        return False

    if not isinstance(payload, dict):
        return False

    data_cuadro = obtener_cuadro_pagos_semanales_proyecto(proy_name)
    num_sem = max(1, min(30, int(data_cuadro.get("num_semanas", 5) or 5)))
    cols_pago = obtener_columnas_pago_semanal(num_sem)
    filas_c = list(data_cuadro.get("filas_contratistas", []))
    fila_ges = dict(data_cuadro.get("fila_gestion", {}))
    fila_gg = dict(data_cuadro.get("fila_gg", {}))
    cols_pp = list(data_cuadro.get("cols_por_pagar", []))

    action = safe_str(payload.get("action", "edit_cells")).strip()
    ts_val = safe_str(payload.get("ts", "")).strip()
    if ts_val:
        last_ts_key = f"_last_pagos_bridge_ts_{proy_name}"
        if st.session_state.get(last_ts_key) == ts_val:
            return False
        st.session_state[last_ts_key] = ts_val

    sync_flags = {"gestion": False, "gg": False}

    def _apply_single_edit(ed: dict):
        r_type = safe_str(ed.get("row_type", "contratista")).strip()
        r_idx = int(ed.get("row_idx", 0) or 0)
        field = safe_str(ed.get("field") or ed.get("col") or "").strip()
        val = ed.get("value")
        has_nota_pago = ("nota_pago" in ed) or ("nota" in ed)
        nota_pago_val = safe_str(ed.get("nota_pago") if "nota_pago" in ed else ed.get("nota", "")).strip()

        target = None
        if r_type == "contratista":
            if 0 <= r_idx < len(filas_c):
                target = filas_c[r_idx]
        elif r_type == "gestion":
            target = fila_ges
        elif r_type == "gg":
            target = fila_gg

        if target is None or not field:
            return

        if "notas_row" in ed:
            target["Notas"] = safe_str(ed.get("notas_row", "")).strip()

        if field in ("Descripcion", "Partida", "Notas", "Moneda"):
            if val is not None:
                s_v = safe_str(val).strip()
                if field == "Moneda":
                    target["Moneda"] = "Dólares" if ("dolar" in s_v.lower() or "dólar" in s_v.lower() or "usd" in s_v.lower()) else "Soles"
                    if r_type in ("gestion", "gg"):
                        sync_flags[r_type] = True
                elif field == "Descripcion":
                    if s_v:
                        target["Descripcion"] = s_v
                else:
                    target[field] = s_v
        elif field == "TOTAL" or field in cols_pago:
            if val is not None:
                if isinstance(val, str):
                    v_clean = re.sub(r"[^\d.\-]", "", val.replace(",", ""))
                    num_v = safe_float(v_clean, 0.0)
                else:
                    num_v = safe_float(val, 0.0)
                target[field] = round(max(0.0, num_v), 2)
            if r_type in ("gestion", "gg") and field == "TOTAL" and val is not None:
                sync_flags[r_type] = True
            if has_nota_pago and field in cols_pago:
                np_map = dict(target.get("Notas_Pagos", {}) if isinstance(target.get("Notas_Pagos"), dict) else {})
                if nota_pago_val:
                    np_map[field] = nota_pago_val
                else:
                    np_map.pop(field, None)
                target["Notas_Pagos"] = np_map

    def _sync_semana_activa(col_w: str):
        if col_w:
            data_cuadro["semana_activa"] = col_w
            st.session_state[f"sel_sem_resumen_{proy_name}"] = col_w

    def _build_pago_entry(src: dict, col_w: str, existing_id: str = "", r_type: str = "contratista") -> dict:
        contra_val = (
            BENEFICIARIO_CAJA_VENTI
            if r_type in ("gestion", "gg")
            else safe_str(src.get("contratista", src.get("Contratista", ""))).strip()
        )
        return {
            "id": existing_id or safe_str(src.get("id", "")).strip() or f"pg_{uuid.uuid4().hex[:8]}",
            "contratista": contra_val,
            "tipo": _normalizar_tipo_pago_cuadro(src.get("tipo", src.get("Tipo", "")), col_w),
            "fecha": _normalizar_fecha_pago_iso(src.get("fecha", src.get("Fecha", ""))),
            "monto": round(max(0.0, safe_float(src.get("monto", src.get("Monto", 0.0)), 0.0)), 2),
            "nota": safe_str(src.get("nota", src.get("Nota", ""))).strip(),
        }

    if action in ("add_payment", "replace_legacy_with_payment"):
        r_type = safe_str(payload.get("row_type", "contratista")).strip()
        r_idx = int(payload.get("row_idx", 0) or 0)
        col_w = _normalizar_col_pago_name(payload.get("field") or payload.get("col") or "", cols_pago)
        target = _resolver_fila_target_cuadro(filas_c, fila_ges, fila_gg, r_type, r_idx)
        pago_new = _build_pago_entry(payload, col_w, r_type=r_type)
        legacy_con_def = BENEFICIARIO_CAJA_VENTI if r_type in ("gestion", "gg") else ""
        if target is not None and col_w in cols_pago and pago_new["monto"] > 0:
            cell_payments_raw = payload.get("cell_payments")
            if isinstance(cell_payments_raw, list) and action == "add_payment":
                for cp_item in cell_payments_raw:
                    if isinstance(cp_item, dict):
                        cp_norm = _build_pago_entry(cp_item, col_w, r_type=r_type)
                        if cp_norm["monto"] > 0 and cp_norm["id"] != pago_new["id"]:
                            registrar_pago_en_fila_dict(
                                target=target,
                                col_w=col_w,
                                contratista=cp_norm["contratista"],
                                tipo=cp_norm["tipo"],
                                fecha=cp_norm["fecha"],
                                monto=cp_norm["monto"],
                                nota=cp_norm["nota"],
                                preserve_legacy=bool(payload.get("preserve_legacy", True)),
                                replace_all=False,
                                payment_id=cp_norm["id"],
                                default_legacy_contratista=legacy_con_def,
                            )
            registrar_pago_en_fila_dict(
                target=target,
                col_w=col_w,
                contratista=pago_new["contratista"],
                tipo=pago_new["tipo"],
                fecha=pago_new["fecha"],
                monto=pago_new["monto"],
                nota=pago_new["nota"],
                preserve_legacy=bool(payload.get("preserve_legacy", True)),
                replace_all=(action == "replace_legacy_with_payment"),
                payment_id=pago_new["id"],
                default_legacy_contratista=legacy_con_def,
            )
            _sync_semana_activa(col_w)
    elif action == "edit_payment":
        r_type = safe_str(payload.get("row_type", "contratista")).strip()
        r_idx = int(payload.get("row_idx", 0) or 0)
        col_w = _normalizar_col_pago_name(payload.get("field") or payload.get("col") or "", cols_pago)
        pid = safe_str(payload.get("payment_id") or payload.get("id") or "").strip()
        target = _resolver_fila_target_cuadro(filas_c, fila_ges, fila_gg, r_type, r_idx)
        if target is not None and col_w in cols_pago and pid:
            pd_map = dict(target.get("Pagos_Detalle", {}) if isinstance(target.get("Pagos_Detalle"), dict) else {})
            cur_list = _normalizar_detalle_pagos_celda(pd_map.get(col_w, []), col_w)
            upd_list = []
            for p in cur_list:
                if p.get("id") == pid:
                    upd = _build_pago_entry(payload, col_w, existing_id=pid, r_type=r_type)
                    if upd["monto"] > 0:
                        upd_list.append(upd)
                else:
                    upd_list.append(p)
            if upd_list:
                pd_map[col_w] = upd_list
                target[col_w] = round(sum(p["monto"] for p in upd_list), 2)
            else:
                pd_map.pop(col_w, None)
                target[col_w] = 0.0
            target["Pagos_Detalle"] = pd_map
            _sync_semana_activa(col_w)
    elif action == "delete_payment":
        r_type = safe_str(payload.get("row_type", "contratista")).strip()
        r_idx = int(payload.get("row_idx", 0) or 0)
        col_w = _normalizar_col_pago_name(payload.get("field") or payload.get("col") or "", cols_pago)
        pid = safe_str(payload.get("payment_id") or payload.get("id") or "").strip()
        target = _resolver_fila_target_cuadro(filas_c, fila_ges, fila_gg, r_type, r_idx)
        if target is not None and col_w in cols_pago and pid:
            pd_map = dict(target.get("Pagos_Detalle", {}) if isinstance(target.get("Pagos_Detalle"), dict) else {})
            cur_list = _normalizar_detalle_pagos_celda(pd_map.get(col_w, []), col_w)
            rem_list = [p for p in cur_list if p.get("id") != pid]
            if rem_list:
                pd_map[col_w] = rem_list
                target[col_w] = round(sum(p["monto"] for p in rem_list), 2)
            else:
                pd_map.pop(col_w, None)
                target[col_w] = 0.0
            target["Pagos_Detalle"] = pd_map
            _sync_semana_activa(col_w)
    elif action == "clear_legacy_cell":
        r_type = safe_str(payload.get("row_type", "contratista")).strip()
        r_idx = int(payload.get("row_idx", 0) or 0)
        col_w = _normalizar_col_pago_name(payload.get("field") or payload.get("col") or "", cols_pago)
        target = _resolver_fila_target_cuadro(filas_c, fila_ges, fila_gg, r_type, r_idx)
        if target is not None and col_w in cols_pago:
            pd_map = dict(target.get("Pagos_Detalle", {}) if isinstance(target.get("Pagos_Detalle"), dict) else {})
            pd_map.pop(col_w, None)
            target["Pagos_Detalle"] = pd_map
            target[col_w] = 0.0
            _sync_semana_activa(col_w)
    elif action == "select_week":
        col_raw = safe_str(payload.get("col") or payload.get("semana") or "").strip()
        if col_raw.upper() == "ALL":
            _sync_semana_activa("ALL")
        else:
            col_w = _normalizar_col_pago_name(col_raw, cols_pago)
            if col_w in cols_pago:
                _sync_semana_activa(col_w)
    elif action == "edit_cells":
        edits = payload.get("edits", [])
        if isinstance(edits, list):
            for ed_item in edits:
                if isinstance(ed_item, dict):
                    _apply_single_edit(ed_item)
        elif "field" in payload:
            _apply_single_edit(payload)
    elif action == "toggle_por_pagar":
        col_t = safe_str(payload.get("col", "")).strip()
        if col_t in cols_pago:
            if col_t in cols_pp:
                cols_pp.remove(col_t)
            else:
                cols_pp.append(col_t)
            data_cuadro["cols_por_pagar"] = cols_pp
            st.session_state.pop(f"por_pagar_cols_{proy_name}", None)
    elif action == "add_row":
        part_name = safe_str(payload.get("Partida") or payload.get("partida") or "").strip() or (filas_c[-1].get("Partida", "General") if filas_c else "General")
        desc_name = safe_str(payload.get("Descripcion", "")).strip() or f"{part_name} — Nuevo Contratista"
        mon_name = safe_str(payload.get("Moneda", "Soles")).strip() or "Soles"
        tot_val = round(safe_float(payload.get("TOTAL", 0.0), 0.0), 2)
        notas_txt = safe_str(payload.get("Notas", "")).strip()
        nueva_f = _normalizar_fila_pago(
            {"Partida": part_name, "Descripcion": desc_name, "Moneda": mon_name, "TOTAL": tot_val, "Notas": notas_txt},
            cols_pago,
            desc_name,
            part_name,
        )
        filas_c.append(nueva_f)
    elif action == "delete_row":
        r_idx = int(payload.get("row_idx", -1))
        if len(filas_c) > 1 and 0 <= r_idx < len(filas_c):
            filas_c.pop(r_idx)

    data_cuadro["filas_contratistas"] = [
        _normalizar_fila_pago(f, cols_pago, f.get("Descripcion", f"Partida {i+1}"), f.get("Partida", ""))
        for i, f in enumerate(filas_c)
    ]
    data_cuadro["fila_gestion"] = _normalizar_fila_pago(fila_ges, cols_pago, "Gestión y supervisión de obras")
    data_cuadro["fila_gg"] = _normalizar_fila_pago(fila_gg, cols_pago, "Gastos Generales")
    if sync_flags["gestion"] or sync_flags["gg"]:
        _sincronizar_gestion_gg_cuadro_a_proyecto(
            proy_name,
            safe_float(data_cuadro.get("tc", 3.60), 3.60),
            fila_ges=data_cuadro["fila_gestion"] if sync_flags["gestion"] else None,
            fila_gg=data_cuadro["fila_gg"] if sync_flags["gg"] else None,
        )
    guardar_cuadro_pagos_semanales_proyecto(proy_name, data_cuadro)
    return True


def calcular_resumen_cuadro_pagos_semanales(data_cuadro: dict) -> dict:
    """
    Calcula PAGADO, POR_PAGAR y SALDO de cada fila, así como las filas de cierre:
    SUB TOTAL (Contratistas), Gestión y supervisión de obras, Gastos Generales,
    TOTAL (Soles) y TOTAL (Dólares).
    """
    num_sem = max(1, min(30, int(data_cuadro.get("num_semanas", 5) or 5)))
    tc = safe_float(data_cuadro.get("tc", 3.60), 3.60)
    if tc <= 0:
        tc = 3.60
    cols_pago = obtener_columnas_pago_semanal(num_sem)
    cols_por_pagar = set(data_cuadro.get("cols_por_pagar", []))
    cols_pagadas = [c for c in cols_pago if c not in cols_por_pagar]

    def _enriquecer_fila(f_raw: dict, default_desc: str = "") -> dict:
        f = _normalizar_fila_pago(f_raw, cols_pago, default_desc)
        pagado = round(sum(safe_float(f.get(c, 0.0), 0.0) for c in cols_pagadas), 2)
        por_pagar = round(sum(safe_float(f.get(c, 0.0), 0.0) for c in cols_pago if c in cols_por_pagar), 2)
        saldo = round(f["TOTAL"] - pagado, 2)
        f["PAGADO"] = pagado
        f["POR_PAGAR"] = por_pagar
        f["SALDO"] = saldo
        return f

    filas_c_calc = [
        _enriquecer_fila(f, f"Partida {i+1}")
        for i, f in enumerate(data_cuadro.get("filas_contratistas", []))
    ]

    sub_total = {
        "Descripcion": "SUB TOTAL",
        "Moneda": "Soles",
        "TOTAL": round(sum(f["TOTAL"] for f in filas_c_calc), 2),
    }
    for c in cols_pago:
        sub_total[c] = round(sum(f[c] for f in filas_c_calc), 2)
    sub_total["PAGADO"] = round(sum(f["PAGADO"] for f in filas_c_calc), 2)
    sub_total["POR_PAGAR"] = round(sum(f["POR_PAGAR"] for f in filas_c_calc), 2)
    sub_total["SALDO"] = round(sum(f["SALDO"] for f in filas_c_calc), 2)
    sub_total["Notas"] = ""

    fila_ges_calc = _enriquecer_fila(data_cuadro.get("fila_gestion", {}), "Gestión y supervisión de obras")
    fila_gg_calc = _enriquecer_fila(data_cuadro.get("fila_gg", {}), "Gastos Generales")

    filas_principales = [sub_total, fila_ges_calc, fila_gg_calc]
    total_soles = {
        "Descripcion": "TOTAL",
        "Moneda": "Soles",
        "TOTAL": round(sum(r["TOTAL"] for r in filas_principales), 2),
    }
    for c in cols_pago:
        total_soles[c] = round(sum(r[c] for r in filas_principales), 2)
    total_soles["PAGADO"] = round(sum(r["PAGADO"] for r in filas_principales), 2)
    total_soles["POR_PAGAR"] = round(sum(r["POR_PAGAR"] for r in filas_principales), 2)
    total_soles["SALDO"] = round(sum(r["SALDO"] for r in filas_principales), 2)
    total_soles["Notas"] = ""

    total_dolares = {
        "Descripcion": "",
        "Moneda": "Dólares",
        "TOTAL": round(total_soles["TOTAL"] / tc, 2),
    }
    for c in cols_pago:
        total_dolares[c] = round(total_soles[c] / tc, 2)
    total_dolares["PAGADO"] = round(total_soles["PAGADO"] / tc, 2)
    total_dolares["POR_PAGAR"] = round(total_soles["POR_PAGAR"] / tc, 2)
    total_dolares["SALDO"] = round(total_soles["SALDO"] / tc, 2)
    total_dolares["Notas"] = f"TC: {tc:.2f}"

    return {
        "num_semanas": num_sem,
        "tc": tc,
        "cols_pago": cols_pago,
        "cols_por_pagar": list(cols_por_pagar),
        "filas_contratistas": filas_c_calc,
        "sub_total": sub_total,
        "fila_gestion": fila_ges_calc,
        "fila_gg": fila_gg_calc,
        "total_soles": total_soles,
        "total_dolares": total_dolares,
    }


def exportar_cuadro_pagos_semanales_excel(
    proy_name: str,
    data_cuadro: dict = None,
    brand_color: str = None,
    studio_name: str = None,
    logo_bytes: bytes = None,
) -> bytes:
    """
    Exporta el Cuadro de Pagos Semanales por Partida/Contratista a un archivo Excel (.xlsx)
    con la misma estética limpia del Presupuesto (logo sobre fondo blanco, encabezado ordenado,
    símbolos de moneda 'S/' o '$', color de marca del Estudio y fórmulas exactas).
    """
    from openpyxl.drawing.image import Image as XLImage
    from cota.utils import (
        aclarar_hex_color,
        hex_a_rgb,
        normalizar_hex_color,
        obtener_marca_estudio,
        oscurecer_hex_color,
        preparar_logo_png_bytes,
    )

    if data_cuadro is None:
        data_cuadro = obtener_cuadro_pagos_semanales_proyecto(proy_name)
    res = calcular_resumen_cuadro_pagos_semanales(data_cuadro)

    marca = obtener_marca_estudio()
    brand_hex_full = normalizar_hex_color(brand_color or marca.get("brand_color", "#C85A32"))
    brand_hex = brand_hex_full.lstrip("#")
    brand_soft_hex = aclarar_hex_color(brand_hex_full, 0.88).lstrip("#")
    nom_estudio = (studio_name if studio_name is not None else marca.get("studio_name", "")).strip()

    b_r, b_g, b_b = hex_a_rgb(brand_hex_full)
    lum_brand = 0.299 * b_r + 0.587 * b_g + 0.114 * b_b
    brand_txt_hex = "262320" if lum_brand > 185 else "FFFFFF"

    if logo_bytes is not None:
        logo_png, logo_dims = preparar_logo_png_bytes(logo_bytes)
    else:
        logo_png = marca.get("logo_png_bytes")
        logo_dims = marca.get("logo_size")

    def _fit_xl_logo(max_w: float, max_h: float):
        xl_img = XLImage(io.BytesIO(logo_png))
        if logo_dims and logo_dims[0] > 0 and logo_dims[1] > 0:
            ratio = min(max_w / float(logo_dims[0]), max_h / float(logo_dims[1]))
            xl_img.width = max(18, int(round(logo_dims[0] * ratio)))
            xl_img.height = max(14, int(round(logo_dims[1] * ratio)))
        return xl_img

    FMT_SOLES = '"S/ "#,##0.00'
    FMT_USD = '"$ "#,##0.00'

    df_p = st.session_state.get("proyectos", pd.DataFrame())
    cliente = ""
    fecha = datetime.date.today().strftime("%Y-%m-%d")
    if not df_p.empty and "Nombre" in df_p.columns:
        m = df_p[df_p["Nombre"] == proy_name]
        if not m.empty:
            cliente = safe_str(m.iloc[0].get("Cliente", ""))

    cols_pago = res["cols_pago"]
    cols_por_pagar = set(res["cols_por_pagar"])
    tc = res["tc"]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Control de Pagos"
    ws.views.sheetView[0].showGridLines = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    if nom_estudio:
        ws.oddHeader.center.text = f"&B{nom_estudio.upper()} — CONTROL DE PAGOS"

    font_family = "Calibri"
    f_meta_lbl = Font(name=font_family, size=10, bold=True, color="262320")
    f_title = Font(name=font_family, size=10, bold=True, color="262320")
    f_meta_val = Font(name=font_family, size=10, bold=False, color="262320")
    f_banner_sub = Font(name=font_family, size=8, bold=True, color=brand_hex)
    f_header = Font(name=font_family, size=10, bold=True, color=brand_txt_hex)
    f_por_pagar = Font(name=font_family, size=9, bold=True, color=brand_hex)
    f_section = Font(name=font_family, size=10, bold=True, color="262320")
    f_row = Font(name=font_family, size=10, bold=False, color="262320")
    f_row_bold = Font(name=font_family, size=10, bold=True, color="262320")
    f_row_paid = Font(name=font_family, size=10, bold=False, color="D92B2B")
    f_subtotal = Font(name=font_family, size=10, bold=True, color="262320")
    f_total = Font(name=font_family, size=10, bold=True, color=brand_txt_hex)
    f_usd = Font(name=font_family, size=10, bold=True, color="262320")
    f_pagado_hi = Font(name=font_family, size=10, bold=True, color="262320")

    fill_brand = PatternFill(start_color=brand_hex, end_color=brand_hex, fill_type="solid")
    fill_brand_soft = PatternFill(start_color=brand_soft_hex, end_color=brand_soft_hex, fill_type="solid")
    fill_logo_box = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    fill_meta_lbl = PatternFill(start_color="EFECE6", end_color="EFECE6", fill_type="solid")
    fill_meta_val = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    fill_header = fill_brand
    fill_por_pagar = fill_brand_soft
    fill_section = fill_brand_soft
    fill_subtotal = PatternFill(start_color="EFECE6", end_color="EFECE6", fill_type="solid")
    fill_total = fill_brand
    fill_usd = fill_brand_soft
    fill_pagado_hi = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

    thin_side = Side(border_style="thin", color="D0C9BD")
    brand_med_side = Side(border_style="medium", color=brand_hex)
    med_bottom = Side(border_style="medium", color="262320")
    border_cell = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    border_header_col = Border(left=thin_side, right=thin_side, top=brand_med_side, bottom=brand_med_side)
    border_closing = Border(left=thin_side, right=thin_side, top=thin_side, bottom=med_bottom)

    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    align_right = Alignment(horizontal="right", vertical="center", wrap_text=True)

    # Columnas:
    # B: Descripción (col 2)
    # C: Moneda (col 3)
    # D: TOTAL (col 4)
    # E .. E+len(cols_pago)-1: ADELANTO 1, Semana 1..N (cols 5 .. 4+len(cols_pago))
    # Col PAGADO: 5 + len(cols_pago)
    # Col SALDO: 6 + len(cols_pago)
    # Col Notas: 7 + len(cols_pago)
    col_idx_pagado = 5 + len(cols_pago)
    col_idx_saldo = 6 + len(cols_pago)
    col_idx_notas = 7 + len(cols_pago)

    let_pagado = get_column_letter(col_idx_pagado)
    let_saldo = get_column_letter(col_idx_saldo)
    let_notas = get_column_letter(col_idx_notas)

    # Encabezado limpio tipo Presupuesto: Proyecto/Fecha + Cliente/TC y Logo sobre fondo BLANCO
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 24
    ws.row_dimensions[3].height = 8
    for r_ban in (1, 2):
        for c_i in range(2, col_idx_notas + 1):
            c_l = get_column_letter(c_i)
            ws[f"{c_l}{r_ban}"].fill = fill_logo_box if c_i == col_idx_notas else fill_meta_val
            ws[f"{c_l}{r_ban}"].font = f_meta_val
            ws[f"{c_l}{r_ban}"].border = border_cell

    ws["B1"] = "Proyecto:"
    ws["B1"].font = f_meta_lbl
    ws["B1"].fill = fill_meta_lbl
    ws["B1"].alignment = align_left
    ws["C1"] = proy_name
    ws["C1"].font = f_title
    ws["C1"].alignment = align_left

    ws["E1"] = "Fecha:"
    ws["E1"].font = f_meta_lbl
    ws["E1"].fill = fill_meta_lbl
    ws["E1"].alignment = align_right
    ws["F1"] = fecha
    ws["F1"].font = f_meta_lbl
    ws["F1"].fill = fill_meta_val
    ws["F1"].alignment = align_center

    ws["B2"] = "Cliente:"
    ws["B2"].font = f_meta_lbl
    ws["B2"].fill = fill_meta_lbl
    ws["B2"].alignment = align_left
    ws["C2"] = cliente
    ws["C2"].font = f_meta_val
    ws["C2"].alignment = align_left

    ws["E2"] = "TC:"
    ws["E2"].font = f_meta_lbl
    ws["E2"].fill = fill_meta_lbl
    ws["E2"].alignment = align_right
    ws["F2"] = float(tc)
    ws["F2"].font = f_title
    ws["F2"].fill = fill_meta_val
    ws["F2"].number_format = '"S/ "0.00'
    ws["F2"].alignment = align_center

    ws.merge_cells(f"{let_notas}1:{let_notas}2")
    ws[f"{let_notas}1"] = nom_estudio.upper() if nom_estudio else ""
    ws[f"{let_notas}1"].font = f_banner_sub
    ws[f"{let_notas}1"].fill = fill_logo_box
    ws[f"{let_notas}1"].alignment = align_center

    if logo_png:
        try:
            ws.add_image(_fit_xl_logo(135, 38), f"{let_notas}1")
            ws[f"{let_notas}1"] = ""
        except Exception:
            pass

    # Fila 4: Cabecera de la tabla (Semana 1, Semana 2, ...)
    headers = [
        (2, "Descripción"),
        (3, "Moneda"),
        (4, "TOTAL"),
    ]
    for i_c, c_name in enumerate(cols_pago):
        headers.append((5 + i_c, etiqueta_export_columna_pago(c_name)))
    headers.append((col_idx_pagado, "PAGADO"))
    headers.append((col_idx_saldo, "SALDO"))
    headers.append((col_idx_notas, "Notas"))

    ws.row_dimensions[4].height = 25
    for c_i, h_text in headers:
        c_let = get_column_letter(c_i)
        cell = ws[f"{c_let}4"]
        cell.value = h_text
        cell.font = f_header
        cell.fill = fill_header
        cell.alignment = align_center
        cell.border = border_header_col

    # Fila 5: Indicadores "Por Pagar" sobre las semanas pendientes (tinta suave del color de marca)
    ws.row_dimensions[5].height = 18 if cols_por_pagar else 6
    for c_i in range(2, col_idx_notas + 1):
        c_let = get_column_letter(c_i)
        ws[f"{c_let}5"].fill = fill_por_pagar if cols_por_pagar else fill_meta_val
        ws[f"{c_let}5"].border = border_cell
    for i_c, c_name in enumerate(cols_pago):
        c_let = get_column_letter(5 + i_c)
        cell = ws[f"{c_let}5"]
        if c_name in cols_por_pagar:
            cell.value = "Por Pagar"
            cell.font = f_por_pagar
            cell.fill = fill_por_pagar
            cell.alignment = align_center
            cell.border = border_cell

    # Fila 6: TRABAJOS CONTRATISTAS (en tinta suave del Estudio, igual a partidas del Presupuesto)
    ws.row_dimensions[6].height = 21
    ws["B6"] = "TRABAJOS CONTRATISTAS"
    ws["B6"].font = f_section
    ws["B6"].alignment = align_left
    for c_i in range(2, col_idx_notas + 1):
        c_let = get_column_letter(c_i)
        ws[f"{c_let}6"].fill = fill_section
        ws[f"{c_let}6"].border = border_cell

    # Construir fórmula de PAGADO para una fila dada (sumando solo columnas que NO están en Por Pagar)
    paid_col_letters = [
        get_column_letter(5 + i_c)
        for i_c, c_name in enumerate(cols_pago)
        if c_name not in cols_por_pagar
    ]

    def _formula_pagado(row_num: int) -> str:
        if not paid_col_letters:
            return "=0"
        if len(paid_col_letters) == len(cols_pago):
            first_l = get_column_letter(5)
            last_l = get_column_letter(4 + len(cols_pago))
            return f"=SUM({first_l}{row_num}:{last_l}{row_num})"
        terms = "+".join(f"{c_l}{row_num}" for c_l in paid_col_letters)
        return f"={terms}"

    curr_r = 7
    first_c_row = curr_r
    for f_c in res["filas_contratistas"]:
        ws.row_dimensions[curr_r].height = 20
        part_s = safe_str(f_c.get("Partida", "")).strip()
        desc_s = safe_str(f_c.get("Descripcion", "")).strip()
        mon_c = safe_str(f_c.get("Moneda", "Soles")) or "Soles"
        es_usd_c = any(d in mon_c.lower() for d in ["dolar", "dólar", "usd", "$"])
        fmt_mon_c = FMT_USD if es_usd_c else FMT_SOLES

        if part_s and desc_s and part_s.upper() not in desc_s.upper():
            ws[f"B{curr_r}"] = f"{part_s} — {desc_s}"
        else:
            ws[f"B{curr_r}"] = desc_s or part_s
        ws[f"B{curr_r}"].alignment = align_left
        ws[f"C{curr_r}"] = mon_c
        ws[f"C{curr_r}"].alignment = align_center
        ws[f"D{curr_r}"] = float(f_c["TOTAL"])
        ws[f"D{curr_r}"].number_format = fmt_mon_c
        ws[f"D{curr_r}"].alignment = align_right

        for c_i in range(2, col_idx_notas + 1):
            c_l = get_column_letter(c_i)
            ws[f"{c_l}{curr_r}"].font = f_row
            ws[f"{c_l}{curr_r}"].border = border_cell

        for i_c, c_name in enumerate(cols_pago):
            c_let = get_column_letter(5 + i_c)
            val_c = float(f_c.get(c_name, 0.0))
            ws[f"{c_let}{curr_r}"] = val_c if val_c != 0.0 else None
            ws[f"{c_let}{curr_r}"].number_format = fmt_mon_c
            ws[f"{c_let}{curr_r}"].alignment = align_right
            ws[f"{c_let}{curr_r}"].font = f_row_paid if (c_name not in cols_por_pagar) else f_row
            np_c = f_c.get("Notas_Pagos", {})
            pd_c = f_c.get("Pagos_Detalle", {})
            c_lines = []
            if isinstance(pd_c, dict) and isinstance(pd_c.get(c_name), list):
                pref_cm = "$ " if es_usd_c else "S/ "
                for p_it in pd_c[c_name]:
                    c_lines.append(
                        f"- {p_it.get('contratista') or 'Sin contratista'} | {p_it.get('tipo', '')} | {_formatear_fecha_ddmmyyyy(p_it.get('fecha', ''))}: {pref_cm}{safe_float(p_it.get('monto', 0.0), 0.0):,.2f}"
                    )
            if c_lines and not (isinstance(np_c, dict) and c_name in np_c and np_c[c_name]):
                ws[f"{c_let}{curr_r}"].comment = Comment("\n".join(c_lines), "Cota")
            if isinstance(np_c, dict) and c_name in np_c and np_c[c_name]:
                ws[f"{c_let}{curr_r}"].comment = Comment("\n".join(c_lines + [str(np_c[c_name]).strip()]), "Cota")

        ws[f"{let_pagado}{curr_r}"] = _formula_pagado(curr_r)
        ws[f"{let_pagado}{curr_r}"].number_format = fmt_mon_c
        ws[f"{let_pagado}{curr_r}"].alignment = align_right

        ws[f"{let_saldo}{curr_r}"] = f"=D{curr_r}-{let_pagado}{curr_r}"
        ws[f"{let_saldo}{curr_r}"].number_format = fmt_mon_c
        ws[f"{let_saldo}{curr_r}"].alignment = align_right

        ws[f"{let_notas}{curr_r}"] = f_c.get("Notas", "")
        ws[f"{let_notas}{curr_r}"].alignment = align_left

        curr_r += 1

    last_c_row = max(first_c_row, curr_r - 1)

    # Fila SUB TOTAL (Gris piedra cálido #EFECE6, igual a SUB TOTAL (Casco) del Presupuesto)
    row_sub = curr_r
    ws.row_dimensions[row_sub].height = 22
    ws[f"B{row_sub}"] = "SUB TOTAL"
    ws[f"B{row_sub}"].alignment = align_left
    ws[f"C{row_sub}"] = "Soles"
    ws[f"C{row_sub}"].alignment = align_center
    for c_i in range(4, col_idx_saldo + 1):
        c_l = get_column_letter(c_i)
        ws[f"{c_l}{row_sub}"] = f"=SUM({c_l}{first_c_row}:{c_l}{last_c_row})"
        ws[f"{c_l}{row_sub}"].number_format = FMT_SOLES
        ws[f"{c_l}{row_sub}"].alignment = align_right
    for c_i in range(2, col_idx_notas + 1):
        c_l = get_column_letter(c_i)
        ws[f"{c_l}{row_sub}"].font = f_subtotal
        ws[f"{c_l}{row_sub}"].fill = fill_subtotal
        ws[f"{c_l}{row_sub}"].border = border_cell

    # Fila Gestión y supervisión de obras
    row_ges = row_sub + 1
    ws.row_dimensions[row_ges].height = 20
    f_ges = res["fila_gestion"]
    mon_ges = safe_str(f_ges.get("Moneda", "Soles")) or "Soles"
    es_usd_ges = any(d in mon_ges.lower() for d in ["dolar", "dólar", "usd", "$"])
    fmt_mon_ges = FMT_USD if es_usd_ges else FMT_SOLES

    ws[f"B{row_ges}"] = "Gestión y supervisión de obras"
    ws[f"B{row_ges}"].alignment = align_left
    ws[f"C{row_ges}"] = mon_ges
    ws[f"C{row_ges}"].alignment = align_center
    ws[f"D{row_ges}"] = float(f_ges["TOTAL"])
    ws[f"D{row_ges}"].number_format = fmt_mon_ges
    ws[f"D{row_ges}"].alignment = align_right
    for c_i in range(2, col_idx_notas + 1):
        c_l = get_column_letter(c_i)
        ws[f"{c_l}{row_ges}"].font = f_row_bold if c_i == 2 else f_row
        ws[f"{c_l}{row_ges}"].border = border_cell
    for i_c, c_name in enumerate(cols_pago):
        c_let = get_column_letter(5 + i_c)
        v_g = float(f_ges.get(c_name, 0.0))
        ws[f"{c_let}{row_ges}"] = v_g if v_g != 0.0 else None
        ws[f"{c_let}{row_ges}"].number_format = fmt_mon_ges
        ws[f"{c_let}{row_ges}"].alignment = align_right
        ws[f"{c_let}{row_ges}"].font = f_row_paid if (c_name not in cols_por_pagar) else f_row
        np_ges = f_ges.get("Notas_Pagos", {})
        pd_ges = f_ges.get("Pagos_Detalle", {})
        comment_lines_ges = []
        if isinstance(pd_ges, dict) and isinstance(pd_ges.get(c_name), list):
            for p_it in pd_ges.get(c_name, []):
                if isinstance(p_it, dict) and safe_float(p_it.get("monto", 0.0), 0.0) > 0:
                    c_nom = BENEFICIARIO_CAJA_VENTI
                    t_nom = safe_str(p_it.get("tipo", "")).strip() or "Pago"
                    f_str = _formatear_fecha_ddmmyyyy(p_it.get("fecha", ""))
                    m_str = f"{safe_float(p_it.get('monto', 0.0), 0.0):,.2f}"
                    comment_lines_ges.append(f"• {c_nom} ({t_nom} - {f_str}): {m_str}")
        if isinstance(np_ges, dict) and c_name in np_ges and np_ges[c_name]:
            comment_lines_ges.append(str(np_ges[c_name]).strip())
        if comment_lines_ges:
            ws[f"{c_let}{row_ges}"].comment = Comment("\n".join(comment_lines_ges), "Cota")
    ws[f"{let_pagado}{row_ges}"] = _formula_pagado(row_ges)
    ws[f"{let_pagado}{row_ges}"].number_format = fmt_mon_ges
    ws[f"{let_pagado}{row_ges}"].alignment = align_right
    ws[f"{let_saldo}{row_ges}"] = f"=D{row_ges}-{let_pagado}{row_ges}"
    ws[f"{let_saldo}{row_ges}"].number_format = fmt_mon_ges
    ws[f"{let_saldo}{row_ges}"].alignment = align_right
    ws[f"{let_notas}{row_ges}"] = f_ges.get("Notas", "")

    # Fila Gastos Generales
    row_gg = row_ges + 1
    ws.row_dimensions[row_gg].height = 20
    f_gg = res["fila_gg"]
    mon_gg = safe_str(f_gg.get("Moneda", "Soles")) or "Soles"
    es_usd_gg = any(d in mon_gg.lower() for d in ["dolar", "dólar", "usd", "$"])
    fmt_mon_gg = FMT_USD if es_usd_gg else FMT_SOLES

    ws[f"B{row_gg}"] = "Gastos Generales"
    ws[f"B{row_gg}"].alignment = align_left
    ws[f"C{row_gg}"] = mon_gg
    ws[f"C{row_gg}"].alignment = align_center
    ws[f"D{row_gg}"] = float(f_gg["TOTAL"])
    ws[f"D{row_gg}"].number_format = fmt_mon_gg
    ws[f"D{row_gg}"].alignment = align_right
    for c_i in range(2, col_idx_notas + 1):
        c_l = get_column_letter(c_i)
        ws[f"{c_l}{row_gg}"].font = f_row_bold if c_i == 2 else f_row
        ws[f"{c_l}{row_gg}"].border = border_cell
    for i_c, c_name in enumerate(cols_pago):
        c_let = get_column_letter(5 + i_c)
        v_gg = float(f_gg.get(c_name, 0.0))
        ws[f"{c_let}{row_gg}"] = v_gg if v_gg != 0.0 else None
        ws[f"{c_let}{row_gg}"].number_format = fmt_mon_gg
        ws[f"{c_let}{row_gg}"].alignment = align_right
        ws[f"{c_let}{row_gg}"].font = f_row_paid if (c_name not in cols_por_pagar) else f_row
        np_gg = f_gg.get("Notas_Pagos", {})
        pd_gg = f_gg.get("Pagos_Detalle", {})
        comment_lines_gg = []
        if isinstance(pd_gg, dict) and isinstance(pd_gg.get(c_name), list):
            for p_it in pd_gg.get(c_name, []):
                if isinstance(p_it, dict) and safe_float(p_it.get("monto", 0.0), 0.0) > 0:
                    c_nom = BENEFICIARIO_CAJA_VENTI
                    t_nom = safe_str(p_it.get("tipo", "")).strip() or "Pago"
                    f_str = _formatear_fecha_ddmmyyyy(p_it.get("fecha", ""))
                    m_str = f"{safe_float(p_it.get('monto', 0.0), 0.0):,.2f}"
                    comment_lines_gg.append(f"• {c_nom} ({t_nom} - {f_str}): {m_str}")
        if isinstance(np_gg, dict) and c_name in np_gg and np_gg[c_name]:
            comment_lines_gg.append(str(np_gg[c_name]).strip())
        if comment_lines_gg:
            ws[f"{c_let}{row_gg}"].comment = Comment("\n".join(comment_lines_gg), "Cota")
    ws[f"{let_pagado}{row_gg}"] = _formula_pagado(row_gg)
    ws[f"{let_pagado}{row_gg}"].number_format = fmt_mon_gg
    ws[f"{let_pagado}{row_gg}"].alignment = align_right
    ws[f"{let_saldo}{row_gg}"] = f"=D{row_gg}-{let_pagado}{row_gg}"
    ws[f"{let_saldo}{row_gg}"].number_format = fmt_mon_gg
    ws[f"{let_saldo}{row_gg}"].alignment = align_right
    ws[f"{let_notas}{row_gg}"] = f_gg.get("Notas", "")

    # Fila TOTAL Soles (Color de Marca + PAGADO resaltado cálido suave)
    row_tot = row_gg + 1
    ws.row_dimensions[row_tot].height = 23
    ws[f"B{row_tot}"] = "TOTAL"
    ws[f"B{row_tot}"].alignment = align_left
    ws[f"C{row_tot}"] = "Soles"
    ws[f"C{row_tot}"].alignment = align_center
    for c_i in range(4, col_idx_saldo + 1):
        c_l = get_column_letter(c_i)
        ws[f"{c_l}{row_tot}"] = f"={c_l}{row_sub}+{c_l}{row_ges}+{c_l}{row_gg}"
        ws[f"{c_l}{row_tot}"].number_format = FMT_SOLES
        ws[f"{c_l}{row_tot}"].alignment = align_right
    for c_i in range(2, col_idx_notas + 1):
        c_l = get_column_letter(c_i)
        ws[f"{c_l}{row_tot}"].font = f_total
        ws[f"{c_l}{row_tot}"].fill = fill_total
        ws[f"{c_l}{row_tot}"].border = border_cell
    ws[f"{let_pagado}{row_tot}"].fill = fill_pagado_hi
    ws[f"{let_pagado}{row_tot}"].font = f_pagado_hi

    # Fila Dólares (Tinta suave del Estudio igual al Presupuesto + PAGADO cálido suave)
    row_usd = row_tot + 1
    ws.row_dimensions[row_usd].height = 23
    ws[f"B{row_usd}"] = "TOTAL (USD)"
    ws[f"B{row_usd}"].alignment = align_left
    ws[f"C{row_usd}"] = "Dólares"
    ws[f"C{row_usd}"].alignment = align_center
    for c_i in range(4, col_idx_saldo + 1):
        c_l = get_column_letter(c_i)
        ws[f"{c_l}{row_usd}"] = f"=IFERROR({c_l}{row_tot}/$F$2,0)"
        ws[f"{c_l}{row_usd}"].number_format = FMT_USD
        ws[f"{c_l}{row_usd}"].alignment = align_right
    for c_i in range(2, col_idx_notas + 1):
        c_l = get_column_letter(c_i)
        ws[f"{c_l}{row_usd}"].font = f_usd
        ws[f"{c_l}{row_usd}"].fill = fill_usd
        ws[f"{c_l}{row_usd}"].border = border_closing
    ws[f"{let_pagado}{row_usd}"].fill = fill_pagado_hi
    ws[f"{let_pagado}{row_usd}"].font = f_pagado_hi

    # Anchos de columna
    ws.column_dimensions["A"].width = 3
    ws.column_dimensions["B"].width = 32
    ws.column_dimensions["C"].width = 18
    ws.column_dimensions["D"].width = 15
    for i_c in range(len(cols_pago)):
        ws.column_dimensions[get_column_letter(5 + i_c)].width = 14
    ws.column_dimensions[let_pagado].width = 15
    ws.column_dimensions[let_saldo].width = 15
    ws.column_dimensions[let_notas].width = 24

    fill_subhdr = PatternFill(start_color="EFECE6", end_color="EFECE6", fill_type="solid")
    f_subhdr = Font(name=font_family, size=10, bold=True, color="262320")
    _agregar_resumen_pagos_semanal_excel(
        ws=ws,
        row_usd=row_usd,
        data_cuadro=data_cuadro,
        fill_header=fill_header,
        fill_subhdr=fill_subhdr,
        f_header=f_header,
        f_subhdr=f_subhdr,
        f_row=f_row,
        f_total=f_total,
        border_cell=border_cell,
        border_closing=border_closing,
        align_left=align_left,
        align_right=align_right,
        align_center=align_center,
        fmt_soles=FMT_SOLES,
        fmt_usd=FMT_USD,
    )

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def exportar_cuadro_pagos_semanales_pdf(
    proy_name: str,
    data_cuadro: dict = None,
    brand_color: str = None,
    studio_name: str = None,
    logo_bytes: bytes = None,
) -> bytes:
    """
    Exporta el Cuadro de Pagos Semanales a PDF horizontal (Landscape A4) replicando
    la misma estética limpia y editorial del Presupuesto (logo sobre fondo blanco a la izquierda,
    encabezado Proyecto/Fecha + Cliente/TC, bordes suaves #D0C9BD, SUB TOTAL en gris piedra,
    TOTAL en color de marca y Dólares en tinta suave del Estudio).
    """
    from fpdf import FPDF
    from cota.pdf import safe_pdf_str
    from cota.utils import (
        aclarar_hex_color,
        hex_a_rgb,
        normalizar_hex_color,
        obtener_marca_estudio,
        oscurecer_hex_color,
        preparar_logo_png_bytes,
    )

    if data_cuadro is None:
        data_cuadro = obtener_cuadro_pagos_semanales_proyecto(proy_name)
    res = calcular_resumen_cuadro_pagos_semanales(data_cuadro)

    marca = obtener_marca_estudio()
    brand_hex_full = normalizar_hex_color(brand_color or marca.get("brand_color", "#C85A32"))
    b_r, b_g, b_b = hex_a_rgb(brand_hex_full)
    d_r, d_g, d_b = hex_a_rgb(oscurecer_hex_color(brand_hex_full, 0.84))
    s_r, s_g, s_b = hex_a_rgb(aclarar_hex_color(brand_hex_full, 0.88))
    lum = 0.299 * b_r + 0.587 * b_g + 0.114 * b_b
    txt_on_brand = (38, 35, 32) if lum > 185 else (255, 255, 255)
    nom_estudio = (studio_name if studio_name is not None else marca.get("studio_name", "")).strip()

    if logo_bytes is not None:
        logo_png, logo_dims = preparar_logo_png_bytes(logo_bytes)
    else:
        logo_png = marca.get("logo_png_bytes")
        logo_dims = marca.get("logo_size")

    df_p = st.session_state.get("proyectos", pd.DataFrame())
    cliente = ""
    if not df_p.empty and "Nombre" in df_p.columns:
        m = df_p[df_p["Nombre"] == proy_name]
        if not m.empty:
            cliente = safe_str(m.iloc[0].get("Cliente", ""))
    fecha_hoy = datetime.date.today().strftime("%Y-%m-%d")

    cols_pago = res["cols_pago"]
    cols_por_pagar = set(res["cols_por_pagar"])
    tc = res["tc"]

    class VentiPagosPDF(FPDF):
        def footer(self):
            self.set_y(-11)
            self.set_font("Helvetica", "I", 7.5)
            self.set_text_color(110, 102, 94)
            brand_lbl = safe_pdf_str(nom_estudio) if nom_estudio else "COTA"
            self.cell(0, 6, f"Pagina {self.page_no()}/{{nb}}  -  {brand_lbl}", align="C")

    pdf = VentiPagosPDF(orientation="L", unit="mm", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=13)
    pdf.set_margins(10, 10, 10)
    pdf.add_page()
    pdf.set_y(10)

    margin_x = 10.0
    usable_w = 277.0  # A4 Landscape 297mm - 2*10mm (igual al Presupuesto)
    w_logo = 22.0
    w_desc = 58.0
    w_mon = 16.0
    w_tot = 23.0
    w_pag = 23.0
    w_sal = 23.0
    rem_w = max(40.0, usable_w - (w_desc + w_mon + w_tot + w_pag + w_sal))
    n_sem_cols = max(1, len(cols_pago))
    w_sem = round(rem_w / n_sem_cols, 2)
    w_desc = round(usable_w - (w_mon + w_tot + w_pag + w_sal + w_sem * n_sem_cols), 2)

    font_size_tbl = 7.4 if n_sem_cols <= 8 else (6.3 if n_sem_cols <= 12 else 5.3)

    def _draw_logo_box(x: float, y: float, w: float, h: float):
        pdf.set_fill_color(255, 255, 255)
        pdf.set_draw_color(208, 201, 189)
        pdf.rect(x, y, w, h, style="DF")
        if logo_png:
            try:
                if logo_dims and logo_dims[0] > 0 and logo_dims[1] > 0:
                    ratio = min((w - 2.4) / float(logo_dims[0]), (h - 2.0) / float(logo_dims[1]))
                    draw_w = float(logo_dims[0]) * ratio
                    draw_h = float(logo_dims[1]) * ratio
                else:
                    draw_h = h - 2.4
                    draw_w = min(w - 2.4, draw_h * 2.0)
                img_x = x + (w - draw_w) / 2.0
                img_y = y + (h - draw_h) / 2.0
                pdf.image(io.BytesIO(logo_png), x=img_x, y=img_y, w=draw_w, h=draw_h)
                return
            except Exception:
                pass
        if nom_estudio:
            pdf.set_font("Helvetica", "B", 7.5)
            pdf.set_text_color(b_r, b_g, b_b)
            pdf.set_xy(x, y + (h - 4.0) / 2.0)
            pdf.cell(w, 4.0, safe_pdf_str(nom_estudio.upper())[:12], align="C")

    # 1. Encabezado limpio estilo Presupuesto (Logo izquierda sobre fondo BLANCO + Proyecto/Fecha + Cliente/TC)
    y_top = 10.0
    _draw_logo_box(margin_x, y_top, w_logo, 15.0)

    x_meta = margin_x + w_logo
    w_lbl_meta = 24.0
    w_right_meta = w_pag + w_sal
    w_val_meta = usable_w - w_logo - w_lbl_meta - w_right_meta

    pdf.set_draw_color(208, 201, 189)
    # Fila Proyecto + Fecha
    pdf.set_xy(x_meta, y_top)
    pdf.set_fill_color(239, 236, 230)
    pdf.set_text_color(38, 35, 32)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(w_lbl_meta, 6.2, safe_pdf_str("Proyecto:"), border=1, align="L", fill=True)
    pdf.set_fill_color(255, 255, 255)
    pdf.cell(w_val_meta, 6.2, safe_pdf_str(proy_name)[:85], border=1, align="L", fill=True)
    pdf.set_font("Helvetica", "B", 8.0)
    pdf.cell(w_right_meta, 6.2, safe_pdf_str(fecha_hoy), border=1, align="C", fill=True)

    # Fila Cliente + TC (tras espacio 2.6mm exacto como Presupuesto)
    y_cli = y_top + 8.8
    pdf.set_xy(x_meta, y_cli)
    pdf.set_fill_color(239, 236, 230)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(w_lbl_meta, 6.2, safe_pdf_str("Cliente:"), border=1, align="L", fill=True)
    pdf.set_fill_color(255, 255, 255)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(w_val_meta, 6.2, safe_pdf_str(cliente)[:85], border=1, align="L", fill=True)
    pdf.set_fill_color(239, 236, 230)
    pdf.set_font("Helvetica", "B", 8.0)
    pdf.cell(w_pag, 6.2, safe_pdf_str("TC:"), border=1, align="R", fill=True)
    pdf.set_fill_color(255, 255, 255)
    pdf.cell(w_sal, 6.2, f"{tc:.2f}", border=1, align="C", fill=True)

    pdf.set_xy(margin_x, y_top + 15.0)

    # 2. Encabezado de columnas con Color de Marca y bordes suaves (#D0C9BD)
    pdf.set_fill_color(b_r, b_g, b_b)
    pdf.set_text_color(*txt_on_brand)
    pdf.set_draw_color(208, 201, 189)
    pdf.set_font("Helvetica", "B", font_size_tbl)

    has_any_pp = len(cols_por_pagar) > 0
    hdr_h = 8.0

    pdf.cell(w_desc, hdr_h, safe_pdf_str("  Descripción"), border=1, align="L", fill=True)
    pdf.cell(w_mon, hdr_h, safe_pdf_str("Moneda"), border=1, align="C", fill=True)
    pdf.cell(w_tot, hdr_h, safe_pdf_str("TOTAL"), border=1, align="C", fill=True)
    for c_name in cols_pago:
        lbl_exp = etiqueta_export_columna_pago(c_name)
        pdf.cell(w_sem, hdr_h, safe_pdf_str(lbl_exp), border=1, align="C", fill=True)
    pdf.cell(w_pag, hdr_h, safe_pdf_str("PAGADO"), border=1, align="C", fill=True)
    pdf.cell(w_sal, hdr_h, safe_pdf_str("SALDO"), border=1, align="C", fill=True, new_x="LMARGIN", new_y="NEXT")

    if has_any_pp:
        pdf.set_fill_color(s_r, s_g, s_b)
        pdf.set_text_color(b_r, b_g, b_b)
        pdf.set_font("Helvetica", "B", max(5.2, font_size_tbl - 0.5))
        pdf.cell(w_desc, 4.8, "", border=1, align="L", fill=True)
        pdf.cell(w_mon, 4.8, "", border=1, align="C", fill=True)
        pdf.cell(w_tot, 4.8, "", border=1, align="C", fill=True)
        for c_name in cols_pago:
            txt_pp = "Por Pagar" if c_name in cols_por_pagar else ""
            pdf.cell(w_sem, 4.8, safe_pdf_str(txt_pp), border=1, align="C", fill=True)
        pdf.cell(w_pag, 4.8, "", border=1, align="C", fill=True)
        pdf.cell(w_sal, 4.8, "", border=1, align="C", fill=True, new_x="LMARGIN", new_y="NEXT")

    # 3. Fila TRABAJOS CONTRATISTAS (tinta suave del Estudio como las Partidas del Presupuesto)
    pdf.set_fill_color(s_r, s_g, s_b)
    pdf.set_text_color(38, 35, 32)
    pdf.set_font("Helvetica", "B", font_size_tbl)
    pdf.cell(w_desc, 6.0, safe_pdf_str("  TRABAJOS CONTRATISTAS"), border=1, align="L", fill=True)
    pdf.set_font("Helvetica", "", font_size_tbl)
    pdf.cell(w_mon, 6.0, "", border=1, fill=True)
    pdf.cell(w_tot, 6.0, "", border=1, fill=True)
    for _ in cols_pago:
        pdf.cell(w_sem, 6.0, "", border=1, fill=True)
    pdf.cell(w_pag, 6.0, "", border=1, fill=True)
    pdf.cell(w_sal, 6.0, "", border=1, fill=True, new_x="LMARGIN", new_y="NEXT")

    def _fmt_pdf_money(val: float, pref: str = "S/ ", blank_zero: bool = False) -> str:
        v = float(val or 0.0)
        if blank_zero and abs(v) < 0.005:
            return ""
        return f"{pref}{v:,.2f}"

    def _draw_data_row(desc_txt: str, fila_d: dict, bold_desc: bool = False):
        mon_s = safe_str(fila_d.get("Moneda", "Soles"))
        es_u = "dólar" in mon_s.lower() or "dolar" in mon_s.lower()
        pref = "$ " if es_u else "S/ "
        row_h = 6.0

        pdf.set_draw_color(208, 201, 189)
        pdf.set_fill_color(255, 255, 255)
        pdf.set_text_color(38, 35, 32)
        pdf.set_font("Helvetica", "B" if bold_desc else "", font_size_tbl)
        pdf.cell(w_desc, row_h, safe_pdf_str(f"  {desc_txt}")[:42], border=1, align="L", fill=True)
        pdf.set_font("Helvetica", "", font_size_tbl)
        pdf.cell(w_mon, row_h, safe_pdf_str(mon_s), border=1, align="C", fill=True)
        pdf.cell(w_tot, row_h, safe_pdf_str(f"{_fmt_pdf_money(fila_d.get('TOTAL', 0.0), pref, False)} "), border=1, align="R", fill=True)

        for c_name in cols_pago:
            v_c = safe_float(fila_d.get(c_name, 0.0), 0.0)
            txt_c = _fmt_pdf_money(v_c, pref, blank_zero=True)
            if txt_c and c_name not in cols_por_pagar:
                pdf.set_text_color(205, 45, 45)  # Rojo para pagos realizados
            else:
                pdf.set_text_color(38, 35, 32)
            pdf.cell(w_sem, row_h, safe_pdf_str(f"{txt_c} " if txt_c else ""), border=1, align="R", fill=True)

        pdf.set_text_color(38, 35, 32)
        pdf.cell(w_pag, row_h, safe_pdf_str(f"{_fmt_pdf_money(fila_d.get('PAGADO', 0.0), pref, False)} "), border=1, align="R", fill=True)
        pdf.cell(w_sal, row_h, safe_pdf_str(f"{_fmt_pdf_money(fila_d.get('SALDO', 0.0), pref, False)} "), border=1, align="R", fill=True, new_x="LMARGIN", new_y="NEXT")

    for f_c in res["filas_contratistas"]:
        part_s = safe_str(f_c.get("Partida", "")).strip()
        desc_s = safe_str(f_c.get("Descripcion", "")).strip()
        lbl_r = f"{part_s} - {desc_s}" if (part_s and desc_s and part_s.upper() not in desc_s.upper()) else (desc_s or part_s)
        _draw_data_row(lbl_r, f_c, bold_desc=False)

    # 4. Fila SUB TOTAL en gris piedra cálido (#EFECE6), igual a SUB TOTAL (Casco) del Presupuesto
    sub_d = res["sub_total"]
    pdf.set_draw_color(208, 201, 189)
    pdf.set_fill_color(239, 236, 230)
    pdf.set_text_color(38, 35, 32)
    pdf.set_font("Helvetica", "B", font_size_tbl)
    pdf.cell(w_desc, 6.2, safe_pdf_str("  SUB TOTAL"), border=1, align="L", fill=True)
    pdf.cell(w_mon, 6.2, "Soles", border=1, align="C", fill=True)
    pdf.cell(w_tot, 6.2, safe_pdf_str(f"{_fmt_pdf_money(sub_d.get('TOTAL', 0.0), 'S/ ', False)} "), border=1, align="R", fill=True)
    for c_name in cols_pago:
        pdf.cell(w_sem, 6.2, safe_pdf_str(f"{_fmt_pdf_money(sub_d.get(c_name, 0.0), 'S/ ', False)} "), border=1, align="R", fill=True)
    pdf.cell(w_pag, 6.2, safe_pdf_str(f"{_fmt_pdf_money(sub_d.get('PAGADO', 0.0), 'S/ ', False)} "), border=1, align="R", fill=True)
    pdf.cell(w_sal, 6.2, safe_pdf_str(f"{_fmt_pdf_money(sub_d.get('SALDO', 0.0), 'S/ ', False)} "), border=1, align="R", fill=True, new_x="LMARGIN", new_y="NEXT")

    # 5. Gestión y supervisión & Gastos Generales (igual al Presupuesto: blanco + etiqueta negrita)
    _draw_data_row("Gestión y supervisión de obras", res["fila_gestion"], bold_desc=True)
    _draw_data_row("Gastos Generales", res["fila_gg"], bold_desc=True)

    # 6. Bloque de Cierre idéntico al Presupuesto: Logo izquierda en blanco + TOTAL (Color de Marca) + Dólares (Tinta suave)
    y_tot = pdf.get_y()
    h_tot = 6.8
    _draw_logo_box(margin_x, y_tot, w_logo, h_tot * 2.0)
    w_desc_tot = max(18.0, w_desc - w_logo)

    for idx_t_row, (lbl_tot, mon_tot, pref_tot, d_tot, row_fill, row_txt) in enumerate([
        ("  TOTAL", "Soles", "S/ ", res["total_soles"], (b_r, b_g, b_b), txt_on_brand),
        ("", "Dólares", "$ ", res["total_dolares"], (s_r, s_g, s_b), (38, 35, 32)),
    ]):
        pdf.set_xy(x_meta, y_tot + idx_t_row * h_tot)
        pdf.set_draw_color(208, 201, 189)
        pdf.set_fill_color(*row_fill)
        pdf.set_text_color(*row_txt)
        pdf.set_font("Helvetica", "B", font_size_tbl + 0.3)
        pdf.cell(w_desc_tot, h_tot, safe_pdf_str(lbl_tot), border=1, align="L", fill=True)
        pdf.cell(w_mon, h_tot, safe_pdf_str(mon_tot), border=1, align="C", fill=True)
        pdf.cell(w_tot, h_tot, safe_pdf_str(f"{_fmt_pdf_money(d_tot.get('TOTAL', 0.0), pref_tot, False)} "), border=1, align="R", fill=True)
        for c_name in cols_pago:
            pdf.cell(w_sem, h_tot, safe_pdf_str(f"{_fmt_pdf_money(d_tot.get(c_name, 0.0), pref_tot, False)} "), border=1, align="R", fill=True)
        # PAGADO en tono amarillo cálido suave (#FEF3C7)
        pdf.set_fill_color(254, 243, 199)
        pdf.set_text_color(38, 35, 32)
        pdf.cell(w_pag, h_tot, safe_pdf_str(f"{_fmt_pdf_money(d_tot.get('PAGADO', 0.0), pref_tot, False)} "), border=1, align="R", fill=True)
        # SALDO con el fondo de la fila
        pdf.set_fill_color(*row_fill)
        pdf.set_text_color(*row_txt)
        pdf.cell(w_sal, h_tot, safe_pdf_str(f"{_fmt_pdf_money(d_tot.get('SALDO', 0.0), pref_tot, False)} "), border=1, align="R", fill=True, new_x="LMARGIN", new_y="NEXT")

    pdf.set_xy(margin_x, y_tot + h_tot * 2.0)

    _agregar_resumen_pagos_semanal_pdf(
        pdf=pdf,
        data_cuadro=data_cuadro,
        brand_rgb=(b_r, b_g, b_b),
        dark_rgb=(d_r, d_g, d_b),
        soft_rgb=(s_r, s_g, s_b),
        txt_on_brand=txt_on_brand,
        margin_x=margin_x,
    )

    return bytes(pdf.output())

def parsear_cuadro_pagos_semanales(file_or_df, tc_default: float = 3.60) -> dict:
    """
    Lee e interpreta un archivo CSV o Excel (.xlsx) con el formato del Cuadro de Pagos Semanales
    (como el compartido por el usuario) y retorna la estructura lista para guardarse en el proyecto.
    """
    rows = _rows_from_input(file_or_df)
    if not rows:
        return {}

    header_idx = None
    col_desc = 1
    col_moneda = 2
    col_total = 3
    col_pagado = None
    col_saldo = None
    cols_semanas_map = {}  # {col_idx: nombre_col}

    for r_i, row in enumerate(rows[:15]):
        row_strs = [_clean_cell_str(c) for c in row]
        row_low = [s.lower() for s in row_strs]
        if any("descrip" in s for s in row_low) and any(
            "adelanto" in s or "semana" in s or re.match(r"^s\d+$", s.strip()) for s in row_low
        ):
            header_idx = r_i
            for c_i, s_l in enumerate(row_low):
                s_clean = s_l.strip()
                if "descrip" in s_clean:
                    col_desc = c_i
                elif "moneda" in s_clean:
                    col_moneda = c_i
                elif s_clean == "total":
                    col_total = c_i
                elif "adelanto" in s_clean:
                    cols_semanas_map[c_i] = "ADELANTO 1"
                elif "semana" in s_clean or re.match(r"^s(\d+)$", s_clean):
                    m_num = re.search(r"(\d+)", s_clean)
                    if m_num:
                        cols_semanas_map[c_i] = f"SEMANA {int(m_num.group(1))}"
                    else:
                        cols_semanas_map[c_i] = row_strs[c_i].strip().upper()
                elif "pagado" in s_clean:
                    col_pagado = c_i
                elif "saldo" in s_clean:
                    col_saldo = c_i
            break

    if header_idx is None:
        return {}

    # Determinar número de semanas
    num_sem = 5
    for c_name in cols_semanas_map.values():
        m_s = re.search(r"SEMANA\s*(\d+)", c_name, re.IGNORECASE)
        if m_s:
            num_sem = max(num_sem, int(m_s.group(1)))

    cols_pago = obtener_columnas_pago_semanal(num_sem)
    cols_por_pagar = []

    # Revisar la fila inmediatamente posterior al header por si dice "Por Pagar"
    start_data_row = header_idx + 1
    if start_data_row < len(rows):
        next_row = rows[start_data_row]
        has_por_pagar = False
        for c_i, cell_v in enumerate(next_row):
            s_v = _clean_cell_str(cell_v).lower()
            if "por pagar" in s_v and c_i in cols_semanas_map:
                cols_por_pagar.append(cols_semanas_map[c_i])
                has_por_pagar = True
        if has_por_pagar:
            start_data_row += 1

    filas_contratistas = []
    fila_gestion = {"Descripcion": "Gestión y supervisión de obras", "Moneda": "Soles", "TOTAL": 0.0}
    fila_gg = {"Descripcion": "Gastos Generales", "Moneda": "Soles", "TOTAL": 0.0}
    tc_detected = tc_default
    total_soles_val = 0.0

    for r_i in range(start_data_row, len(rows)):
        row = rows[r_i]
        desc = _clean_cell_str(row[col_desc]) if col_desc < len(row) else ""
        mon = _clean_cell_str(row[col_moneda]) if col_moneda < len(row) else "Soles"
        tot_v, _ = _parse_number_or_pct(row[col_total] if col_total < len(row) else 0.0, 0.0)

        desc_low = desc.lower()
        mon_low = mon.lower()

        if desc_low.startswith("resumen de pagos"):
            break
        if "trabajos contratistas" in desc_low:
            continue
        if desc_low in ["sub total", "subtotal"]:
            continue

        # Detectar fila de Dólares al final para inferir TC si aplica
        if any(d in mon_low for d in ["dolar", "dólar", "usd"]) and (not desc or "total" in desc_low):
            if tot_v > 0 and total_soles_val > 0:
                tc_detected = round(total_soles_val / tot_v, 2)
            continue

        if desc_low == "total":
            total_soles_val = tot_v
            continue

        if not desc and tot_v == 0.0:
            continue

        # Extraer notas en columnas posteriores a SALDO
        notas_parts = []
        start_notas_col = (col_saldo + 1) if col_saldo is not None else (max(cols_semanas_map.keys(), default=col_total) + 3)
        for c_n in range(start_notas_col, len(row)):
            s_n = _clean_cell_str(row[c_n])
            if s_n:
                notas_parts.append(s_n)
        notas_str = " | ".join(notas_parts)

        fila_dict = {
            "Descripcion": desc,
            "Moneda": mon or "Soles",
            "TOTAL": round(tot_v, 2),
            "Notas": notas_str,
        }
        for c_i, c_name in cols_semanas_map.items():
            v_sem, _ = _parse_number_or_pct(row[c_i] if c_i < len(row) else 0.0, 0.0)
            fila_dict[c_name] = round(v_sem, 2)

        if any(k in desc_low for k in ["gestión", "gestion", "supervisión", "supervision", "utilidad"]):
            fila_gestion = _normalizar_fila_pago(fila_dict, cols_pago, "Gestión y supervisión de obras")
        elif "gastos generales" in desc_low:
            fila_gg = _normalizar_fila_pago(fila_dict, cols_pago, "Gastos Generales")
        else:
            filas_contratistas.append(_normalizar_fila_pago(fila_dict, cols_pago, desc))

    return {
        "num_semanas": num_sem,
        "tc": tc_detected if tc_detected > 0 else tc_default,
        "cols_por_pagar": cols_por_pagar,
        "filas_contratistas": filas_contratistas,
        "fila_gestion": _normalizar_fila_pago(fila_gestion, cols_pago, "Gestión y supervisión de obras"),
        "fila_gg": _normalizar_fila_pago(fila_gg, cols_pago, "Gastos Generales"),
    }

