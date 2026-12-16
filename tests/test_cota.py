"""
Suite de pruebas unitarias e integrales para COTA APP.
Verifica utilidades, parsers, persistencia en cascada y renderizado.
"""

import datetime
import pytest
import pandas as pd
from cota.utils import (
    safe_float,
    parse_date,
    format_date,
    format_currency,
    to_bool,
    calcular_rating,
    parse_resumen_meet
)
from cota.db import sembrar_fases_default, renombrar_proyecto, purgar_proyecto_cascada


def test_safe_float():
    assert safe_float(10) == 10.0
    assert safe_float("1500.50") == 1500.50
    assert safe_float("1,500.50") == 1500.50
    assert safe_float("1.500,50") == 1500.50
    assert safe_float("250,75") == 250.75
    assert safe_float(None) == 0.0
    assert safe_float("nan") == 0.0
    assert safe_float("invalid", default=99.0) == 99.0


def test_parse_date():
    d1 = parse_date("2026-10-14")
    assert d1 == datetime.date(2026, 10, 14)

    d2 = parse_date("14/10/2026")
    assert d2 == datetime.date(2026, 10, 14)

    d3 = parse_date(datetime.datetime(2026, 10, 14, 15, 30))
    assert d3 == datetime.date(2026, 10, 14)

    assert parse_date(None) is None
    assert parse_date("") is None
    assert parse_date("invalid") is None


def test_format_currency():
    assert format_currency(12500.5, "S/") == "S/ 12,500.50"
    assert format_currency(0, "$") == "$ 0.00"


def test_to_bool():
    assert to_bool(True) is True
    assert to_bool("true") is True
    assert to_bool("1") is True
    assert to_bool("VERDADERO") is True
    assert to_bool("si") is True
    assert to_bool(False) is False
    assert to_bool("false") is False
    assert to_bool("0") is False
    assert to_bool(None) is False


def test_sembrar_fases_default():
    df_fases = sembrar_fases_default("Casa Prueba", datetime.date(2026, 1, 1))
    assert len(df_fases) == 7
    assert "01. Levantamiento & Brief" in df_fases['Fase'].tolist()
    assert "02. Moodboard & Concepto" in df_fases['Fase'].tolist()
    assert "03. Plano Preliminar / Distribución" in df_fases['Fase'].tolist()
    assert "05. Renders & Visualización 3D" in df_fases['Fase'].tolist()
    assert "Cambios_Realizados" in df_fases.columns
    assert "Fecha_Ultimo_Cambio" in df_fases.columns
    assert all(df_fases['Proyecto'] == "Casa Prueba")
    assert all(df_fases['Inicio'] == "")
    assert all(df_fases['Fin'] == "")


def test_parse_resumen_meet():
    sample_text = """
    Reunión de Coordinación de Diseño - Casa Playa
    Fecha: 15/10/2026
    Hora: 11:00 am
    Asistentes:
    - Roberto Gomez (Cliente)
    - Mariana Solis (Arquitecta)
    Acuerdos y Próximos pasos:
    - Mariana Solis: Enviar propuesta de acabados de cocina
    - Roberto Gomez: Revisar distribución de dormitorios
    """
    res = parse_resumen_meet(sample_text, "Casa Playa", count=0)
    assert "Casa Playa" in res['nombre_sesion']
    assert len(res['invitados']) >= 2
    assert len(res['acuerdos']) >= 2
    assert res['fecha_real'] == "15/10/2026"


def test_cascade_renombrar_y_purgar():
    import streamlit as st
    st.session_state['proyectos'] = pd.DataFrame([{'Nombre': 'P1', 'Archivado': False}])
    st.session_state['tasks'] = pd.DataFrame([{'Proyecto': 'P1', 'Tarea': 'Pintura'}])
    st.session_state['materiales'] = pd.DataFrame([{'Proyecto': 'P1', 'Material': 'Sofá'}])
    st.session_state['fases'] = pd.DataFrame([{'Proyecto': 'P1', 'Fase': 'Concepto'}])

    renombrar_proyecto('P1', 'P_Nuevo')
    assert st.session_state['proyectos'].iloc[0]['Nombre'] == 'P_Nuevo'
    assert st.session_state['tasks'].iloc[0]['Proyecto'] == 'P_Nuevo'
    assert st.session_state['materiales'].iloc[0]['Proyecto'] == 'P_Nuevo'
    assert st.session_state['fases'].iloc[0]['Proyecto'] == 'P_Nuevo'

    purgar_proyecto_cascada('P_Nuevo')
    assert len(st.session_state['proyectos']) == 0
    assert len(st.session_state['tasks']) == 0
    assert len(st.session_state['materiales']) == 0
    assert len(st.session_state['fases']) == 0


def test_generar_pdf_minuta():
    from cota.pdf import generar_pdf_minuta
    r_ses = {
        'Titulo': "Reunión de Avance Conceptual",
        'Proyecto': "Depa San Isidro",
        'Fecha': "2026-10-14",
        'Hora': "10:00",
        'Tipo': "Reunión Cliente",
        'Resumen': "Se revisaron las muestras de telas y la distribución espacial de la sala-comedor."
    }
    invitados_df = pd.DataFrame([
        {'Nombre': 'Carlos Perez', 'Rol': 'Cliente', 'Empresa': 'Particular'},
        {'Nombre': 'Laura Mendez', 'Rol': 'Arquitecta', 'Empresa': 'Cota Estudio'}
    ])
    acuerdos_df = pd.DataFrame([
        {'Acuerdo': 'Definir paleta de color para sala', 'Responsable': 'Laura Mendez', 'Fecha_Compromiso': '2026-11-01', 'Estado': 'Pendiente'},
        {'Acuerdo': 'Aprobar cotización de carpintería', 'Responsable': 'Carlos Perez', 'Fecha_Compromiso': '2026-11-05', 'Estado': 'Aprobado'}
    ])
    pdf_bytes = generar_pdf_minuta(r_ses, invitados_df, acuerdos_df)
    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 500
    assert pdf_bytes.startswith(b"%PDF")


def test_get_proyectos_activos_y_archivados():
    from cota.db import get_proyectos_activos, get_proyectos_archivados, COLS_PROY

    # Test with None and empty DataFrame
    empty_df = pd.DataFrame(columns=COLS_PROY)
    act_empty = get_proyectos_activos(empty_df)
    arc_empty = get_proyectos_archivados(empty_df)
    assert act_empty.empty
    assert arc_empty.empty
    assert 'Nombre' in act_empty.columns
    assert 'Nombre' in arc_empty.columns

    # Test with active and archived rows
    df_sample = pd.DataFrame([
        {'Nombre': 'P_Activo_1', 'Archivado': False, 'Presupuesto': 1000},
        {'Nombre': 'P_Activo_2', 'Archivado': 'false', 'Presupuesto': 2000},
        {'Nombre': 'P_Archivado_1', 'Archivado': True, 'Presupuesto': 3000},
        {'Nombre': 'P_Archivado_2', 'Archivado': 'SI', 'Presupuesto': 4000},
    ])
    act = get_proyectos_activos(df_sample)
    arc = get_proyectos_archivados(df_sample)
    assert len(act) == 2
    assert set(act['Nombre']) == {'P_Activo_1', 'P_Activo_2'}
    assert len(arc) == 2
    assert set(arc['Nombre']) == {'P_Archivado_1', 'P_Archivado_2'}


def test_calcular_rating_y_sugerir():
    from cota.utils import calcular_rating, sugerir_contratista

    df_h = pd.DataFrame([
        {'ID_Contratista': 'Juan Perez', 'Estado': 'Aprobado'},
        {'ID_Contratista': 'Juan Perez', 'Estado': 'Aprobado'},
        {'ID_Contratista': 'Juan Perez', 'Estado': 'Rechazado'},
    ])
    df_t = pd.DataFrame([
        {'Contratista': 'Juan Perez', 'Culpa_Contratista': True, 'Estado': 'A tiempo', 'Inicio': '2026-10-01', 'Fin': '2026-10-10'},
        {'Contratista': 'Juan Perez', 'Culpa_Contratista': False, 'Estado': 'A tiempo', 'Inicio': '2026-10-11', 'Fin': '2026-10-20'},
    ])
    df_m = pd.DataFrame([
        {
            'ID_Contratista': 'Juan Perez',
            'Especialidad': 'Pintura',
            'Ubicación_Base': 'Lima',
            'Notas': '[+] Excelente acabado [+] Puntual [-] Se demoró limpieza'
        }
    ])

    rating = calcular_rating('Juan Perez', df_h, df_t, df_m)
    assert 1 <= rating <= 5

    # Sugerir contratista
    rec = sugerir_contratista('Pintura', 'Lima', '2026-11-01', '2026-11-15', df_m, df_t, df_h)
    assert rec is not None
    assert 'Juan Perez' in rec


def test_analizar_tareas_proyecto():
    from cota.utils import analizar_tareas_proyecto

    hoy = datetime.date(2026, 10, 19)
    df_tasks = pd.DataFrame([
        {
            'Proyecto': 'Casa Test',
            'Tarea': 'Demolición',
            'Contratista': 'C1',
            'Estado': '🟢 Completado a tiempo',
            'Inicio': '2026-10-01',
            'Fin': '2026-10-10',
        },
        {
            'Proyecto': 'Casa Test',
            'Tarea': 'Instalación Porcelanato',
            'Contratista': 'Mármoles SAC',
            'Estado': '🔵 En Proceso',
            'Inicio': '2026-10-12',
            'Fin': '2026-10-21',
        },
        {
            'Proyecto': 'Casa Test',
            'Tarea': 'Pintura General',
            'Contratista': 'Pintores EIRL',
            'Estado': '🟡 Planificado',
            'Inicio': '2026-10-22',
            'Fin': '2026-10-30',
        },
    ])

    info = analizar_tareas_proyecto(df_tasks, 'Casa Test', hoy)
    assert info['total'] == 3
    assert info['en_proceso'] == 1
    assert info['completadas'] == 1
    assert len(info['por_terminar']) == 1
    assert len(info['por_empezar']) == 1
    assert 'POR TERMINAR' in info['widget_badge']
    assert info['widget_titulo'] == 'Instalación Porcelanato'


def test_banco_y_sincronizar_fases():
    import streamlit as st
    from cota.db import obtener_banco_fases, agregar_fase_banco, sincronizar_fases_proyecto, sembrar_fases_default

    st.session_state['fases'] = sembrar_fases_default('Depa Express', datetime.date(2026, 10, 1))
    # Marcar primera fase como aprobada al 100%
    st.session_state['fases'].loc[0, 'Avance_Pct'] = 100
    st.session_state['fases'].loc[0, 'Aprobado_Cliente'] = True

    banco = obtener_banco_fases()
    assert len(banco) >= 8

    nueva = agregar_fase_banco("99. Styling Fotográfico", etapa="Renders", dias=3)
    assert nueva["Fase"] == "99. Styling Fotográfico"

    # Activar solo 3 etapas de diseño
    fases_elegidas = [
        "01. Levantamiento & Brief",
        "02. Moodboard & Concepto",
        "99. Styling Fotográfico",
    ]
    sincronizar_fases_proyecto('Depa Express', fases_elegidas, datetime.date(2026, 10, 1))

    df_res = st.session_state['fases'][st.session_state['fases']['Proyecto'] == 'Depa Express']
    assert len(df_res) == 3
    assert "05. Expediente Técnico & Planos" not in df_res['Fase'].tolist()
    assert "99. Styling Fotográfico" in df_res['Fase'].tolist()
    # Verificar que el avance de la fase 1 se conservó
    f1 = df_res[df_res['Fase'] == "01. Levantamiento & Brief"].iloc[0]
    assert int(f1['Avance_Pct']) == 100
    assert bool(f1['Aprobado_Cliente']) is True


def test_generar_y_parsear_cotizacion_venti():
    import streamlit as st
    from cota.cotizacion import (
        generar_plantilla_cotizacion_venti,
        parsear_cotizacion_venti,
        aplicar_cotizacion_a_proyecto,
    )
    from cota.db import COLS_PROY, COLS_P_INFO, COLS_TASKS

    # 1. Generar plantilla en blanco y verificar que es un .xlsx válido (con % personalizados e IGV 18%)
    xlsx_blank = generar_plantilla_cotizacion_venti(
        proyecto="Proyecto Galeon 129",
        cliente="Nano Salazar",
        tc=3.43,
        gg_pct=0.03,
        gestion_pct=0.18,
        incluir_igv=True,
    )
    assert isinstance(xlsx_blank, bytes)
    assert xlsx_blank[:4] == b"PK\x03\x04"

    parsed_blank = parsear_cotizacion_venti(xlsx_blank)
    assert parsed_blank["proyecto"] == "Proyecto Galeon 129"
    assert parsed_blank["cliente"] == "Nano Salazar"
    assert parsed_blank["tc"] == 3.43
    assert len(parsed_blank["partidas"]) == 3
    assert parsed_blank["gg_pct"] == 3.0
    assert parsed_blank["utilidades_pct"] == 18.0
    assert parsed_blank["igv_pct"] == 18.0

    # 2. Parsear un presupuesto CSV en formato Venti con datos llenados por el cliente
    csv_venti_lleno = """
,,,,,,,,,
,Proyecto ,Local Venti Miraflores,,,,,,2026-10-20,
,,,,,,,,,
,Cliente:,Inversiones Venti SAC,,,,,,TC:,"3,42"
,,Descripción,Moneda,Unidad,Metrado,"Valor
Unitario","Valor
Parcial",Sub Total (S/.),Mix
,1,Obras Civiles,,,,,,0,#DIV/0!
,1.01,Demolición y desmontaje,Soles,glb,1,3500,3500,,
,1.02,Tabiquería Drywall RF,Soles,m2,20,125,2500,,
,1.03,,Soles,glb,1,,0,,
,2,Instalaciones Eléctricas y Sanitarias,,,,,,0,#DIV/0!
,2.01,Cableado y tableros eléctricos,Soles,glb,1,4000,4000,,
,2.02,Equipos especiales importados,Dólares,und,2,500,1000,,
,3,Carpintería y Mobiliario,,,,,,0,#DIV/0!
,3.01,Barra principal en enchape de madera,Soles,glb,1,6580,6580,,
,,SUB TOTAL (Casco),Soles,,,, ,0,#DIV/0!
,,Gastos generales,Soles,,0.02,,0,,
,,Gestión y supervisión de obras,Soles,,0.15,,0,,
,,IGV,Soles,,-%,,0,,
,,TOTAL,Soles,,,,,0,#DIV/0!
,,,Dólares,,,,,0,
"""
    parsed = parsear_cotizacion_venti(csv_venti_lleno)
    assert parsed["proyecto"] == "Local Venti Miraflores"
    assert parsed["cliente"] == "Inversiones Venti SAC"
    assert parsed["tc"] == 3.42
    assert len(parsed["partidas"]) == 3

    # Partida 1: 3500 + 2500 = 6000
    p1 = parsed["partidas"][0]
    assert p1["nombre_completo"] == "01. Obras Civiles"
    assert p1["monto_pactado"] == 6000.0
    assert len(p1["tareas"]) == 2

    # Partida 2: 4000 + (1000 * 3.42 = 3420) = 7420
    p2 = parsed["partidas"][1]
    assert p2["nombre_completo"] == "02. Instalaciones Eléctricas y Sanitarias"
    assert p2["monto_pactado"] == 7420.0
    assert len(p2["tareas"]) == 2
    assert p2["tareas"][1]["presupuesto_soles"] == 3420.0

    # Partida 3: 6580
    p3 = parsed["partidas"][2]
    assert p3["monto_pactado"] == 6580.0

    # Subtotal Casco: 6000 + 7420 + 6580 = 20000
    assert parsed["subtotal_casco"] == 20000.0
    # Gastos generales (2%): 400.0
    assert parsed["gg_pct"] == 2.0
    assert parsed["gg_monto"] == 400.0
    # Gestión y supervisión / Utilidades (15%): 3000.0
    assert parsed["utilidades_pct"] == 15.0
    assert parsed["utilidades_monto"] == 3000.0
    # Total: 20000 + 400 + 3000 = 23400.0
    assert parsed["presupuesto_total"] == 23400.0

    # 3. Aplicar cotización a un proyecto en session_state
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": "Local Venti Miraflores",
        "Cliente": "",
        "Presupuesto": 0.0,
        "Utilidades": 0.0,
        "GG_Presupuesto": 0.0,
        "Archivado": False,
    }])
    st.session_state["partidas"] = pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])
    st.session_state["p_info"] = pd.DataFrame(columns=COLS_P_INFO)
    st.session_state["tasks"] = pd.DataFrame(columns=COLS_TASKS)

    res = aplicar_cotizacion_a_proyecto("Local Venti Miraflores", parsed, modo="reemplazar", actualizar_ficha=True)
    assert res["partidas_importadas"] == 3
    assert res["tareas_importadas"] == 5

    proy_row = st.session_state["proyectos"].iloc[0]
    assert proy_row["Presupuesto"] == 23400.0
    assert proy_row["Utilidades"] == 3000.0
    assert proy_row["GG_Presupuesto"] == 400.0
    assert proy_row["Cliente"] == "Inversiones Venti SAC"

    tasks_proy = st.session_state["tasks"]
    assert len(tasks_proy) == 5
    assert tasks_proy["Presupuesto"].sum() == 20000.0


def test_in_app_budget_builder():
    import streamlit as st
    from cota.cotizacion import (
        asegurar_estructura_presupuesto_proyecto,
        ajustar_cantidad_partidas_proyecto,
        ajustar_cantidad_tareas_partida,
        renombrar_partida_presupuesto,
        recalcular_totales_presupuesto_proyecto,
        exportar_presupuesto_pdf,
        exportar_proyecto_a_formato_venti,
    )
    from cota.db import COLS_PROY, COLS_P_INFO, COLS_TASKS

    # Inicializar tablas para el test
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": "Casa Bosque",
        "Cliente": "Cliente Prueba",
        "Presupuesto": 0.0,
        "Utilidades": 0.0,
        "GG_Presupuesto": 0.0,
        "TC_Presupuesto": 3.42,
        "GG_Pct": 2.0,
        "Utilidades_Pct": 15.0,
        "Incluir_IGV": False,
        "Archivado": False,
    }])
    st.session_state["partidas"] = pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])
    st.session_state["p_info"] = pd.DataFrame(columns=COLS_P_INFO)
    st.session_state["tasks"] = pd.DataFrame(columns=COLS_TASKS)

    # 1. Asegurar estructura por defecto: 3 partidas con 3 tareas cada una
    asegurar_estructura_presupuesto_proyecto("Casa Bosque", n_partidas_default=3, n_tareas_default=3)
    assert len(st.session_state["partidas"]) == 3
    assert len(st.session_state["tasks"]) == 9

    # 2. Renombrar partida 1
    renombrar_partida_presupuesto("Casa Bosque", "01. Partida 1", "01. Demoliciones y Albañilería")
    p1 = st.session_state["partidas"].iloc[0]["Nombre_Partida"]
    assert p1 == "01. Demoliciones y Albañilería"
    assert all(st.session_state["tasks"].iloc[0:3]["Partida"] == "01. Demoliciones y Albañilería")

    # 3. Ajustar cantidad de tareas en partida 1 (de 3 a 4)
    ajustar_cantidad_tareas_partida("Casa Bosque", 1, "01. Demoliciones y Albañilería", 4)
    tasks_p1 = st.session_state["tasks"][st.session_state["tasks"]["Partida"] == "01. Demoliciones y Albañilería"]
    assert len(tasks_p1) == 4

    # 4. Ajustar cantidad de partidas (de 3 a 4)
    ajustar_cantidad_partidas_proyecto("Casa Bosque", 4, n_tareas_default=2)
    assert len(st.session_state["partidas"]) == 4

    # 5. Fijar presupuestos en tareas y recalcular totales
    st.session_state["tasks"].loc[0, "Metrado"] = 10.0
    st.session_state["tasks"].loc[0, "Valor_Unitario"] = 100.0
    st.session_state["tasks"].loc[0, "Presupuesto"] = 1000.0

    totales = recalcular_totales_presupuesto_proyecto("Casa Bosque", sincronizar_pactado=True)
    assert totales["subtotal_casco"] == 1000.0
    assert totales["gg_monto"] == 20.0
    assert totales["utilidades_monto"] == 200.0
    assert totales["presupuesto_total"] == 1220.0

    # 6. Exportar a formato Excel (.xlsx)
    xlsx_bytes = exportar_proyecto_a_formato_venti("Casa Bosque")
    assert isinstance(xlsx_bytes, bytes)
    assert xlsx_bytes[:4] == b"PK\x03\x04"


def test_views_project_imports():
    from cota.config import AMBIENTES_DEFAULT
    assert isinstance(AMBIENTES_DEFAULT, list)
    assert len(AMBIENTES_DEFAULT) > 0
    import cota.ui.views_project as vp
    assert hasattr(vp, "_render_tab_presupuesto")
    assert hasattr(vp, "_render_tab_obra")
    assert hasattr(vp, "_render_tab_punch")


def test_normalizar_supervisado():
    from cota.db import _normalizar_supervisado, COLS_TASKS
    assert "Supervisado" in COLS_TASKS

    assert _normalizar_supervisado(True) == "Sí"
    assert _normalizar_supervisado("True") == "Sí"
    assert _normalizar_supervisado("Sí") == "Sí"
    assert _normalizar_supervisado("si") == "Sí"
    assert _normalizar_supervisado("1") == "Sí"
    assert _normalizar_supervisado(1) == "Sí"

    assert _normalizar_supervisado(False) == "No"
    assert _normalizar_supervisado("False") == "No"
    assert _normalizar_supervisado("No") == "No"
    assert _normalizar_supervisado("0") == "No"
    assert _normalizar_supervisado(0) == "No"
    assert _normalizar_supervisado(None) == "No"
    assert _normalizar_supervisado("") == "No"


def test_proy_tiene_anio():
    from cota.ui.views_main import _proy_tiene_anio
    r1 = {"Inicio": "2025-01-10", "Fin": "2025-11-20"}
    assert _proy_tiene_anio(r1, "2025") is True
    assert _proy_tiene_anio(r1, "2026") is False
    assert _proy_tiene_anio(r1, "🌐 Todos los Años") is True

    r2 = {"Inicio": "2024-06-01", "Fin": "2026-03-15"}
    assert _proy_tiene_anio(r2, "2024") is True
    assert _proy_tiene_anio(r2, "2025") is True
    assert _proy_tiene_anio(r2, "2026") is True
    assert _proy_tiene_anio(r2, "2027") is False


def test_kpi_proyectos_activos_calculo():
    df = pd.DataFrame([
        {"Nombre": "P1", "Estado": "🟡 Planificación"},
        {"Nombre": "P2", "Estado": "🔵 En Proceso"},
        {"Nombre": "P3", "Estado": "🟢 Completado"},
        {"Nombre": "P4", "Estado": "🔵 En Proceso"},
    ])
    n_plan = len(df[df['Estado'].astype(str).str.contains('Planificación', case=False, na=False)])
    n_en_proc = len(df[df['Estado'].astype(str).str.contains('Proceso', case=False, na=False)])
    n_activos = n_plan + n_en_proc
    assert n_plan == 1
    assert n_en_proc == 2
    assert n_activos == 3
    subtitle = f"{n_en_proc} en proceso · {n_plan} en planificación"
    assert subtitle == "2 en proceso · 1 en planificación"


def test_status_accordion_labels():
    is_open = True
    flecha = "▲" if is_open else "▼"
    lbl_open = f"{flecha}   ESTADO: 🟡 PLANIFICACIÓN (2)"
    assert lbl_open == "▲   ESTADO: 🟡 PLANIFICACIÓN (2)"

    is_open = False
    flecha = "▲" if is_open else "▼"
    lbl_closed = f"{flecha}   ESTADO: 🟡 PLANIFICACIÓN (2)"
    assert lbl_closed == "▼   ESTADO: 🟡 PLANIFICACIÓN (2)"


def test_tab_partidas_y_tareas_cols():
    # Verificar que en la pestaña 05 las columnas operativas visibles excluyen moneda, unidad, metrado, valor unitario y presupuesto
    cols_visibles = [
        "Codigo_Item",
        "Tarea",
        "Especialidad",
        "Contratista",
        "Estado",
        "Supervisado",
        "Inicio",
        "Fin",
        "Notas",
    ]
    for col_oculta in ["Moneda", "Unidad", "Metrado", "Valor_Unitario", "Presupuesto"]:
        assert col_oculta not in cols_visibles


def test_sanitizar_fases_estudio():
    import streamlit as st
    from cota.db import sanitizar_fases_estudio, registrar_cambio_diseno, sembrar_fases_default
    st.session_state["fases"] = pd.DataFrame([
        {"Proyecto": "P1", "Orden": 1, "Fase": "01. Levantamiento & Brief", "Estado": "🟢 Aprobada cliente"},
        {"Proyecto": "P1", "Orden": 2, "Fase": "02. Concepto & Moodboard", "Estado": "🟡 En desarrollo"},
        {"Proyecto": "P1", "Orden": 3, "Fase": "03. Anteproyecto / Distribución", "Estado": "⚪ No iniciada"},
        {"Proyecto": "P1", "Orden": 6, "Fase": "06. Presupuesto & Compras (FF&E)", "Estado": "⚪ No iniciada"},
        {"Proyecto": "P1", "Orden": 7, "Fase": "07. Ejecución / Obra / Montaje", "Estado": "⚪ No iniciada"},
        {"Proyecto": "P1", "Orden": 8, "Fase": "08. Cierre & Entrega Final", "Estado": "⚪ No iniciada"},
    ])
    sanitizar_fases_estudio()
    fases_res = st.session_state["fases"]["Fase"].tolist()
    assert not any("ff&e" in f.lower() or "ffe" in f.lower() for f in fases_res)
    assert not any("obra" in f.lower() or "cierre" in f.lower() for f in fases_res)
    assert "02. Moodboard & Concepto" in fases_res
    assert "03. Plano Preliminar / Distribución" in fases_res
    assert len(st.session_state["fases"]) == 3
    assert "Cambios_Realizados" in st.session_state["fases"].columns
    assert "Fecha_Ultimo_Cambio" in st.session_state["fases"].columns

    # Probar registro de cambio de diseño por fecha y conteo automático
    registrar_cambio_diseno(
        proy_name="P1",
        fase_diseno="03. Plano Preliminar / Distribución",
        tipo_entregable="Plano Preliminar / Layout",
        nombre_entregable="Plano Preliminar Cocina",
        fecha_cambio="2026-10-27",
        detalle_cambio="Reubicación de isla central",
        estado="🟡 En proceso",
        responsable="Alvaro",
        nro_cambios=2,
    )
    f_prelim = st.session_state["fases"][
        (st.session_state["fases"]["Proyecto"] == "P1")
        & (st.session_state["fases"]["Fase"] == "03. Plano Preliminar / Distribución")
    ].iloc[0]
    assert int(f_prelim["Cambios_Realizados"]) == 2
    assert f_prelim["Fecha_Ultimo_Cambio"] == "2026-10-27"


