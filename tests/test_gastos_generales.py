"""
Pruebas unitarias y de integración UI para el Módulo de Gastos Generales y Balanceo entre Socios.
"""

import datetime
import io
import json
from pathlib import Path

import openpyxl
import pandas as pd
import streamlit as st
from streamlit.testing.v1 import AppTest

from cota.db import COLS_GG, cargar_tabla, renombrar_proyecto
from cota.gastos_generales import (
    TIPO_GASTO,
    TIPO_INGRESO,
    TIPO_NETEO_COBRO,
    TIPO_NETEO_PAGO,
    aplicar_ediciones_gg,
    calcular_balanceo_gg,
    calcular_total_gastos_gg,
    crear_movimiento_gg,
    crear_movimientos_neteo,
    detectar_ingresos_gg_cuadro_pagos,
    exportar_gastos_generales_excel,
    filtrar_df_gg,
    format_monto_signado,
    importar_ingresos_gg_cuadro_pagos,
    normalizar_df_gg,
    obtener_mapa_gastos_gg_por_proyecto,
)


APP_PATH = str((Path(__file__).parent.parent / "app.py").resolve())


def test_balanceo_exacto_con_pagado_si_y_no():
    """Verifica el cálculo exacto del balanceo entre 2 socios (solo Pagado == 'SI')."""
    df = pd.DataFrame([
        # Socio A: Ingresos SI = 2678.53, Gastos SI = 6072.59 -> Total = -3394.06
        {"Proyecto": "La Floresta", "Fecha": "2026-10-01", "Responsable": "Socio A", "Concepto": "Gastos Generales", "Tipo": "Ingreso", "Pagado": "SI", "Monto": 2678.53},
        {"Proyecto": "La Floresta", "Fecha": "2026-10-02", "Responsable": "Socio A", "Concepto": "Gastos acumulados", "Tipo": "Gasto", "Pagado": "SI", "Monto": 6072.59},
        # Pendiente Pagado = NO (NO debe entrar al balanceo)
        {"Proyecto": "Ayacucho", "Fecha": "2026-10-03", "Responsable": "Socio A", "Concepto": "Depósito GG pendiente", "Tipo": "Ingreso", "Pagado": "NO", "Monto": 966.47},
        # Socio B: Ingresos SI = 1145.00, Gastos SI = 3291.00 -> Total = -2146.00
        {"Proyecto": "La Floresta", "Fecha": "2026-10-01", "Responsable": "Socio B", "Concepto": "Gastos Generales", "Tipo": "Ingreso", "Pagado": "SI", "Monto": 1145.00},
        {"Proyecto": "General", "Fecha": "2026-10-05", "Responsable": "Socio B", "Concepto": "Gasolina y peajes", "Tipo": "Gasto", "Pagado": "SI", "Monto": 3291.00},
        # Pendiente Pagado = NO (NO debe entrar al balanceo)
        {"Proyecto": "General", "Fecha": "2026-10-06", "Responsable": "Socio B", "Concepto": "Peaje por rendir", "Tipo": "Gasto", "Pagado": "NO", "Monto": 602.00},
    ])

    bal = calcular_balanceo_gg(df, socios_balanceo=["Socio B", "Socio A"])
    assert bal["por_socio"]["Socio B"]["total"] == -2146.00
    assert bal["por_socio"]["Socio A"]["total"] == -3394.06
    assert bal["total_estudio"] == -5540.06
    assert bal["cada_uno"] == -2770.03
    assert bal["por_socio"]["Socio B"]["diferencia"] == 624.03
    assert bal["por_socio"]["Socio A"]["diferencia"] == -624.03

    # Socio B gastó menos neto -> debe transferir S/ 624.03 a Socio A
    assert bal["transferencias"] == [{"de": "Socio B", "a": "Socio A", "monto": 624.03}]

    # Resumen de pendientes NO intacto
    assert bal["pendientes_info"]["count"] == 2
    assert bal["pendientes_info"]["ingresos"] == 966.47
    assert bal["pendientes_info"]["gastos"] == 602.00

    # Registrar el neteo debe dejar diferencias en 0.00 sin alterar ingresos/gastos reales ni caja chica
    filas_net = crear_movimientos_neteo("Socio B", "Socio A", 624.03, fecha="2026-10-10")
    assert len(filas_net) == 2
    df_post = pd.concat([normalizar_df_gg(df), pd.DataFrame(filas_net, columns=COLS_GG)], ignore_index=True)

    bal_post = calcular_balanceo_gg(df_post, socios_balanceo=["Socio B", "Socio A"])
    assert bal_post["por_socio"]["Socio B"]["diferencia"] == 0.0
    assert bal_post["por_socio"]["Socio A"]["diferencia"] == 0.0
    assert bal_post["transferencias"] == []
    assert bal_post["tiene_neteos"] is True
    assert bal_post["resumen_ingresos_total"] == bal["resumen_ingresos_total"]
    assert bal_post["resumen_gastos_total"] == bal["resumen_gastos_total"]
    assert calcular_total_gastos_gg(df_post) == round(6072.59 + 3291.00, 2)


