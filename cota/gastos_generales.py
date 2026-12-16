"""
Motor de lógica de negocio para el Módulo de Gastos Generales y Balanceo entre Socios:
- Normalización y migración no destructiva de `gg_log`.
- Registro de gastos por proyecto, ingresos de gastos generales (depósitos a un socio o divididos)
  y transferencias de neteo / liquidación entre socios.
- Cálculo de balanceo / neteo equitativo entre socios considerando únicamente `Pagado == "SI"`.
- Filtros combinados (socio, proyecto, tipo, pagado, año, mes, búsqueda).
- Detección e importación deduplicada de ingresos GG desde el Cuadro de Pagos Semanales.
- Exportación a Excel (.xlsx) con detalle unificado + resumen y balanceo.
"""

import datetime
import hashlib
import io
import time
import uuid

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd

from cota.cotizacion import (
    etiqueta_export_columna_pago,
    obtener_columnas_pago_semanal,
    obtener_cuadro_pagos_semanales_proyecto,
)
from cota.db import COLS_GG
from cota.utils import format_date, parse_date, safe_float, safe_str, to_bool


TIPO_GASTO = "Gasto"
TIPO_INGRESO = "Ingreso"
TIPO_NETEO_PAGO = "Neteo (Pago)"
TIPO_NETEO_COBRO = "Neteo (Cobro)"

TIPOS_GG_VALIDOS = [
    TIPO_GASTO,
    TIPO_INGRESO,
    TIPO_NETEO_PAGO,
    TIPO_NETEO_COBRO,
]

ESTADOS_PAGADO_GG = ["SI", "NO"]

MESES_ES_GG = [
    "",
    "Enero",
    "Febrero",
    "Marzo",
    "Abril",
    "Mayo",
    "Junio",
    "Julio",
    "Agosto",
    "Septiembre",
    "Octubre",
    "Noviembre",
    "Diciembre",
]


def normalizar_tipo_gg(val, monto_raw: float = 0.0) -> str:
    """Normaliza el tipo de movimiento GG a Gasto, Ingreso, Neteo (Pago) o Neteo (Cobro)."""
    s = safe_str(val).strip().lower()
    if not s:
        return TIPO_GASTO
    if "neteo" in s or "liquid" in s or "transf" in s:
        if "cobro" in s or "recib" in s or "+" in s or "entrada" in s:
            return TIPO_NETEO_COBRO
        if "pago" in s or "envi" in s or "-" in s or "salida" in s:
            return TIPO_NETEO_PAGO
        return TIPO_NETEO_COBRO if safe_float(monto_raw, 0.0) > 0 else TIPO_NETEO_PAGO
    if "ingr" in s or "depos" in s or "abon" in s or s == "+":
        return TIPO_INGRESO
    if "gast" in s or "egre" in s or s == "-":
        return TIPO_GASTO
    return TIPO_GASTO