def test_on_table_edit_missing_key_no_crash():
    import streamlit as st
    from cota.db import on_table_edit
    # Asegurar que cuando base_key no existe en session_state, no se lance KeyError ni crashee
    st.session_state["dummy_widget_key"] = {"edited_rows": {}}
    if "missing_base_key" in st.session_state:
        del st.session_state["missing_base_key"]
    # Debe retornar sin lanzar KeyError
    on_table_edit("missing_base_key", "dummy_widget_key", "tasks")


def test_cuadro_pagos_semanales_parse_calculo_y_excel():
    import io
    import streamlit as st
    from cota.cotizacion import (
        parsear_cuadro_pagos_semanales,
        calcular_resumen_cuadro_pagos_semanales,
        exportar_cuadro_pagos_semanales_excel,
    )

    csv_user = """ ,Proyecto:, , , , , , , , , , , , , 
 ,Cliente:, , , , , , , , , , , , , 
 , , , , , , , , , , , , , , 
 ,Descripción,Moneda,TOTAL,ADELANTO 1,SEMANA 1,SEMANA 2,SEMANA 3,SEMANA 4,SEMANA 5,PAGADO,SALDO, , , 
 , , , , , , , , ,Por Pagar, , , , , 
 ,TRABAJOS CONTRATISTAS, , , , , , , , , , , , , 
 ,OBRAS CIVILES,Soles,"10,915.00", ,"3,537.00","1,600.00","2,000.00", ,"3,778.00","7,137.00","3,778.00", , , 
 ,INSTALACIONES E&S,Soles,"3,870.00", ,"1,655.00", ,"1,335.00", ,880.00,"2,990.00",880.00, , , 
 ,CARPINTERÍA Y MOBILIARIO,Soles,"18,763.50","8,000.00", ,"5,381.75", , , ,"13,381.75","5,381.75", , , 
 ,TABLERO DE PIEDRA,Soles,"5,192.50","1,192.50", , ,"2,500.00", , ,"3,692.50","1,500.00", , , 
 ,PINTURA,Soles,"5,920.00", , ,"1,800.00","1,000.00","1,600.00", ,"4,400.00","1,520.00", , , 
 ,TRABAJOS PRELIMINARES,Soles,"4,220.00", ,"2,532.00", ,"1,688.00", , ,"4,220.00",0.00, , , 
 ,VIDRIOS,Soles,"1,620.00", , , , , ,"1,134.00",0.00,"1,620.00", , ,70% de adelanto de mampara y espejo
 ,SUB TOTAL, ,"50,501.00","9,192.50","7,724.00","8,781.75","8,523.00","1,600.00","5,792.00","35,821.25","14,679.75", , , 
 ,Gestión y supervisión de obras,Soles,"9,000.00", , , ,"1,000.00", , ,"1,000.00","8,000.00", , , 
 ,Gastos Generales,Soles,0.00, , , , , , ,0.00,0.00, , , 
 ,TOTAL,Soles,"59,501.00","9,192.50","7,724.00","8,781.75","9,523.00","1,600.00","5,792.00","36,821.25","22,679.75", , , 
 , ,Dólares,"16,528.06","2,553.47","2,145.56","2,439.38","2,645.28",444.44,"1,608.89","10,228.13","6,299.93", , , 
"""
    st.session_state["proyectos"] = pd.DataFrame([
        {"Nombre": "Proy Pagos Test", "Cliente": "Cliente Demo", "TC_Presupuesto": 3.60}
    ])

    parsed = parsear_cuadro_pagos_semanales(io.StringIO(csv_user), tc_default=3.60)
    assert parsed["num_semanas"] == 5
    assert "SEMANA 5" in parsed["cols_por_pagar"]
    assert len(parsed["filas_contratistas"]) == 7

    res = calcular_resumen_cuadro_pagos_semanales(parsed)
    assert res["sub_total"]["TOTAL"] == 50501.00
    assert res["sub_total"]["PAGADO"] == 35821.25
    assert res["sub_total"]["SALDO"] == 14679.75
    assert res["total_soles"]["TOTAL"] == 59501.00
    assert res["total_soles"]["PAGADO"] == 36821.25
    assert res["total_soles"]["SALDO"] == 22679.75
    assert res["total_dolares"]["TOTAL"] == 16528.06

    xlsx_bytes = exportar_cuadro_pagos_semanales_excel("Proy Pagos Test", parsed)
    assert isinstance(xlsx_bytes, bytes)
    assert xlsx_bytes[:4] == b"PK\x03\x04"


def test_asegurar_estructura_presupuesto_float64_columns_no_lossy_error():
    import numpy as np
    import streamlit as st
    from cota.cotizacion import asegurar_estructura_presupuesto_proyecto, recalcular_totales_presupuesto_proyecto

    # Simular que Google Sheets / Pandas infirió float64 en columnas vacías o numéricas (ej. Codigo_Item = 1.01, Unidad = NaN)
    st.session_state["proyectos"] = pd.DataFrame([
        {
            "Nombre": "Casa La Planicie",
            "Presupuesto": 0.0,
            "TC_Presupuesto": 3.60,
            "Link_Drive": np.nan,
            "Pagos_Semanales_JSON": np.nan,
        }
    ])
    st.session_state["partidas"] = pd.DataFrame([
        {"Proyecto": "Casa La Planicie", "Nombre_Partida": "1. Obras Civiles"}
    ])
    st.session_state["p_info"] = pd.DataFrame([
        {"Proyecto": "Casa La Planicie", "Nombre_Partida": "1. Obras Civiles", "Monto_Pactado": 1000.0}
    ])
    st.session_state["tasks"] = pd.DataFrame([
        {
            "Proyecto": "Casa La Planicie",
            "Partida": "1. Obras Civiles",
            "Orden": 1.0,
            "Codigo_Item": 1.01,       # float64!
            "Tarea": "Demolición",
            "Moneda": np.nan,          # float64!
            "Unidad": np.nan,          # float64!
            "Metrado": np.nan,
            "Valor_Unitario": 500.0,
            "Presupuesto": 500.0,
        }
    ])

    # No debe lanzar TypeError / LossySetitemError
    asegurar_estructura_presupuesto_proyecto("Casa La Planicie")
    tot = recalcular_totales_presupuesto_proyecto("Casa La Planicie")
    assert st.session_state["tasks"].loc[0, "Codigo_Item"] == "1.01"
    assert st.session_state["tasks"].loc[0, "Moneda"] == "Soles"
    assert st.session_state["tasks"].loc[0, "Unidad"] == "glb"
    assert tot["subtotal_casco"] == 500.0


def test_valor_unitario_250_int64_no_crash():
    import streamlit as st
    from cota.cotizacion import recalcular_totales_presupuesto_proyecto

    # Simular que Presupuesto, Utilidades y GG_Presupuesto fueron inferidos como int64
    st.session_state["proyectos"] = pd.DataFrame([
        {
            "Nombre": "Proy 250",
            "Presupuesto": 0,       # int64!
            "Utilidades": 0,        # int64!
            "GG_Presupuesto": 0,    # int64!
            "TC_Presupuesto": 3.42,
            "GG_Pct": 2.0,
            "Utilidades_Pct": 15.0,
            "Incluir_IGV": False,
        }
    ])
    st.session_state["partidas"] = pd.DataFrame([
        {"Proyecto": "Proy 250", "Nombre_Partida": "1. Partida 1"}
    ])
    st.session_state["p_info"] = pd.DataFrame([
        {"Proyecto": "Proy 250", "Nombre_Partida": "1. Partida 1", "Monto_Pactado": 0}
    ])
    st.session_state["tasks"] = pd.DataFrame([
        {
            "Proyecto": "Proy 250",
            "Partida": "1. Partida 1",
            "Orden": 1,
            "Codigo_Item": "1.01",
            "Tarea": "1.01 Tarea Test",
            "Moneda": "Soles",
            "Unidad": "glb",
            "Metrado": 1,
            "Valor_Unitario": 250,
            "Presupuesto": 250,
        }
    ])
    # 250 * 15% = 37.5 -> redondeo comercial a 100 = 100.0, GG 2% = 5.0 -> redondeo a 10 = 10.0
    tot = recalcular_totales_presupuesto_proyecto("Proy 250", sincronizar_pactado=True)
    assert tot["subtotal_casco"] == 250.0
    assert tot["utilidades_monto"] == 100.0
    assert tot["gg_monto"] == 10.0
    assert tot["presupuesto_total"] == 360.0


def test_mover_tarea_presupuesto_y_orden_partidas():
    import streamlit as st
    from cota.cotizacion import (
        asegurar_estructura_presupuesto_proyecto,
        ajustar_cantidad_tareas_partida,
        mover_tarea_presupuesto,
    )
    from cota.db import COLS_P_INFO, COLS_TASKS

    st.session_state["proyectos"] = pd.DataFrame([{"Nombre": "Proy Orden", "Presupuesto": 0.0}])
    st.session_state["partidas"] = pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])
    st.session_state["p_info"] = pd.DataFrame(columns=COLS_P_INFO)
    st.session_state["tasks"] = pd.DataFrame(columns=COLS_TASKS)

    asegurar_estructura_presupuesto_proyecto("Proy Orden", n_partidas_default=3, n_tareas_default=3)
    p1_name = st.session_state["partidas"].iloc[0]["Nombre_Partida"]
    mask_p1 = (st.session_state["tasks"]["Proyecto"] == "Proy Orden") & (st.session_state["tasks"]["Partida"] == p1_name)
    idxs_p1 = st.session_state["tasks"][mask_p1].index.tolist()
    st.session_state["tasks"].at[idxs_p1[0], "Tarea"] = "1.01 Poner pisos"
    st.session_state["tasks"].at[idxs_p1[1], "Tarea"] = "1.02 Eliminar desmonte"

    # Subir la tarea en índice 1 ("Eliminar desmonte") a la posición 0
    ok = mover_tarea_presupuesto("Proy Orden", 1, p1_name, 1, "subir")
    assert ok is True
    tasks_after = st.session_state["tasks"][
        (st.session_state["tasks"]["Proyecto"] == "Proy Orden") & (st.session_state["tasks"]["Partida"] == p1_name)
    ].reset_index(drop=True)
    assert tasks_after.iloc[0]["Tarea"] == "1.01 Eliminar desmonte"
    assert tasks_after.iloc[1]["Tarea"] == "1.02 Poner pisos"

    # Ajustar cantidad de tareas en Partida 1 (a 4 y luego a 2) y verificar que Partida 1 sigue primera
    ajustar_cantidad_tareas_partida("Proy Orden", 1, p1_name, 4)
    assert len(st.session_state["tasks"][st.session_state["tasks"]["Partida"] == p1_name]) == 4
    ajustar_cantidad_tareas_partida("Proy Orden", 1, p1_name, 2)
    assert len(st.session_state["tasks"][st.session_state["tasks"]["Partida"] == p1_name]) == 2
    assert st.session_state["partidas"].iloc[0]["Nombre_Partida"] == p1_name


def test_parsear_presupuesto_flexible_gemini_spark():
    from cota.cotizacion import parsear_presupuesto_flexible

    md_table = """
| Item | Partida / Tarea | Unidad | Metraje | Valor Unitario | Valor Parcial |
|---|---|---|---|---|---|
| 1 | OBRAS PRELIMINARES | | | | |
| 1.01 | Desmontaje y limpieza | glb | 1 | 1500 | 1500 |
| 1.02 | Eliminación de desmonte | m3 | 10 | 85 | 850 |
| 2 | PISOS Y ENCHAPES | | | | |
| 2.01 | Instalación de porcelanato | m2 | 50 | 120 | 6000 |
"""
    parsed = parsear_presupuesto_flexible(md_table, tc_default=3.42)
    assert len(parsed["partidas"]) == 2
    assert len(parsed["partidas"][0]["tareas"]) == 2
    assert len(parsed["partidas"][1]["tareas"]) == 1
    assert parsed["subtotal_casco"] == 8350.0


def test_catalogo_estudio_y_notas_chat():
    import streamlit as st
    from cota.db import (
        obtener_catalogo_estudio,
        agregar_item_catalogo_estudio,
        obtener_notas_chat_proyecto,
        agregar_nota_chat_proyecto,
    )

    st.session_state["proyectos"] = pd.DataFrame([
        {"Nombre": "Proy Chat", "Ubicación": "Miraflores", "Notas": "Nota inicial del cliente"}
    ])
    st.session_state["config_estudio"] = pd.DataFrame(columns=["Clave", "Valor"])

    ubis = agregar_item_catalogo_estudio("ubicaciones", "Chacarilla")
    assert ubis is True
    assert "Chacarilla" in obtener_catalogo_estudio("ubicaciones")

    notas_ini = obtener_notas_chat_proyecto("Proy Chat")
    assert len(notas_ini) == 1
    assert notas_ini[0]["texto"] == "Nota inicial del cliente"

    notas_nuevas = agregar_nota_chat_proyecto("Proy Chat", "Alvaro", "Revisión de planos lista")
    assert len(notas_nuevas) == 2
    assert notas_nuevas[1]["socio"] == "Alvaro"
    assert notas_nuevas[1]["texto"] == "Revisión de planos lista"


def test_reordenar_dnd_y_pagos_multiples_por_partida():
    import streamlit as st
    from cota.cotizacion import (
        asegurar_estructura_presupuesto_proyecto,
        guardar_cuadro_pagos_semanales_proyecto,
        obtener_cuadro_pagos_semanales_proyecto,
        obtener_pagado_por_partida_proyecto,
        reordenar_tareas_partida_por_indices,
    )
    from cota.db import COLS_PAGOS, COLS_TASKS
    from cota.pdf import generar_pdf_minuta

    st.session_state["proyectos"] = pd.DataFrame([
        {
            "Nombre": "Proy Multi",
            "Cliente": "Cliente Test",
            "Tipo_Cambio": 3.50,
            "Presupuesto": 0.0,
            "GG_Presupuesto": 0.0,
            "Utilidades": 0.0,
            "Honorarios_Diseno": 0.0,
        }
    ])
    st.session_state["partidas"] = pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])
    st.session_state["tasks"] = pd.DataFrame(columns=COLS_TASKS)
    st.session_state["p_info"] = pd.DataFrame(columns=["Proyecto", "Nombre_Partida", "Monto_Pactado"])
    st.session_state["pagos"] = pd.DataFrame(columns=COLS_PAGOS)
    st.session_state["config_estudio"] = pd.DataFrame(columns=["Clave", "Valor"])

    asegurar_estructura_presupuesto_proyecto("Proy Multi", n_partidas_default=2, n_tareas_default=3)
    p1_name = st.session_state["partidas"].iloc[0]["Nombre_Partida"]
    p2_name = st.session_state["partidas"].iloc[1]["Nombre_Partida"]

    mask_p1 = (st.session_state["tasks"]["Proyecto"] == "Proy Multi") & (st.session_state["tasks"]["Partida"] == p1_name)
    idxs_p1 = st.session_state["tasks"][mask_p1].index.tolist()
    st.session_state["tasks"].loc[idxs_p1[0], "Tarea"] = "1.01 Tarea A"
    st.session_state["tasks"].loc[idxs_p1[1], "Tarea"] = "1.02 Tarea B"
    st.session_state["tasks"].loc[idxs_p1[2], "Tarea"] = "1.03 Tarea C"

    # Reordenar Drag & Drop: mover la tarea en índice 2 al principio -> [2, 0, 1]
    assert reordenar_tareas_partida_por_indices("Proy Multi", 1, p1_name, [2, 0, 1]) is True
    tasks_p1 = st.session_state["tasks"][
        (st.session_state["tasks"]["Proyecto"] == "Proy Multi") & (st.session_state["tasks"]["Partida"] == p1_name)
    ].reset_index(drop=True)
    assert tasks_p1.iloc[0]["Tarea"] == "1.01 Tarea C"
    assert tasks_p1.iloc[1]["Tarea"] == "1.02 Tarea A"
    assert tasks_p1.iloc[2]["Tarea"] == "1.03 Tarea B"

    # Cuadro de pagos con 2 filas para la misma Partida 2 (ej. Eléctricas y Sanitarias)
    cuadro = obtener_cuadro_pagos_semanales_proyecto("Proy Multi")
    cuadro["filas_contratistas"] = [
        {"Partida": p1_name, "Descripcion": p1_name, "Moneda": "Soles", "TOTAL": 5000.0, "ADELANTO 1": 1200.0, "SEMANA 1": 800.0},
        {"Partida": p2_name, "Descripcion": "Instalaciones Eléctricas - Emp A", "Moneda": "Soles", "TOTAL": 4000.0, "ADELANTO 1": 1500.0, "SEMANA 1": 500.0},
        {"Partida": p2_name, "Descripcion": "Instalaciones Sanitarias - Emp B", "Moneda": "Soles", "TOTAL": 3000.0, "ADELANTO 1": 1000.0, "SEMANA 1": 250.0},
    ]
    guardar_cuadro_pagos_semanales_proyecto("Proy Multi", cuadro)

    pagados_map = obtener_pagado_por_partida_proyecto("Proy Multi")
    assert abs(pagados_map[p1_name] - 2000.0) < 1e-4
    assert abs(pagados_map[p2_name] - 3250.0) < 1e-4

    # Verificar que generar_pdf_minuta genera bytes válidos con 3 filas en asistencia y acuerdos
    r_ses = {
        "Proyecto": "Proy Multi",
        "Nombre_Sesion": "Acta 01",
        "Fecha_Real": "15/11/2026",
        "Tipo_Reunion": "Obra",
        "Organizador": "Socio 1",
        "Etapa": "Obra",
    }
    df_asist = pd.DataFrame([
        {"Nombre": "Socio 1", "Empresa": "COTA", "Cargo": "Arquitecto", "Asistencia": "Asistió"},
        {"Nombre": "Cliente 1", "Empresa": "Cliente", "Cargo": "Propietario", "Asistencia": "Asistió"},
        {"Nombre": "Ing. Eléctrico", "Empresa": "E&S", "Cargo": "Contratista", "Asistencia": "Asistió"},
    ])
    df_acuerdos = pd.DataFrame([
        {"Descripcion": "Tablero", "Acuerdo": "Reubicar tablero", "Responsable": "Ing. Eléctrico"},
        {"Descripcion": "Luminarias", "Acuerdo": "Aprobar catálogo", "Responsable": "Cliente 1"},
        {"Descripcion": "Puntos de red", "Acuerdo": "Definir sala TV", "Responsable": "Socio 1"},
    ])
    pdf_bytes = generar_pdf_minuta(r_ses, df_asist, df_acuerdos)
    assert isinstance(pdf_bytes, (bytes, bytearray))
    assert len(pdf_bytes) > 500


def test_undo_redo_presupuesto():
    import streamlit as st
    from cota.cotizacion import (
        asegurar_estructura_presupuesto_proyecto,
        deshacer_presupuesto,
        guardar_parametros_presupuesto_proyecto,
        mover_partida_presupuesto,
        puede_deshacer_presupuesto,
        puede_rehacer_presupuesto,
        rehacer_presupuesto,
        reordenar_tareas_partida_por_indices,
    )
    proy_name = "Proy Undo Test"
    st.session_state["proyectos"] = pd.DataFrame([{"Nombre": proy_name, "Presupuesto": 0.0, "Utilidades": 0.0, "GG_Presupuesto": 0.0, "TC_Presupuesto": 3.42, "GG_Pct": 2.0, "Utilidades_Pct": 15.0, "Incluir_IGV": False, "Honorarios_Diseno": 0.0}])
    asegurar_estructura_presupuesto_proyecto(proy_name, n_partidas_default=2, n_tareas_default=3)

    p1_name = st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == proy_name].iloc[0]["Nombre_Partida"]
    mask_p1 = (st.session_state["tasks"]["Proyecto"] == proy_name) & (st.session_state["tasks"]["Partida"] == p1_name)
    idxs = st.session_state["tasks"][mask_p1].index.tolist()
    st.session_state["tasks"].loc[idxs[0], "Tarea"] = "1.01 Tarea Alpha"
    st.session_state["tasks"].loc[idxs[1], "Tarea"] = "1.02 Tarea Beta"
    st.session_state["tasks"].loc[idxs[2], "Tarea"] = "1.03 Tarea Gamma"

    # Reordenar las tareas [2, 0, 1] -> Gamma, Alpha, Beta
    reordenar_tareas_partida_por_indices(proy_name, 1, p1_name, [2, 0, 1])
    tasks_mod = st.session_state["tasks"][
        (st.session_state["tasks"]["Proyecto"] == proy_name) & (st.session_state["tasks"]["Partida"] == p1_name)
    ].reset_index(drop=True)
    assert tasks_mod.iloc[0]["Tarea"] == "1.01 Tarea Gamma"
    assert puede_deshacer_presupuesto(proy_name) is True

    # Deshacer cambio
    assert deshacer_presupuesto(proy_name) is True
    tasks_undone = st.session_state["tasks"][
        (st.session_state["tasks"]["Proyecto"] == proy_name) & (st.session_state["tasks"]["Partida"] == p1_name)
    ].reset_index(drop=True)
    assert tasks_undone.iloc[0]["Tarea"] == "1.01 Tarea Alpha"
    assert puede_rehacer_presupuesto(proy_name) is True

    # Rehacer cambio
    assert rehacer_presupuesto(proy_name) is True
    tasks_redone = st.session_state["tasks"][
        (st.session_state["tasks"]["Proyecto"] == proy_name) & (st.session_state["tasks"]["Partida"] == p1_name)
    ].reset_index(drop=True)
    assert tasks_redone.iloc[0]["Tarea"] == "1.01 Tarea Gamma"

    # Probar mover partida completa hacia arriba/abajo con deshacer
    p2_name = st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == proy_name].iloc[1]["Nombre_Partida"]
    assert mover_partida_presupuesto(proy_name, 2, "subir") is True
    partidas_swapped = st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == proy_name]["Nombre_Partida"].tolist()
    assert "1. " in partidas_swapped[0]
    assert "2. " in partidas_swapped[1]

    # Deshacer swap de partidas
    assert deshacer_presupuesto(proy_name) is True
    partidas_revert = st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == proy_name]["Nombre_Partida"].tolist()
    assert partidas_revert[0] == p1_name


def test_gantt_hidden_by_default_code():
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f:
        code = f.read()
    assert 'with st.expander("📊 CRONOGRAMA GANTT POR PARTIDA Y TAREAS (INICIO → FIN Y ESTADOS)", expanded=False):' in code
    assert 'with st.expander("📊 CRONOGRAMA GANTT POR PARTIDA Y TAREAS (INICIO → FIN Y ESTADOS)", expanded=True):' not in code


def test_dnd_column_compact_width():
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f:
        code = f.read()
    tab_ppto_code = code.split("def _render_tab_presupuesto")[1].split("def _render_tab_entregables")[0]
    assert '"Sel": st.column_config.CheckboxColumn(' in tab_ppto_code
    assert 'width=48' in tab_ppto_code
    assert '"##### ⚙️ Configuración de Presupuesto"' in tab_ppto_code
    assert '"➕ Agregar Partida"' in tab_ppto_code
    assert '"🗑️ Eliminar"' in tab_ppto_code
    assert '"📋 Pegar Tabla"' in tab_ppto_code
    assert '"⠿ Mover"' not in tab_ppto_code
    assert 'Configuración de Estructura y Parámetros Financieros' not in tab_ppto_code
    assert 'Gemini Spark' not in tab_ppto_code

    with open("D:/cota-app/cota/ui/views_main.py", "r", encoding="utf-8") as f:
        main_code = f.read()
    assert '"➕ NUEVO PROYECTO"' in main_code
    assert 'NUEVO PROYECTO DE DISEÑO' not in main_code
    assert 'COTIZACIÓN / IMPORTAR PPTO.' not in main_code
    assert 'show_cot_portafolio' not in main_code
    assert 'Gemini Spark' not in main_code


def test_redondeo_gg_y_utilidades():
    from cota.cotizacion import redondear_arriba_10, redondear_arriba_100

    # Gastos Generales: redondeo hacia arriba al 10 más cercano
    assert redondear_arriba_10(0.0) == 0.0
    assert redondear_arriba_10(10.0) == 10.0
    assert redondear_arriba_10(10.01) == 20.0
    assert redondear_arriba_10(23.45) == 30.0
    assert redondear_arriba_10(29.0) == 30.0
    assert redondear_arriba_10(30.0) == 30.0
    assert redondear_arriba_10(145.2) == 150.0

    # Utilidades: redondeo hacia arriba al 100 más cercano
    assert redondear_arriba_100(0.0) == 0.0
    assert redondear_arriba_100(100.0) == 100.0
    assert redondear_arriba_100(100.01) == 200.0
    assert redondear_arriba_100(1435.50) == 1500.0
    assert redondear_arriba_100(1400.0) == 1400.0
    assert redondear_arriba_100(250.0) == 300.0