def test_balanceo_tres_socios_y_deposito_unico():
    """Verifica balanceo con 3 socios cuando uno recibe un depósito GG y otro paga gastos."""
    df = pd.DataFrame([
        {"Proyecto": "Proy X", "Responsable": "Socio 1", "Concepto": "Depósito GG", "Tipo": "Ingreso", "Pagado": "SI", "Monto": 900.0},
        {"Proyecto": "Proy X", "Responsable": "Socio 2", "Concepto": "Materiales", "Tipo": "Gasto", "Pagado": "SI", "Monto": 300.0},
        # Socio 3 sin movimientos -> total 0.0
    ])
    bal = calcular_balanceo_gg(df, socios_balanceo=["Socio 1", "Socio 2", "Socio 3"])
    # Total estudio = 900 - 300 + 0 = +600 -> Cada uno = +200
    # Dif Socio 1 = +700 (debe transferir 700), Dif Socio 2 = -500 (recibe 500), Dif Socio 3 = -200 (recibe 200)
    assert bal["total_estudio"] == 600.0
    assert bal["cada_uno"] == 200.0
    assert bal["por_socio"]["Socio 1"]["diferencia"] == 700.0
    assert bal["por_socio"]["Socio 2"]["diferencia"] == -500.0
    assert bal["por_socio"]["Socio 3"]["diferencia"] == -200.0
    assert bal["transferencias"] == [
        {"de": "Socio 1", "a": "Socio 2", "monto": 500.0},
        {"de": "Socio 1", "a": "Socio 3", "monto": 200.0},
    ]


def test_crear_ingreso_dividido_y_filtros_combinados():
    """Verifica división equitativa al centavo y todos los filtros combinados."""
    filas_div = crear_movimiento_gg(
        proyecto="La Floresta",
        responsable="",
        concepto="Gastos Generales",
        monto=100.01,
        tipo=TIPO_INGRESO,
        fecha="2026-11-10",
        pagado="SI",
        dividir_entre_socios=["Socio 1", "Socio 2", "Socio 3"],
    )
    assert len(filas_div) == 3
    assert round(sum(r["Monto"] for r in filas_div), 2) == 100.01

    extra = crear_movimiento_gg(
        proyecto="General",
        responsable="Socio 1",
        concepto="Gasolina obra",
        monto=120.0,
        tipo=TIPO_GASTO,
        fecha="",
        pagado="NO",
        notas="Grifo Primax",
    )
    df = normalizar_df_gg(pd.DataFrame(filas_div + extra, columns=COLS_GG))

    assert len(filtrar_df_gg(df, socios=["Socio 1"])) == 2
    assert len(filtrar_df_gg(df, proyectos=["La Floresta"])) == 3
    assert len(filtrar_df_gg(df, tipos=[TIPO_GASTO])) == 1
    assert len(filtrar_df_gg(df, pagado="NO")) == 1
    assert len(filtrar_df_gg(df, anio="Sin fecha")) == 1
    assert len(filtrar_df_gg(df, anio="2026", mes="Noviembre")) == 3
    assert len(filtrar_df_gg(df, busqueda="primax")) == 1