def normalizar_pagado_gg(val, default: str = "SI") -> str:
    """Normaliza el estado Pagado a 'SI' o 'NO'."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    if isinstance(val, bool):
        return "SI" if val else "NO"
    s = safe_str(val).strip().lower()
    if not s:
        return default
    if s in ("no", "false", "0", "n", "pendiente", "por pagar", "🟡 no", "⏳ no"):
        return "NO"
    if s in ("si", "sí", "true", "1", "s", "yes", "pagado", "🟢 si", "✓ si") or "si" in s or "sí" in s:
        return "SI"
    return "SI" if to_bool(val) else default


def monto_signado_gg(tipo: str, monto: float) -> float:
    """Retorna el monto con signo para cálculos de balanceo (+ para ingresos/cobros, - para gastos/pagos)."""
    m = round(abs(safe_float(monto, 0.0)), 2)
    t_norm = normalizar_tipo_gg(tipo, monto)
    if t_norm in (TIPO_INGRESO, TIPO_NETEO_COBRO):
        return m
    return round(-m, 2)


def format_monto_signado(val: float, symbol: str = "S/", show_plus: bool = False) -> str:
    """Formatea un monto con signo legible ('-S/ 21.00', '+S/ 150.00' o 'S/ 150.00')."""
    f = round(safe_float(val, 0.0), 2)
    if abs(f) < 0.005:
        return f"{symbol} 0.00"
    if f < 0:
        return f"-{symbol} {abs(f):,.2f}"
    prefix = "+" if show_plus else ""
    return f"{prefix}{symbol} {f:,.2f}"


def generar_id_gg_estable(row_dict: dict, idx: int) -> str:
    """Genera un ID determinístico para filas heredadas de gg_log que no tenían columna ID."""
    seed = "|".join([
        str(idx),
        safe_str(row_dict.get("Proyecto", "")),
        safe_str(row_dict.get("Fecha", "")),
        safe_str(row_dict.get("Responsable", "")),
        safe_str(row_dict.get("Concepto", "")),
        f"{safe_float(row_dict.get('Monto', 0.0), 0.0):.2f}",
    ])
    digest = hashlib.md5(seed.encode("utf-8")).hexdigest()[:8]
    return f"GG_LEG_{idx + 1:04d}_{digest}"


def generar_id_gg_nuevo() -> str:
    """Genera un ID único para un nuevo movimiento en gg_log."""
    return f"GG_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"


def _normalizar_fecha_iso_gg(val) -> str:
    """Normaliza una fecha a formato ISO 'YYYY-MM-DD' o '' si está vacía."""
    d = parse_date(val)
    return d.strftime("%Y-%m-%d") if d is not None else ""


def normalizar_df_gg(df: pd.DataFrame | None) -> pd.DataFrame:
    """
    Retorna una copia limpia y tipada de `gg_log` garantizando todas las columnas de `COLS_GG`,
    migrando filas heredadas (sin ID/Tipo/Pagado) de forma no destructiva.
    """
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame(columns=COLS_GG)

    res = df.copy().reset_index(drop=True)
    had_tipo_col = "Tipo" in res.columns
    had_pagado_col = "Pagado" in res.columns

    for col in COLS_GG:
        if col not in res.columns:
            res[col] = 0.0 if col == "Monto" else ""

    rows_norm = []
    seen_ids: set[str] = set()
    for idx, row in res.iterrows():
        raw_monto = safe_float(row.get("Monto", 0.0), 0.0)
        raw_tipo = safe_str(row.get("Tipo", "")).strip() if had_tipo_col else ""
        if raw_tipo:
            tipo_val = normalizar_tipo_gg(raw_tipo, raw_monto)
        else:
            tipo_val = TIPO_GASTO

        monto_abs = round(abs(raw_monto), 2)
        pagado_val = normalizar_pagado_gg(row.get("Pagado", "SI") if had_pagado_col else "SI", default="SI")
        fecha_iso = _normalizar_fecha_iso_gg(row.get("Fecha", ""))
        proy_val = safe_str(row.get("Proyecto", "")).strip()
        resp_val = safe_str(row.get("Responsable", "")).strip()
        conc_val = safe_str(row.get("Concepto", "")).strip()
        notas_val = safe_str(row.get("Notas", "")).strip()
        origen_val = safe_str(row.get("Origen_Ref", "")).strip()

        id_val = safe_str(row.get("ID", "")).strip()
        if not id_val or id_val in seen_ids:
            id_val = generar_id_gg_estable(
                {
                    "Proyecto": proy_val,
                    "Fecha": fecha_iso,
                    "Responsable": resp_val,
                    "Concepto": conc_val,
                    "Monto": monto_abs,
                },
                idx,
            )
            while id_val in seen_ids:
                id_val = f"{id_val}_{len(seen_ids)}"
        seen_ids.add(id_val)

        rows_norm.append({
            "ID": id_val,
            "Proyecto": proy_val,
            "Fecha": fecha_iso,
            "Responsable": resp_val,
            "Concepto": conc_val,
            "Tipo": tipo_val,
            "Pagado": pagado_val,
            "Monto": monto_abs,
            "Notas": notas_val,
            "Origen_Ref": origen_val,
        })

    out = pd.DataFrame(rows_norm, columns=COLS_GG)
    for col in COLS_GG:
        if col == "Monto":
            out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0.0).astype(float)
        else:
            out[col] = out[col].fillna("").astype(str).astype(object)
    return out


def calcular_total_gastos_gg(df_gg: pd.DataFrame | None, solo_pagados: bool = True) -> float:
    """
    Retorna la suma positiva de gastos reales (`Tipo == 'Gasto'`) en `gg_log`,
    excluyendo ingresos GG y transferencias internas de neteo.
    Compatible con DataFrames heredados que solo tengan `Proyecto` y `Monto`.
    """
    if df_gg is None or not isinstance(df_gg, pd.DataFrame) or df_gg.empty or "Monto" not in df_gg.columns:
        return 0.0
    df_n = normalizar_df_gg(df_gg)
    mask = df_n["Tipo"] == TIPO_GASTO
    if solo_pagados:
        mask = mask & (df_n["Pagado"] == "SI")
    return round(float(df_n.loc[mask, "Monto"].sum()), 2)


def obtener_mapa_gastos_gg_por_proyecto(df_gg: pd.DataFrame | None, solo_pagados: bool = True) -> dict[str, float]:
    """
    Retorna un diccionario `{proyecto: total_gastos_gg}` considerando únicamente gastos reales
    (`Tipo == 'Gasto'`) para alimentar los KPIs de Caja Chica en Finanzas y Proyectos.
    """
    if (
        df_gg is None
        or not isinstance(df_gg, pd.DataFrame)
        or df_gg.empty
        or "Proyecto" not in df_gg.columns
        or "Monto" not in df_gg.columns
    ):
        return {}
    df_n = normalizar_df_gg(df_gg)
    mask = df_n["Tipo"] == TIPO_GASTO
    if solo_pagados:
        mask = mask & (df_n["Pagado"] == "SI")
    sub = df_n.loc[mask]
    if sub.empty:
        return {}
    grouped = sub.groupby("Proyecto", sort=False)["Monto"].sum()
    return {str(k): round(float(v), 2) for k, v in grouped.items()}


def filtrar_df_gg(
    df_gg: pd.DataFrame | None,
    socios: list[str] | None = None,
    proyectos: list[str] | None = None,
    tipos: list[str] | None = None,
    pagado: str = "Todos",
    anio: str = "Todos",
    mes: str = "Todos",
    busqueda: str = "",
) -> pd.DataFrame:
    """Filtra `gg_log` normalizado por socio, proyecto, tipo, estado Pagado, año, mes y texto."""
    df_n = normalizar_df_gg(df_gg)
    if df_n.empty:
        return df_n

    mask = pd.Series(True, index=df_n.index)

    if socios:
        soc_set = set()
        incluir_vacio_s = False
        for s in socios:
            s_c = safe_str(s).strip()
            if s_c in ("", "Sin asignar"):
                incluir_vacio_s = True
            else:
                soc_set.add(s_c)
        m_soc = df_n["Responsable"].isin(soc_set)
        if incluir_vacio_s:
            m_soc = m_soc | (df_n["Responsable"].str.strip() == "")
        mask = mask & m_soc

    if proyectos:
        proy_set = set()
        incluir_vacio_p = False
        for p in proyectos:
            p_c = safe_str(p).strip()
            if p_c in ("", "Sin proyecto", "Sin Proyecto"):
                incluir_vacio_p = True
            else:
                proy_set.add(p_c)
        m_proy = df_n["Proyecto"].isin(proy_set)
        if incluir_vacio_p:
            m_proy = m_proy | (df_n["Proyecto"].str.strip() == "")
        mask = mask & m_proy

    if tipos:
        tipos_norm = set()
        for t in tipos:
            t_s = safe_str(t).strip()
            if t_s.lower() == "neteo":
                tipos_norm.update([TIPO_NETEO_PAGO, TIPO_NETEO_COBRO])
            else:
                tipos_norm.add(normalizar_tipo_gg(t_s))
        mask = mask & df_n["Tipo"].isin(tipos_norm)

    pag_clean = safe_str(pagado).strip().upper()
    if pag_clean in ("SI", "NO"):
        mask = mask & (df_n["Pagado"] == pag_clean)

    anio_clean = safe_str(anio).strip()
    if anio_clean and anio_clean != "Todos":
        if anio_clean == "Sin fecha":
            mask = mask & (df_n["Fecha"].apply(lambda x: parse_date(x) is None))
        else:
            mask = mask & (
                df_n["Fecha"].apply(lambda x: (d := parse_date(x)) is not None and str(d.year) == anio_clean)
            )

    mes_clean = safe_str(mes).strip()
    if mes_clean and mes_clean != "Todos":
        mes_idx = None
        if mes_clean.isdigit():
            mes_idx = int(mes_clean)
        elif mes_clean in MESES_ES_GG:
            mes_idx = MESES_ES_GG.index(mes_clean)
        if mes_idx:
            mask = mask & (
                df_n["Fecha"].apply(lambda x: (d := parse_date(x)) is not None and d.month == mes_idx)
            )

    q = safe_str(busqueda).strip().lower()
    if q:
        m_q = (
            df_n["Concepto"].str.lower().str.contains(q, na=False, regex=False)
            | df_n["Proyecto"].str.lower().str.contains(q, na=False, regex=False)
            | df_n["Responsable"].str.lower().str.contains(q, na=False, regex=False)
            | df_n["Notas"].str.lower().str.contains(q, na=False, regex=False)
        )
        mask = mask & m_q

    return df_n.loc[mask].reset_index(drop=True)


def calcular_transferencias_neteo(diferencias_por_socio: dict[str, float]) -> list[dict]:
    """
    Calcula la lista mínima de transferencias `[{"de": socio_deudor, "a": socio_acreedor, "monto": float}]`
    para llevar la diferencia de todos los socios a 0.

    Convención matemática (idéntica a la hoja de cálculo):
    - `total_s = ingresos_s - gastos_s + neteo_neto_s`
    - `cada_uno = sum(total_s) / N`
    - `diferencia_s = total_s - cada_uno`
    - `diferencia_s > 0`: el socio está por encima del promedio (gastó menos / recibió más) -> DEBE transferir.
    - `diferencia_s < 0`: el socio está por debajo del promedio (gastó más / recibió menos) -> DEBE recibir.
    """
    deudores = []
    acreedores = []
    for socio, diff in diferencias_por_socio.items():
        d_val = round(safe_float(diff, 0.0), 2)
        if d_val >= 0.01:
            deudores.append([socio, d_val])
        elif d_val <= -0.01:
            acreedores.append([socio, round(-d_val, 2)])

    # Ordenar de mayor a menor para minimizar transferencias
    deudores.sort(key=lambda x: (-x[1], x[0]))
    acreedores.sort(key=lambda x: (-x[1], x[0]))

    transferencias = []
    i = 0
    j = 0
    while i < len(deudores) and j < len(acreedores):
        soc_de, monto_de = deudores[i]
        soc_a, monto_a = acreedores[j]
        pago = round(min(monto_de, monto_a), 2)
        if pago >= 0.01:
            transferencias.append({"de": soc_de, "a": soc_a, "monto": pago})
        deudores[i][1] = round(monto_de - pago, 2)
        acreedores[j][1] = round(monto_a - pago, 2)
        if deudores[i][1] < 0.01:
            i += 1
        if acreedores[j][1] < 0.01:
            j += 1

    return transferencias


def calcular_balanceo_gg(
    df_gg: pd.DataFrame | None,
    socios_balanceo: list[str] | None = None,
) -> dict:
    """
    Calcula el balanceo / neteo completo entre socios y el resumen Ingresos vs Gastos
    usando exclusivamente los movimientos con `Pagado == 'SI'`.
    Los movimientos con `Pagado == 'NO'` se reportan aparte en `pendientes_info`.
    """
    df_n = normalizar_df_gg(df_gg)
    df_pag = df_n[df_n["Pagado"] == "SI"].copy()
    df_pend = df_n[df_n["Pagado"] == "NO"].copy()

    socios_en_datos = [
        s for s in df_n["Responsable"].dropna().astype(str).str.strip().unique().tolist()
        if s
    ]
    if socios_balanceo is not None:
        socios_lista = list(dict.fromkeys(safe_str(s).strip() for s in socios_balanceo if safe_str(s).strip()))
    else:
        socios_lista = list(dict.fromkeys(socios_en_datos))

    por_socio: dict[str, dict] = {}
    for soc in socios_lista:
        sub_s = df_pag[df_pag["Responsable"] == soc]
        ing_s = round(float(sub_s.loc[sub_s["Tipo"] == TIPO_INGRESO, "Monto"].sum()), 2)
        gas_s = round(float(sub_s.loc[sub_s["Tipo"] == TIPO_GASTO, "Monto"].sum()), 2)
        net_cob_s = round(float(sub_s.loc[sub_s["Tipo"] == TIPO_NETEO_COBRO, "Monto"].sum()), 2)
        net_pag_s = round(float(sub_s.loc[sub_s["Tipo"] == TIPO_NETEO_PAGO, "Monto"].sum()), 2)
        neteo_s = round(net_cob_s - net_pag_s, 2)
        total_s = round(ing_s - gas_s + neteo_s, 2)
        n_mov_s = int(len(sub_s))
        por_socio[soc] = {
            "socio": soc,
            "ingresos": ing_s,
            "gastos": gas_s,
            "neto_operativo": round(ing_s - gas_s, 2),
            "neteo_neto": neteo_s,
            "total": total_s,
            "diferencia": 0.0,
            "movimientos": n_mov_s,
        }

    n_soc = len(socios_lista)
    total_estudio = round(sum(por_socio[s]["total"] for s in socios_lista), 2)
    cada_uno = round(total_estudio / n_soc, 2) if n_soc > 0 else 0.0

    diferencias_map: dict[str, float] = {}
    for soc in socios_lista:
        diff_s = round(por_socio[soc]["total"] - cada_uno, 2)
        if abs(diff_s) < 0.005:
            diff_s = 0.0
        por_socio[soc]["diferencia"] = diff_s
        diferencias_map[soc] = diff_s

    transferencias = calcular_transferencias_neteo(diferencias_map)

    resumen_ingresos_total = round(sum(por_socio[s]["ingresos"] for s in socios_lista), 2)
    resumen_gastos_total = round(sum(por_socio[s]["gastos"] for s in socios_lista), 2)
    resumen_diferencia = round(resumen_ingresos_total - resumen_gastos_total, 2)
    tiene_neteos = any(abs(por_socio[s]["neteo_neto"]) >= 0.01 for s in socios_lista)

    # Movimientos pagados sin socio asignado o fuera de los socios del balanceo
    socios_set = set(socios_lista)
    df_sin_soc = df_pag[df_pag["Responsable"].str.strip() == ""]
    sin_soc_neto = round(
        sum(monto_signado_gg(r["Tipo"], r["Monto"]) for _, r in df_sin_soc.iterrows()),
        2,
    )
    df_fuera_soc = df_pag[(df_pag["Responsable"].str.strip() != "") & (~df_pag["Responsable"].isin(socios_set))]
    fuera_soc_neto = round(
        sum(monto_signado_gg(r["Tipo"], r["Monto"]) for _, r in df_fuera_soc.iterrows()),
        2,
    )

    # Resumen de pendientes (Pagado == 'NO')
    pend_ing = round(float(df_pend.loc[df_pend["Tipo"] == TIPO_INGRESO, "Monto"].sum()), 2)
    pend_gas = round(float(df_pend.loc[df_pend["Tipo"] == TIPO_GASTO, "Monto"].sum()), 2)
    pend_info = {
        "count": int(len(df_pend)),
        "ingresos": pend_ing,
        "gastos": pend_gas,
        "neto": round(pend_ing - pend_gas, 2),
    }

    # Resumen por proyecto (solo movimientos operativos Gasto/Ingreso)
    resumen_proyectos = []
    if not df_n.empty:
        df_ops = df_n[df_n["Tipo"].isin([TIPO_GASTO, TIPO_INGRESO])].copy()
        df_ops["_Proy_Lbl"] = df_ops["Proyecto"].apply(lambda x: x if safe_str(x).strip() else "Sin Proyecto")
        for proy_lbl, grp in df_ops.groupby("_Proy_Lbl", sort=False):
            grp_pag = grp[grp["Pagado"] == "SI"]
            grp_pnd = grp[grp["Pagado"] == "NO"]
            ing_p = round(float(grp_pag.loc[grp_pag["Tipo"] == TIPO_INGRESO, "Monto"].sum()), 2)
            gas_p = round(float(grp_pag.loc[grp_pag["Tipo"] == TIPO_GASTO, "Monto"].sum()), 2)
            resumen_proyectos.append({
                "Proyecto": str(proy_lbl),
                "Ingresos": ing_p,
                "Gastos": gas_p,
                "Saldo_Neto": round(ing_p - gas_p, 2),
                "Movimientos_Pagados": int(len(grp_pag)),
                "Pendientes_NO": int(len(grp_pnd)),
            })
        resumen_proyectos.sort(key=lambda r: (r["Proyecto"] == "General", r["Proyecto"] == "Sin Proyecto", -r["Gastos"], r["Proyecto"]))

    return {
        "socios": socios_lista,
        "por_socio": por_socio,
        "total_estudio": total_estudio,
        "cada_uno": cada_uno,
        "transferencias": transferencias,
        "resumen_ingresos_total": resumen_ingresos_total,
        "resumen_gastos_total": resumen_gastos_total,
        "resumen_diferencia": resumen_diferencia,
        "tiene_neteos": tiene_neteos,
        "count_pagados": int(len(df_pag)),
        "pendientes_info": pend_info,
        "sin_socio_info": {"count": int(len(df_sin_soc)), "neto": sin_soc_neto},
        "fuera_socios_info": {
            "count": int(len(df_fuera_soc)),
            "neto": fuera_soc_neto,
            "socios": sorted(df_fuera_soc["Responsable"].unique().tolist()),
        },
        "resumen_proyectos": resumen_proyectos,
    }


def _repartir_monto_en_partes(monto_total: float, n_partes: int) -> list[float]:
    """Divide un monto en `n_partes` iguales preservando la suma exacta al centavo."""
    if n_partes <= 0:
        return []
    total_cents = int(round(abs(safe_float(monto_total, 0.0)) * 100))
    base_cents, rem = divmod(total_cents, n_partes)
    partes = []
    for idx in range(n_partes):
        c = base_cents + (1 if idx < rem else 0)
        partes.append(round(c / 100.0, 2))
    return partes


def crear_movimiento_gg(
    proyecto: str,
    responsable: str,
    concepto: str,
    monto: float,
    tipo: str = TIPO_GASTO,
    fecha=None,
    pagado: str = "SI",
    notas: str = "",
    origen_ref: str = "",
    dividir_entre_socios: list[str] | None = None,
) -> list[dict]:
    """
    Crea uno o más registros listos para agregar a `gg_log`.
    Si `dividir_entre_socios` tiene >= 2 socios y `tipo == TIPO_INGRESO`,
    divide el monto equitativamente creando un registro por socio.
    """
    m_abs = round(abs(safe_float(monto, 0.0)), 2)
    t_norm = normalizar_tipo_gg(tipo, m_abs)
    p_norm = normalizar_pagado_gg(pagado, default="SI")
    f_iso = _normalizar_fecha_iso_gg(fecha)
    proy_c = safe_str(proyecto).strip()
    conc_c = safe_str(concepto).strip() or ("Gastos Generales" if t_norm == TIPO_INGRESO else "Gasto")
    notas_c = safe_str(notas).strip()
    orig_c = safe_str(origen_ref).strip()

    socios_split = [safe_str(s).strip() for s in (dividir_entre_socios or []) if safe_str(s).strip()]
    if t_norm == TIPO_INGRESO and len(socios_split) >= 2:
        partes = _repartir_monto_en_partes(m_abs, len(socios_split))
        filas = []
        for soc, parte_m in zip(socios_split, partes):
            ref_s = f"{orig_c}::SPLIT::{soc}" if orig_c else ""
            nota_s = notas_c
            if not nota_s:
                nota_s = f"Ingreso dividido entre {len(socios_split)} socios (total S/ {m_abs:,.2f})"
            filas.append({
                "ID": generar_id_gg_nuevo(),
                "Proyecto": proy_c,
                "Fecha": f_iso,
                "Responsable": soc,
                "Concepto": conc_c,
                "Tipo": t_norm,
                "Pagado": p_norm,
                "Monto": parte_m,
                "Notas": nota_s,
                "Origen_Ref": ref_s,
            })
        return filas

    return [{
        "ID": generar_id_gg_nuevo(),
        "Proyecto": proy_c,
        "Fecha": f_iso,
        "Responsable": safe_str(responsable).strip(),
        "Concepto": conc_c,
        "Tipo": t_norm,
        "Pagado": p_norm,
        "Monto": m_abs,
        "Notas": notas_c,
        "Origen_Ref": orig_c,
    }]


def crear_movimientos_neteo(
    de_socio: str,
    a_socio: str,
    monto: float,
    fecha=None,
    notas: str = "",
) -> list[dict]:
    """
    Crea el par balanceado de movimientos de liquidación / neteo entre dos socios:
    - `de_socio`: `Neteo (Pago)` (reduce su saldo a favor / cancela su deuda)
    - `a_socio`: `Neteo (Cobro)` (compensa el excedente que adelantó)
    No altera `Gastos`, `Ingresos` ni `Caja Chica` de proyectos.
    """
    s_de = safe_str(de_socio).strip()
    s_a = safe_str(a_socio).strip()
    m_abs = round(abs(safe_float(monto, 0.0)), 2)
    if not s_de or not s_a or s_de == s_a or m_abs < 0.01:
        return []
    f_iso = _normalizar_fecha_iso_gg(fecha) or datetime.date.today().strftime("%Y-%m-%d")
    lote_ref = f"NETEO::{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}"
    nota_c = safe_str(notas).strip()
    return [
        {
            "ID": generar_id_gg_nuevo(),
            "Proyecto": "General",
            "Fecha": f_iso,
            "Responsable": s_de,
            "Concepto": f"Neteo GG → {s_a}",
            "Tipo": TIPO_NETEO_PAGO,
            "Pagado": "SI",
            "Monto": m_abs,
            "Notas": nota_c or f"Liquidación de saldo GG transferida a {s_a}",
            "Origen_Ref": f"{lote_ref}::PAGO",
        },
        {
            "ID": generar_id_gg_nuevo(),
            "Proyecto": "General",
            "Fecha": f_iso,
            "Responsable": s_a,
            "Concepto": f"Neteo GG ← {s_de}",
            "Tipo": TIPO_NETEO_COBRO,
            "Pagado": "SI",
            "Monto": m_abs,
            "Notas": nota_c or f"Liquidación de saldo GG recibida de {s_de}",
            "Origen_Ref": f"{lote_ref}::COBRO",
        },
    ]


def aplicar_ediciones_gg(
    df_master: pd.DataFrame | None,
    orig_ids: list[str],
    edits: dict | None,
    default_socio: str = "",
) -> pd.DataFrame:
    """
    Aplica ediciones, eliminaciones e inserciones de `st.data_editor` sobre `df_master`
    emparejando por `ID`, de modo que las filas ocultas por filtros activos se preservan intactas.
    """
    master = normalizar_df_gg(df_master)
    if not edits or not isinstance(edits, dict):
        return master

    # 1. Celdas editadas
    for idx_str, cols in edits.get("edited_rows", {}).items():
        try:
            pos = int(idx_str)
        except (TypeError, ValueError):
            continue
        if not (0 <= pos < len(orig_ids)):
            continue
        row_id = orig_ids[pos]
        matches = master.index[master["ID"] == row_id].tolist()
        if not matches:
            continue
        m_idx = matches[0]

        for col, val in cols.items():
            if col not in COLS_GG or col == "ID":
                continue
            if col == "Fecha":
                master.at[m_idx, "Fecha"] = _normalizar_fecha_iso_gg(val)
            elif col == "Pagado":
                master.at[m_idx, "Pagado"] = normalizar_pagado_gg(val, default="SI")
            elif col == "Tipo":
                master.at[m_idx, "Tipo"] = normalizar_tipo_gg(val)
            elif col == "Monto":
                raw_m = safe_float(val, 0.0)
                if raw_m < 0 and "Tipo" not in cols:
                    master.at[m_idx, "Tipo"] = TIPO_GASTO
                master.at[m_idx, "Monto"] = round(abs(raw_m), 2)
            else:
                master.at[m_idx, col] = safe_str(val).strip()

    # 2. Filas eliminadas
    ids_to_delete = set()
    for idx_del in edits.get("deleted_rows", []):
        try:
            pos = int(idx_del)
        except (TypeError, ValueError):
            continue
        if 0 <= pos < len(orig_ids):
            ids_to_delete.add(orig_ids[pos])
    if ids_to_delete:
        master = master[~master["ID"].isin(ids_to_delete)].reset_index(drop=True)

    # 3. Filas agregadas
    nuevas_filas = []
    for added in edits.get("added_rows", []):
        if not isinstance(added, dict):
            continue
        conc = safe_str(added.get("Concepto", "")).strip()
        raw_m = safe_float(added.get("Monto", 0.0), 0.0)
        if not conc and abs(raw_m) < 0.005:
            continue
        raw_tipo = safe_str(added.get("Tipo", "")).strip()
        tipo_f = normalizar_tipo_gg(raw_tipo, raw_m) if raw_tipo else (TIPO_GASTO if raw_m <= 0 else TIPO_GASTO)
        resp_f = safe_str(added.get("Responsable", "")).strip() or safe_str(default_socio).strip()
        proy_f = safe_str(added.get("Proyecto", "")).strip() or "General"
        pag_f = normalizar_pagado_gg(added.get("Pagado", "SI"), default="SI")
        fecha_f = _normalizar_fecha_iso_gg(added.get("Fecha", ""))
        notas_f = safe_str(added.get("Notas", "")).strip()
        nuevas_filas.append({
            "ID": generar_id_gg_nuevo(),
            "Proyecto": proy_f,
            "Fecha": fecha_f,
            "Responsable": resp_f,
            "Concepto": conc or ("Gastos Generales" if tipo_f == TIPO_INGRESO else "Gasto"),
            "Tipo": tipo_f,
            "Pagado": pag_f,
            "Monto": round(abs(raw_m), 2),
            "Notas": notas_f,
            "Origen_Ref": "",
        })

    if nuevas_filas:
        master = pd.concat([master, pd.DataFrame(nuevas_filas, columns=COLS_GG)], ignore_index=True)

    return normalizar_df_gg(master)


def detectar_ingresos_gg_cuadro_pagos(
    df_proyectos: pd.DataFrame | None,
    df_gg_actual: pd.DataFrame | None,
    incluir_archivados: bool = False,
) -> dict:
    """
    Escanea el Cuadro de Pagos Semanales (`fila_gg`) de los proyectos y detecta todos los pagos
    de Gastos Generales, separando los pendientes de importar de los ya importados en `gg_log`.
    """
    if df_proyectos is None or not isinstance(df_proyectos, pd.DataFrame) or df_proyectos.empty:
        return {"pendientes": [], "ya_importados": []}

    df_gg_n = normalizar_df_gg(df_gg_actual)
    refs_existentes = set(df_gg_n["Origen_Ref"].dropna().astype(str).str.strip().tolist())
    refs_existentes.discard("")

    def _ya_existe_ref(base_ref: str) -> bool:
        if base_ref in refs_existentes:
            return True
        pref = f"{base_ref}::SPLIT::"
        return any(r.startswith(pref) for r in refs_existentes)

    pendientes = []
    ya_importados = []

    from cota.cotizacion import _leer_cuadro_pagos_json_rapido

    for _, pr in df_proyectos.iterrows():
        if not incluir_archivados and to_bool(pr.get("Archivado", False)):
            continue
        proy_name = safe_str(pr.get("Nombre", "")).strip()
        if not proy_name:
            continue
        raw_j = safe_str(pr.get("Pagos_Semanales_JSON", "")).strip()
        if not raw_j:
            continue
        data_cuadro = _leer_cuadro_pagos_json_rapido(proy_name, proy_row=pr.to_dict())
        if not isinstance(data_cuadro, dict):
            continue
        num_sem = int(data_cuadro.get("num_semanas", 5) or 5)
        cols_pago = data_cuadro.get("cols_pago") or obtener_columnas_pago_semanal(num_sem)
        cols_por_pagar = set(data_cuadro.get("cols_por_pagar", []) or [])
        tc = safe_float(data_cuadro.get("tc", 3.60), 3.60)
        if tc <= 0:
            tc = 3.60

        f_gg = data_cuadro.get("fila_gg", {})
        if not isinstance(f_gg, dict):
            continue
        mon_raw = safe_str(f_gg.get("Moneda", "Soles")).lower()
        es_usd = any(tok in mon_raw for tok in ("dolar", "dólar", "usd", "$"))
        mult = tc if es_usd else 1.0
        pd_map = f_gg.get("Pagos_Detalle", {}) if isinstance(f_gg.get("Pagos_Detalle"), dict) else {}

        for c_k in cols_pago:
            es_por_pagar = c_k in cols_por_pagar
            pagado_est = "NO" if es_por_pagar else "SI"
            sem_lbl = etiqueta_export_columna_pago(c_k)
            det_list = pd_map.get(c_k, [])
            if isinstance(det_list, list) and len(det_list) > 0:
                for idx_p, p in enumerate(det_list):
                    if not isinstance(p, dict):
                        continue
                    m_raw = safe_float(p.get("monto", 0.0), 0.0)
                    if m_raw <= 0:
                        continue
                    m_soles = round(m_raw * mult, 2)
                    pid = safe_str(p.get("id", "")).strip() or f"P{idx_p + 1}"
                    ref = f"CPGG::{proy_name}::{c_k}::{pid}"
                    nota_p = safe_str(p.get("nota", "")).strip()
                    f_iso = _normalizar_fecha_iso_gg(p.get("fecha", ""))
                    item = {
                        "origen_ref": ref,
                        "proyecto": proy_name,
                        "semana": c_k,
                        "semana_label": sem_lbl,
                        "fecha": f_iso,
                        "concepto": f"Gastos Generales ({sem_lbl})",
                        "monto_soles": m_soles,
                        "moneda_origen": "USD" if es_usd else "S/",
                        "monto_origen": round(m_raw, 2),
                        "tc": tc,
                        "pagado": pagado_est,
                        "notas": nota_p or (f"Importado de Cuadro de Pagos ({sem_lbl}, $ {m_raw:,.2f} @ TC {tc:.2f})" if es_usd else f"Importado de Cuadro de Pagos ({sem_lbl})"),
                    }
                    if _ya_existe_ref(ref):
                        ya_importados.append(item)
                    else:
                        pendientes.append(item)
            else:
                m_cell = safe_float(f_gg.get(c_k, 0.0), 0.0)
                if m_cell <= 0:
                    continue
                m_soles = round(m_cell * mult, 2)
                ref = f"CPGG::{proy_name}::{c_k}::CELL"
                item = {
                    "origen_ref": ref,
                    "proyecto": proy_name,
                    "semana": c_k,
                    "semana_label": sem_lbl,
                    "fecha": "",
                    "concepto": f"Gastos Generales ({sem_lbl})",
                    "monto_soles": m_soles,
                    "moneda_origen": "USD" if es_usd else "S/",
                    "monto_origen": round(m_cell, 2),
                    "tc": tc,
                    "pagado": pagado_est,
                    "notas": (f"Importado de Cuadro de Pagos ({sem_lbl}, $ {m_cell:,.2f} @ TC {tc:.2f})" if es_usd else f"Importado de Cuadro de Pagos ({sem_lbl})"),
                }
                if _ya_existe_ref(ref):
                    ya_importados.append(item)
                else:
                    pendientes.append(item)

    return {"pendientes": pendientes, "ya_importados": ya_importados}


def importar_ingresos_gg_cuadro_pagos(
    df_gg_actual: pd.DataFrame | None,
    items_con_destino: list[dict],
    socios_split: list[str] | None = None,
) -> tuple[pd.DataFrame, int]:
    """
    Importa una lista de items de GG detectados desde el Cuadro de Pagos en `gg_log`,
    evitando duplicados por `Origen_Ref`.
    Cada item debe incluir `destino`: nombre de socio o `'__DIVIDIR__'`.
    Retorna `(df_actualizado, cantidad_items_importados)`.
    """
    df_base = normalizar_df_gg(df_gg_actual)
    refs_existentes = set(df_base["Origen_Ref"].dropna().astype(str).str.strip().tolist())
    refs_existentes.discard("")

    nuevas_filas = []
    importados = 0
    for it in items_con_destino:
        ref = safe_str(it.get("origen_ref", "")).strip()
        if ref and (ref in refs_existentes or any(r.startswith(f"{ref}::SPLIT::") for r in refs_existentes)):
            continue
        destino = safe_str(it.get("destino", "")).strip()
        split_list = socios_split if destino == "__DIVIDIR__" else None
        resp_unico = "" if destino == "__DIVIDIR__" else destino
        filas_it = crear_movimiento_gg(
            proyecto=it.get("proyecto", "General"),
            responsable=resp_unico,
            concepto=it.get("concepto", "Gastos Generales"),
            monto=it.get("monto_soles", 0.0),
            tipo=TIPO_INGRESO,
            fecha=it.get("fecha", ""),
            pagado=it.get("pagado", "SI"),
            notas=it.get("notas", ""),
            origen_ref=ref,
            dividir_entre_socios=split_list,
        )
        if filas_it:
            nuevas_filas.extend(filas_it)
            for f in filas_it:
                if f.get("Origen_Ref"):
                    refs_existentes.add(f["Origen_Ref"])
            if ref:
                refs_existentes.add(ref)
            importados += 1

    if nuevas_filas:
        df_out = pd.concat([df_base, pd.DataFrame(nuevas_filas, columns=COLS_GG)], ignore_index=True)
        return normalizar_df_gg(df_out), importados
    return df_base, 0


def exportar_gastos_generales_excel(
    df_filtrado: pd.DataFrame | None,
    balanceo: dict,
    studio_name: str = "Estudio",
    brand_color: str = "#C85A32",
) -> bytes:
    """
    Genera un archivo Excel (.xlsx) profesional con dos pestañas:
    1. `Gastos Generales`: listado unificado de movimientos con montos signados y estado Pagado.
    2. `Balanceo y Resumen`: cuadro de neteo entre socios, resumen Ingresos/Gastos y resumen por proyecto.
    """
    wb = openpyxl.Workbook()
    hex_brand = safe_str(brand_color, "#C85A32").lstrip("#").upper()
    if len(hex_brand) != 6:
        hex_brand = "C85A32"

    fill_brand = PatternFill("solid", fgColor=hex_brand)
    fill_sub = PatternFill("solid", fgColor="EFECE6")
    fill_total = PatternFill("solid", fgColor="FAF8F5")
    fill_si = PatternFill("solid", fgColor="E4F2E7")
    fill_no = PatternFill("solid", fgColor="FDF2DC")

    font_title = Font(name="Calibri", size=13, bold=True, color="262320")
    font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_bold = Font(name="Calibri", size=10, bold=True, color="262320")
    font_reg = Font(name="Calibri", size=10, color="262320")
    font_green = Font(name="Calibri", size=10, bold=True, color="2E7D32")
    font_red = Font(name="Calibri", size=10, bold=True, color="C62828")
    font_muted = Font(name="Calibri", size=10, bold=True, color="5A534A")

    thin_side = Side(style="thin", color="DFD9CE")
    border_cell = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # --- HOJA 1: GASTOS GENERALES ---
    ws1 = wb.active
    ws1.title = "Gastos Generales"
    ws1.views.sheetView[0].showGridLines = True

    studio_lbl = safe_str(studio_name).strip() or "Estudio"
    ws1["A1"] = f"GASTOS GENERALES — {studio_lbl.upper()}"
    ws1["A1"].font = font_title
    ws1["A2"] = f"Generado el {datetime.date.today().strftime('%d/%m/%Y')}"
    ws1["A2"].font = Font(name="Calibri", size=9, italic=True, color="6E665E")

    headers = ["Socio", "Proyecto", "Producto / Servicio", "Tipo", "Fecha", "Pagado", "Monto (S/)", "Notas"]
    hdr_row = 4
    for col_i, h in enumerate(headers, start=1):
        cell = ws1.cell(row=hdr_row, column=col_i, value=h)
        cell.font = font_hdr
        cell.fill = fill_brand
        cell.alignment = Alignment(horizontal="center" if col_i in (4, 5, 6) else ("right" if col_i == 7 else "left"), vertical="center")
        cell.border = border_cell

    df_exp = normalizar_df_gg(df_filtrado)
    cur_r = hdr_row + 1
    tot_signed = 0.0
    for _, r in df_exp.iterrows():
        m_sig = monto_signado_gg(r["Tipo"], r["Monto"])
        tot_signed = round(tot_signed + m_sig, 2)
        f_disp = format_date(r["Fecha"], default="")
        vals = [
            r["Responsable"] or "Sin asignar",
            r["Proyecto"] or "Sin Proyecto",
            r["Concepto"],
            r["Tipo"],
            f_disp,
            r["Pagado"],
            m_sig,
            r["Notas"],
        ]
        for col_i, val in enumerate(vals, start=1):
            c = ws1.cell(row=cur_r, column=col_i, value=val)
            c.border = border_cell
            if col_i == 6:
                c.alignment = Alignment(horizontal="center")
                c.fill = fill_si if val == "SI" else fill_no
                c.font = font_green if val == "SI" else Font(name="Calibri", size=10, bold=True, color="B26A00")
            elif col_i == 7:
                c.number_format = '"S/ "#,##0.00;-"S/ "#,##0.00;"S/ "0.00'
                c.alignment = Alignment(horizontal="right")
                if r["Tipo"] == TIPO_INGRESO:
                    c.font = font_green
                elif r["Tipo"] == TIPO_GASTO:
                    c.font = font_red
                else:
                    c.font = font_muted
            elif col_i in (4, 5):
                c.alignment = Alignment(horizontal="center")
                c.font = font_reg
            else:
                c.font = font_reg
        cur_r += 1

    # Fila total en hoja 1
    ws1.cell(row=cur_r, column=1, value="TOTAL FILTRADO").font = font_bold
    for col_i in range(1, 9):
        cell_t = ws1.cell(row=cur_r, column=col_i)
        cell_t.fill = fill_sub
        cell_t.border = border_cell
    c_tot = ws1.cell(row=cur_r, column=7, value=tot_signed)
    c_tot.number_format = '"S/ "#,##0.00;-"S/ "#,##0.00;"S/ "0.00'
    c_tot.font = font_green if tot_signed >= 0 else font_red
    c_tot.alignment = Alignment(horizontal="right")

    widths1 = [18, 22, 34, 15, 13, 10, 16, 30]
    for i, w in enumerate(widths1, start=1):
        ws1.column_dimensions[get_column_letter(i)].width = w

    # --- HOJA 2: BALANCEO Y RESUMEN ---
    ws2 = wb.create_sheet("Balanceo y Resumen")
    ws2.views.sheetView[0].showGridLines = True

    ws2["A1"] = f"BALANCEO Y RESUMEN DE GASTOS GENERALES — {studio_lbl.upper()}"
    ws2["A1"].font = font_title
    ws2["A2"] = "Cálculo realizado exclusivamente sobre movimientos con Pagado = SI."
    ws2["A2"].font = Font(name="Calibri", size=9, italic=True, color="6E665E")

    # Tabla 1: Balanceo / Neteo
    r2 = 4
    ws2.cell(row=r2, column=1, value="BALANCEO ENTRE SOCIOS").font = font_hdr
    ws2.cell(row=r2, column=1).fill = fill_brand
    ws2.cell(row=r2, column=2, value="Monto (S/)").font = font_hdr
    ws2.cell(row=r2, column=2).fill = fill_brand
    ws2.cell(row=r2, column=2).alignment = Alignment(horizontal="right")
    r2 += 1

    socios_b = balanceo.get("socios", [])
    por_soc = balanceo.get("por_socio", {})
    for soc in socios_b:
        tot_s = por_soc[soc]["total"]
        c1 = ws2.cell(row=r2, column=1, value=f"Total {soc}:")
        c2 = ws2.cell(row=r2, column=2, value=tot_s)
        c1.font = font_reg
        c2.font = font_green if tot_s >= 0 else font_red
        c2.number_format = '"S/ "#,##0.00;-"S/ "#,##0.00;"S/ "0.00'
        c1.border = c2.border = border_cell
        r2 += 1

    for lbl_row, val_row in [
        (f"Total {studio_lbl}:", balanceo.get("total_estudio", 0.0)),
        ("Cada uno:", balanceo.get("cada_uno", 0.0)),
    ]:
        c1 = ws2.cell(row=r2, column=1, value=lbl_row)
        c2 = ws2.cell(row=r2, column=2, value=val_row)
        c1.font = font_bold
        c2.font = font_green if val_row >= 0 else font_red
        c1.fill = c2.fill = fill_total
        c2.number_format = '"S/ "#,##0.00;-"S/ "#,##0.00;"S/ "0.00'
        c1.border = c2.border = border_cell
        r2 += 1

    for soc in socios_b:
        diff_s = por_soc[soc]["diferencia"]
        c1 = ws2.cell(row=r2, column=1, value=f"Diferencia {soc}:")
        c2 = ws2.cell(row=r2, column=2, value=diff_s)
        c1.font = font_reg
        c2.font = font_green if diff_s >= 0 else font_red
        c2.number_format = '"S/ "#,##0.00;-"S/ "#,##0.00;"S/ "0.00'
        c1.border = c2.border = border_cell
        r2 += 1

    # Transferencias sugeridas
    r2 += 1
    ws2.cell(row=r2, column=1, value="TRANSFERENCIAS PARA NETEAR").font = font_bold
    r2 += 1
    transfs = balanceo.get("transferencias", [])
    if transfs:
        for tr in transfs:
            c1 = ws2.cell(row=r2, column=1, value=f"{tr['de']} debe transferir a {tr['a']}")
            c2 = ws2.cell(row=r2, column=2, value=tr["monto"])
            c1.font = font_reg
            c2.font = font_bold
            c2.number_format = '"S/ "#,##0.00'
            c1.border = c2.border = border_cell
            r2 += 1
    else:
        ws2.cell(row=r2, column=1, value="Cuentas cuadradas (S/ 0.00)").font = font_green
        r2 += 1

    # Tabla 2: Resumen Ingresos vs Gastos
    r2 += 2
    for idx_h, h_txt in enumerate(["Resumen", "Ingresos", "Gastos", "Saldo Neto"], start=1):
        ch = ws2.cell(row=r2, column=idx_h, value=h_txt)
        ch.font = font_hdr
        ch.fill = fill_brand
        ch.alignment = Alignment(horizontal="left" if idx_h == 1 else "right")
        ch.border = border_cell
    r2 += 1

    for soc in socios_b:
        d_s = por_soc[soc]
        for idx_c, v_c in enumerate([soc, d_s["ingresos"], d_s["gastos"], d_s["neto_operativo"]], start=1):
            cell_r = ws2.cell(row=r2, column=idx_c, value=v_c)
            cell_r.border = border_cell
            cell_r.font = font_reg
            if idx_c >= 2:
                cell_r.number_format = '"S/ "#,##0.00;-"S/ "#,##0.00;"S/ "0.00'
                cell_r.alignment = Alignment(horizontal="right")
        r2 += 1

    tot_ing = balanceo.get("resumen_ingresos_total", 0.0)
    tot_gas = balanceo.get("resumen_gastos_total", 0.0)
    tot_dif = balanceo.get("resumen_diferencia", 0.0)
    for idx_c, v_c in enumerate(["Total", tot_ing, tot_gas, tot_dif], start=1):
        cell_t = ws2.cell(row=r2, column=idx_c, value=v_c)
        cell_t.border = border_cell
        cell_t.fill = fill_sub
        cell_t.font = font_bold
        if idx_c >= 2:
            cell_t.number_format = '"S/ "#,##0.00;-"S/ "#,##0.00;"S/ "0.00'
            cell_t.alignment = Alignment(horizontal="right")
    r2 += 1

    c_dif_lbl = ws2.cell(row=r2, column=1, value="Diferencia:")
    c_dif_val = ws2.cell(row=r2, column=2, value=tot_dif)
    c_dif_lbl.font = font_bold
    c_dif_val.font = font_green if tot_dif >= 0 else font_red
    c_dif_val.number_format = '"S/ "#,##0.00;-"S/ "#,##0.00;"S/ "0.00'
    c_dif_lbl.border = c_dif_val.border = border_cell

    # Tabla 3: Resumen por Proyecto
    res_proys = balanceo.get("resumen_proyectos", [])
    if res_proys:
        r2 += 3
        for idx_h, h_txt in enumerate(["Proyecto", "Ingresos GG", "Gastos", "Saldo Neto", "Mov. Pagados"], start=1):
            ch = ws2.cell(row=r2, column=idx_h, value=h_txt)
            ch.font = font_hdr
            ch.fill = fill_brand
            ch.alignment = Alignment(horizontal="left" if idx_h == 1 else "right")
            ch.border = border_cell
        r2 += 1
        for rp in res_proys:
            for idx_c, v_c in enumerate(
                [rp["Proyecto"], rp["Ingresos"], rp["Gastos"], rp["Saldo_Neto"], rp["Movimientos_Pagados"]],
                start=1,
            ):
                cp = ws2.cell(row=r2, column=idx_c, value=v_c)
                cp.border = border_cell
                cp.font = font_reg
                if idx_c in (2, 3, 4):
                    cp.number_format = '"S/ "#,##0.00;-"S/ "#,##0.00;"S/ "0.00'
                    cp.alignment = Alignment(horizontal="right")
                elif idx_c == 5:
                    cp.alignment = Alignment(horizontal="center")
            r2 += 1

    widths2 = [34, 18, 18, 18, 15]
    for i, w in enumerate(widths2, start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