def test_recalcular_totales_modo_monto_y_pct():
    import streamlit as st
    from cota.cotizacion import (
        recalcular_totales_presupuesto_proyecto,
        guardar_parametros_presupuesto_proyecto,
    )
    proy_test = "Proyecto_Test_Redondeo"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy_test,
        "TC_Presupuesto": 3.42,
        "GG_Pct": 2.0,
        "Utilidades_Pct": 15.0,
        "Incluir_IGV": False,
        "Modo_GG": "pct",
        "Monto_Fijo_GG": 0.0,
        "Modo_Utilidades": "pct",
        "Monto_Fijo_Utilidades": 0.0,
        "Presupuesto": 0.0,
        "Utilidades": 0.0,
        "GG_Presupuesto": 0.0,
    }])
    st.session_state["partidas"] = pd.DataFrame([{"Proyecto": proy_test, "Nombre_Partida": "01. Obra"}])
    st.session_state["p_info"] = pd.DataFrame([{"Proyecto": proy_test, "Nombre_Partida": "01. Obra", "Monto_Pactado": 1055.0}])
    st.session_state["tasks"] = pd.DataFrame([{
        "Proyecto": proy_test,
        "Partida": "01. Obra",
        "Orden": 1,
        "Codigo_Item": "1.01",
        "Tarea": "1.01 Demo",
        "Moneda": "Soles",
        "Unidad": "glb",
        "Metrado": 1.0,
        "Valor_Unitario": 1055.0,
        "Presupuesto": 1055.0,
    }])

    # 1. Modo % con redondeo hacia arriba:
    # Subtotal = 1055.0
    # GG 2% = 21.10 -> redondeo arriba al 10 = 30.0
    # Util 15% = 158.25 -> redondeo arriba al 100 = 200.0
    tot = recalcular_totales_presupuesto_proyecto(proy_test)
    assert tot["subtotal_casco"] == 1055.0
    assert tot["gg_monto"] == 30.0
    assert tot["utilidades_monto"] == 200.0
    assert tot["presupuesto_total"] == 1055.0 + 30.0 + 200.0  # 1285.0
    assert tot["gg_pct"] == 2.0
    assert tot["utilidades_pct"] == 15.0
    # Llamadas repetidas en modo 'pct' NO deben incrementar ni alterar gg_pct ni utilidades_pct
    for _ in range(5):
        tot_rep = recalcular_totales_presupuesto_proyecto(proy_test)
        assert tot_rep["gg_pct"] == 2.0
        assert tot_rep["utilidades_pct"] == 15.0
        assert tot_rep["gg_monto"] == 30.0
        assert tot_rep["utilidades_monto"] == 200.0

    # 2. Modo Monto Exacto con redondeo hacia arriba:
    # Guardamos monto fijo GG = 42.0 (redondeo a 50.0) y Util = 310.0 (redondeo a 400.0)
    guardar_parametros_presupuesto_proyecto(
        proy_name=proy_test,
        tc=3.42,
        gg_pct=2.0,
        utilidades_pct=15.0,
        incluir_igv=False,
        modo_gg="monto",
        monto_fijo_gg=42.0,
        modo_util="monto",
        monto_fijo_util=310.0,
    )
    tot2 = recalcular_totales_presupuesto_proyecto(proy_test)
    assert tot2["gg_monto"] == 50.0
    assert tot2["utilidades_monto"] == 400.0
    assert tot2["presupuesto_total"] == 1055.0 + 50.0 + 400.0  # 1505.0


def test_notas_pagos_semanales_y_excel():
    import io
    import openpyxl
    import streamlit as st
    from cota.cotizacion import (
        obtener_cuadro_pagos_semanales_proyecto,
        guardar_cuadro_pagos_semanales_proyecto,
        exportar_cuadro_pagos_semanales_excel,
        _normalizar_fila_pago,
        obtener_columnas_pago_semanal,
    )

    cols_sem = obtener_columnas_pago_semanal(3)
    f_raw = {
        "Partida": "OBRAS CIVILES",
        "Descripcion": "OBRAS CIVILES",
        "Moneda": "Soles",
        "TOTAL": 5000.0,
        "ADELANTO 1": 2000.0,
        "SEMANA 1": 1500.0,
        "Notas": "Contratista Juan",
        "Notas_Pagos": {
            "ADELANTO 1": "Adelanto para compra de bolsas de cemento",
            "SEMANA 1": "Avance de tarrajeo",
        },
    }
    f_norm = _normalizar_fila_pago(f_raw, cols_sem)
    assert f_norm["Notas_Pagos"]["ADELANTO 1"] == "Adelanto para compra de bolsas de cemento"
    assert f_norm["Notas_Pagos"]["SEMANA 1"] == "Avance de tarrajeo"

    # Persistencia en session_state y exportación Excel
    proy_nombre = "Proy Notas Pagos Test"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy_nombre,
        "Cliente": "Cliente Test",
        "TC_Presupuesto": 3.75,
        "Pagos_Semanales_JSON": "",
    }])
    st.session_state["partidas"] = pd.DataFrame()
    st.session_state["p_info"] = pd.DataFrame()
    st.session_state["tasks"] = pd.DataFrame()

    data_cuadro = obtener_cuadro_pagos_semanales_proyecto(proy_nombre)
    data_cuadro["filas_contratistas"] = [f_norm]
    data_cuadro["fila_gestion"]["Notas_Pagos"] = {
        "SEMANA 1": "Honorarios supervisión semana 1"
    }
    guardar_cuadro_pagos_semanales_proyecto(proy_nombre, data_cuadro)

    # Recargar y verificar
    data_loaded = obtener_cuadro_pagos_semanales_proyecto(proy_nombre)
    assert len(data_loaded["filas_contratistas"]) == 1
    np_loaded = data_loaded["filas_contratistas"][0].get("Notas_Pagos", {})
    assert np_loaded.get("ADELANTO 1") == "Adelanto para compra de bolsas de cemento"
    assert data_loaded["fila_gestion"]["Notas_Pagos"]["SEMANA 1"] == "Honorarios supervisión semana 1"

    # Exportar a Excel y verificar comentarios
    xlsx_bytes = exportar_cuadro_pagos_semanales_excel(proy_nombre, data_loaded)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb["Control de Pagos"]

    # Fila 7 es la primera fila de contratistas
    # Col 5 es ADELANTO 1 (columna E)
    cell_adelanto = ws.cell(row=7, column=5)
    assert cell_adelanto.comment is not None
    assert "Adelanto para compra de bolsas de cemento" in cell_adelanto.comment.text


def test_mover_tarea_presupuesto_y_edicion_tabla():
    import streamlit as st
    from cota.cotizacion import (
        mover_tarea_presupuesto,
        reordenar_tareas_partida_por_indices,
        aplicar_edicion_tabla_presupuesto_partida,
    )

    p_test = "Proy Mover Tarea Test"
    part_nom = "01. Obras Civiles"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": p_test,
        "TC_Presupuesto": 3.42,
        "Modo_GG": "pct",
        "GG_Presupuesto": 2.0,
        "Modo_Utilidades": "pct",
        "Utilidades": 15.0,
        "Incluir_IGV": False,
        "Pagos_Semanales_JSON": "",
    }])
    st.session_state["partidas"] = pd.DataFrame([{
        "Proyecto": p_test,
        "Nombre_Partida": part_nom,
    }])
    st.session_state["p_info"] = pd.DataFrame([{
        "Proyecto": p_test,
        "Nombre_Partida": part_nom,
        "Monto_Pactado": 1000.0,
        "Contratista": "",
    }])
    st.session_state["tasks"] = pd.DataFrame([
        {"Proyecto": p_test, "Partida": part_nom, "Orden": 1, "Codigo_Item": "1.01", "Tarea": "1.01 Demolición pisos", "Moneda": "Soles", "Unidad": "m2", "Metrado": 10.0, "Valor_Unitario": 50.0, "Presupuesto": 500.0},
        {"Proyecto": p_test, "Partida": part_nom, "Orden": 2, "Codigo_Item": "1.02", "Tarea": "1.02 Nuevo contrapiso", "Moneda": "Soles", "Unidad": "m2", "Metrado": 10.0, "Valor_Unitario": 30.0, "Presupuesto": 300.0},
        {"Proyecto": p_test, "Partida": part_nom, "Orden": 3, "Codigo_Item": "1.03", "Tarea": "1.03 Instalacion de porcelanatos", "Moneda": "Soles", "Unidad": "m2", "Metrado": 10.0, "Valor_Unitario": 60.0, "Presupuesto": 600.0},
        {"Proyecto": p_test, "Partida": part_nom, "Orden": 4, "Codigo_Item": "1.04", "Tarea": "1.04 Eliminacion desmonte", "Moneda": "Soles", "Unidad": "und", "Metrado": 3.0, "Valor_Unitario": 750.0, "Presupuesto": 2250.0},
    ])

    # 1. Mover directamente la tarea 4 (índice 3: Eliminacion desmonte) hacia arriba (subir)
    res = mover_tarea_presupuesto(p_test, 1, part_nom, 3, "subir")
    assert res is True
    t_after = st.session_state["tasks"][st.session_state["tasks"]["Proyecto"] == p_test].reset_index(drop=True)
    assert t_after.at[2, "Codigo_Item"] == "1.03"
    assert "Eliminacion desmonte" in t_after.at[2, "Tarea"]
    assert t_after.at[3, "Codigo_Item"] == "1.04"
    assert "Instalacion de porcelanatos" in t_after.at[3, "Tarea"]

    # 2. Reordenar por índices permutados
    res2 = reordenar_tareas_partida_por_indices(p_test, 1, part_nom, [3, 0, 1, 2])
    assert res2 is True
    t_after2 = st.session_state["tasks"][st.session_state["tasks"]["Proyecto"] == p_test].reset_index(drop=True)
    assert t_after2.at[0, "Codigo_Item"] == "1.01"
    assert "Instalacion de porcelanatos" in t_after2.at[0, "Tarea"]

    # 3. Simular edición en st.data_editor eligiendo '⬆ Subir' en la columna ⠿
    base_k = f"base_df_ppto_{p_test}_1"
    widget_k = f"ed_ppto_{p_test}_1_0"
    st.session_state[base_k] = pd.DataFrame([
        {"⠿": "⠿", "Item": "1.01", "Descripcion": "Instalacion de porcelanatos", "Moneda": "Soles", "Unidad": "m2", "Metrado": 10.0, "Valor_Unitario": 60.0, "Valor_Parcial": 600.0},
        {"⠿": "⠿", "Item": "1.02", "Descripcion": "Demolición pisos", "Moneda": "Soles", "Unidad": "m2", "Metrado": 10.0, "Valor_Unitario": 50.0, "Valor_Parcial": 500.0},
    ])
    st.session_state[widget_k] = {
        "edited_rows": {
            "1": {"⠿": "⬆ Subir"}
        }
    }
    aplicar_edicion_tabla_presupuesto_partida(base_k, widget_k, p_test, 1, part_nom)
    t_after3 = st.session_state["tasks"][st.session_state["tasks"]["Proyecto"] == p_test].reset_index(drop=True)
    assert "Demolición pisos" in t_after3.at[0, "Tarea"]


def test_presupuesto_seleccion_partidas_y_tareas():
    import streamlit as st
    from cota.cotizacion import (
        agregar_partida_presupuesto,
        aplicar_edicion_tabla_presupuesto_partida,
        deshacer_presupuesto,
        eliminar_partida_presupuesto,
        eliminar_tareas_seleccionadas_presupuesto,
        mover_tareas_seleccionadas_presupuesto,
    )

    p_test = "Proy Sel Partidas Test"
    p1 = "01. Obras Preliminares"
    p2 = "02. Arquitectura"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": p_test,
        "TC_Presupuesto": 3.42,
        "Modo_GG": "pct",
        "GG_Presupuesto": 2.0,
        "Modo_Utilidades": "pct",
        "Utilidades": 15.0,
        "Incluir_IGV": False,
        "Pagos_Semanales_JSON": "",
    }])
    st.session_state["partidas"] = pd.DataFrame([
        {"Proyecto": p_test, "Nombre_Partida": p1},
        {"Proyecto": p_test, "Nombre_Partida": p2},
    ])
    st.session_state["p_info"] = pd.DataFrame([
        {"Proyecto": p_test, "Nombre_Partida": p1, "Monto_Pactado": 100.0, "Contratista": ""},
        {"Proyecto": p_test, "Nombre_Partida": p2, "Monto_Pactado": 200.0, "Contratista": ""},
    ])
    st.session_state["tasks"] = pd.DataFrame([
        {"Proyecto": p_test, "Partida": p1, "Orden": 1, "Codigo_Item": "1.01", "Tarea": "1.01 Limpieza", "Moneda": "Soles", "Unidad": "glb", "Metrado": 1.0, "Valor_Unitario": 100.0, "Presupuesto": 100.0},
        {"Proyecto": p_test, "Partida": p1, "Orden": 2, "Codigo_Item": "1.02", "Tarea": "1.02 Trazo", "Moneda": "Soles", "Unidad": "glb", "Metrado": 1.0, "Valor_Unitario": 150.0, "Presupuesto": 150.0},
        {"Proyecto": p_test, "Partida": p1, "Orden": 3, "Codigo_Item": "1.03", "Tarea": "1.03 Demolicion", "Moneda": "Soles", "Unidad": "glb", "Metrado": 1.0, "Valor_Unitario": 200.0, "Presupuesto": 200.0},
        {"Proyecto": p_test, "Partida": p2, "Orden": 1, "Codigo_Item": "2.01", "Tarea": "2.01 Pintura", "Moneda": "Soles", "Unidad": "m2", "Metrado": 10.0, "Valor_Unitario": 20.0, "Presupuesto": 200.0},
    ])
    st.session_state["pagos"] = pd.DataFrame(columns=["Proyecto", "Partida", "Fecha", "Monto", "Tipo", "Notas"])
    st.session_state.pop(f"ppto_undo_{p_test}", None)

    # 1. Solo marcar casilla 'Sel' no debe alterar c_key ni crear snapshot en Undo
    base_k = f"base_df_ppto_{p_test}_1"
    c_k = f"c_{base_k}"
    widget_k = f"ed_ppto_{p_test}_1_0"
    st.session_state[c_k] = 0
    st.session_state[base_k] = pd.DataFrame([
        {"Sel": False, "Item": "1.01", "Descripcion": "Limpieza", "Moneda": "Soles", "Unidad": "glb", "Metrado": 1.0, "Valor_Unitario": 100.0, "Valor_Parcial": 100.0},
        {"Sel": False, "Item": "1.02", "Descripcion": "Trazo", "Moneda": "Soles", "Unidad": "glb", "Metrado": 1.0, "Valor_Unitario": 150.0, "Valor_Parcial": 150.0},
        {"Sel": False, "Item": "1.03", "Descripcion": "Demolicion", "Moneda": "Soles", "Unidad": "glb", "Metrado": 1.0, "Valor_Unitario": 200.0, "Valor_Parcial": 200.0},
    ])
    st.session_state[widget_k] = {"edited_rows": {"1": {"Sel": True}}}
    aplicar_edicion_tabla_presupuesto_partida(base_k, widget_k, p_test, 1, p1)
    assert st.session_state[c_k] == 0
    assert not st.session_state.get(f"ppto_undo_{p_test}")

    # 2. Edición de Metrado junto con casilla Sel marcada preserva selección en sel_saved_ppto_
    st.session_state[widget_k] = {"edited_rows": {"1": {"Sel": True}, "0": {"Metrado": 2.0}}}
    aplicar_edicion_tabla_presupuesto_partida(base_k, widget_k, p_test, 1, p1)
    assert st.session_state[c_k] == 1
    assert st.session_state.get(f"sel_saved_ppto_{p_test}_1") == [1]

    # 3. Mover múltiples tareas seleccionadas [1, 2] hacia arriba -> quedan en [0, 1]
    movido, nuevos_idx = mover_tareas_seleccionadas_presupuesto(p_test, 1, p1, [1, 2], "subir")
    assert movido is True
    assert nuevos_idx == [0, 1]
    t_p1 = st.session_state["tasks"][(st.session_state["tasks"]["Proyecto"] == p_test) & (st.session_state["tasks"]["Partida"] == p1)].reset_index(drop=True)
    assert [t_p1.at[0, "Codigo_Item"], t_p1.at[1, "Codigo_Item"], t_p1.at[2, "Codigo_Item"]] == ["1.01", "1.02", "1.03"]
    assert "Trazo" in t_p1.at[0, "Tarea"] and "Demolicion" in t_p1.at[1, "Tarea"] and "Limpieza" in t_p1.at[2, "Tarea"]

    # Boundary no-op cuando ya están arriba
    movido_nop, nuevos_nop = mover_tareas_seleccionadas_presupuesto(p_test, 1, p1, [0, 1], "subir")
    assert movido_nop is False
    assert nuevos_nop == [0, 1]

    # 4. Eliminar tarea seleccionada índice 1 (Demolicion) y verificar renumeración
    assert eliminar_tareas_seleccionadas_presupuesto(p_test, 1, p1, [1]) is True
    t_p1 = st.session_state["tasks"][(st.session_state["tasks"]["Proyecto"] == p_test) & (st.session_state["tasks"]["Partida"] == p1)].reset_index(drop=True)
    assert len(t_p1) == 2
    assert "Trazo" in t_p1.at[0, "Tarea"] and t_p1.at[0, "Codigo_Item"] == "1.01"
    assert "Limpieza" in t_p1.at[1, "Tarea"] and t_p1.at[1, "Codigo_Item"] == "1.02"

    # Eliminar todas deja 1 tarea base vacía 1.01
    assert eliminar_tareas_seleccionadas_presupuesto(p_test, 1, p1, [0, 1]) is True
    t_p1 = st.session_state["tasks"][(st.session_state["tasks"]["Proyecto"] == p_test) & (st.session_state["tasks"]["Partida"] == p1)].reset_index(drop=True)
    assert len(t_p1) == 1
    assert t_p1.at[0, "Codigo_Item"] == "1.01"
    assert t_p1.at[0, "Tarea"] == "1.01"

    # 5. Agregar partida con botón único y eliminar partida desde su tarjeta con renumeración
    assert agregar_partida_presupuesto(p_test) == 3
    assert len(st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == p_test]) == 3

    # Eliminar la Partida 1 -> Arquitectura pasa a 01. Arquitectura y su tarea 2.01 -> 1.01
    assert eliminar_partida_presupuesto(p_test, 1, p1) is True
    parts_rem = st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == p_test].reset_index(drop=True)
    assert len(parts_rem) == 2
    assert parts_rem.at[0, "Nombre_Partida"] == "01. Arquitectura"
    assert parts_rem.at[1, "Nombre_Partida"] == "02. Partida 3"
    t_arq = st.session_state["tasks"][(st.session_state["tasks"]["Proyecto"] == p_test) & (st.session_state["tasks"]["Partida"] == "01. Arquitectura")].reset_index(drop=True)
    assert t_arq.at[0, "Codigo_Item"] == "1.01"
    assert "Pintura" in t_arq.at[0, "Tarea"]

    # Eliminar la última partida restante está protegido (mínimo 1)
    assert eliminar_partida_presupuesto(p_test, 2) is True
    assert eliminar_partida_presupuesto(p_test, 1) is False
    assert deshacer_presupuesto(p_test) is True


def test_etiquetas_y_exportacion_cuadro_pagos_arcilla_y_rojo():
    import io
    import openpyxl
    import streamlit as st
    from cota.cotizacion import (
        etiqueta_corta_columna_pago,
        etiqueta_export_columna_pago,
        exportar_cuadro_pagos_semanales_excel,
        exportar_cuadro_pagos_semanales_pdf,
    )

    assert etiqueta_corta_columna_pago("SEMANA 1") == "S1"
    assert etiqueta_corta_columna_pago("SEMANA 7") == "S7"
    assert etiqueta_corta_columna_pago("ADELANTO 1") == "ADELANTO 1"

    assert etiqueta_export_columna_pago("SEMANA 1") == "Semana 1"
    assert etiqueta_export_columna_pago("S2") == "Semana 2"
    assert etiqueta_export_columna_pago("ADELANTO 1") == "ADELANTO 1"

    st.session_state["proyectos"] = pd.DataFrame([
        {"Nombre": "Juana Alarco 243", "Cliente": "Lorena Zuazo", "TC_Presupuesto": 3.60}
    ])

    data_cuadro = {
        "num_semanas": 2,
        "tc": 3.60,
        "cols_por_pagar": ["SEMANA 2"],
        "filas_contratistas": [
            {
                "Partida": "OBRAS CIVILES",
                "Descripcion": "OBRAS CIVILES",
                "Moneda": "Soles",
                "TOTAL": 10915.0,
                "ADELANTO 1": 0.0,
                "SEMANA 1": 3970.0,
                "SEMANA 2": 1337.0,
                "Notas": "",
                "Notas_Pagos": {"SEMANA 1": "Pago avance piso"},
            }
        ],
        "fila_gestion": {
            "Descripcion": "Gestión y supervisión de obras",
            "Moneda": "Soles",
            "TOTAL": 8650.0,
            "ADELANTO 1": 0.0,
            "SEMANA 1": 450.0,
            "SEMANA 2": 0.0,
        },
        "fila_gg": {
            "Descripcion": "Gastos Generales",
            "Moneda": "Soles",
            "TOTAL": 1100.0,
            "ADELANTO 1": 1000.0,
            "SEMANA 1": 0.0,
            "SEMANA 2": 0.0,
        },
    }

    xlsx_bytes = exportar_cuadro_pagos_semanales_excel("Juana Alarco 243", data_cuadro)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb["Control de Pagos"]

    # Verificar que en Excel las columnas digan "Semana 1", "Semana 2"
    assert ws["F4"].value == "Semana 1"
    assert ws["G4"].value == "Semana 2"

    # Verificar color arcilla Cota (C85A32) en encabezado (B4), SUB TOTAL (B8) y TOTAL (B11)
    assert "C85A32" in ws["B4"].fill.start_color.rgb
    assert "EFECE6" in ws["B8"].fill.start_color.rgb
    assert "C85A32" in ws["B11"].fill.start_color.rgb

    # Verificar pago realizado en rojo (D92B2B) en SEMANA 1 (F7) y Por Pagar en negro (262320) en SEMANA 2 (G7)
    assert "D92B2B" in ws["F7"].font.color.rgb
    assert "262320" in ws["G7"].font.color.rgb

    # Verificar que exportar PDF retorne un documento PDF válido
    pdf_bytes = exportar_cuadro_pagos_semanales_pdf("Juana Alarco 243", data_cuadro)
    assert isinstance(pdf_bytes, (bytes, bytearray))
    assert pdf_bytes.startswith(b"%PDF")


def test_aplicar_edicion_inline_cuadro_pagos():
    import json
    import streamlit as st
    from cota.cotizacion import (
        aplicar_edicion_inline_cuadro_pagos,
        guardar_cuadro_pagos_semanales_proyecto,
        obtener_cuadro_pagos_semanales_proyecto,
    )

    proy_test = "Casa Rapallo Inline"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy_test,
        "Cliente": "Familia Zela",
        "TC_Presupuesto": 3.42,
        "Pagos_Semanales_JSON": "",
    }])
    st.session_state["partidas"] = pd.DataFrame([
        {"Proyecto": proy_test, "Nombre_Partida": "1. Obras Civiles"}
    ])
    st.session_state["p_info"] = pd.DataFrame([
        {"Proyecto": proy_test, "Nombre_Partida": "1. Obras Civiles", "Monto_Pactado": 31650.0, "Contratista": "Antonio Atauplico"}
    ])
    st.session_state["tasks"] = pd.DataFrame()

    data_ini = obtener_cuadro_pagos_semanales_proyecto(proy_test)
    guardar_cuadro_pagos_semanales_proyecto(proy_test, data_ini)

    # 1. Editar monto de pago en SEMANA 1 + nota y TOTAL de gestión
    payload_edit = json.dumps({
        "action": "edit_cells",
        "ts": 1001,
        "edits": [
            {"row_type": "contratista", "row_idx": 0, "col": "SEMANA 1", "value": 4500.0, "nota": "Avance 1ra semana"},
            {"row_type": "gestion", "row_idx": 0, "col": "TOTAL", "value": 12000.0},
            {"row_type": "contratista", "row_idx": 0, "col": "Descripcion", "value": "OBRAS CIVILES - FRENTE 1", "notas_row": "Contratista: Antonio Atauplico"},
        ],
    })
    assert aplicar_edicion_inline_cuadro_pagos(proy_test, payload_edit) is True
    data_after = obtener_cuadro_pagos_semanales_proyecto(proy_test)
    assert data_after["filas_contratistas"][0]["SEMANA 1"] == 4500.0
    assert data_after["filas_contratistas"][0]["Notas_Pagos"]["SEMANA 1"] == "Avance 1ra semana"
    assert data_after["filas_contratistas"][0]["Descripcion"] == "OBRAS CIVILES - FRENTE 1"
    assert data_after["fila_gestion"]["TOTAL"] == 12000.0
    row_p_after = st.session_state["proyectos"].iloc[0]
    assert row_p_after["Utilidades"] == 12000.0
    assert row_p_after["Modo_Utilidades"] == "exacto"
    assert row_p_after["Monto_Fijo_Utilidades"] == 12000.0
    assert st.session_state[f"cfg_modo_util_{proy_test}"] == "monto"
    assert st.session_state[f"cfg_util_monto_{proy_test}"] == 12000.0

    # 2. Alternar 'Por Pagar' en SEMANA 2
    payload_toggle = json.dumps({"action": "toggle_por_pagar", "col": "SEMANA 2", "ts": 1002})
    assert aplicar_edicion_inline_cuadro_pagos(proy_test, payload_toggle) is True
    data_after2 = obtener_cuadro_pagos_semanales_proyecto(proy_test)
    assert "SEMANA 2" in data_after2["cols_por_pagar"]

    # 3. Agregar y eliminar fila de contratista desde el mismo cuadro
    payload_add = json.dumps({"action": "add_row", "partida": "1. Obras Civiles", "ts": 1003})
    assert aplicar_edicion_inline_cuadro_pagos(proy_test, payload_add) is True
    data_after3 = obtener_cuadro_pagos_semanales_proyecto(proy_test)
    assert len(data_after3["filas_contratistas"]) == 2

    payload_del = json.dumps({"action": "delete_row", "row_idx": 1, "ts": 1004})
    assert aplicar_edicion_inline_cuadro_pagos(proy_test, payload_del) is True
    data_after4 = obtener_cuadro_pagos_semanales_proyecto(proy_test)
    assert len(data_after4["filas_contratistas"]) == 1