def test_edicion_inline_preserva_filas_ocultas_por_filtro():
    """Editar, eliminar y agregar filas en una vista filtrada no debe borrar las filas ocultas."""
    df_master = normalizar_df_gg(pd.DataFrame([
        {"ID": "GG_1", "Proyecto": "La Floresta", "Fecha": "2026-10-01", "Responsable": "Socio 1", "Concepto": "Arena", "Tipo": "Gasto", "Pagado": "NO", "Monto": 50.0},
        {"ID": "GG_2", "Proyecto": "Ayacucho", "Fecha": "2026-10-02", "Responsable": "Socio 2", "Concepto": "Peaje", "Tipo": "Gasto", "Pagado": "SI", "Monto": 20.0},
        {"ID": "GG_3", "Proyecto": "La Floresta", "Fecha": "2026-10-03", "Responsable": "Socio 1", "Concepto": "Flete", "Tipo": "Gasto", "Pagado": "SI", "Monto": 80.0},
    ]))

    # Vista filtrada solo para 'La Floresta' -> ['GG_1', 'GG_3'] ('GG_2' está oculta)
    orig_ids = ["GG_1", "GG_3"]
    edits = {
        "edited_rows": {0: {"Pagado": "SI", "Monto": 55.5}},
        "deleted_rows": [1],  # elimina GG_3
        "added_rows": [{"Proyecto": "La Floresta", "Concepto": "Cemento", "Tipo": "Gasto", "Pagado": "SI", "Monto": 35.0}],
    }
    df_res = aplicar_ediciones_gg(df_master, orig_ids, edits, default_socio="Socio 1")

    ids_res = set(df_res["ID"].tolist())
    assert "GG_2" in ids_res  # fila oculta intacta!
    assert "GG_1" in ids_res
    assert "GG_3" not in ids_res  # eliminada correctamente
    assert len(df_res) == 3

    row_1 = df_res[df_res["ID"] == "GG_1"].iloc[0]
    assert row_1["Pagado"] == "SI"
    assert row_1["Monto"] == 55.5

    row_new = df_res[df_res["Concepto"] == "Cemento"].iloc[0]
    assert row_new["Responsable"] == "Socio 1"
    assert row_new["Monto"] == 35.0