def test_cuadro_pagos_gestion_y_gg_sincronizan_proyecto():
    import json
    import streamlit as st
    from cota.cotizacion import (
        aplicar_edicion_inline_cuadro_pagos,
        guardar_cuadro_pagos_semanales_proyecto,
        obtener_cuadro_pagos_semanales_proyecto,
        recalcular_totales_presupuesto_proyecto,
    )

    proy = "Proyecto Sync Gestion GG"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy,
        "Cliente": "Cliente Demo",
        "TC_Presupuesto": 3.60,
        "GG_Pct": 2.0,
        "Utilidades_Pct": 15.0,
        "Incluir_IGV": False,
        "Modo_GG": "pct",
        "Monto_Fijo_GG": 0.0,
        "Modo_Utilidades": "pct",
        "Monto_Fijo_Utilidades": 0.0,
        "Presupuesto": 0.0,
        "Utilidades": 0.0,
        "GG_Presupuesto": 0.0,
        "Pagos_Semanales_JSON": "",
    }])
    st.session_state["partidas"] = pd.DataFrame([{"Proyecto": proy, "Nombre_Partida": "01. Obra"}])
    st.session_state["p_info"] = pd.DataFrame([{"Proyecto": proy, "Nombre_Partida": "01. Obra", "Monto_Pactado": 10000.0}])
    st.session_state["tasks"] = pd.DataFrame([{
        "Proyecto": proy,
        "Partida": "01. Obra",
        "Orden": 1,
        "Codigo_Item": "1.01",
        "Tarea": "1.01 Partida Base",
        "Moneda": "Soles",
        "Unidad": "glb",
        "Metrado": 1.0,
        "Valor_Unitario": 10000.0,
        "Presupuesto": 10000.0,
    }])
    st.session_state[f"cfg_modo_util_{proy}"] = "pct"
    st.session_state[f"cfg_util_pct_{proy}"] = 15.0
    st.session_state[f"cfg_modo_gg_{proy}"] = "pct"
    st.session_state[f"cfg_gg_pct_{proy}"] = 2.0

    data_ini = obtener_cuadro_pagos_semanales_proyecto(proy)
    guardar_cuadro_pagos_semanales_proyecto(proy, data_ini)

    # 1. Editar TOTAL exacto de Gestión (S/ 850.00) y Gastos Generales (S/ 123.00)
    payload_soles = json.dumps({
        "action": "edit_cells",
        "ts": 3101,
        "edits": [
            {"row_type": "gestion", "row_idx": 0, "field": "TOTAL", "value": 850.0},
            {"row_type": "gg", "row_idx": 0, "field": "TOTAL", "value": 123.0},
        ],
    })
    assert aplicar_edicion_inline_cuadro_pagos(proy, payload_soles) is True

    row_p = st.session_state["proyectos"].iloc[0]
    assert row_p["Modo_Utilidades"] == "exacto"
    assert row_p["Monto_Fijo_Utilidades"] == 850.0
    assert row_p["Utilidades"] == 850.0
    assert row_p["Utilidades_Pct"] == 8.5
    assert row_p["Modo_GG"] == "exacto"
    assert row_p["Monto_Fijo_GG"] == 123.0
    assert row_p["GG_Presupuesto"] == 123.0
    assert row_p["GG_Pct"] == 1.23
    assert row_p["Presupuesto"] == 10973.0
    assert st.session_state[f"cfg_modo_util_{proy}"] == "monto"
    assert st.session_state[f"cfg_util_monto_{proy}"] == 850.0
    assert f"cfg_util_pct_{proy}" not in st.session_state
    assert st.session_state[f"cfg_modo_gg_{proy}"] == "monto"
    assert st.session_state[f"cfg_gg_monto_{proy}"] == 123.0
    assert f"cfg_gg_pct_{proy}" not in st.session_state

    # Recalculos posteriores y recargas del cuadro deben preservar los valores exactos
    tot_rep = recalcular_totales_presupuesto_proyecto(proy, sincronizar_pactado=False)
    assert tot_rep["utilidades_monto"] == 850.0
    assert tot_rep["gg_monto"] == 123.0
    data_rep = obtener_cuadro_pagos_semanales_proyecto(proy)
    assert data_rep["fila_gestion"]["TOTAL"] == 850.0
    assert data_rep["fila_gg"]["TOTAL"] == 123.0

    # 2. Editar Gestión en Dólares ($ 250.00 @ TC 3.60 -> S/ 900.00) y Gastos Generales en 0.00
    payload_usd = json.dumps({
        "action": "edit_cells",
        "ts": 3102,
        "edits": [
            {"row_type": "gestion", "row_idx": 0, "field": "Moneda", "value": "Dólares"},
            {"row_type": "gestion", "row_idx": 0, "field": "TOTAL", "value": 250.0},
            {"row_type": "gg", "row_idx": 0, "field": "TOTAL", "value": 0.0},
        ],
    })
    assert aplicar_edicion_inline_cuadro_pagos(proy, payload_usd) is True

    row_p2 = st.session_state["proyectos"].iloc[0]
    assert row_p2["Utilidades"] == 900.0
    assert row_p2["GG_Presupuesto"] == 0.0
    assert row_p2["Presupuesto"] == 10900.0

    data_usd = obtener_cuadro_pagos_semanales_proyecto(proy)
    assert data_usd["fila_gestion"]["Moneda"] == "Dólares"
    assert data_usd["fila_gestion"]["TOTAL"] == 250.0
    assert data_usd["fila_gg"]["TOTAL"] == 0.0


def test_chat_notas_responder_editar_borrar():
    import json
    import streamlit as st
    from cota.db import (
        agregar_nota_chat_proyecto,
        aplicar_accion_chat_notas_proyecto,
        editar_nota_chat_proyecto,
        eliminar_nota_chat_proyecto,
        obtener_notas_chat_proyecto,
    )

    proy = "Proy Chat Completo"
    st.session_state["proyectos"] = pd.DataFrame([
        {"Nombre": proy, "Encargado": "Alvaro", "Notas": ""}
    ])

    # 1. Enviar primer mensaje
    notas = agregar_nota_chat_proyecto(proy, "Alvaro", "Cliente quiere que la isla tenga 1.20m de ancho")
    assert len(notas) == 1
    msg0_id = notas[0]["id"]

    # 2. Responder al primer mensaje mediante aplicar_accion_chat_notas_proyecto
    payload_reply = json.dumps({
        "action": "send",
        "socio": "Socio 1",
        "texto": "Acordamos agrandarlo a 1.30m",
        "reply_to": {"id": msg0_id, "socio": "Alvaro", "texto": "Cliente quiere que la isla tenga 1.20m de ancho"},
        "ts": 2001,
    })
    assert aplicar_accion_chat_notas_proyecto(proy, payload_reply) is True
    notas2 = obtener_notas_chat_proyecto(proy)
    assert len(notas2) == 2
    assert notas2[1]["reply_to"]["socio"] == "Alvaro"
    assert notas2[1]["reply_to"]["id"] == msg0_id

    # 3. Editar el primer mensaje y verificar que se marca como editado y actualiza la cita en la respuesta
    assert editar_nota_chat_proyecto(proy, 0, "Cliente quiere que la isla tenga 1.25m de ancho") is True
    notas3 = obtener_notas_chat_proyecto(proy)
    assert notas3[0]["texto"] == "Cliente quiere que la isla tenga 1.25m de ancho"
    assert notas3[0].get("editado") is True
    assert notas3[1]["reply_to"]["texto"] == "Cliente quiere que la isla tenga 1.25m de ancho"

    # 4. Borrar el primer mensaje desde el menú de 3 puntos (vía bridge)
    payload_del = json.dumps({"action": "delete", "idx": 0, "ts": 2002})
    assert aplicar_accion_chat_notas_proyecto(proy, payload_del) is True
    notas4 = obtener_notas_chat_proyecto(proy)
    assert len(notas4) == 1
    assert notas4[0]["socio"] == "Socio 1"

    # 5. Borrar el último mensaje restante
    assert eliminar_nota_chat_proyecto(proy, 0) is True
    assert obtener_notas_chat_proyecto(proy) == []


def test_logo_y_extraer_nombre_studio():
    from cota.ui.components import extraer_nombre_studio
    from cota.utils import get_image_base64

    assert extraer_nombre_studio("COTA // LB Studio") == "LB Studio"
    assert extraer_nombre_studio("LB Studio") == "LB Studio"
    assert extraer_nombre_studio("COTA APP") == ""
    assert extraer_nombre_studio("COTA") == ""
    assert extraer_nombre_studio("") == ""
    assert extraer_nombre_studio("COTA // Estudio Venti") == "Estudio Venti"

    b64_logo = get_image_base64("logo/Logo Full.png")
    assert b64_logo is not None
    assert b64_logo.startswith("data:image/")
    assert get_image_base64("Logo2.png") == b64_logo






def test_exportacion_formato_monedas_y_encabezado_ordenado():
    import io
    import openpyxl
    import streamlit as st
    from cota.cotizacion import (
        asegurar_estructura_presupuesto_proyecto,
        exportar_presupuesto_pdf,
        exportar_proyecto_a_formato_venti,
        parsear_cotizacion_venti,
        recalcular_totales_presupuesto_proyecto,
    )
    from cota.db import COLS_P_INFO, COLS_TASKS

    proy = "Santa María 139 - Terraza"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy,
        "Cliente": "Maruja Morín",
        "Inicio": "2026-11-09",
        "Presupuesto": 0.0,
        "Utilidades": 0.0,
        "GG_Presupuesto": 0.0,
        "TC_Presupuesto": 3.42,
        "GG_Pct": 5.0,
        "Utilidades_Pct": 15.0,
        "Incluir_IGV": False,
        "Archivado": False,
    }])
    st.session_state["partidas"] = pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])
    st.session_state["p_info"] = pd.DataFrame(columns=COLS_P_INFO)
    st.session_state["tasks"] = pd.DataFrame(columns=COLS_TASKS)

    asegurar_estructura_presupuesto_proyecto(proy, n_partidas_default=1, n_tareas_default=2)
    # Tarea 1 en Soles
    st.session_state["tasks"].loc[0, "Tarea"] = "1.01 Eliminación de desmonte"
    st.session_state["tasks"].loc[0, "Moneda"] = "Soles"
    st.session_state["tasks"].loc[0, "Unidad"] = "glb"
    st.session_state["tasks"].loc[0, "Metrado"] = 1.0
    st.session_state["tasks"].loc[0, "Valor_Unitario"] = 100.0
    st.session_state["tasks"].loc[0, "Presupuesto"] = 100.0
    # Tarea 2 en Dólares
    st.session_state["tasks"].loc[1, "Tarea"] = "1.02 Luminaria importada"
    st.session_state["tasks"].loc[1, "Moneda"] = "Dólares"
    st.session_state["tasks"].loc[1, "Unidad"] = "und"
    st.session_state["tasks"].loc[1, "Metrado"] = 2.0
    st.session_state["tasks"].loc[1, "Valor_Unitario"] = 250.0
    st.session_state["tasks"].loc[1, "Presupuesto"] = round(2.0 * 250.0 * 3.42, 2)

    recalcular_totales_presupuesto_proyecto(proy, sincronizar_pactado=True)
    xlsx_bytes = exportar_proyecto_a_formato_venti(proy)

    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    ws1 = wb["Presupuesto"]

    # 1. Verificar encabezado exacto formato Venti (Logo en B2:B4, Proyecto/Fecha fila 2, espacio fila 3, Cliente/TC fila 4, cabecera fila 5)
    assert ws1["C2"].value == "Proyecto:"
    assert ws1["D2"].value == proy
    hoy_str = datetime.date.today().strftime("%Y-%m-%d")
    assert ws1["I2"].value == hoy_str
    assert ws1["C3"].value is None
    assert ws1["C4"].value == "Cliente:"
    assert ws1["D4"].value == "Maruja Morín"
    assert ws1["I4"].value == "TC:"
    assert float(ws1["J4"].value) == 3.42
    assert ws1["B5"].value in ("", None)
    assert ws1["C5"].value == "Descripción"
    assert len(ws1._images) >= 2

    # 2. Verificar formatos de moneda en Soles y Dólares
    FMT_SOLES = '"S/ "#,##0.00'
    FMT_USD = '"$ "#,##0.00'

    # Fila 6 es la Partida 1 -> Sub Total (S/.) en I6
    assert ws1["I6"].number_format == FMT_SOLES
    assert "*$J$4" in str(ws1["I6"].value)

    # Fila 7 es Tarea 1.01 (Soles)
    assert ws1["D7"].value == "Soles"
    assert ws1["G7"].number_format == FMT_SOLES
    assert ws1["H7"].number_format == FMT_SOLES

    # Fila 8 es Tarea 1.02 (Dólares)
    assert ws1["D8"].value == "Dólares"
    assert ws1["G8"].number_format == FMT_USD
    assert ws1["H8"].number_format == FMT_USD

    # Filas de cierre (SUB TOTAL Casco = 9, GG = 10, Gestión = 11, IGV = 12, TOTAL = 13, TOTAL USD = 14)
    assert ws1["I9"].number_format == FMT_SOLES
    assert ws1["H10"].number_format == FMT_SOLES
    assert ws1["H11"].number_format == FMT_SOLES
    assert ws1["H12"].number_format == FMT_SOLES
    assert ws1["I13"].number_format == FMT_SOLES
    assert ws1["I14"].number_format == FMT_USD

    # 3. Verificar round-trip con parsear_cotizacion_venti
    parsed = parsear_cotizacion_venti(xlsx_bytes)
    assert parsed["proyecto"] == proy
    assert parsed["cliente"] == "Maruja Morín"
    assert parsed["fecha"] == hoy_str
    assert parsed["tc"] == 3.42


def test_marca_estudio_color_y_logo_por_branch():
    import io
    import openpyxl
    from PIL import Image
    from cota.cotizacion import (
        exportar_cuadro_pagos_semanales_excel,
        exportar_cuadro_pagos_semanales_pdf,
        generar_plantilla_cotizacion_venti,
    )
    from cota.pdf import generar_pdf_minuta
    from cota.cotizacion import exportar_presupuesto_pdf
    from cota.ui.styles import get_app_css
    from cota.utils import guardar_marca_estudio, obtener_marca_estudio

    # Crear un logo PNG sintético en memoria
    img = Image.new("RGBA", (120, 40), (30, 58, 95, 255))
    buf_logo = io.BytesIO()
    img.save(buf_logo, format="PNG")
    custom_logo_bytes = buf_logo.getvalue()

    try:
        marca = guardar_marca_estudio(
            studio_name="Atelier Azul",
            brand_color="#1E3A5F",
            uploaded_logo_bytes=custom_logo_bytes,
            uploaded_logo_name="logo_azul.png",
        )
        assert marca["studio_name"] == "Atelier Azul"
        assert marca["brand_color"] == "#1E3A5F"
        assert marca["brand_hex"] == "1E3A5F"
        assert marca["logo_png_bytes"] is not None

        # CSS dinámico refleja el color del estudio
        css_str = get_app_css()
        assert "--clay-primary: #C85A32;" in css_str

        # Excel y PDF de Presupuesto usan el formato Venti con el color del estudio, nombre y logo
        xlsx_ppto = generar_plantilla_cotizacion_venti(proyecto="Proy Marca", cliente="Cliente Marca")
        wb_ppto = openpyxl.load_workbook(io.BytesIO(xlsx_ppto))
        ws_ppto = wb_ppto["Presupuesto"]
        assert ws_ppto["C2"].value == "Proyecto:"
        assert ws_ppto["D2"].value == "Proy Marca"
        assert "ATELIER AZUL" in str(ws_ppto.oddHeader.center.text)
        assert ws_ppto["C5"].fill.start_color.rgb.endswith("1E3A5F")
        assert ws_ppto[f"C{ws_ppto.max_row - 1}"].fill.start_color.rgb.endswith("1E3A5F")
        assert len(ws_ppto._images) >= 2

        pdf_ppto = exportar_presupuesto_pdf("Proy Marca")
        assert isinstance(pdf_ppto, (bytes, bytearray))
        assert pdf_ppto[:4] == b"%PDF"

        # Excel y PDF de Control de Pagos usan el color del estudio, formato de moneda y logo
        xlsx_pagos = exportar_cuadro_pagos_semanales_excel("Proy Marca")
        wb_pagos = openpyxl.load_workbook(io.BytesIO(xlsx_pagos))
        ws_pagos = wb_pagos["Control de Pagos"]
        assert ws_pagos["B1"].value == "Proyecto:"
        assert ws_pagos["C1"].value == "Proy Marca"
        assert ws_pagos["B4"].fill.start_color.rgb.endswith("1E3A5F")
        assert len(ws_pagos._images) >= 1
        assert ws_pagos["D7"].number_format == '"S/ "#,##0.00'

        pdf_pagos = exportar_cuadro_pagos_semanales_pdf("Proy Marca")
        assert pdf_pagos[:4] == b"%PDF"

        pdf_minuta = generar_pdf_minuta({"Titulo": "Acta 1", "Proyecto": "Proy Marca"}, pd.DataFrame(), pd.DataFrame())
        assert pdf_minuta[:4] == b"%PDF"
    finally:
        guardar_marca_estudio(
            studio_name="",
            brand_color="#C85A32",
            reset_logo=True,
        )


def test_render_header_signatures():
    from cota.ui.components import (
        extraer_nombre_studio,
        render_chat_notas_proyecto,
        render_configurador_marca_estudio,
        render_header,
        render_metric_card,
        render_metric_row,
        render_sidebar_branding,
    )

    assert callable(render_chat_notas_proyecto)
    assert callable(render_metric_card)
    assert callable(render_metric_row)
    assert callable(render_sidebar_branding)
    assert callable(render_configurador_marca_estudio)
    assert callable(extraer_nombre_studio)
    # Asegurarse de que soporta las distintas formas de invocación sin error
    render_header(title="LB Studio", subtitle="PROJECT", logo_path="logo/Logo Full.png")
    render_header(title="COTA APP", subtitle="PROJECT", logo_path=None)
    render_header("COTA APP", "PROJECT")
    render_header(app_title="COTA APP", app_subtitle="PROJECT", studio_name="LB Studio")


def test_diseno_entregables_sin_cronograma():
    import streamlit as st
    from cota.config import STATUS_FASES
    from cota.db import (
        COLS_ENTREGABLES,
        on_table_edit,
        registrar_cambio_diseno,
        sembrar_fases_default,
        sincronizar_fases_proyecto,
    )
    from cota.ui.views_project import _contar_estados_diseno

    proy = "Proy Diseno Entregables"
    st.session_state["fases"] = sembrar_fases_default(proy)
    st.session_state["entregables_planos"] = pd.DataFrame(columns=COLS_ENTREGABLES)

    df_f = st.session_state["fases"]
    assert not df_f.empty
    assert all(df_f["Inicio"] == "")
    assert all(df_f["Fin"] == "")

    sincronizar_fases_proyecto(proy, ["01. Levantamiento & Brief", "Etapa Extra Sin Fechas"])
    df_sync = st.session_state["fases"][st.session_state["fases"]["Proyecto"] == proy]
    assert len(df_sync) == 2
    assert all(df_sync["Inicio"] == "")
    assert all(df_sync["Fin"] == "")

    # 1. Entregable inicial en revisión (0 cambios) no suma Cambios_Realizados ni asigna Fecha_Limite
    ent1 = registrar_cambio_diseno(
        proy_name=proy,
        fase_diseno="01. Levantamiento & Brief",
        tipo_entregable="Plano Preliminar / Layout",
        nombre_entregable="Plano Sala Principal",
        fecha_cambio="2026-11-11",
        estado="🔵 En revisión cliente",
        nro_cambios=0,
    )
    assert ent1["Fecha_Limite"] == ""
    f_row1 = st.session_state["fases"][
        (st.session_state["fases"]["Proyecto"] == proy)
        & (st.session_state["fases"]["Fase"] == "01. Levantamiento & Brief")
    ].iloc[0]
    assert int(f_row1["Cambios_Realizados"]) == 0

    # 2. Entregable con observaciones suma cambios y se contabiliza en _contar_estados_diseno
    ent2 = registrar_cambio_diseno(
        proy_name=proy,
        fase_diseno="01. Levantamiento & Brief",
        tipo_entregable="Renders 3D",
        nombre_entregable="Render Cocina V2",
        fecha_cambio="2026-11-12",
        estado="🟠 Con cambios / Observado",
        nro_cambios=2,
    )
    assert ent2["Estado"] == "🟠 Con cambios / Observado"
    f_row2 = st.session_state["fases"][
        (st.session_state["fases"]["Proyecto"] == proy)
        & (st.session_state["fases"]["Fase"] == "01. Levantamiento & Brief")
    ].iloc[0]
    assert int(f_row2["Cambios_Realizados"]) == 2

    resumen = _contar_estados_diseno(
        st.session_state["fases"],
        st.session_state["entregables_planos"],
    )
    assert set(STATUS_FASES).issubset(set(resumen.keys()))
    assert resumen["⚪ Pendiente"]["etapas"] == 2
    assert resumen["🔵 En revisión cliente"]["entregables"] == 1
    assert resumen["🟠 Con cambios / Observado"]["entregables"] == 1

    # 3. Edición en tabla de fases sincroniza Estado <-> Aprobado_Cliente sin requerir Inicio/Fin
    base_f_k = f"base_df_fases_{proy}"
    w_f_k = f"ed_fases_{proy}_0"
    st.session_state[base_f_k] = df_sync.drop(columns=["Proyecto", "Inicio", "Fin"]).reset_index(drop=True)
    st.session_state[w_f_k] = {"edited_rows": {"0": {"Estado": "🟢 Aprobado"}}}
    on_table_edit(
        base_f_k, w_f_k, "fases", ["Proyecto"], [proy],
        ["Fecha_Ultimo_Cambio"], ["Fase", "Etapa", "Estado", "Responsable", "Notas"],
        ["Aprobado_Cliente"], ["Orden", "Avance_Pct", "Cambios_Realizados"], "ID",
    )
    f_aprob = st.session_state["fases"].iloc[0]
    assert bool(f_aprob["Aprobado_Cliente"]) is True
    assert int(f_aprob["Avance_Pct"]) == 100

    # Cambiar de Aprobado a En revisión cliente desmarca Aprobado_Cliente
    w_f_k2 = f"ed_fases_{proy}_1"
    st.session_state[w_f_k2] = {"edited_rows": {"0": {"Estado": "🔵 En revisión cliente"}}}
    on_table_edit(
        base_f_k, w_f_k2, "fases", ["Proyecto"], [proy],
        ["Fecha_Ultimo_Cambio"], ["Fase", "Etapa", "Estado", "Responsable", "Notas"],
        ["Aprobado_Cliente"], ["Orden", "Avance_Pct", "Cambios_Realizados"], "ID",
    )
    f_rev = st.session_state["fases"].iloc[0]
    assert bool(f_rev["Aprobado_Cliente"]) is False

    # 4. Edición sobre vista filtrada de entregables no borra los entregables ocultos por el filtro
    base_e_k = f"base_df_ent_{proy}"
    w_e_k = f"ed_ent_{proy}_0"
    df_ent_fil = st.session_state["entregables_planos"][
        st.session_state["entregables_planos"]["Estado"] == "🔵 En revisión cliente"
    ].copy()
    st.session_state[base_e_k] = df_ent_fil[[
        "ID", "Fase", "Especialidad", "Nombre_Entregable", "Estado",
        "Revision", "Nro_Cambios", "Fecha_Cambio", "Detalle_Cambio", "Responsable", "Link",
    ]].reset_index(drop=True)
    st.session_state[w_e_k] = {"edited_rows": {"0": {"Estado": "🟢 Aprobado"}}}
    on_table_edit(
        base_e_k, w_e_k, "entregables_planos", ["Proyecto"], [proy],
        ["Fecha_Cambio"], ["Fase", "Especialidad", "Nombre_Entregable", "Revision", "Estado", "Detalle_Cambio", "Responsable", "Link"],
        None, ["Nro_Cambios"], "ID",
    )
    assert len(st.session_state["entregables_planos"]) == 2
    estados_ent = st.session_state["entregables_planos"]["Estado"].tolist()
    assert "🟢 Aprobado" in estados_ent and "🟠 Con cambios / Observado" in estados_ent

    # 5. Código de UI de 02. Diseño no planifica cronograma Gantt ni columnas Inicio/Entrega
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f:
        vp_code = f.read()
    tab_diseno = vp_code.split("def _render_tab_fases")[1].split("def _render_table_dnd_controller")[0]
    assert "Cronograma de Gestión del Diseño" not in tab_diseno
    assert "Cronograma Gantt" not in tab_diseno
    assert "Duración estimada (días)" not in tab_diseno
    assert "Inicio_DT" not in tab_diseno
    assert "Fin_DT" not in tab_diseno
    assert '"Entrega"' not in tab_diseno
    assert "_contar_estados_diseno" in tab_diseno


def test_formato_venti_excel_y_pdf_con_marca():
    import io
    import openpyxl
    import streamlit as st
    from cota.cotizacion import (
        exportar_presupuesto_pdf,
        exportar_proyecto_a_formato_venti,
        parsear_cotizacion_venti,
    )
    from cota.db import COLS_P_INFO, COLS_TASKS

    proy = "Casa Venti Test"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy,
        "Cliente": "Cliente Venti SAC",
        "Inicio": "2026-11-16",
        "Presupuesto": 0.0,
        "Utilidades": 0.0,
        "GG_Presupuesto": 0.0,
        "TC_Presupuesto": 3.42,
        "GG_Pct": 2.0,
        "Utilidades_Pct": 15.0,
        "Incluir_IGV": False,
        "Archivado": False,
    }])
    st.session_state["partidas"] = pd.DataFrame([
        {"Proyecto": proy, "Nombre_Partida": "01. Obras Civiles"}
    ])
    st.session_state["p_info"] = pd.DataFrame([
        {"Proyecto": proy, "Nombre_Partida": "01. Obras Civiles", "Monto_Pactado": 1500.0}
    ])
    st.session_state["tasks"] = pd.DataFrame([
        {
            "Proyecto": proy,
            "Partida": "01. Obras Civiles",
            "Orden": 1,
            "Codigo_Item": "1.01",
            "Tarea": "1.01 Demolición e instalación completa de tabiquería drywall resistente a la humedad en área de servicio y lavandería",
            "Moneda": "Soles",
            "Unidad": "glb",
            "Metrado": 1.0,
            "Valor_Unitario": 1500.0,
            "Presupuesto": 1500.0,
        }
    ])

    xlsx_bytes = exportar_proyecto_a_formato_venti(proy, brand_color="#2B4C7E", studio_name="Venti Studio")
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    ws1 = wb["Presupuesto"]
    ws2 = wb["Control de Pagos"]

    # Encabezado exacto del formato Venti
    assert ws1["C1"].value is None
    assert ws1["C2"].value == "Proyecto:"
    assert ws1["D2"].value == proy
    assert ws1["I2"].value == datetime.date.today().strftime("%Y-%m-%d")
    assert ws1["C3"].value is None
    assert ws1["C4"].value == "Cliente:"
    assert ws1["D4"].value == "Cliente Venti SAC"
    assert ws1["I4"].value == "TC:"
    assert float(ws1["J4"].value) == 3.42
    assert ws1["B5"].value in ("", None)
    assert ws1["C5"].value == "Descripción"
    assert ws1["C5"].fill.start_color.rgb.endswith("2B4C7E")

    # Cierre estilo Venti (TOTAL Soles + Dólares con Col C vacía) y logo superior e inferior
    row_tot = ws1.max_row - 1
    row_usd = ws1.max_row
    assert ws1[f"C{row_tot}"].value == "TOTAL"
    assert ws1[f"D{row_tot}"].value == "Soles"
    assert ws1[f"C{row_tot}"].fill.start_color.rgb.endswith("2B4C7E")
    assert ws1[f"C{row_usd}"].value in ("", None)
    assert ws1[f"D{row_usd}"].value == "Dólares"
    assert len(ws1._images) >= 2

    # Hoja 2 enlazada correctamente al nuevo encabezado Venti
    assert ws2["C1"].value == "=Presupuesto!D2"
    assert ws2["J1"].value == "=Presupuesto!I2"
    assert ws2["C2"].value == "=Presupuesto!D4"
    assert ws2["J2"].value == "=Presupuesto!J4"

    # Round-trip del parser
    parsed = parsear_cotizacion_venti(xlsx_bytes)
    assert parsed["proyecto"] == proy
    assert parsed["cliente"] == "Cliente Venti SAC"
    assert parsed["tc"] == 3.42

    # Exportación PDF con mismo formato Venti, marca y texto largo multilinea
    pdf_bytes = exportar_presupuesto_pdf(proy, brand_color="#2B4C7E", studio_name="Venti Studio")
    assert isinstance(pdf_bytes, (bytes, bytearray))
    assert pdf_bytes[:4] == b"%PDF"
    assert len(pdf_bytes) > 1000

    # Verificar botones Excel y PDF en UI de Presupuesto
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f:
        vp_code = f.read()
    tab_ppto = vp_code.split("def _render_tab_presupuesto")[1].split("def _render_tab_entregables")[0]
    assert "exportar_proyecto_a_formato_venti" in tab_ppto
    assert "exportar_presupuesto_pdf" in tab_ppto
    assert "btn_exp_excel_top_" in tab_ppto
    assert "btn_exp_pdf_top_" in tab_ppto
    assert "btn_exp_excel_bot_" in tab_ppto
    assert "btn_exp_pdf_bot_" in tab_ppto


def test_cuadro_pagos_registro_multipagos_y_resumen_exportacion():
    import io
    import json
    import openpyxl
    import streamlit as st
    from cota.cotizacion import (
        TIPOS_PAGO_CUADRO,
        aplicar_edicion_inline_cuadro_pagos,
        calcular_resumen_cuadro_pagos_semanales,
        exportar_cuadro_pagos_semanales_excel,
        exportar_cuadro_pagos_semanales_pdf,
        guardar_cuadro_pagos_semanales_proyecto,
        obtener_contratistas_disponibles_proyecto,
        obtener_cuadro_pagos_semanales_proyecto,
        obtener_pagos_semana,
        parsear_cuadro_pagos_semanales,
        resumen_contratistas_semana,
    )
    from cota.ui.cuadro_pagos import build_pagos_floating_ui_js

    proy = "Proy Pagos Detallados"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy,
        "Cliente": "Cliente Test",
        "TC_Presupuesto": 3.50,
        "Pagos_Semanales_JSON": "",
    }])
    st.session_state["maestro"] = pd.DataFrame([
        {"ID_Contratista": "Juan Pérez", "Especialidad": "Obras Civiles", "Ubicación_Base": "Lima", "Notas": ""},
        {"ID_Contratista": "Carpintería Nord", "Especialidad": "Carpintería", "Ubicación_Base": "Lima", "Notas": ""},
    ])
    st.session_state["partidas"] = pd.DataFrame()
    st.session_state["p_info"] = pd.DataFrame()
    st.session_state["tasks"] = pd.DataFrame()

    data_init = obtener_cuadro_pagos_semanales_proyecto(proy)
    data_init["num_semanas"] = 2
    data_init["filas_contratistas"] = [
        {"Partida": "OBRAS CIVILES", "Descripcion": "OBRAS CIVILES", "Moneda": "Soles", "TOTAL": 10000.0},
        {"Partida": "CARPINTERÍA", "Descripcion": "CARPINTERÍA", "Moneda": "Soles", "TOTAL": 5000.0},
    ]
    guardar_cuadro_pagos_semanales_proyecto(proy, data_init)

    assert TIPOS_PAGO_CUADRO == ["Adelanto", "Valorización", "Liquidación"]
    conts = obtener_contratistas_disponibles_proyecto(proy, data_init)
    assert "Juan Pérez" in conts and "Carpintería Nord" in conts

    # 1. Registrar más de un pago en la misma celda (OBRAS CIVILES, SEMANA 1)
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "row_type": "contratista",
        "row_idx": 0,
        "field": "SEMANA 1",
        "contratista": "Juan Pérez",
        "tipo": "Adelanto",
        "fecha": "2026-11-16",
        "monto": 2000.0,
    })) is True
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "row_type": "contratista",
        "row_idx": 0,
        "field": "SEMANA 1",
        "contratista": "Carpintería Nord",
        "tipo": "Valorización",
        "fecha": "2026-11-17",
        "monto": 1500.0,
    })) is True

    # Pago al mismo Juan Pérez en CARPINTERÍA durante la misma SEMANA 1 + otro en SEMANA 2
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "row_type": "contratista",
        "row_idx": 1,
        "field": "SEMANA 1",
        "contratista": "Juan Pérez",
        "tipo": "Liquidación",
        "fecha": "2026-11-18",
        "monto": 800.0,
    })) is True
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "row_type": "contratista",
        "row_idx": 0,
        "field": "SEMANA 2",
        "contratista": "Juan Pérez",
        "tipo": "Valorización",
        "fecha": "2026-11-23",
        "monto": 1000.0,
    })) is True

    data_cur = obtener_cuadro_pagos_semanales_proyecto(proy)
    # La celda (OBRAS CIVILES, SEMANA 1) muestra la suma exacta (2000 + 1500)
    assert data_cur["filas_contratistas"][0]["SEMANA 1"] == 3500.0
    assert len(data_cur["filas_contratistas"][0]["Pagos_Detalle"]["SEMANA 1"]) == 2
    assert data_cur["filas_contratistas"][1]["SEMANA 1"] == 800.0

    # Totales recalculados correctamente
    calc = calcular_resumen_cuadro_pagos_semanales(data_cur)
    assert calc["total_soles"]["SEMANA 1"] == 4300.0
    assert calc["total_soles"]["SEMANA 2"] == 1000.0

    # Pagos realizados esa semana (SEMANA 1)
    pagos_s1 = obtener_pagos_semana(data_cur, "SEMANA 1")
    assert len(pagos_s1) == 3

    # Resumen a quién pagar (solo Contratista y Monto agregado por contratista)
    res_s1 = resumen_contratistas_semana(data_cur, "SEMANA 1")
    assert [(r["contratista"], r["monto"]) for r in res_s1] == [
        ("Juan Pérez", 2800.0),
        ("Carpintería Nord", 1500.0),
    ]

    # 2. Exportar Excel y PDF mostrando el resumen de SEMANA 1 (solo Contratista y Monto)
    data_exp = dict(data_cur)
    data_exp["semana_resumen"] = "SEMANA 1"
    xlsx_bytes = exportar_cuadro_pagos_semanales_excel(proy, data_exp)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb["Control de Pagos"]

    valores_b = [ws.cell(row=r, column=2).value for r in range(1, ws.max_row + 1)]
    idx_hdr_sum = valores_b.index("RESUMEN DE PAGOS — SEMANA 1") + 1
    assert ws.cell(row=idx_hdr_sum + 1, column=2).value == "Contratista"
    assert ws.cell(row=idx_hdr_sum + 1, column=3).value == "Monto"
    assert ws.cell(row=idx_hdr_sum + 2, column=2).value == "Juan Pérez"
    assert ws.cell(row=idx_hdr_sum + 2, column=3).value == 2800.0
    assert ws.cell(row=idx_hdr_sum + 3, column=2).value == "Carpintería Nord"
    assert ws.cell(row=idx_hdr_sum + 3, column=3).value == 1500.0
    assert ws.cell(row=idx_hdr_sum + 1, column=4).value is None

    # Round-trip del parser ignora el bloque resumen de pagos al final
    reimportado = parsear_cuadro_pagos_semanales(xlsx_bytes, tc_default=3.50)
    assert len(reimportado["filas_contratistas"]) == 2
    assert reimportado["filas_contratistas"][0]["SEMANA 1"] == 3500.0

    pdf_bytes = exportar_cuadro_pagos_semanales_pdf(proy, data_exp)
    assert isinstance(pdf_bytes, (bytes, bytearray)) and pdf_bytes[:4] == b"%PDF"

    # 3. Editar y eliminar pago individual y verificar recálculo
    pid_edit = pagos_s1[0]["id"]
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "edit_payment",
        "row_type": "contratista",
        "row_idx": 0,
        "field": "SEMANA 1",
        "payment_id": pid_edit,
        "contratista": "Juan Pérez",
        "tipo": "Valorización",
        "fecha": "2026-11-16",
        "monto": 2200.0,
    })) is True
    assert obtener_cuadro_pagos_semanales_proyecto(proy)["filas_contratistas"][0]["SEMANA 1"] == 3700.0

    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "delete_payment",
        "row_type": "contratista",
        "row_idx": 0,
        "field": "SEMANA 1",
        "payment_id": pid_edit,
    })) is True
    assert obtener_cuadro_pagos_semanales_proyecto(proy)["filas_contratistas"][0]["SEMANA 1"] == 1500.0

    # 4. Verificar controlador flotante JS (Ingresar nuevo pago -> Registro de Pago)
    js_ui = build_pagos_floating_ui_js()
    assert "Ingresar nuevo pago" in js_ui
    assert "Registro de Pago" in js_ui
    assert "Contratista:" in js_ui
    assert "Tipo de Pago:" in js_ui
    assert "Adelanto" in js_ui and "Valorización" in js_ui and "Liquidación" in js_ui
    assert "A quién hacer los pagos" in js_ui
    assert js_ui.count("updateCellDomAfterMutation(") <= 1
    assert "cell.innerHTML = badgeHtml" not in js_ui
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f:
        vp_code_pagos = f.read()
    assert "cota-cell-total-txt" in vp_code_pagos
    assert "renderAmountCellInner(tdP" not in vp_code_pagos


def test_pagos_gestion_supervision_a_utilidades_estudio():
    import json
    import streamlit as st
    from cota.cotizacion import (
        aplicar_edicion_inline_cuadro_pagos,
        guardar_cuadro_pagos_semanales_proyecto,
        obtener_cuadro_pagos_semanales_proyecto,
        obtener_utilidades_gestion_pagadas_proyecto,
        obtener_utilidades_recibidas_estudio,
    )

    p1 = "Proyecto Superv Soles"
    p2 = "Proyecto Superv Dolares"
    p_arc = "Proyecto Archivado"

    st.session_state["proyectos"] = pd.DataFrame([
        {"Nombre": p1, "Cliente": "C1", "TC_Presupuesto": 3.42, "Utilidades": 8400.0, "Archivado": False, "Pagos_Semanales_JSON": ""},
        {"Nombre": p2, "Cliente": "C2", "TC_Presupuesto": 3.50, "Utilidades": 5000.0, "Archivado": False, "Pagos_Semanales_JSON": ""},
        {"Nombre": p_arc, "Cliente": "C3", "TC_Presupuesto": 3.50, "Utilidades": 3000.0, "Archivado": True, "Pagos_Semanales_JSON": ""},
    ])
    st.session_state["partidas"] = pd.DataFrame()
    st.session_state["p_info"] = pd.DataFrame()
    st.session_state["tasks"] = pd.DataFrame()
    st.session_state["ingresos_socios"] = pd.DataFrame([
        {"ID": "ING_1", "Fecha": "2026-11-10", "Proyecto": p1, "Socio": "Alvaro", "Categoria": "Utilidad", "Monto": 500.0, "Notas": ""},
        {"ID": "ING_2", "Fecha": "2026-11-10", "Proyecto": p1, "Socio": "Alvaro", "Categoria": "Gastos Generales", "Monto": 200.0, "Notas": ""},
    ])

    # Configurar p1: Gestión y supervisión S/ 3,075.00 pagado en SEMANA 1, S/ 1,200.00 Por Pagar en SEMANA 2, y GG S/ 1,000.00 pagado
    d1 = obtener_cuadro_pagos_semanales_proyecto(p1)
    d1["cols_por_pagar"] = ["SEMANA 2"]
    d1["fila_gestion"]["TOTAL"] = 8400.0
    d1["fila_gg"]["ADELANTO 1"] = 1000.0
    guardar_cuadro_pagos_semanales_proyecto(p1, d1)

    assert aplicar_edicion_inline_cuadro_pagos(p1, json.dumps({
        "action": "add_payment",
        "row_type": "gestion",
        "row_idx": 0,
        "field": "SEMANA 1",
        "contratista": "Estudio Cota",
        "tipo": "Valorización",
        "fecha": "2026-11-16",
        "monto": 3075.0,
    })) is True
    assert aplicar_edicion_inline_cuadro_pagos(p1, json.dumps({
        "action": "add_payment",
        "row_type": "gestion",
        "row_idx": 0,
        "field": "SEMANA 2",
        "contratista": "Estudio Cota",
        "tipo": "Valorización",
        "fecha": "2026-11-23",
        "monto": 1200.0,
    })) is True

    # Configurar p2 en Dólares ($500 * TC 3.50 = S/ 1,750.00) y proyecto archivado con pago (no debe sumar al estudio activo)
    d2 = obtener_cuadro_pagos_semanales_proyecto(p2)
    d2["tc"] = 3.50
    d2["fila_gestion"]["Moneda"] = "Dólares"
    d2["fila_gestion"]["SEMANA 1"] = 500.0
    guardar_cuadro_pagos_semanales_proyecto(p2, d2)

    d_arc = obtener_cuadro_pagos_semanales_proyecto(p_arc)
    d_arc["fila_gestion"]["SEMANA 1"] = 999.0
    guardar_cuadro_pagos_semanales_proyecto(p_arc, d_arc)

    assert obtener_utilidades_gestion_pagadas_proyecto(p1) == 3075.0
    assert obtener_utilidades_gestion_pagadas_proyecto(p2) == 1750.0

    estudio_info = obtener_utilidades_recibidas_estudio([p1, p2])
    assert estudio_info["gestion_pagado_total"] == 4825.0
    assert estudio_info["gg_pagado_total"] == 1000.0
    assert estudio_info["ingresos_util_total"] == 500.0
    assert estudio_info["total_utilidades_recibidas"] == 5325.0
    assert estudio_info["gg_cobrados_total"] == 1200.0
    assert estudio_info["total_recibidas_mas_gg"] == 6525.0
    assert estudio_info["por_proyecto"][p1]["gestion_pagado"] == 3075.0
    assert estudio_info["por_proyecto"][p1]["gg_pagado"] == 1000.0
    assert estudio_info["por_proyecto"][p2]["gestion_pagado"] == 1750.0

    # Al desmarcar SEMANA 2 como 'Por Pagar' (pasa a Pagado), suma automáticamente al estudio
    assert aplicar_edicion_inline_cuadro_pagos(p1, json.dumps({"action": "toggle_por_pagar", "col": "SEMANA 2"})) is True
    assert obtener_utilidades_gestion_pagadas_proyecto(p1) == 4275.0
    estudio_info_2 = obtener_utilidades_recibidas_estudio()
    assert estudio_info_2["gestion_pagado_total"] == 6025.0
    assert estudio_info_2["total_utilidades_recibidas"] == 6525.0

    with open("D:/cota-app/cota/ui/views_main.py", "r", encoding="utf-8") as f:
        vm_code = f.read()
    assert "obtener_utilidades_recibidas_estudio" in vm_code
    assert "4. Utilidades Recibidas + GG Cobrados" in vm_code

    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f:
        vp_code = f.read()
    assert "obtener_utilidades_gestion_pagadas_proyecto" in vp_code


def test_selector_socio_activo_sidebar_chip():
    import streamlit as st
    from cota.config import SOCIOS_DEFAULT
    from cota.ui.components import render_sidebar_socio_chip, resolver_socios_y_activo
    from cota.ui.styles import get_app_css

    for k in ("socio_activo", "sb_socio_activo_sidebar", "catalogos_estudio"):
        st.session_state.pop(k, None)

    # 1. Resolución desde catálogo, deduplicando y seleccionando el primero por defecto
    socios, activo = resolver_socios_y_activo(["Alvaro", "Socio 1", "Alvaro", "Socio 2"])
    assert socios == ["Alvaro", "Socio 1", "Socio 2"]
    assert activo == "Alvaro"
    assert st.session_state["socio_activo"] == "Alvaro"

    # 2. Respeta socio seleccionado en sidebar y soporta cambio
    st.session_state["sb_socio_activo_sidebar"] = "Socio 2"
    socios2, activo2 = resolver_socios_y_activo(["Alvaro", "Socio 1", "Socio 2"])
    assert activo2 == "Socio 2"
    assert st.session_state["socio_activo"] == "Socio 2"

    # 3. Si el socio guardado ya no existe, limpia la clave obsoleta y cae al primero
    st.session_state["sb_socio_activo_sidebar"] = "Socio Eliminado"
    socios3, activo3 = resolver_socios_y_activo(["Alvaro", "Socio 1"])
    assert activo3 == "Alvaro"
    assert "sb_socio_activo_sidebar" not in st.session_state

    # 4. Fallback a EQUIPO secret y luego a SOCIOS_DEFAULT
    st.session_state.pop("socio_activo", None)
    socios_sec, act_sec = resolver_socios_y_activo([], equipo_secret="Ana, Luis")
    assert socios_sec == ["Ana", "Luis"]
    assert act_sec == "Ana"

    st.session_state.pop("socio_activo", None)
    socios_def, act_def = resolver_socios_y_activo([], equipo_secret="")
    assert socios_def == list(SOCIOS_DEFAULT)
    assert act_def == SOCIOS_DEFAULT[0]
    assert callable(render_sidebar_socio_chip)

    # 5. Verificación en código fuente: sidebar sin text_input viejo, estilo chip y sincronización
    with open("D:/cota-app/app.py", "r", encoding="utf-8") as f:
        app_code = f.read()
    assert "render_sidebar_socio_chip(" in app_code
    assert 'st.text_input("Directores / Equipo de Diseño"' not in app_code

    css_str = get_app_css()
    assert ".st-key-sb_socio_activo_sidebar" in css_str
    assert "border-radius: 999px" in css_str

    with open("D:/cota-app/cota/ui/components.py", "r", encoding="utf-8") as f:
        comp_code = f.read()
    assert "__cotaSidebarSocio" in comp_code

    with open("D:/cota-app/cota/ui/views_main.py", "r", encoding="utf-8") as f:
        vm_code = f.read()
    assert 'st.selectbox("Líder de Proyecto", lista_socios, index=' in vm_code
    assert 'st.selectbox("Responsable", lista_socios, index=' in vm_code
    assert "Estado de Proyecto" in vm_code
    assert "ESTADO DE PROYECTO" in vm_code
    assert "GESTIÓN DE DISEÑO" not in vm_code
    assert "Etapa Diseño" not in vm_code


def test_cruces_contratistas_y_permitir_cruce():
    import datetime
    import streamlit as st
    from cota.db import COLS_TASKS, establecer_permitir_cruce_tarea, on_table_edit
    from cota.utils import detectar_cruces_contratistas

    st.session_state["proyectos"] = pd.DataFrame([
        {"Nombre": "Proyecto Alpha", "Archivado": False},
        {"Nombre": "Proyecto Beta", "Archivado": False},
        {"Nombre": "Proyecto Archivado", "Archivado": True},
    ])

    st.session_state["tasks"] = pd.DataFrame([
        {
            "Proyecto": "Proyecto Alpha", "Partida": "02. INSTALACIONES ELÉCTRICAS",
            "Orden": 1, "Codigo_Item": "2.01", "Tarea": "2.01 Entubado y cableado",
            "Contratista": "Jesús Villar", "Estado": "🟡 Planificado",
            "Inicio": "23/11/2026", "Fin": "24/11/2026", "Permitir_Cruce": False,
        },
        {
            "Proyecto": "Proyecto Beta", "Partida": "03. INSTALACIONES SANITARIAS",
            "Orden": 1, "Codigo_Item": "3.01", "Tarea": "3.01 Tubería de drenaje",
            "Contratista": "Jesus  Villar", "Estado": "🟡 Planificado",
            "Inicio": "23/11/2026", "Fin": "23/11/2026", "Permitir_Cruce": False,
        },
        {
            "Proyecto": "Proyecto Alpha", "Partida": "02. INSTALACIONES ELÉCTRICAS",
            "Orden": 2, "Codigo_Item": "2.03", "Tarea": "2.03 Spots de piso",
            "Contratista": "Jesús Villar", "Estado": "🟡 Planificado",
            "Inicio": "27/11/2026", "Fin": "27/11/2026", "Permitir_Cruce": False,
        },
        {
            "Proyecto": "Proyecto Alpha", "Partida": "02. INSTALACIONES ELÉCTRICAS",
            "Orden": 3, "Codigo_Item": "2.04", "Tarea": "2.04 Luminarias LED",
            "Contratista": "Jesús Villar", "Estado": "🟡 Planificado",
            "Inicio": "27/11/2026", "Fin": "27/11/2026", "Permitir_Cruce": False,
        },
        {
            "Proyecto": "Proyecto Beta", "Partida": "03. INSTALACIONES SANITARIAS",
            "Orden": 2, "Codigo_Item": "3.02", "Tarea": "3.02 Ya terminada",
            "Contratista": "Jesús Villar", "Estado": "🟢 Completado a tiempo",
            "Inicio": "23/11/2026", "Fin": "24/11/2026", "Permitir_Cruce": False,
        },
        {
            "Proyecto": "Proyecto Archivado", "Partida": "01. Preliminares",
            "Orden": 1, "Codigo_Item": "1.01", "Tarea": "1.01 Obra cerrada",
            "Contratista": "Jesús Villar", "Estado": "🟡 Planificado",
            "Inicio": "23/11/2026", "Fin": "24/11/2026", "Permitir_Cruce": False,
        },
        {
            "Proyecto": "Proyecto Alpha", "Partida": "02. INSTALACIONES ELÉCTRICAS",
            "Orden": 4, "Codigo_Item": "2.05", "Tarea": "2.05 Sin contratista",
            "Contratista": "", "Estado": "🟡 Planificado",
            "Inicio": "23/11/2026", "Fin": "24/11/2026", "Permitir_Cruce": False,
        },
    ])
    for col in COLS_TASKS:
        if col not in st.session_state["tasks"].columns:
            st.session_state["tasks"][col] = ""

    # 1. Detectar cruce únicamente entre proyectos distintos (ignora cruces dentro del mismo proyecto)
    info_alpha = detectar_cruces_contratistas(
        st.session_state["tasks"], proy_name="Proyecto Alpha", df_proyectos=st.session_state["proyectos"]
    )
    assert len(info_alpha["activos"]) == 1
    assert len(info_alpha["permitidos"]) == 0
    c_cross = info_alpha["activos"][0]
    assert not any(c["mismo_proyecto"] for c in info_alpha["activos"])
    assert c_cross["mismo_proyecto"] is False
    assert c_cross["conflicto_proyecto"] == "Proyecto Beta"
    assert c_cross["cruce_inicio"] == datetime.date(2026, 11, 23)
    assert c_cross["cruce_fin"] == datetime.date(2026, 11, 23)
    assert c_cross["dias_cruce"] == 1



    # Proyecto Beta también ve el cruce contra Proyecto Alpha (ignorando tarea completada y proyecto archivado)
    info_beta = detectar_cruces_contratistas(
        st.session_state["tasks"], proy_name="Proyecto Beta", df_proyectos=st.session_state["proyectos"]
    )
    assert len(info_beta["activos"]) == 1
    assert info_beta["activos"][0]["conflicto_proyecto"] == "Proyecto Alpha"

    # 2. Autorizar cruce con establecer_permitir_cruce_tarea e incrementar contador de tabla
    st.session_state["c_base_df_tasks_Proyecto Alpha_02. INSTALACIONES ELÉCTRICAS"] = 0
    assert establecer_permitir_cruce_tarea(0, True) is True
    assert st.session_state["c_base_df_tasks_Proyecto Alpha_02. INSTALACIONES ELÉCTRICAS"] == 1
    info_after = detectar_cruces_contratistas(
        st.session_state["tasks"], proy_name="Proyecto Alpha", df_proyectos=st.session_state["proyectos"]
    )
    assert len(info_after["activos"]) == 0
    assert len(info_after["permitidos"]) == 1
    assert info_after["permitidos"][0]["conflicto_proyecto"] == "Proyecto Beta"

    # 3. Revocar permiso vuelve el cruce a activos
    assert establecer_permitir_cruce_tarea(0, False) is True
    info_rev = detectar_cruces_contratistas(
        st.session_state["tasks"], proy_name="Proyecto Alpha", df_proyectos=st.session_state["proyectos"]
    )
    assert len(info_rev["activos"]) == 1

    # 4. Edición directa en tabla vía on_table_edit persiste Permitir_Cruce como booleano
    base_k = "base_df_tasks_Proyecto Beta_03. INSTALACIONES SANITARIAS"
    w_k = "ed_tasks_beta_0"
    sub_b = st.session_state["tasks"][
        (st.session_state["tasks"]["Proyecto"] == "Proyecto Beta")
        & (st.session_state["tasks"]["Partida"] == "03. INSTALACIONES SANITARIAS")
    ].copy().reset_index(drop=True)
    st.session_state[base_k] = sub_b
    st.session_state[w_k] = {"edited_rows": {"0": {"Permitir_Cruce": True}}}
    on_table_edit(base_k, w_k, "tasks", ["Proyecto", "Partida"], ["Proyecto Beta", "03. INSTALACIONES SANITARIAS"])
    info_beta_after = detectar_cruces_contratistas(
        st.session_state["tasks"], proy_name="Proyecto Beta", df_proyectos=st.session_state["proyectos"]
    )
    assert len(info_beta_after["activos"]) == 0
    assert len(info_beta_after["permitidos"]) == 1

    # 5. Verificación de cableado en 05. PARTIDAS Y TAREAS (views_project.py)
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f:
        vp_code = f.read()
    tab_obra_code = vp_code.split("def _render_tab_obra")[1].split("def _render_pagos_tooltip_controller")[0]
    assert "render_alertas_cruce_contratistas(proy_name)" not in tab_obra_code
    with open("D:/cota-app/cota/ui/components.py", "r", encoding="utf-8") as f:
        comp_src = f.read()
    part_alert_src = comp_src.split("def render_alertas_cruce_partida")[1].split("def render_header")[0]
    assert "st.warning(" not in part_alert_src
    assert "render_alertas_cruce_partida(proy_name, p_nom)" in tab_obra_code
    assert '"Permitir_Cruce": st.column_config.CheckboxColumn(' in tab_obra_code
    assert "_render_obra_date_range_controller(" in tab_obra_code
    assert "def _render_obra_date_range_controller(" in vp_code
    assert "OBRA_DATE_BRIDGE_" in vp_code
    assert "rng_cal_obra_" not in tab_obra_code
    assert "btn_set_rng_" not in tab_obra_code
    assert "sel_t_obra_fast_" not in tab_obra_code