def test_importacion_gg_desde_cuadro_pagos_y_deduplicacion():
    """Detecta e importa pagos GG (Soles y USD, SI y Por Pagar) desde Cuadro de Pagos sin duplicar."""
    from cota.cotizacion import (
        aplicar_edicion_inline_cuadro_pagos,
        guardar_cuadro_pagos_semanales_proyecto,
        obtener_cuadro_pagos_semanales_proyecto,
    )

    p1 = "Casa GG Soles"
    p2 = "Casa GG Dolares"
    st.session_state["proyectos"] = pd.DataFrame([
        {"Nombre": p1, "Cliente": "C1", "TC_Presupuesto": 3.50, "GG_Presupuesto": 2000.0, "Archivado": False, "Pagos_Semanales_JSON": ""},
        {"Nombre": p2, "Cliente": "C2", "TC_Presupuesto": 3.60, "GG_Presupuesto": 1000.0, "Archivado": False, "Pagos_Semanales_JSON": ""},
    ])
    st.session_state["partidas"] = pd.DataFrame()
    st.session_state["p_info"] = pd.DataFrame()
    st.session_state["tasks"] = pd.DataFrame()

    d1 = obtener_cuadro_pagos_semanales_proyecto(p1)
    d1["cols_por_pagar"] = ["SEMANA 2"]
    guardar_cuadro_pagos_semanales_proyecto(p1, d1)
    assert aplicar_edicion_inline_cuadro_pagos(p1, json.dumps({
        "action": "add_payment", "row_type": "gg", "row_idx": 0,
        "field": "SEMANA 1", "contratista": "", "tipo": "Valorización",
        "fecha": "2026-10-10", "monto": 300.0,
    })) is True
    assert aplicar_edicion_inline_cuadro_pagos(p1, json.dumps({
        "action": "add_payment", "row_type": "gg", "row_idx": 0,
        "field": "SEMANA 2", "contratista": "", "tipo": "Valorización",
        "fecha": "2026-10-17", "monto": 450.0,
    })) is True

    d2 = obtener_cuadro_pagos_semanales_proyecto(p2)
    d2["tc"] = 3.60
    d2["fila_gg"]["Moneda"] = "Dólares"
    d2["fila_gg"]["ADELANTO 1"] = 100.0  # $100 * 3.60 = S/ 360.00
    guardar_cuadro_pagos_semanales_proyecto(p2, d2)

    df_gg = pd.DataFrame(columns=COLS_GG)
    det = detectar_ingresos_gg_cuadro_pagos(st.session_state["proyectos"], df_gg)
    assert len(det["pendientes"]) == 3
    assert len(det["ya_importados"]) == 0

    by_proy_sem = {(it["proyecto"], it["semana"]): it for it in det["pendientes"]}
    assert by_proy_sem[(p1, "SEMANA 1")]["monto_soles"] == 300.0
    assert by_proy_sem[(p1, "SEMANA 1")]["pagado"] == "SI"
    assert by_proy_sem[(p1, "SEMANA 2")]["monto_soles"] == 450.0
    assert by_proy_sem[(p1, "SEMANA 2")]["pagado"] == "NO"
    assert by_proy_sem[(p2, "ADELANTO 1")]["monto_soles"] == 360.0
    assert by_proy_sem[(p2, "ADELANTO 1")]["pagado"] == "SI"

    # Importar: p1 SEMANA 1 dividido 50/50 entre 2 socios, y p2 ADELANTO 1 a Socio 1
    items_imp = [
        dict(by_proy_sem[(p1, "SEMANA 1")], destino="__DIVIDIR__"),
        dict(by_proy_sem[(p2, "ADELANTO 1")], destino="Socio 1"),
    ]
    df_gg_after, cant = importar_ingresos_gg_cuadro_pagos(df_gg, items_imp, socios_split=["Socio 1", "Socio 2"])
    assert cant == 2
    assert len(df_gg_after) == 3  # 2 filas del split (150 c/u) + 1 fila de p2 (360)

    # Re-detectar: solo debe quedar pendiente p1 SEMANA 2
    det2 = detectar_ingresos_gg_cuadro_pagos(st.session_state["proyectos"], df_gg_after)
    assert len(det2["pendientes"]) == 1
    assert det2["pendientes"][0]["semana"] == "SEMANA 2"
    assert len(det2["ya_importados"]) == 2

    # Intentar re-importar los mismos no debe duplicar
    df_gg_dup, cant_dup = importar_ingresos_gg_cuadro_pagos(df_gg_after, items_imp, socios_split=["Socio 1", "Socio 2"])
    assert cant_dup == 0
    assert len(df_gg_dup) == 3