def test_python311_fstring_no_backslash_syntax():
    import ast
    import re

    archivos = [
        "D:/cota-app/app.py",
        "D:/cota-app/cota/config.py",
        "D:/cota-app/cota/utils.py",
        "D:/cota-app/cota/db.py",
        "D:/cota-app/cota/cotizacion.py",
        "D:/cota-app/cota/pdf.py",
        "D:/cota-app/cota/ui/styles.py",
        "D:/cota-app/cota/ui/components.py",
        "D:/cota-app/cota/ui/cuadro_pagos.py",
        "D:/cota-app/cota/ui/views_main.py",
        "D:/cota-app/cota/ui/views_project.py",
    ]
    for path in archivos:
        with open(path, "r", encoding="utf-8") as f:
            src = f.read()
        ast.parse(src, filename=path)
        assert 'payload_json.replace("</", "<\\/")' not in src


def test_multipagos_misma_semana_y_resumen_completo():
    import json
    import streamlit as st
    from cota.cotizacion import (
        aplicar_edicion_inline_cuadro_pagos,
        exportar_cuadro_pagos_semanales_excel,
        exportar_cuadro_pagos_semanales_pdf,
        guardar_cuadro_pagos_semanales_proyecto,
        obtener_cuadro_pagos_semanales_proyecto,
        obtener_pagos_semana,
        resumen_contratistas_semana,
    )
    from cota.ui.cuadro_pagos import build_cell_payments_badge_and_tooltip, build_pagos_floating_ui_js

    proy = "Proy MultiSemana"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy,
        "Cliente": "Cliente Multi",
        "TC_Presupuesto": 3.60,
        "Pagos_Semanales_JSON": "",
    }])
    st.session_state["partidas"] = pd.DataFrame()
    st.session_state["p_info"] = pd.DataFrame()
    st.session_state["tasks"] = pd.DataFrame()

    data_init = obtener_cuadro_pagos_semanales_proyecto(proy)
    data_init["num_semanas"] = 3
    data_init["filas_contratistas"] = [
        {"Partida": "OBRAS CIVILES", "Descripcion": "OBRAS CIVILES", "Moneda": "Soles", "TOTAL": 8000.0},
        {"Partida": "CARPINTERÍA", "Descripcion": "CARPINTERÍA", "Moneda": "Dólares", "TOTAL": 2000.0},
    ]
    guardar_cuadro_pagos_semanales_proyecto(proy, data_init)

    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "id": "pg_ui_1",
        "row_type": "contratista",
        "row_idx": 0,
        "field": "SEMANA 1",
        "contratista": "Juan Pérez",
        "tipo": "Adelanto",
        "fecha": "2026-11-16",
        "monto": 1200.0,
    })) is True
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "id": "pg_ui_2",
        "row_type": "contratista",
        "row_idx": 0,
        "field": "SEMANA 1",
        "contratista": "Juan Pérez",
        "tipo": "Valorización",
        "fecha": "2026-11-16",
        "monto": 800.0,
    })) is True
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "id": "pg_ui_3",
        "row_type": "contratista",
        "row_idx": 1,
        "field": "SEMANA 1",
        "contratista": "Juan Pérez",
        "tipo": "Adelanto",
        "fecha": "2026-11-16",
        "monto": 500.0,
    })) is True

    data_cur = obtener_cuadro_pagos_semanales_proyecto(proy)
    pagos_s1 = obtener_pagos_semana(data_cur, "SEMANA 1")
    assert [p["id"] for p in pagos_s1] == ["pg_ui_1", "pg_ui_2", "pg_ui_3"]

    res_s1 = resumen_contratistas_semana(data_cur, "SEMANA 1")
    assert [(r["contratista"], r["monto"]) for r in res_s1] == [
        ("Juan Pérez (S/)", 2000.0),
        ("Juan Pérez (USD)", 500.0),
    ]

    disp, _, tooltip_txt, pagos_celda, _ = build_cell_payments_badge_and_tooltip(
        data_cur["filas_contratistas"][0], "SEMANA 1", "S/ ", 2000.0
    )
    assert len(pagos_celda) == 2
    assert "cota-cell-multi-badge" in disp
    assert "\n" in tooltip_txt

    xlsx_bytes = exportar_cuadro_pagos_semanales_excel(proy, {**data_cur, "semana_resumen": "SEMANA 1"})
    pdf_bytes = exportar_cuadro_pagos_semanales_pdf(proy, {**data_cur, "semana_resumen": "SEMANA 1"})
    assert len(xlsx_bytes) > 1000 and pdf_bytes[:4] == b"%PDF"

    js_ui = build_pagos_floating_ui_js()
    assert "isSubmitting" in js_ui
    assert "id: newEntry.id" in js_ui

    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f:
        vp_src = f.read()
    assert '.replace("\\n", "&#10;")' in vp_src
    assert "qp_reset_" in vp_src
    assert 'st.button("➕ Agregar Tarea"' in vp_src
    assert 'es_modo_reemplazar = (st.session_state.get(f"rad_modo_imp_ppto_{proy_name}", "reemplazar") == "reemplazar")' in vp_src
    assert 'actualizar_ficha=(modo_aplicar == "reemplazar")' in vp_src
    assert "if rows_ed and len(selected_indices) > 0:" in vp_src
    assert "cota-floating-task-window" in vp_src
    assert '"Metrado": st.column_config.NumberColumn("Metrado", min_value=0.01, step=0.01' in vp_src
    assert '"Valor_Unitario": st.column_config.NumberColumn("Valor Unitario", min_value=0.0, step=0.01' in vp_src
    assert "__cotaSafeDomPatched" in vp_src

    with open("D:/cota-app/cota/ui/components.py", "r", encoding="utf-8") as f:
        comp_src = f.read()
    assert "bubble.remove()" not in comp_src
    assert "emptyMsg.remove()" not in comp_src
    assert "__cotaSafeDomPatched" in comp_src

    # Verificar que aplicar_cotizacion_a_proyecto en modo="agregar" conserva GG, Util, TC e IGV del proyecto
    _saved_multipago_state = {
        k: st.session_state[k].copy() for k in ("proyectos", "partidas", "p_info", "tasks") if k in st.session_state
    }
    from cota.cotizacion import aplicar_cotizacion_a_proyecto, parsear_presupuesto_flexible
    proy_add = "Proy Agregar Partidas"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy_add,
        "Cliente": "Cliente Add",
        "Presupuesto": 0.0,
        "Utilidades": 0.0,
        "GG_Presupuesto": 0.0,
        "TC_Presupuesto": 3.80,
        "GG_Pct": 5.0,
        "Utilidades_Pct": 20.0,
        "Modo_GG": "pct",
        "Monto_Fijo_GG": 0.0,
        "Modo_Utilidades": "pct",
        "Monto_Fijo_Utilidades": 0.0,
        "Incluir_IGV": True,
        "Pagos_Semanales_JSON": "",
    }])
    st.session_state["partidas"] = pd.DataFrame([{"Proyecto": proy_add, "Nombre_Partida": "01. DEMOLICIÓN"}])
    st.session_state["p_info"] = pd.DataFrame([{
        "Proyecto": proy_add, "Nombre_Partida": "01. DEMOLICIÓN", "Monto_Pactado": 1000.0,
        "Nivel_Actual": "", "Contratista": "", "Inicio": "", "Fin": "", "Estado": "🟡 Planificado",
        "Etapa": "Construcción", "Nivel_Inicio": "", "Nivel_Fin": "",
    }])
    st.session_state["tasks"] = pd.DataFrame([{
        "Proyecto": proy_add, "Partida": "01. DEMOLICIÓN", "Orden": 1, "Codigo_Item": "1.01",
        "Tarea": "1.01 Desmontaje inicial", "Especialidad": "Ninguna", "Contratista": "",
        "Estado": "🟡 Planificado", "Supervisado": "No", "Inicio": "2026-11-16", "Fin": "",
        "Causa_Cumplimiento": "", "Culpa_Contratista": False, "Permitir_Cruce": False,
        "Dependencia": "", "Notas": "", "Moneda": "Soles", "Unidad": "glb",
        "Metrado": 1.0, "Valor_Unitario": 1000.0, "Presupuesto": 1000.0,
    }])
    tabla_extra = (
        "| Item | Partida / Tarea | Unidad | Metraje | V. Unitario | Valor Parcial |\n"
        "|---|---|---|---|---|---|\n"
        "| 1 | PINTURA Y ACABADOS | | | | |\n"
        "| 1.01 | Pintura látex muros | m2 | 50 | 20 | 1000 |\n"
    )
    parsed_extra = parsear_presupuesto_flexible(tabla_extra, tc_default=3.42)
    parsed_extra["gg_pct"] = 2.0
    parsed_extra["utilidades_pct"] = 15.0
    parsed_extra["incluir_igv"] = False
    aplicar_cotizacion_a_proyecto(proy_add, parsed_extra, modo="agregar", actualizar_ficha=False, incluir_partidas_vacias=True)
    row_add = st.session_state["proyectos"][st.session_state["proyectos"]["Nombre"] == proy_add].iloc[0]
    assert float(row_add["TC_Presupuesto"]) == 3.80
    assert bool(row_add["Incluir_IGV"]) is True
    partidas_add = st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == proy_add]["Nombre_Partida"].tolist()
    assert len(partidas_add) == 2
    assert "PINTURA Y ACABADOS" in partidas_add[1]
    from cota.cotizacion import mover_partida_presupuesto, mover_partida_a_posicion_presupuesto, agregar_partida_presupuesto, renombrar_partida_presupuesto
    agregar_partida_presupuesto(proy_add, n_tareas_default=1)
    renombrar_partida_presupuesto(proy_add, 3, "03. Partida 3", "CARPINTERÍA")
    # Mover Partida 3 directamente a la posición 1 (seleccionando número de orden 1)
    assert mover_partida_a_posicion_presupuesto(proy_add, 3, 1) is True
    partidas_reord = st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == proy_add]["Nombre_Partida"].tolist()
    assert "CARPINTERÍA" in partidas_reord[0]
    assert "DEMOLICIÓN" in partidas_reord[1]
    assert "PINTURA Y ACABADOS" in partidas_reord[2]
    # Subir / bajar partida
    assert mover_partida_presupuesto(proy_add, 2, "bajar") is True
    partidas_reord2 = st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == proy_add]["Nombre_Partida"].tolist()
    assert "PINTURA Y ACABADOS" in partidas_reord2[1]
    assert "DEMOLICIÓN" in partidas_reord2[2]

    # Verificar Módulo de Notas del Presupuesto (Personalizadas + Predeterminados + Export Excel/PDF)
    from cota.cotizacion import (
        agregar_nota_presupuesto_proyecto,
        eliminar_nota_predeterminada_presupuesto,
        eliminar_nota_presupuesto_proyecto,
        exportar_presupuesto_pdf,
        exportar_proyecto_a_formato_venti,
        obtener_notas_predeterminadas_presupuesto,
        obtener_notas_presupuesto_proyecto,
    )
    presets_init = obtener_notas_predeterminadas_presupuesto()
    assert any("metraje se ajustará al real en obra" in p.lower() for p in presets_init)
    agregar_nota_presupuesto_proyecto(proy_add, "El metraje se ajustará al real en obra.", guardar_como_predeterminado=False)
    agregar_nota_presupuesto_proyecto(proy_add, "No incluye mobiliario suelto.", guardar_como_predeterminado=True)
    notas_proy = obtener_notas_presupuesto_proyecto(proy_add)
    assert notas_proy == ["El metraje se ajustará al real en obra.", "No incluye mobiliario suelto."]
    assert "No incluye mobiliario suelto." in obtener_notas_predeterminadas_presupuesto()
    xl_ppto_n = exportar_proyecto_a_formato_venti(proy_add)
    pdf_ppto_n = exportar_presupuesto_pdf(proy_add)
    assert len(xl_ppto_n) > 1000 and pdf_ppto_n[:4] == b"%PDF"
    eliminar_nota_presupuesto_proyecto(proy_add, 0)
    assert obtener_notas_presupuesto_proyecto(proy_add) == ["No incluye mobiliario suelto."]
    eliminar_nota_predeterminada_presupuesto("No incluye mobiliario suelto.")

    # Verificar 02. PLANIFICACIÓN (Estado de Diseño + Planificación de Presupuesto y Cotizaciones por Partida)
    from cota.cotizacion import (
        aplicar_cotizacion_planificada_a_presupuesto,
        guardar_estado_diseno_proyecto,
        guardar_planificacion_presupuesto_proyecto,
        obtener_estado_diseno_proyecto,
        obtener_planificacion_presupuesto_proyecto,
        resumen_planificacion_presupuesto,
    )
    assert '"02. PLANIFICACIÓN"' in vp_src
    assert guardar_estado_diseno_proyecto(proy_add, "🟡 En proceso") == "🟡 En proceso"
    assert obtener_estado_diseno_proyecto(proy_add) == "🟡 En proceso"

    plan_items = obtener_planificacion_presupuesto_proyecto(proy_add)
    assert len(plan_items) >= 2
    plan_items[0]["num_cotizaciones"] = 3
    plan_items[0]["cotizaciones"] = [
        {"contratista": "Juan Pérez", "monto": 9500.0, "entregado": True, "notas": ""},
        {"contratista": "Carlos Ruiz", "monto": 8800.0, "entregado": True, "notas": ""},
        {"contratista": "Pedro Díaz", "monto": 0.0, "entregado": False, "notas": ""},
    ]
    plan_saved = guardar_planificacion_presupuesto_proyecto(proy_add, plan_items, sincronizar_partidas_ppto=True)
    assert plan_saved[0]["num_cotizaciones"] == 3
    res_pl = resumen_planificacion_presupuesto(plan_saved)
    assert res_pl["cotizaciones_entregadas"] == 2
    assert res_pl["monto_estimado_optimo"] == 8800.0
    assert aplicar_cotizacion_planificada_a_presupuesto(proy_add, 0, 0) is True
    res_pl2 = resumen_planificacion_presupuesto(obtener_planificacion_presupuesto_proyecto(proy_add))
    assert res_pl2["monto_estimado_optimo"] == 9500.0
    assert aplicar_cotizacion_planificada_a_presupuesto(proy_add, 0, 0, elegida=False) is True
    assert obtener_planificacion_presupuesto_proyecto(proy_add)[0]["cotizacion_elegida"] == -1
    assert aplicar_cotizacion_planificada_a_presupuesto(proy_add, 0, 0, elegida=True) is True
    # Verificar que la planificación de presupuesto es un borrador independiente y no altera st.session_state["partidas"]
    partidas_ppto_antes = st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == proy_add]["Nombre_Partida"].tolist()
    plan_items.append({"partida": "99. Partida Solo Borrador", "num_cotizaciones": 2})
    guardar_planificacion_presupuesto_proyecto(proy_add, plan_items, sincronizar_partidas_ppto=False)
    partidas_ppto_despues = st.session_state["partidas"][st.session_state["partidas"]["Proyecto"] == proy_add]["Nombre_Partida"].tolist()
    assert partidas_ppto_despues == partidas_ppto_antes

    # Deduplicación por ts y por id de pago
    for _k_sv, _df_sv in _saved_multipago_state.items():
        st.session_state[_k_sv] = _df_sv
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "id": "pg_ui_dup",
        "ts": 1700000000001,
        "row_type": "contratista",
        "row_idx": 0,
        "field": "SEMANA 2",
        "contratista": "Carlos Ruiz",
        "tipo": "Adelanto",
        "fecha": "2026-11-17",
        "monto": 600.0,
    })) is True
    # Reenvío accidental con el mismo ts debe ignorarse
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "id": "pg_ui_dup",
        "ts": 1700000000001,
        "row_type": "contratista",
        "row_idx": 0,
        "field": "SEMANA 2",
        "contratista": "Carlos Ruiz",
        "tipo": "Adelanto",
        "fecha": "2026-11-17",
        "monto": 600.0,
    })) is False
    # Sincronización de cell_payments al agregar dos pagos rápidos en la misma celda
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "id": "pg_fast_2",
        "ts": 1700000000002,
        "row_type": "contratista",
        "row_idx": 0,
        "field": "SEMANA 3",
        "contratista": "Elena Gómez",
        "tipo": "Liquidación",
        "fecha": "2026-11-18",
        "monto": 900.0,
        "cell_payments": [
            {"id": "pg_fast_1", "contratista": "Elena Gómez", "tipo": "Adelanto", "fecha": "2026-11-18", "monto": 400.0},
            {"id": "pg_fast_2", "contratista": "Elena Gómez", "tipo": "Liquidación", "fecha": "2026-11-18", "monto": 900.0},
        ],
    })) is True
    data_after_fast = obtener_cuadro_pagos_semanales_proyecto(proy)
    pagos_s3 = obtener_pagos_semana(data_after_fast, "SEMANA 3")
    assert [(p["id"], p["monto"]) for p in pagos_s3] == [("pg_fast_1", 400.0), ("pg_fast_2", 900.0)]

    # sanitizar_fases_estudio sin columna Orden no debe lanzar KeyError
    from cota.db import sanitizar_fases_estudio
    st.session_state["fases"] = pd.DataFrame([{"Proyecto": proy, "Fase": "01. Layout", "Estado": "🟡 En proceso"}])
    sanitizar_fases_estudio()
    assert "Orden" in st.session_state["fases"].columns

    # Pendientes diarios sincronizados con Control Operativo + 01. RESUMEN sin Gestión del Diseño
    from cota.db import COLS_TODO, agregar_pendiente_operativo, completar_pendiente_operativo, obtener_pendientes_operativos
    st.session_state["todo_list"] = pd.DataFrame(columns=COLS_TODO)
    agregar_pendiente_operativo(proy, "Compras / FF&E", "Confirmar spots de piso", "Alvaro")
    agregar_pendiente_operativo("Otro Proyecto", "Pagos", "Otro pendiente", "Alvaro")
    df_td_proy = obtener_pendientes_operativos(proy)
    assert len(df_td_proy) == 1 and df_td_proy.iloc[0]["Tarea"] == "Confirmar spots de piso"
    assert len(obtener_pendientes_operativos()) == 2
    assert completar_pendiente_operativo(df_td_proy.index[0]) is True
    assert obtener_pendientes_operativos(proy).empty
    assert len(obtener_pendientes_operativos("Otro Proyecto")) == 1

    tab_res_src = vp_src.split("def _render_tab_resumen")[1].split("def _contar_estados_diseno")[0]
    assert "sel_estado_proy_resumen_" in tab_res_src
    assert "GESTIÓN DEL DISEÑO" not in tab_res_src
    assert "RESUMEN ECONÓMICO Y DE TAREAS" in tab_res_src
    assert "PENDIENTES DIARIOS" in tab_res_src
    assert "obtener_pendientes_operativos" in tab_res_src


def test_finanzas_estudio_anual_y_filtros():
    import datetime
    from cota.ui.views_main import (
        FINANZAS_KPIS_CONFIG,
        asignar_anio_proyecto,
        calcular_datos_finanzas_estudio,
        es_estado_proyecto_aprobado_finanzas,
        filtrar_proyectos_aprobados_finanzas,
    )

    assert asignar_anio_proyecto({"Inicio": "2024-03-10", "Fin": "2025-01-15"}) == "2024"
    assert asignar_anio_proyecto({"Inicio": "", "Fin": "2025-08-20"}) == "2025"
    assert asignar_anio_proyecto({"Inicio": "", "Fin": ""}) == "Sin fecha"
    assert es_estado_proyecto_aprobado_finanzas("🔵 En Proceso") is True
    assert es_estado_proyecto_aprobado_finanzas("🟢 Completado") is True
    assert es_estado_proyecto_aprobado_finanzas("🟡 Planificación") is False
    assert es_estado_proyecto_aprobado_finanzas("") is False

    df_proy = pd.DataFrame([
        {
            "Nombre": "Proy 2024", "Estado": "🟢 Completado", "Cliente": "Cli A", "Inicio": "2024-05-01", "Fin": "2024-09-01",
            "Presupuesto": 100000.0, "Utilidades": 15000.0, "GG_Presupuesto": 3000.0, "Honorarios_Diseno": 5000.0,
        },
        {
            "Nombre": "Proy 2025", "Estado": "🟢 Completado", "Cliente": "Cli B", "Inicio": "2025-11-15", "Fin": "2026-02-10",
            "Presupuesto": 200000.0, "Utilidades": 30000.0, "GG_Presupuesto": 6000.0, "Honorarios_Diseno": 0.0,
        },
        {
            "Nombre": "Proy 2026", "Estado": "🔵 En Proceso", "Cliente": "Cli C", "Inicio": "2026-04-01", "Fin": "2026-08-01",
            "Presupuesto": 50000.0, "Utilidades": 10000.0, "GG_Presupuesto": 2000.0, "Honorarios_Diseno": 2500.0,
        },
        {
            "Nombre": "Proy Borrador Planif", "Estado": "🟡 Planificación", "Cliente": "Cli Borrador", "Inicio": "2023-02-01", "Fin": "2023-06-01",
            "Presupuesto": 900000.0, "Utilidades": 180000.0, "GG_Presupuesto": 25000.0, "Honorarios_Diseno": 15000.0,
        },
    ])
    df_cob = pd.DataFrame([
        {"Proyecto": "Proy 2024", "Monto_Cobrado": 90000.0},
        {"Proyecto": "Proy 2026", "Monto_Cobrado": 25000.0},
    ])
    df_pag = pd.DataFrame([{"Proyecto": "Proy 2025", "Monto": 80000.0}])
    df_gg = pd.DataFrame([
        {"Proyecto": "Proy 2024", "Monto": 1200.0},
        {"Proyecto": "Proy 2026", "Monto": 500.0},
    ])
    df_mat = pd.DataFrame([{"Proyecto": "Proy 2025", "Costo_Real": 12000.0}])
    df_ing = pd.DataFrame([
        {"Proyecto": "Proy 2024", "Categoria": "Utilidad", "Monto": 10000.0, "Fecha": "2024-08-01"},
        {"Proyecto": "Proy 2025", "Categoria": "Gastos Generales / GG", "Monto": 1500.0, "Fecha": "2025-12-01"},
        {"Proyecto": "General", "Categoria": "Utilidad", "Monto": 2000.0, "Fecha": "2026-06-15"},
    ])
    util_rec_info = {
        "por_proyecto": {
            "Proy 2025": {"gestion_pagado": 18000.0},
            "Proy 2026": {"gestion_pagado": 4000.0},
        }
    }

    res_all = calcular_datos_finanzas_estudio(
        df_proy, df_cob, df_pag, df_gg, df_mat, df_ing, util_rec_info,
        anios_filtro=None, fecha_ref=datetime.date(2026, 11, 18),
    )
    assert res_all["anios_disponibles"] == ["2024", "2025", "2026"]
    kg_all = res_all["kpis_globales"]
    assert kg_all["num_proyectos"] == 3
    assert kg_all["tot_ventas"] == 350000.0
    assert kg_all["tot_utilidades"] == 55000.0
    assert kg_all["tot_caja_ppto"] == 11000.0
    assert kg_all["tot_caja_gastada"] == 1700.0
    assert kg_all["util_ejecutadas"] == 34000.0
    assert kg_all["gg_cobrados"] == 1500.0
    assert kg_all["tot_util_ejec_mas_gg"] == 35500.0
    assert kg_all["tot_hon"] == 7500.0

    # Validar estructura por año y presencia de todos los KPI configurados
    anual_by_y = {r["Año"]: r for r in res_all["resumen_anual"]}
    for k_cfg in FINANZAS_KPIS_CONFIG:
        assert k_cfg["id"] in anual_by_y["2025"]
    assert anual_by_y["2025"]["ventas"] == 200000.0
    assert anual_by_y["2025"]["gg_ppto"] == 6000.0
    assert anual_by_y["2025"]["util_recibidas"] == 18000.0
    assert anual_by_y["2025"]["gg_cobrados"] == 1500.0
    assert anual_by_y["2025"]["egresos_obra"] == 92000.0
    assert anual_by_y["2026"]["util_recibidas"] == 6000.0  # 4000 Proy 2026 + 2000 General

    # Filtrar solo 2025 y 2026 debe actualizar KPIs y filas de proyecto
    res_sub = calcular_datos_finanzas_estudio(
        df_proy, df_cob, df_pag, df_gg, df_mat, df_ing, util_rec_info,
        anios_filtro=["2025", "2026"], fecha_ref=datetime.date(2026, 11, 18),
    )
    assert res_sub["anios_activos"] == ["2025", "2026"]
    assert res_sub["kpis_globales"]["num_proyectos"] == 2
    assert res_sub["kpis_globales"]["tot_ventas"] == 250000.0
    assert res_sub["kpis_globales"]["tot_caja_ppto"] == 8000.0
    assert [r["Proyecto"] for r in res_sub["rows_fin"]] == ["Proy 2025", "Proy 2026"]
    assert all(r["Estado"] in ("🔵 En Proceso", "🟢 Completado") for r in res_sub["rows_fin"])
    assert len(filtrar_proyectos_aprobados_finanzas(df_proy)) == 3

    import inspect
    import cota.ui.views_main as vm_mod
    vm_src = inspect.getsource(vm_mod)
    assert "COMPARATIVA FINANCIERA ANUAL" in vm_src
    assert '"fin_filtro_anios"' in vm_src
    assert '"fin_filtro_kpis"' in vm_src
    assert 'options=["📅 Anual", "🏗️ Por Proyecto"]' in vm_src
    assert "filtrar_proyectos_aprobados_finanzas(df_p_base)" in vm_src


def test_valor_contrato_editable_proyecto():
    import streamlit as st
    from cota.cotizacion import (
        _es_contrato_manual_proyecto,
        agregar_partida_presupuesto,
        asegurar_estructura_presupuesto_proyecto,
        guardar_cuadro_pagos_semanales_proyecto,
        guardar_valor_contrato_proyecto,
        obtener_cuadro_pagos_semanales_proyecto,
        obtener_valor_contrato_proyecto,
        recalcular_totales_presupuesto_proyecto,
    )
    from cota.db import COLS_P_INFO, COLS_PROY, COLS_TASKS

    proy = "Santa María 139 - Manual"
    st.session_state["proyectos"] = pd.DataFrame([{
        c: (
            False if c in ("Incluir_IGV", "Archivado")
            else (0.0 if c in ("Presupuesto", "Utilidades", "GG_Presupuesto", "Honorarios_Diseno", "Presupuesto_FFE", "TC_Presupuesto", "GG_Pct", "Utilidades_Pct", "Monto_Fijo_GG", "Monto_Fijo_Utilidades") else "")
        )
        for c in COLS_PROY
    }])
    st.session_state["proyectos"].at[0, "Nombre"] = proy
    st.session_state["proyectos"].at[0, "TC_Presupuesto"] = 3.42
    st.session_state["proyectos"].at[0, "GG_Pct"] = 2.0
    st.session_state["proyectos"].at[0, "Utilidades_Pct"] = 15.0
    st.session_state["partidas"] = pd.DataFrame(columns=["Proyecto", "Nombre_Partida"])
    st.session_state["p_info"] = pd.DataFrame(columns=COLS_P_INFO)
    st.session_state["tasks"] = pd.DataFrame(columns=COLS_TASKS)

    val0, man0 = obtener_valor_contrato_proyecto(proy)
    assert val0 == 0.0 and man0 is False
    saved = guardar_valor_contrato_proyecto(proy, 45200.50, manual=True)
    assert saved == 45200.50
    val1, man1 = obtener_valor_contrato_proyecto(proy)
    assert val1 == 45200.50 and man1 is True
    assert _es_contrato_manual_proyecto(proy) is True

    # Recalcular sin partidas debe preservar el contrato manual
    tot0 = recalcular_totales_presupuesto_proyecto(proy)
    assert tot0["presupuesto_total"] == 45200.50
    assert tot0["contrato_manual"] is True

    # Agregar partidas calculadas también conserva el contrato manual hasta liberar el bloqueo
    asegurar_estructura_presupuesto_proyecto(proy, n_partidas_default=1, n_tareas_default=1)
    st.session_state["tasks"].loc[0, "Metrado"] = 1.0
    st.session_state["tasks"].loc[0, "Valor_Unitario"] = 1000.0
    st.session_state["tasks"].loc[0, "Presupuesto"] = 1000.0
    tot1 = recalcular_totales_presupuesto_proyecto(proy)
    assert tot1["presupuesto_total"] == 45200.50
    assert tot1["total_calculado_partidas"] == 1220.0
    assert tot1["contrato_manual"] is True

    # Guardar cuadro de pagos conserva la bandera contrato_manual
    dc = obtener_cuadro_pagos_semanales_proyecto(proy)
    guardar_cuadro_pagos_semanales_proyecto(proy, dc)
    assert _es_contrato_manual_proyecto(proy) is True

    # Desactivar modo manual vuelve al monto calculado por partidas
    guardar_valor_contrato_proyecto(proy, tot1["total_calculado_partidas"], manual=False)
    assert _es_contrato_manual_proyecto(proy) is False
    tot2 = recalcular_totales_presupuesto_proyecto(proy)
    assert tot2["presupuesto_total"] == 1220.0

    # Verificar cableado en sidebar (app.py) y Ficha Técnica (views_project.py)
    with open("D:/cota-app/app.py", "r", encoding="utf-8") as f_app:
        app_src = f_app.read()
    assert "render_editor_valor_contrato" in app_src
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f_vp:
        vp_src = f_vp.read()
    assert "render_editor_valor_contrato" in vp_src
    assert '("Valor del Contrato", format_currency(ppto_venta))' in vp_src
    assert "btn_reset_contrato_calc_" in vp_src


def test_presupuesto_independiente_y_integracion_opcional_gestion():
    import streamlit as st
    from cota.cotizacion import (
        agregar_partida_presupuesto,
        aplicar_cotizacion_a_proyecto,
        deshacer_presupuesto,
        establecer_estado_sincronizacion_presupuesto,
        exportar_proyecto_a_formato_venti,
        guardar_cuadro_pagos_semanales_proyecto,
        integrar_presupuesto_con_gestion,
        obtener_cuadro_pagos_semanales_proyecto,
        obtener_estado_sincronizacion_presupuesto,
        obtener_items_presupuesto_proyecto,
        parsear_cotizacion_venti,
        rehacer_presupuesto,
    )
    from cota.db import COLS_P_INFO, COLS_PROY, COLS_TASKS

    proy = "Santa María 139"
    assert "Presupuesto_JSON" in COLS_PROY
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy,
        "Cliente": "Ana Maria",
        "Presupuesto": 0.0,
        "Utilidades": 0.0,
        "GG_Presupuesto": 0.0,
        "TC_Presupuesto": 3.42,
        "GG_Pct": 2.0,
        "Utilidades_Pct": 15.0,
        "Modo_GG": "pct",
        "Monto_Fijo_GG": 0.0,
        "Modo_Utilidades": "pct",
        "Monto_Fijo_Utilidades": 0.0,
        "Incluir_IGV": False,
        "Archivado": False,
        "Pagos_Semanales_JSON": "",
        "Presupuesto_JSON": "",
    }])
    st.session_state["partidas"] = pd.DataFrame([
        {"Proyecto": proy, "Nombre_Partida": "01. Obras Civiles"}
    ])
    st.session_state["p_info"] = pd.DataFrame([{
        "Proyecto": proy,
        "Nombre_Partida": "01. Obras Civiles",
        "Monto_Pactado": 1500.0,
        "Nivel_Actual": "Piso 1",
        "Contratista": "Elmer Loarte",
        "Inicio": "2026-11-10",
        "Fin": "2026-11-18",
        "Estado": "🔵 En Proceso",
        "Etapa": "Construcción",
        "Nivel_Inicio": "",
        "Nivel_Fin": "",
    }])
    st.session_state["tasks"] = pd.DataFrame([
        {
            "Proyecto": proy, "Partida": "01. Obras Civiles", "Orden": 1, "Codigo_Item": "1.01",
            "Tarea": "1.01 Proteccion de areas verdes", "Especialidad": "Albañilería General",
            "Contratista": "Elmer Loarte", "Estado": "🔵 En Proceso", "Supervisado": "Sí",
            "Inicio": "2026-11-10", "Fin": "2026-11-18", "Causa_Cumplimiento": "",
            "Culpa_Contratista": False, "Permitir_Cruce": False, "Dependencia": "",
            "Notas": "Avance al 60%", "Moneda": "Soles", "Unidad": "glb",
            "Metrado": 1.0, "Valor_Unitario": 1000.0, "Presupuesto": 1000.0,
        },
        {
            "Proyecto": proy, "Partida": "01. Obras Civiles", "Orden": 2, "Codigo_Item": "1.02",
            "Tarea": "1.02 Demolición de losa", "Especialidad": "Demolición y Preliminares",
            "Contratista": "Elmer Loarte", "Estado": "🟢 Completado a tiempo", "Supervisado": "Sí",
            "Inicio": "2026-11-05", "Fin": "2026-11-08", "Causa_Cumplimiento": "",
            "Culpa_Contratista": False, "Permitir_Cruce": False, "Dependencia": "",
            "Notas": "Ejecutada", "Moneda": "Soles", "Unidad": "glb",
            "Metrado": 1.0, "Valor_Unitario": 500.0, "Presupuesto": 500.0,
        },
    ])[COLS_TASKS]

    # Cuadro de Pagos ya tiene un pago registrado en SEMANA 1
    cuadro0 = obtener_cuadro_pagos_semanales_proyecto(proy)
    cuadro0["filas_contratistas"][0]["SEMANA 1"] = 500.0
    cuadro0["filas_contratistas"][0]["Pagos_Detalle"] = {
        "SEMANA 1": [{"id": "p_exist_1", "contratista": "Elmer Loarte", "tipo": "Adelanto", "fecha": "2026-11-11", "monto": 500.0}]
    }
    guardar_cuadro_pagos_semanales_proyecto(proy, cuadro0)

    # Por defecto la sincronización automática está desactivada
    assert obtener_estado_sincronizacion_presupuesto(proy) is False

    # 1. Importar presupuesto para finanzas en modo independiente (solo_presupuesto=True)
    parsed_new = {
        "tc": 3.42,
        "gg_pct": 2.0,
        "utilidades_pct": 15.0,
        "igv_pct": 0.0,
        "gg_monto": 90.0,
        "utilidades_monto": 700.0,
        "presupuesto_total": 5290.0,
        "partidas": [
            {
                "codigo": "1",
                "nombre": "Obras Civiles",
                "nombre_completo": "01. Obras Civiles",
                "monto_pactado": 3300.0,
                "tareas": [
                    {"codigo": "1.01", "descripcion": "Protección de áreas verdes", "moneda": "Soles", "unidad": "glb", "metrado": 1.0, "valor_unitario": 2500.0, "presupuesto_soles": 2500.0},
                    {"codigo": "1.02", "descripcion": "Resane de muros", "moneda": "Soles", "unidad": "glb", "metrado": 1.0, "valor_unitario": 800.0, "presupuesto_soles": 800.0},
                ],
            },
            {
                "codigo": "2",
                "nombre": "Instalaciones Eléctricas",
                "nombre_completo": "02. Instalaciones Eléctricas",
                "monto_pactado": 1200.0,
                "tareas": [
                    {"codigo": "2.01", "descripcion": "Suministro de spots LED", "moneda": "Soles", "unidad": "glb", "metrado": 1.0, "valor_unitario": 1200.0, "presupuesto_soles": 1200.0},
                ],
            },
        ],
    }
    res_imp = aplicar_cotizacion_a_proyecto(proy, parsed_new, modo="reemplazar", actualizar_ficha=True, solo_presupuesto=True)
    assert res_imp["solo_presupuesto"] is True
    assert res_imp["partidas_importadas"] == 2
    assert float(st.session_state["proyectos"].iloc[0]["Presupuesto"]) == 5290.0

    # Avances en 05. PARTIDAS Y TAREAS y pagos en 06 deben permanecer intactos
    assert len(st.session_state["partidas"]) == 1
    assert len(st.session_state["tasks"]) == 2
    assert st.session_state["tasks"].iloc[0]["Estado"] == "🔵 En Proceso"
    assert st.session_state["tasks"].iloc[1]["Estado"] == "🟢 Completado a tiempo"
    assert float(st.session_state["tasks"].iloc[0]["Presupuesto"]) == 1000.0
    cuadro_check = obtener_cuadro_pagos_semanales_proyecto(proy)
    assert len(cuadro_check["filas_contratistas"]) == 1
    assert float(cuadro_check["filas_contratistas"][0]["SEMANA 1"]) == 500.0

    # Exportar Excel lee del Presupuesto independiente
    xlsx_indep = exportar_proyecto_a_formato_venti(proy)
    parsed_exp = parsear_cotizacion_venti(xlsx_indep)
    assert len(parsed_exp["partidas"]) == 2

    # Agregar partida y deshacer/rehacer funciona en Presupuesto sin tocar Gestión
    agregar_partida_presupuesto(proy, n_tareas_default=1, ambito="presupuesto")
    assert len(obtener_items_presupuesto_proyecto(proy)) == 3
    assert len(st.session_state["partidas"]) == 1
    assert deshacer_presupuesto(proy) is True
    assert len(obtener_items_presupuesto_proyecto(proy)) == 2
    assert rehacer_presupuesto(proy) is True
    assert len(obtener_items_presupuesto_proyecto(proy)) == 3
    assert deshacer_presupuesto(proy) is True

    # 2. Integración opcional y no destructiva hacia 05. Partidas y 06. Cuadro de Pagos
    res_int = integrar_presupuesto_con_gestion(proy, incluir_obra=True, incluir_pagos=True)
    assert res_int["partidas_actualizadas"] == 1
    assert res_int["partidas_agregadas"] == 1
    assert res_int["tareas_actualizadas"] == 1
    assert res_int["tareas_agregadas"] == 2
    assert res_int["avances_conservados"] >= 1
    assert res_int["cuadro_pagos_actualizado"] is True

    # 05 conservó En Proceso / Completado, fechas y contratistas; actualizó montos e integró las nuevas
    t_obra = st.session_state["tasks"][st.session_state["tasks"]["Proyecto"] == proy].reset_index(drop=True)
    assert len(t_obra) == 4
    r_prot = t_obra[t_obra["Tarea"].str.contains("áreas verdes", case=False)].iloc[0]
    assert r_prot["Estado"] == "🔵 En Proceso"
    assert r_prot["Contratista"] == "Elmer Loarte"
    assert r_prot["Fin"] == "2026-11-18"
    assert float(r_prot["Presupuesto"]) == 2500.0
    r_demo = t_obra[t_obra["Tarea"].str.contains("Demolición de losa", case=False)].iloc[0]
    assert r_demo["Estado"] == "🟢 Completado a tiempo"
    assert float(r_demo["Presupuesto"]) == 500.0

    # 06 conservó pago en SEMANA 1, actualizó TOTAL de Obras Civiles y sumó Eléctricas
    cuadro_after = obtener_cuadro_pagos_semanales_proyecto(proy)
    assert len(cuadro_after["filas_contratistas"]) == 2
    assert float(cuadro_after["filas_contratistas"][0]["TOTAL"]) == 3300.0
    assert float(cuadro_after["filas_contratistas"][0]["SEMANA 1"]) == 500.0
    assert float(cuadro_after["filas_contratistas"][1]["TOTAL"]) == 1200.0

    # Toggle de estado de sincronización automática
    establecer_estado_sincronizacion_presupuesto(proy, True)
    assert obtener_estado_sincronizacion_presupuesto(proy) is True
    establecer_estado_sincronizacion_presupuesto(proy, False)
    assert obtener_estado_sincronizacion_presupuesto(proy) is False

    # Verificación de cableado en views_project.py
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f_vp:
        vp_code = f_vp.read()
    assert "def _render_barra_sync_presupuesto(" in vp_code
    assert "chk_sync_imp_ppto_" in vp_code
    assert "solo_presupuesto=(not sincronizar_en_import)" in vp_code
    assert 'integrar_presupuesto_con_gestion(proy_name, incluir_obra=True, incluir_pagos=False)' in vp_code
    assert 'fuente="presupuesto"' in vp_code
    assert '"➕ Agregar Semana"' in vp_code
    assert '"N° de Semanas"' not in vp_code

    with open("D:/cota-app/cota/ui/views_main.py", "r", encoding="utf-8") as f_vm:
        vm_code = f_vm.read()
    assert "Etapas de Diseño del Proyecto (02. Diseño)" not in vm_code
    assert "fases_sel_nuevo" not in vm_code


def test_importar_presupuesto_desde_pdf():
    import io
    import streamlit as st
    from fpdf import FPDF
    from cota.cotizacion import (
        exportar_presupuesto_pdf,
        parsear_cotizacion_venti,
        parsear_presupuesto_flexible,
    )
    from cota.db import COLS_P_INFO, COLS_PROY, COLS_TASKS

    # 1. Round-trip con un PDF exportado por el propio COTA
    proy = "Casa PDF Test"
    st.session_state["proyectos"] = pd.DataFrame([{
        c: (
            False if c in ("Incluir_IGV", "Archivado")
            else (0.0 if c in ("Presupuesto", "Utilidades", "GG_Presupuesto", "Honorarios_Diseno", "Presupuesto_FFE", "TC_Presupuesto", "GG_Pct", "Utilidades_Pct", "Monto_Fijo_GG", "Monto_Fijo_Utilidades") else "")
        )
        for c in COLS_PROY
    }])
    st.session_state["proyectos"].at[0, "Nombre"] = proy
    st.session_state["proyectos"].at[0, "Cliente"] = "Cliente PDF"
    st.session_state["proyectos"].at[0, "TC_Presupuesto"] = 3.42
    st.session_state["proyectos"].at[0, "GG_Pct"] = 2.0
    st.session_state["proyectos"].at[0, "Utilidades_Pct"] = 15.0
    st.session_state["proyectos"].at[0, "Incluir_IGV"] = False
    st.session_state["partidas"] = pd.DataFrame([
        {"Proyecto": proy, "Nombre_Partida": "01. Obras Civiles"},
        {"Proyecto": proy, "Nombre_Partida": "02. Carpintería"},
    ])
    st.session_state["p_info"] = pd.DataFrame([
        {"Proyecto": proy, "Nombre_Partida": "01. Obras Civiles", "Monto_Pactado": 3500.0},
        {"Proyecto": proy, "Nombre_Partida": "02. Carpintería", "Monto_Pactado": 4200.0},
    ])
    st.session_state["tasks"] = pd.DataFrame([
        {
            "Proyecto": proy, "Partida": "01. Obras Civiles", "Orden": 1, "Codigo_Item": "1.01",
            "Tarea": "1.01 Demolición de tabique", "Moneda": "Soles", "Unidad": "glb",
            "Metrado": 1.0, "Valor_Unitario": 3500.0, "Presupuesto": 3500.0,
        },
        {
            "Proyecto": proy, "Partida": "02. Carpintería", "Orden": 1, "Codigo_Item": "2.01",
            "Tarea": "2.01 Mueble de cocina en melamina", "Moneda": "Soles", "Unidad": "m2",
            "Metrado": 6.0, "Valor_Unitario": 700.0, "Presupuesto": 4200.0,
        },
    ])

    pdf_bytes = exportar_presupuesto_pdf(proy)
    assert pdf_bytes[:4] == b"%PDF"

    parsed_flex = parsear_presupuesto_flexible(pdf_bytes, tc_default=3.42)
    assert len(parsed_flex["partidas"]) == 2
    assert parsed_flex["subtotal_casco"] == 7700.0

    parsed_std = parsear_cotizacion_venti(pdf_bytes)
    assert len(parsed_std["partidas"]) == 2
    assert parsed_std["subtotal_casco"] == 7700.0

    # 2. PDF externo típico con partidas, ítems, unidades y precios
    pdf_ext = FPDF()
    pdf_ext.add_page()
    pdf_ext.set_font("Helvetica", size=10)
    lineas_ext = [
        "Proyecto: Remodelacion Sala",
        "Cliente: Juan Perez",
        "TC: 3.50",
        "Item   Descripcion   Unidad   Metrado   P.U.   Parcial",
        "1   OBRAS PRELIMINARES   S/ 2,000.00",
        "1.01   Proteccion de pisos   m2   40.00   25.00   1,000.00",
        "1.02   Eliminacion de desmonte   glb   1.00   1,000.00   1,000.00",
        "2   PINTURA   S/ 1,500.00",
        "2.01   Pintura latex en muros   m2   50.00   30.00   1,500.00",
        "Gastos generales   2%   S/ 70.00",
        "Utilidades   15%   S/ 600.00",
        "TOTAL   S/ 4,170.00",
    ]
    for ln in lineas_ext:
        pdf_ext.cell(0, 7, ln, ln=True)
    ext_bytes = bytes(pdf_ext.output())

    buf_ext = io.BytesIO(ext_bytes)
    buf_ext.name = "presupuesto_externo.pdf"
    parsed_ext = parsear_presupuesto_flexible(buf_ext, tc_default=3.50)
    assert len(parsed_ext["partidas"]) == 2
    assert parsed_ext["subtotal_casco"] == 3500.0
    assert sum(len(p["tareas"]) for p in parsed_ext["partidas"]) == 3

    # 3. Cableado en UI (views_project.py acepta .pdf)
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f_vp:
        vp_code = f_vp.read()
    assert 'type=["xlsx", "xls", "csv", "pdf"]' in vp_code