def test_compatibilidad_finanzas_migracion_y_export_excel():
    """Verifica que ingresos GG y neteos no distorsionan Caja Chica en Finanzas y exporta Excel válido."""
    from cota.ui.views_main import calcular_datos_finanzas_estudio

    # 1. Retrocompatibilidad con gg_log heredado (solo Proyecto + Monto)
    df_gg_legacy = pd.DataFrame([
        {"Proyecto": "Proy A", "Monto": 400.0},
    ])
    assert obtener_mapa_gastos_gg_por_proyecto(df_gg_legacy) == {"Proy A": 400.0}

    # 2. Con ingresos, gastos pagados, gastos pendientes NO y neteos mezclados
    df_gg_mix = normalizar_df_gg(pd.DataFrame([
        {"Proyecto": "Proy A", "Responsable": "Socio 1", "Concepto": "Material", "Tipo": "Gasto", "Pagado": "SI", "Monto": 400.0},
        {"Proyecto": "Proy A", "Responsable": "Socio 1", "Concepto": "Pendiente", "Tipo": "Gasto", "Pagado": "NO", "Monto": 250.0},
        {"Proyecto": "Proy A", "Responsable": "Socio 1", "Concepto": "GG Cliente", "Tipo": "Ingreso", "Pagado": "SI", "Monto": 1000.0},
        {"Proyecto": "General", "Responsable": "Socio 2", "Concepto": "Neteo", "Tipo": "Neteo (Pago)", "Pagado": "SI", "Monto": 300.0},
    ]))
    assert obtener_mapa_gastos_gg_por_proyecto(df_gg_mix) == {"Proy A": 400.0}

    df_proy = pd.DataFrame([{
        "Nombre": "Proy A", "Estado": "🔵 En Proceso", "Cliente": "Cli", "Inicio": "2026-03-01",
        "Fin": "2026-09-01", "Presupuesto": 50000.0, "Utilidades": 8000.0, "GG_Presupuesto": 2000.0,
        "Honorarios_Diseno": 0.0, "Archivado": False,
    }])
    fin = calcular_datos_finanzas_estudio(
        df_proy, pd.DataFrame(), pd.DataFrame(), df_gg_mix, pd.DataFrame(), pd.DataFrame(),
        {"por_proyecto": {}}, anios_filtro=None, fecha_ref=datetime.date(2026, 6, 1),
    )
    assert fin["kpis_globales"]["tot_caja_gastada"] == 400.0
    assert fin["kpis_globales"]["saldo_caja"] == 1600.0

    # 3. Exportar Excel con 2 hojas
    bal = calcular_balanceo_gg(df_gg_mix, socios_balanceo=["Socio 1", "Socio 2"])
    xlsx_bytes = exportar_gastos_generales_excel(df_gg_mix, bal, studio_name="Estudio Demo")
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Gastos Generales", "Balanceo y Resumen"]
    assert wb["Gastos Generales"]["A1"].value == "GASTOS GENERALES — ESTUDIO DEMO"

    # 4. Renombrar proyecto actualiza Proyecto y Origen_Ref en gg_log
    st.session_state["proyectos"] = df_proy.copy()
    st.session_state["gg_log"] = normalizar_df_gg(pd.DataFrame([{
        "ID": "GG_R1", "Proyecto": "Proy A", "Fecha": "2026-05-01", "Responsable": "Socio 1",
        "Concepto": "GG", "Tipo": "Ingreso", "Pagado": "SI", "Monto": 500.0,
        "Notas": "", "Origen_Ref": "CPGG::Proy A::SEMANA 1::P1",
    }]))
    renombrar_proyecto("Proy A", "Proy A Renovado")
    assert st.session_state["gg_log"].loc[0, "Proyecto"] == "Proy A Renovado"
    assert st.session_state["gg_log"].loc[0, "Origen_Ref"] == "CPGG::Proy A Renovado::SEMANA 1::P1"
    assert format_monto_signado(-21.0) == "-S/ 21.00"
    assert format_monto_signado(150.0, show_plus=True) == "+S/ 150.00"
    assert format_monto_signado(0.0) == "S/ 0.00"


def test_app_render_gastos_generales_en_pestana_y_finanzas():
    """
    Prueba de integración UI (AppTest):
    Renderiza app.py con `modulo_caja_chica_abierto = True` para verificar que tanto la pestaña
    'GASTOS GENERALES' (`gg_tab`) como el sub-módulo en 'FINANZAS' (`gg_fin`) se renderizan
    simultáneamente sin excepciones ni claves duplicadas.
    """
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.session_state["authenticated"] = True
    at.session_state["vista_actual"] = "main"
    at.session_state["proy_activo"] = None
    at.session_state["modulo_caja_chica_abierto"] = True
    at.run()

    assert not at.exception, f"App raised an exception: {at.exception}"
    all_md = "\n".join(m.value for m in at.markdown)
    assert "GASTOS GENERALES Y BALANCEO ENTRE SOCIOS" in all_md
    assert "BALANCEO Y NETEO ENTRE SOCIOS" in all_md
    assert "RESUMEN INGRESOS VS GASTOS" in all_md