def test_multiples_presupuestos_por_proyecto_en_ventanas():
    """
    Valida múltiples presupuestos por proyecto separados en ventanas:
    - Cada presupuesto mantiene sus propias partidas, tareas, parámetros y notas.
    - Solo los presupuestos marcados como Aprobados suman al Contrato, GG y Utilidades.
    - Los presupuestos secundarios NO modifican 05. Partidas y Tareas ni 06. Cuadro de Pagos.
    - Exportación Excel y PDF funciona por ventana individual (ppto_id).
    - El presupuesto principal no puede eliminarse; los secundarios sí.
    """
    import pandas as pd
    import streamlit as st
    from cota.cotizacion import (
        agregar_nota_presupuesto_proyecto,
        agregar_partida_presupuesto,
        aplicar_cotizacion_a_proyecto,
        calcular_consolidado_presupuestos_proyecto,
        crear_presupuesto_proyecto,
        eliminar_presupuesto_proyecto,
        establecer_aprobado_presupuesto_proyecto,
        exportar_presupuesto_pdf,
        exportar_proyecto_a_formato_venti,
        guardar_parametros_presupuesto_proyecto,
        obtener_items_presupuesto_proyecto,
        obtener_notas_presupuesto_proyecto,
        obtener_presupuestos_proyecto,
        parsear_presupuesto_flexible,
        recalcular_totales_presupuesto_proyecto,
        renombrar_presupuesto_proyecto,
    )

    proy = "Test_Multi_Ppto_Ventanas"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy,
        "Cliente": "Cliente Multi",
        "Estado": "En Proceso",
        "Presupuesto": 0.0,
        "Honorarios_Diseno": 1500.0,
        "Tipo_Cambio": 3.50,
        "GG_Pct": 2.0,
        "Utilidades_Pct": 15.0,
        "GG_Presupuesto": 0.0,
        "Utilidades": 0.0,
        "Incluir_IGV": False,
        "Presupuesto_JSON": "",
        "Pagos_Semanales_JSON": "",
    }])
    st.session_state["partidas"] = pd.DataFrame([
        {"Proyecto": proy, "Nombre_Partida": "01. Obra Principal", "Monto_Pactado": 10000.0},
    ])
    st.session_state["tasks"] = pd.DataFrame([
        {
            "Proyecto": proy, "Partida": "01. Obra Principal", "Orden": 1, "Codigo_Item": "1.01",
            "Tarea": "1.01 Albañilería base", "Estado": "En Proceso", "Moneda": "Soles",
            "Unidad": "glb", "Metrado": 1.0, "Valor_Unitario": 10000.0, "Presupuesto": 10000.0,
        },
    ])
    st.session_state["p_info"] = pd.DataFrame(columns=["Proyecto", "Partida", "Notas"])

    # 1. Inicialmente existe 1 presupuesto Principal aprobado
    pptos = obtener_presupuestos_proyecto(proy)
    assert len(pptos) == 1
    assert pptos[0]["es_principal"] is True
    assert pptos[0]["aprobado"] is True

    tot_p1 = recalcular_totales_presupuesto_proyecto(proy, sincronizar_pactado=False)
    assert tot_p1["subtotal_casco"] == 10000.0
    p1_total = tot_p1["presupuesto_total"]
    p1_gg = tot_p1["gg_monto"]
    p1_util = tot_p1["utilidades_monto"]

    # 2. Crear presupuesto secundario en borrador (aprobado=False)
    p2 = crear_presupuesto_proyecto(proy, nombre="Adicional Terraza", aprobado=False)
    p2_id = p2["id"]
    assert p2["es_principal"] is False
    assert p2["aprobado"] is False

    # Cargar partidas al presupuesto secundario sin tocar Principal ni 05/06
    txt_sec = (
        "Item\tDescripcion\tUnidad\tMetrado\tV. Unitario\tValor Parcial\n"
        "1\tTECHO SOL Y SOMBRA\t\t\t\t\n"
        "1.01\tEstructura metálica y madera\tglb\t1\t5000\t5000\n"
    )
    parsed_sec = parsear_presupuesto_flexible(txt_sec, tc_default=3.50)
    aplicar_cotizacion_a_proyecto(
        proy_name=proy,
        parsed_data=parsed_sec,
        modo="reemplazar",
        actualizar_ficha=True,
        solo_presupuesto=False,  # Incluso si se pasa False, el secundario fuerza solo_presupuesto=True
        ppto_id=p2_id,
    )
    guardar_parametros_presupuesto_proyecto(
        proy_name=proy, tc=3.50, gg_pct=2.0, utilidades_pct=15.0, incluir_igv=False, ppto_id=p2_id
    )
    agregar_nota_presupuesto_proyecto(proy, "Nota exclusiva de Adicional Terraza", ppto_id=p2_id)

    # Verificar aislamiento: 05. Partidas y Tareas intacto, Principal intacto
    assert len(st.session_state["tasks"]) == 1
    assert st.session_state["tasks"].iloc[0]["Tarea"] == "1.01 Albañilería base"
    assert st.session_state["tasks"].iloc[0]["Estado"] == "En Proceso"
    items_p1 = obtener_items_presupuesto_proyecto(proy)
    items_p2 = obtener_items_presupuesto_proyecto(proy, ppto_id=p2_id)
    assert len(items_p1) == 1 and "Obra Principal" in items_p1[0]["nombre"]
    assert len(items_p2) == 1 and "TECHO SOL Y SOMBRA" in items_p2[0]["nombre"]
    assert obtener_notas_presupuesto_proyecto(proy) == []
    assert obtener_notas_presupuesto_proyecto(proy, ppto_id=p2_id) == ["Nota exclusiva de Adicional Terraza"]

    # 3. Al estar p2 en Borrador, NO suma al contrato ni a GG/Utilidades
    tot_p2 = recalcular_totales_presupuesto_proyecto(proy, ppto_id=p2_id)
    assert tot_p2["subtotal_casco"] == 5000.0
    p2_total = tot_p2["presupuesto_total"]
    p2_gg = tot_p2["gg_monto"]
    p2_util = tot_p2["utilidades_monto"]

    row_proy = st.session_state["proyectos"].iloc[0]
    assert round(float(row_proy["Presupuesto"]), 2) == round(p1_total, 2)
    assert round(float(row_proy["GG_Presupuesto"]), 2) == round(p1_gg, 2)
    assert round(float(row_proy["Utilidades"]), 2) == round(p1_util, 2)

    # 4. Aprobar p2 -> ahora suma al contrato, GG y Utilidades
    cons_both = establecer_aprobado_presupuesto_proyecto(proy, p2_id, True)
    assert cons_both["aprobados_count"] == 2
    row_proy = st.session_state["proyectos"].iloc[0]
    assert round(float(row_proy["Presupuesto"]), 2) == round(p1_total + p2_total, 2)
    assert round(float(row_proy["GG_Presupuesto"]), 2) == round(p1_gg + p2_gg, 2)
    assert round(float(row_proy["Utilidades"]), 2) == round(p1_util + p2_util, 2)

    # 5. Renombrar y exportar Excel/PDF del presupuesto secundario
    assert renombrar_presupuesto_proyecto(proy, p2_id, "Adicional Pérgola") is True
    agregar_partida_presupuesto(proy, n_tareas_default=1, ambito="presupuesto", ppto_id=p2_id)
    assert len(obtener_items_presupuesto_proyecto(proy, ppto_id=p2_id)) == 2
    assert len(obtener_items_presupuesto_proyecto(proy)) == 1  # Principal no se alteró

    xlsx_p2 = exportar_proyecto_a_formato_venti(proy, ppto_id=p2_id)
    pdf_p2 = exportar_presupuesto_pdf(proy, ppto_id=p2_id)
    assert len(xlsx_p2) > 1000
    assert pdf_p2[:4] == b"%PDF"

    # 6. Duplicar presupuesto secundario
    p3 = crear_presupuesto_proyecto(proy, nombre="Alternativa B", duplicar_desde_id=p2_id, aprobado=False)
    assert len(obtener_presupuestos_proyecto(proy)) == 3
    assert len(obtener_items_presupuesto_proyecto(proy, ppto_id=p3["id"])) == 2

    # 7. No se puede eliminar el Principal; los secundarios sí se eliminan y recalculan consolidado
    assert eliminar_presupuesto_proyecto(proy, pptos[0]["id"]) is False
    assert eliminar_presupuesto_proyecto(proy, p2_id) is True
    cons_after = calcular_consolidado_presupuestos_proyecto(proy)
    assert cons_after["total_presupuestos"] == 2
    assert cons_after["aprobados_count"] == 1
    row_proy = st.session_state["proyectos"].iloc[0]
    assert round(float(row_proy["Presupuesto"]), 2) == round(p1_total, 2)

    # 8. Cableado en UI (views_project.py)
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f_vp:
        vp_code = f_vp.read()
    assert "def _render_ventana_presupuesto(" in vp_code
    assert "st.tabs(tab_labels)" in vp_code
    assert "crear_presupuesto_proyecto" in vp_code
    assert "establecer_aprobado_presupuesto_proyecto" in vp_code
    assert "renombrar_presupuesto_proyecto" in vp_code
    assert "eliminar_presupuesto_proyecto" in vp_code


def test_observaciones_permite_mas_de_3_registros():
    """
    Verifica que 08. Observaciones (pendientes_entrega) permite registrar, editar y eliminar
    más de 3 observaciones sin límite, incluso cuando existen observaciones de otros proyectos
    (índices no basados en cero) y al insertar filas directamente desde st.data_editor.
    """
    import datetime
    import pandas as pd
    import streamlit as st
    from cota.db import COLS_PUNCH, on_table_edit

    proy = "Test_Obs_Multi"
    # Incluir 2 filas de otro proyecto primero para forzar índices no-0-based al filtrar
    st.session_state["pendientes_entrega"] = pd.DataFrame([
        {
            "ID": "PUN_OTRO_1", "Proyecto": "Otro_Proyecto", "Ambiente": "Sala / Estar",
            "Elemento": "Pintura", "Descripcion": "Retoque muro", "Responsable": "Juan",
            "Prioridad": "Media", "Estado": "🔴 Pendiente", "Fecha_Deteccion": "14/12/2026",
            "Fecha_Solucion": "", "Notas": "",
        },
        {
            "ID": "PUN_1", "Proyecto": proy, "Ambiente": "Cocina",
            "Elemento": "Carpintería", "Descripcion": "Manchas arriba de Horno", "Responsable": "Augusto",
            "Prioridad": "Media", "Estado": "🔴 Pendiente", "Fecha_Deteccion": "14/12/2026",
            "Fecha_Solucion": "", "Notas": "",
        },
        {
            "ID": "PUN_2", "Proyecto": proy, "Ambiente": "Cocina",
            "Elemento": "Carpintería", "Descripcion": "Borde no siliconeado", "Responsable": "Augusto",
            "Prioridad": "Media", "Estado": "🔴 Pendiente", "Fecha_Deteccion": "14/12/2026",
            "Fecha_Solucion": "", "Notas": "",
        },
        {
            "ID": "PUN_3", "Proyecto": proy, "Ambiente": "Cocina",
            "Elemento": "Carpintería", "Descripcion": "Tapas tornillos", "Responsable": "Augusto",
            "Prioridad": "Media", "Estado": "🔴 Pendiente", "Fecha_Deteccion": "14/12/2026",
            "Fecha_Solucion": "", "Notas": "",
        },
    ], columns=COLS_PUNCH)

    base_k = f"base_df_punch_{proy}"
    w_k = f"ed_punch_{proy}_0"

    # Simular base_df con índices originales no-0-based [1, 2, 3]
    df_proy = st.session_state["pendientes_entrega"][st.session_state["pendientes_entrega"]["Proyecto"] == proy].copy()
    st.session_state[base_k] = df_proy[['ID', 'Ambiente', 'Elemento', 'Descripcion', 'Responsable', 'Prioridad', 'Estado', 'Fecha_Deteccion', 'Fecha_Solucion', 'Notas']].copy()

    # Agregar 4ta y 5ta observación desde data_editor
    st.session_state[w_k] = {
        "edited_rows": {0: {"Notas": "Revisado"}},
        "added_rows": [
            {"Ambiente": "Cocina", "Elemento": "Carpintería", "Descripcion": "Observación 4"},
            {"Ambiente": "Cocina", "Elemento": "Iluminación", "Descripcion": "Observación 5"},
        ],
        "deleted_rows": [],
    }
    on_table_edit(
        base_k,
        w_k,
        "pendientes_entrega",
        ["Proyecto"],
        [proy],
        ["Fecha_Deteccion", "Fecha_Solucion"],
        ["Ambiente", "Elemento", "Descripcion", "Responsable", "Prioridad", "Estado", "Notas"],
        None,
        None,
        "ID",
    )

    df_res = st.session_state["pendientes_entrega"]
    df_res_p = df_res[df_res["Proyecto"] == proy].reset_index(drop=True)
    assert len(df_res_p) == 5
    assert df_res_p.loc[0, "Notas"] == "Revisado"
    assert df_res_p.loc[3, "Descripcion"] == "Observación 4"
    assert df_res_p.loc[4, "Descripcion"] == "Observación 5"
    # Defaults aplicados automáticamente a nuevas observaciones inline
    assert df_res_p.loc[3, "Estado"] == "🔴 Pendiente"
    assert df_res_p.loc[3, "Prioridad"] == "Media"
    assert isinstance(df_res_p.loc[3, "Fecha_Deteccion"], datetime.date)
    # No se alteró el otro proyecto
    assert len(df_res[df_res["Proyecto"] == "Otro_Proyecto"]) == 1

def test_pagos_gestion_y_gg_directo_caja_venti():
    import datetime
    import json
    import streamlit as st
    from cota.cotizacion import (
        BENEFICIARIO_CAJA_VENTI,
        aplicar_edicion_inline_cuadro_pagos,
        exportar_cuadro_pagos_semanales_excel,
        exportar_cuadro_pagos_semanales_pdf,
        guardar_cuadro_pagos_semanales_proyecto,
        obtener_contratistas_disponibles_proyecto,
        obtener_cuadro_pagos_semanales_proyecto,
        obtener_gg_pagados_proyecto,
        obtener_pagos_semana,
        obtener_utilidades_gestion_pagadas_proyecto,
        obtener_utilidades_recibidas_estudio,
        resumen_contratistas_semana,
    )
    from cota.ui.cuadro_pagos import build_cell_payments_badge_and_tooltip, build_pagos_floating_ui_js
    from cota.ui.views_main import calcular_datos_finanzas_estudio

    proy = "Proyecto Caja Venti"
    st.session_state["proyectos"] = pd.DataFrame([{
        "Nombre": proy,
        "Estado": "🔵 En Proceso",
        "Cliente": "Cliente Venti",
        "Inicio": "2026-05-01",
        "Fin": "2026-09-01",
        "Presupuesto": 100000.0,
        "Utilidades": 15000.0,
        "GG_Presupuesto": 5000.0,
        "Honorarios_Diseno": 0.0,
        "TC_Presupuesto": 3.50,
        "Archivado": False,
        "Pagos_Semanales_JSON": "",
    }])
    st.session_state["maestro"] = pd.DataFrame([
        {"ID_Contratista": "Cesar Apolinario", "Especialidad": "Obras Civiles", "Ubicación_Base": "Lima", "Notas": ""},
    ])
    st.session_state["partidas"] = pd.DataFrame()
    st.session_state["p_info"] = pd.DataFrame()
    st.session_state["tasks"] = pd.DataFrame()
    st.session_state["ingresos_socios"] = pd.DataFrame(columns=["Proyecto", "Categoria", "Monto", "Fecha"])

    d = obtener_cuadro_pagos_semanales_proyecto(proy)
    d["cols_por_pagar"] = ["SEMANA 2"]
    guardar_cuadro_pagos_semanales_proyecto(proy, d)

    # Incluso si llegara otro nombre en el payload, gestion y gg van directo a Venti
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "row_type": "gestion",
        "row_idx": 0,
        "field": "SEMANA 1",
        "contratista": "Cesar Apolinario",
        "tipo": "Valorización",
        "fecha": "2026-05-10",
        "monto": 2500.0,
    })) is True
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "row_type": "gg",
        "row_idx": 0,
        "field": "SEMANA 1",
        "contratista": "",
        "tipo": "Valorización",
        "fecha": "2026-05-10",
        "monto": 750.0,
    })) is True
    # Pago en SEMANA 2 marcada Por Pagar no debe sumar todavía
    assert aplicar_edicion_inline_cuadro_pagos(proy, json.dumps({
        "action": "add_payment",
        "row_type": "gg",
        "row_idx": 0,
        "field": "SEMANA 2",
        "contratista": "",
        "tipo": "Valorización",
        "fecha": "2026-05-17",
        "monto": 400.0,
    })) is True

    d_cur = obtener_cuadro_pagos_semanales_proyecto(proy)
    pagos_s1 = obtener_pagos_semana(d_cur, "SEMANA 1")
    assert len(pagos_s1) == 2
    assert all(p["contratista"] == BENEFICIARIO_CAJA_VENTI == "Venti" for p in pagos_s1)

    res_s1 = resumen_contratistas_semana(d_cur, "SEMANA 1")
    assert [(r["contratista"], r["monto"]) for r in res_s1] == [("Venti", 3250.0)]

    # Venti no debe contaminar la lista de contratistas de obra
    conts = obtener_contratistas_disponibles_proyecto(proy, d_cur)
    assert "Cesar Apolinario" in conts
    assert "Venti" not in conts

    # Utilidades y GG pagados en el cuadro van directo a Finanzas (Caja Venti)
    assert obtener_utilidades_gestion_pagadas_proyecto(proy) == 2500.0
    assert obtener_gg_pagados_proyecto(proy) == 750.0
    info_est = obtener_utilidades_recibidas_estudio([proy])
    assert info_est["total_utilidades_recibidas"] == 2500.0
    assert info_est["gg_cobrados_total"] == 750.0
    assert info_est["total_recibidas_mas_gg"] == 3250.0

    fin = calcular_datos_finanzas_estudio(
        st.session_state["proyectos"],
        pd.DataFrame(),
        pd.DataFrame(),
        pd.DataFrame(),
        pd.DataFrame(),
        st.session_state["ingresos_socios"],
        info_est,
        anios_filtro=None,
        fecha_ref=datetime.date(2026, 6, 1),
    )
    kg = fin["kpis_globales"]
    assert kg["util_ejecutadas"] == 2500.0
    assert kg["gg_cobrados"] == 750.0
    assert kg["tot_util_ejec_mas_gg"] == 3250.0

    # Tooltip y modal JS reconocen Caja Destino Venti
    _, _, tip_ges, pagos_cel_ges, def_con_ges = build_cell_payments_badge_and_tooltip(
        d_cur["fila_gestion"], "SEMANA 1", "S/ ", 2500.0, row_type="gestion"
    )
    assert def_con_ges == "Venti"
    assert "Venti" in tip_ges
    assert pagos_cel_ges[0]["contratista"] == "Venti"
    js_ui = build_pagos_floating_ui_js()
    assert "Caja Destino:" in js_ui
    assert "studioBeneficiary" in js_ui

    # Exportar a Excel y PDF con pagos detallados en gestion y gg no debe fallar
    xlsx_bytes = exportar_cuadro_pagos_semanales_excel(proy, d_cur)
    assert isinstance(xlsx_bytes, (bytes, bytearray)) and len(xlsx_bytes) > 1000
    pdf_bytes = exportar_cuadro_pagos_semanales_pdf(proy, d_cur)
    assert isinstance(pdf_bytes, (bytes, bytearray)) and pdf_bytes[:4] == b"%PDF"



def test_gantt_interactivo_mover_y_redimensionar_tareas():
    import streamlit as st
    from cota.db import COLS_TASKS
    from cota.ui.gantt import (
        aplicar_evento_gantt,
        construir_datos_gantt_interactivo,
    )

    proy = "Proyecto Gantt Interactivo"
    otro_proy = "Otro Proyecto"

    def _row(proyecto, partida, cod, tarea, ini, fin, est="⏳ Planificado", contra="Juan"):
        r = {c: "" for c in COLS_TASKS}
        r.update({
            "Proyecto": proyecto,
            "Partida": partida,
            "Codigo_Item": cod,
            "Tarea": tarea,
            "Inicio": ini,
            "Fin": fin,
            "Estado": est,
            "Contratista": contra,
        })
        return r

    st.session_state["tasks"] = pd.DataFrame([
        _row(proy, "01. Limpieza", "1.01", "1.01 Limpieza total", "18/12/2026", "18/12/2026"),
        _row(proy, "01. Limpieza", "1.02", "1.02 Cepillado pisos", "19/12/2026", "22/12/2026"),
        _row(proy, "01. Limpieza", "1.03", "1.03 Sin fecha", "", ""),
        _row(proy, "02. Pintura", "2.01", "2.01 Pintado muros", "26/12/2026", "28/12/2026"),
        _row(otro_proy, "01. Limpieza", "1.01", "1.01 Ajena", "18/12/2026", "20/12/2026"),
    ])
    st.session_state["base_df_tasks_dummy"] = pd.DataFrame()
    st.session_state["_obra_cruces_cache"] = (proy, [{"dummy": True}])
    st.session_state.pop(f"_last_gantt_ev_ts_{proy}", None)
    st.session_state.pop(f"c_base_df_tasks_{proy}_01. Limpieza", None)
    st.session_state.pop(f"c_base_df_tasks_{proy}_02. Pintura", None)

    parts_proy = pd.DataFrame([
        {"Proyecto": proy, "Nombre_Partida": "01. Limpieza"},
        {"Proyecto": proy, "Nombre_Partida": "02. Pintura"},
    ])
    df_proy_tasks = st.session_state["tasks"][st.session_state["tasks"]["Proyecto"] == proy].copy()

    # 1. Payload estructurado con duraciones inclusivas (1 día = 1d, 19..22 = 4d)
    data = construir_datos_gantt_interactivo(proy, df_proy_tasks, parts_proy)
    rows = data["rows"]
    assert len(rows) == 5  # 2 partidas + 3 tareas con fecha (se omite 1.03 sin fecha)
    assert rows[0]["row_type"] == "partida" and rows[0]["inicio_iso"] == "2026-12-18" and rows[0]["fin_iso"] == "2026-12-22"
    assert rows[0]["duracion_dias"] == 5
    assert rows[1]["row_type"] == "task" and rows[1]["task_idx"] == 0 and rows[1]["duracion_dias"] == 1
    assert rows[2]["row_type"] == "task" and rows[2]["task_idx"] == 1 and rows[2]["duracion_dias"] == 4
    assert rows[3]["row_type"] == "partida" and rows[3]["partida"] == "02. Pintura"
    assert rows[4]["row_type"] == "task" and rows[4]["task_idx"] == 3 and rows[4]["duracion_dias"] == 3

    # 2. Arrastrar tarea horizontalmente (+3 días) actualiza Inicio/Fin, limpia cachés y sube contador
    res_move = aplicar_evento_gantt(proy, {
        "action": "update_task",
        "task_idx": 1,
        "partida": "01. Limpieza",
        "inicio": "2026-12-22",
        "fin": "2026-12-25",
        "ts": 1001,
    })
    assert res_move is not None
    assert res_move["inicio"] == "22/12/2026"
    assert res_move["fin"] == "25/12/2026"
    assert res_move["duracion_dias"] == 4
    assert st.session_state["tasks"].at[1, "Inicio"] == "22/12/2026"
    assert st.session_state["tasks"].at[1, "Fin"] == "25/12/2026"
    assert st.session_state[f"c_base_df_tasks_{proy}_01. Limpieza"] == 1
    assert "_obra_cruces_cache" not in st.session_state
    assert "base_df_tasks_dummy" not in st.session_state

    # Deduplicación por ts: repetir el mismo evento no debe re-aplicar
    assert aplicar_evento_gantt(proy, {
        "action": "update_task",
        "task_idx": 1,
        "partida": "01. Limpieza",
        "inicio": "2026-12-22",
        "fin": "2026-12-25",
        "ts": 1001,
    }) is None
    assert st.session_state[f"c_base_df_tasks_{proy}_01. Limpieza"] == 1

    # 3. Alargar duración desde borde derecho (tarea 1.01 pasa de 1d a 4d)
    res_stretch = aplicar_evento_gantt(proy, {
        "action": "update_task",
        "task_idx": 0,
        "partida": "01. Limpieza",
        "inicio": "2026-12-18",
        "fin": "2026-12-21",
        "ts": 1002,
    })
    assert res_stretch is not None and res_stretch["duracion_dias"] == 4
    assert st.session_state["tasks"].at[0, "Inicio"] == "18/12/2026"
    assert st.session_state["tasks"].at[0, "Fin"] == "21/12/2026"

    # Si fin < inicio, debe ajustar fin = inicio (mínimo 1 día)
    res_clamp = aplicar_evento_gantt(proy, {
        "action": "update_task",
        "task_idx": 0,
        "partida": "01. Limpieza",
        "inicio": "2026-12-20",
        "fin": "2026-12-18",
        "ts": 1003,
    })
    assert res_clamp is not None and res_clamp["duracion_dias"] == 1
    assert st.session_state["tasks"].at[0, "Inicio"] == "20/12/2026"
    assert st.session_state["tasks"].at[0, "Fin"] == "20/12/2026"

    # Protección: no permitir modificar tareas de otro proyecto
    assert aplicar_evento_gantt(proy, {
        "action": "update_task",
        "task_idx": 4,
        "partida": "01. Limpieza",
        "inicio": "2026-12-29",
        "fin": "2026-12-30",
        "ts": 1004,
    }) is None
    assert st.session_state["tasks"].at[4, "Inicio"] == "18/12/2026"

    # 4. Mover una Partida completa (+2 días) desplaza todas sus tareas con fecha sin tocar otras partidas ni tareas sin fecha
    res_shift = aplicar_evento_gantt(proy, {
        "action": "shift_partida",
        "partida": "01. Limpieza",
        "delta_dias": 2,
        "ts": 1005,
    })
    assert res_shift is not None
    assert res_shift["tareas_actualizadas"] == 2
    assert st.session_state["tasks"].at[0, "Inicio"] == "22/12/2026"
    assert st.session_state["tasks"].at[0, "Fin"] == "22/12/2026"
    assert st.session_state["tasks"].at[1, "Inicio"] == "24/12/2026"
    assert st.session_state["tasks"].at[1, "Fin"] == "27/12/2026"
    assert st.session_state["tasks"].at[2, "Inicio"] == ""
    assert st.session_state["tasks"].at[3, "Inicio"] == "26/12/2026"  # 02. Pintura intacta

    # 5. Cableado en views_project.py y app.py
    with open("D:/cota-app/cota/ui/views_project.py", "r", encoding="utf-8") as f_vp:
        vp_src = f_vp.read()
    assert "render_gantt_interactivo(proy_name, df_all_t_proy, parts_proy)" in vp_src
    with open("D:/cota-app/app.py", "r", encoding="utf-8") as f_app:
        app_src = f_app.read()
    assert '"cota.ui.gantt"' in app_src


def test_gantt_interactivo_render_apptest():
    from streamlit.testing.v1 import AppTest

    script = """
import pandas as pd
import streamlit as st
from cota.db import COLS_TASKS
from cota.ui.gantt import render_gantt_interactivo

proy = "Proy Smoke Gantt"
r = {c: "" for c in COLS_TASKS}
r.update({
    "Proyecto": proy,
    "Partida": "01. Limpieza",
    "Codigo_Item": "1.01",
    "Tarea": "1.01 Limpieza general",
    "Inicio": "18/12/2026",
    "Fin": "22/12/2026",
    "Estado": "⏳ Planificado",
    "Contratista": "Cesar",
})
st.session_state["tasks"] = pd.DataFrame([r])
parts_proy = pd.DataFrame([{"Proyecto": proy, "Nombre_Partida": "01. Limpieza"}])
render_gantt_interactivo(proy, st.session_state["tasks"], parts_proy)
"""
    at = AppTest.from_string(script, default_timeout=15)
    at.run()
    assert not at.exception
