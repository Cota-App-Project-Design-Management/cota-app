"""
COTA APP - Sistema de Estilos Visuales (Warm Architectural Atelier · v2.1)
Paleta: Blanco Hueso (#F7F4EF), Piedra Travertino (#EFECE6), Rojo Arcilla (#C85A32), Carbón Cálido (#262320).
"""


def _hex_to_rgb_tuple(hex_color: str) -> tuple[int, int, int] | None:
    s = str(hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return None


def _darken_hex(hex_color: str, factor: float = 0.84) -> str:
    rgb = _hex_to_rgb_tuple(hex_color)
    if not rgb:
        return "#A94622"
    r, g, b = (max(0, min(255, int(c * factor))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def get_app_css(brand_color: str = None) -> str:
    """Retorna el bloque CSS completo con la identidad cálida y fluida para arquitectos y diseñadores."""
    primary = "#C85A32"
    if brand_color and _hex_to_rgb_tuple(brand_color):
        primary = "#" + str(brand_color).strip().lstrip("#").upper()
    primary_hover = _darken_hex(primary, 0.84) if primary != "#C85A32" else "#A94622"
    rgb = _hex_to_rgb_tuple(primary) or (200, 90, 50)
    primary_soft = f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, 0.10)"
    primary_softer = f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, 0.05)"
    primary_border = f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, 0.30)"
    primary_shadow = f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, 0.20)"
    primary_shadow_hover = f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, 0.28)"

    css_template = """
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600;700&display=swap');

        :root {
            --bg-bone: #F7F4EF;
            --bg-stone: #EFECE6;
            --bg-card: #FAF8F5;
            --bg-elevated: #FCFBF8;
            --bg-white: #FFFFFF;
            --card-bg: #FFFFFF;
            --border-color: #DFD9CE;
            --border-subtle: #EAE5DC;
            --clay-primary: __PRIMARY__;
            --clay-hover: __PRIMARY_HOVER__;
            --clay-soft: __PRIMARY_SOFT__;
            --clay-softer: __PRIMARY_SOFTER__;
            --clay-border: __PRIMARY_BORDER__;
            --clay-shadow: __PRIMARY_SHADOW__;
            --clay-shadow-hover: __PRIMARY_SHADOW_HOVER__;
            --text-charcoal: #262320;
            --text-taupe: #6E665E;
            --text-muted: #8C8277;
            --border-sand: #DFD9CE;
            --status-ok: #4A7C59;
            --status-ok-soft: rgba(74, 124, 89, 0.10);
            --status-warn: #D98A2B;
            --status-warn-soft: rgba(217, 138, 43, 0.11);
            --status-err: #C93B2B;
            --status-err-soft: rgba(201, 59, 43, 0.10);
            --shadow-xs: 0 1px 2px rgba(38, 35, 32, 0.04);
            --shadow-sm: 0 2px 8px rgba(38, 35, 32, 0.04), 0 1px 2px rgba(38, 35, 32, 0.03);
            --shadow-md: 0 6px 20px rgba(38, 35, 32, 0.06), 0 2px 6px rgba(38, 35, 32, 0.03);
            --shadow-lg: 0 14px 36px rgba(38, 35, 32, 0.10), 0 4px 12px rgba(38, 35, 32, 0.04);
            --radius-sm: 7px;
            --radius-md: 10px;
            --radius-lg: 14px;
            --ease-fluid: cubic-bezier(0.22, 1, 0.36, 1);
        }

        @keyframes cotaFadeUp {
            from { opacity: 0; transform: translateY(4px); }
            to { opacity: 1; transform: translateY(0); }
        }

        @keyframes cotaPulseDot {
            0%, 100% { box-shadow: 0 0 0 0 rgba(200, 90, 50, 0.45); }
            50% { box-shadow: 0 0 0 5px rgba(200, 90, 50, 0); }
        }

        /* 1. FONDOS GENERALES, CHROME LIMPIO Y TIPOGRAFÍA BASE */
        html, body, [class*="css"], .stApp {
            background-color: var(--bg-bone) !important;
            color: var(--text-charcoal) !important;
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
            -webkit-font-smoothing: antialiased;
            -moz-osx-font-smoothing: grayscale;
        }

        header[data-testid="stHeader"] {
            background: rgba(247, 244, 239, 0.84) !important;
            backdrop-filter: blur(10px) !important;
            -webkit-backdrop-filter: blur(10px) !important;
            border-bottom: 1px solid rgba(223, 217, 206, 0.55) !important;
        }

        .main .block-container {
            padding-top: 1.45rem !important;
            padding-bottom: 2.5rem !important;
            max-width: 1480px;
        }

        h1, h2, h3, h4, h5, h6 {
            color: var(--text-charcoal) !important;
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            font-weight: 700 !important;
            letter-spacing: -0.02em;
        }

        p, label, span, div {
            color: var(--text-charcoal);
        }

        /* Scrollbars refinados Warm Atelier */
        ::-webkit-scrollbar {
            width: 7px;
            height: 7px;
        }
        ::-webkit-scrollbar-track {
            background: transparent;
        }
        ::-webkit-scrollbar-thumb {
            background: #D5CEC2;
            border-radius: 999px;
        }
        ::-webkit-scrollbar-thumb:hover {
            background: #B8AEA0;
        }

        /* 2. SIDEBAR (PIEDRA CALIZA CÁLIDA) */
        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #F2EFE9 0%, #ECE8E0 100%) !important;
            border-right: 1px solid var(--border-sand) !important;
        }

        section[data-testid="stSidebar"] > div:first-child {
            padding-top: 1.1rem !important;
        }

        section[data-testid="stSidebar"] .stMarkdown h2 {
            color: var(--clay-primary) !important;
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            letter-spacing: 0.04em;
            font-weight: 700 !important;
        }

        .cota-sidebar-status {
            background: var(--bg-white);
            border: 1px solid var(--border-sand);
            border-radius: var(--radius-md);
            padding: 10px 12px;
            margin-bottom: 10px;
            font-size: 11.5px;
            box-shadow: var(--shadow-xs);
        }

        .cota-pulse-dot {
            display: inline-block;
            width: 8px;
            height: 8px;
            border-radius: 50%;
            margin-right: 6px;
            vertical-align: middle;
        }

        .cota-pulse-dot.pending {
            background-color: var(--clay-primary);
            animation: cotaPulseDot 2s infinite;
        }

        .cota-pulse-dot.synced {
            background-color: var(--status-ok);
        }

        /* 3. ENCABEZADO CORPORATIVO DEL ESTUDIO */
        .header-container {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 20px;
            background: linear-gradient(135deg, #FFFFFF 0%, #FCF9F4 100%);
            border: 1px solid var(--border-sand);
            border-left: 5px solid var(--clay-primary);
            border-radius: var(--radius-lg);
            padding: 12px 24px;
            min-height: 76px;
            margin-bottom: 18px;
            box-shadow: var(--shadow-md);
            transition: box-shadow 0.25s var(--ease-fluid);
        }

        .header-left {
            display: flex;
            align-items: center;
            gap: 20px;
            min-width: 0;
        }

        .header-logo {
            height: 54px;
            max-height: 56px;
            flex-shrink: 0;
            display: block;
            mix-blend-mode: multiply;
            width: auto;
            object-fit: contain;
        }

        .header-divider {
            width: 1.5px;
            min-height: 40px;
            flex-shrink: 0;
            height: 38px;
            background: linear-gradient(180deg, transparent, var(--border-sand), transparent);
        }

        .header-title-box {
            display: flex;
            flex-direction: column;
            justify-content: center;
            min-width: 0;
        }

        .header-title {
            font-size: 22px !important;
            font-weight: 800 !important;
            color: var(--text-charcoal) !important;
            margin: 0 !important;
            padding: 0 !important;
            line-height: 1.18 !important;
            letter-spacing: -0.015em !important;
        }

        .header-subtitle {
            font-family: 'JetBrains Mono', monospace !important;
            font-size: 10.5px !important;
            font-weight: 600 !important;
            color: var(--text-taupe) !important;
            letter-spacing: 0.14em !important;
            text-transform: uppercase;
            margin-top: 3px;
        }

        .header-meta-pill {
            display: inline-flex;
            align-items: center;
            gap: 7px;
            background: var(--bg-card);
            border: 1px solid var(--border-sand);
            border-radius: 999px;
            padding: 5px 12px;
            font-family: 'JetBrains Mono', monospace;
            font-size: 11px;
            font-weight: 600;
            color: var(--text-taupe);
            white-space: nowrap;
            flex-shrink: 0;
        }

        /* Banner ejecutivo del proyecto abierto */
        .cota-project-banner {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 12px 18px;
            background: linear-gradient(135deg, #FFFFFF 0%, #FAF7F2 100%);
            border: 1px solid var(--border-sand);
            border-left-width: 5px;
            border-left-style: solid;
            border-radius: var(--radius-lg);
            padding: 14px 20px;
            margin-bottom: 14px;
            box-shadow: var(--shadow-sm);
            animation: cotaFadeUp 0.22s var(--ease-fluid);
        }

        .cota-project-banner-title {
            font-size: 19px;
            font-weight: 800;
            letter-spacing: -0.02em;
            line-height: 1.2;
            margin: 0 0 6px 0;
        }

        .cota-meta-pills {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 6px;
        }

        .cota-meta-pill {
            display: inline-flex;
            align-items: center;
            gap: 5px;
            background: var(--bg-card);
            border: 1px solid var(--border-sand);
            border-radius: 999px;
            padding: 3px 10px;
            font-size: 11.5px;
            font-weight: 600;
            color: var(--text-taupe);
            white-space: nowrap;
        }

        .cota-status-pill {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 6px 14px;
            border-radius: 999px;
            font-family: 'JetBrains Mono', monospace;
            font-size: 12px;
            font-weight: 700;
            letter-spacing: 0.03em;
            white-space: nowrap;
            border: 1px solid transparent;
        }

        /* 4. TARJETA DE LOGIN EDITORIAL */
        .login-card {
            background: linear-gradient(180deg, #FFFFFF 0%, #FCF9F4 100%);
            border: 1px solid var(--border-sand);
            border-top: 4px solid var(--clay-primary);
            border-radius: var(--radius-lg);
            padding: 36px 32px 28px 32px;
            text-align: center;
            box-shadow: var(--shadow-lg);
            margin-bottom: 18px;
        }

        .login-title {
            color: var(--text-charcoal) !important;
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            font-size: 28px !important;
            font-weight: 700 !important;
            letter-spacing: 0.04em !important;
            margin-bottom: 6px !important;
        }

        .login-subtitle {
            color: var(--clay-primary) !important;
            font-family: 'JetBrains Mono', monospace !important;
            font-size: 11px !important;
            font-weight: 500 !important;
            letter-spacing: 0.16em !important;
            text-transform: uppercase;
            margin-bottom: 18px !important;
        }

        .login-access {
            color: var(--text-taupe) !important;
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            font-size: 12px !important;
            font-weight: 500;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            padding-top: 14px;
            border-top: 1px solid var(--border-sand);
            margin-bottom: 0 !important;
        }

        /* 5. TARJETAS DE MÉTRICAS Y KPIs (.metric-card, .cota-kpi-grid y stMetric) */
        .cota-kpi-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
            gap: 14px;
            width: 100%;
            align-items: stretch;
            margin-bottom: 14px;
        }

        .metric-card {
            background: linear-gradient(180deg, #FFFFFF 0%, #FDFCFA 100%);
            border: 1px solid var(--border-sand);
            border-top: 3px solid var(--clay-primary);
            border-radius: 12px;
            padding: 14px 16px;
            box-shadow: var(--shadow-sm);
            margin-bottom: 10px;
            height: 118px;
            min-height: 118px;
            max-height: 118px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            box-sizing: border-box;
            overflow: hidden;
            transition: transform 0.2s var(--ease-fluid), box-shadow 0.2s var(--ease-fluid), border-color 0.2s ease;
        }

        .cota-kpi-grid .metric-card {
            margin-bottom: 0;
        }

        .metric-card:hover {
            transform: translateY(-2px);
            box-shadow: var(--shadow-md);
            border-color: #D2C9BA;
        }

        .metric-card .metric-label,
        .metric-card h4 {
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            font-size: 10.5px !important;
            font-weight: 700 !important;
            text-transform: uppercase !important;
            letter-spacing: 0.07em !important;
            color: var(--text-taupe) !important;
            margin: 0 !important;
            padding: 0 !important;
            line-height: 1.2 !important;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        .metric-card .metric-value,
        .metric-card h2 {
            font-family: 'JetBrains Mono', monospace !important;
            font-variant-numeric: tabular-nums;
            font-size: clamp(14.5px, 1.28vw, 19.5px) !important;
            font-weight: 700 !important;
            color: var(--text-charcoal) !important;
            margin: 4px 0 !important;
            padding: 0 !important;
            line-height: 1.22 !important;
            white-space: nowrap !important;
            overflow: hidden !important;
            text-overflow: ellipsis !important;
        }

        .metric-card .metric-sub,
        .metric-card small {
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            font-size: 11px !important;
            color: var(--text-muted) !important;
            line-height: 1.28 !important;
            min-height: 28px;
            max-height: 28px;
            display: -webkit-box;
            -webkit-line-clamp: 2;
            -webkit-box-orient: vertical;
            overflow: hidden;
            margin: 0 !important;
        }

        div[data-testid="stMetric"] {
            background: linear-gradient(180deg, #FFFFFF 0%, #FDFCFA 100%) !important;
            border: 1px solid var(--border-sand) !important;
            border-left: 4px solid var(--clay-primary) !important;
            border-radius: 12px !important;
            padding: 16px 20px !important;
            box-shadow: var(--shadow-sm) !important;
            min-height: 108px !important;
            transition: transform 0.2s var(--ease-fluid), box-shadow 0.2s var(--ease-fluid);
        }

        div[data-testid="stMetric"]:hover {
            transform: translateY(-1px);
            box-shadow: var(--shadow-md) !important;
        }

        div[data-testid="stMetricLabel"] p {
            color: var(--text-taupe) !important;
            font-size: 11.5px !important;
            font-weight: 700 !important;
            text-transform: uppercase;
            letter-spacing: 0.06em;
        }

        div[data-testid="stMetricValue"] div {
            color: var(--text-charcoal) !important;
            font-family: 'JetBrains Mono', monospace !important;
            font-variant-numeric: tabular-nums;
            font-size: clamp(16px, 1.4vw, 22px) !important;
            font-weight: 700 !important;
            white-space: nowrap !important;
        }

        /* 6. CABECERAS DE SECCIÓN, PROGRESO Y BADGES DE OBRA */
        .cota-status-header {
            display: flex;
            align-items: center;
            gap: 10px;
            font-size: 13px !important;
            font-weight: 700 !important;
            letter-spacing: 0.06em !important;
            text-transform: uppercase;
            margin: 14px 0 10px 0 !important;
        }

        .cota-status-header-bar {
            display: inline-block;
            width: 10px;
            height: 10px;
            border-radius: 3px;
        }

        .cota-progress-track {
            margin-top: 10px;
            background: var(--bg-stone);
            border-radius: 999px;
            height: 7px;
            overflow: hidden;
            box-shadow: inset 0 1px 2px rgba(38, 35, 32, 0.07);
        }

        .cota-progress-fill {
            height: 100%;
            border-radius: 999px;
            transition: width 0.35s var(--ease-fluid);
        }

        .cota-empty-state {
            background: linear-gradient(180deg, #FFFFFF 0%, #FAF8F5 100%);
            border: 1.5px dashed var(--border-sand);
            border-radius: var(--radius-lg);
            padding: 26px 20px;
            text-align: center;
            margin: 10px 0 14px 0;
        }

        .cota-empty-state-icon {
            font-size: 24px;
            margin-bottom: 6px;
            line-height: 1;
        }

        .cota-empty-state-title {
            font-size: 14px;
            font-weight: 700;
            color: var(--text-charcoal);
            margin-bottom: 3px;
        }

        .cota-empty-state-sub {
            font-size: 12.5px;
            color: var(--text-muted);
        }

        .cota-operativo-card {
            background: var(--bg-white);
            border: 1px solid var(--border-sand);
            border-left-width: 3.5px;
            border-left-style: solid;
            border-radius: 9px;
            padding: 10px 12px;
            margin-bottom: 7px;
            box-shadow: var(--shadow-xs);
            transition: transform 0.16s var(--ease-fluid), box-shadow 0.16s ease, border-color 0.16s ease;
        }

        .cota-operativo-card:hover {
            transform: translateY(-1px);
            box-shadow: var(--shadow-sm);
            border-color: #CFC6B7;
        }

        /* Cabeceras de Estado Plegables / Desplegables (Acordeón de Proyectos) */
        div[class*="st-key-btn_est_"] {
            margin-top: 16px !important;
            margin-bottom: 8px !important;
        }

        div[class*="st-key-btn_est_"] .stButton > button {
            display: flex !important;
            flex-direction: row !important;
            justify-content: flex-start !important;
            align-items: center !important;
            text-align: left !important;
            width: 100% !important;
            background: linear-gradient(90deg, #FAF8F5 0%, #F4F0E9 100%) !important;
            border: 1px solid var(--border-sand) !important;
            border-left: 5px solid var(--clay-primary) !important;
            border-radius: 9px !important;
            padding: 9px 16px !important;
            min-height: 42px !important;
            box-shadow: var(--shadow-xs) !important;
            cursor: pointer !important;
            transition: all 0.18s var(--ease-fluid) !important;
        }

        div[class*="st-key-btn_est_"] .stButton > button:hover {
            background: var(--bg-stone) !important;
            border-color: var(--clay-primary) !important;
            box-shadow: var(--shadow-sm) !important;
            transform: none !important;
        }

        div[class*="st-key-btn_est_"] .stButton > button div[data-testid="stMarkdownContainer"] {
            text-align: left !important;
            width: 100% !important;
            display: flex !important;
            justify-content: flex-start !important;
        }

        div[class*="st-key-btn_est_"] .stButton > button p {
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            font-size: 12.5px !important;
            font-weight: 700 !important;
            letter-spacing: 0.05em !important;
            color: var(--text-charcoal) !important;
            margin: 0 !important;
            padding: 0 !important;
            display: flex !important;
            align-items: center !important;
            gap: 10px !important;
            text-align: left !important;
        }

        div[class*="st-key-btn_est_"][class*="Planificaci"] .stButton > button {
            border-left-color: #D98A2B !important;
        }

        div[class*="st-key-btn_est_"][class*="Proceso"] .stButton > button {
            border-left-color: var(--clay-primary) !important;
        }

        div[class*="st-key-btn_est_"][class*="Completado"] .stButton > button {
            border-left-color: #4A7C59 !important;
        }

        .cota-section-header {
            background: linear-gradient(90deg, #EFECE6 0%, #F5F2EC 100%);
            border: 1px solid var(--border-sand);
            border-left: 4px solid var(--clay-primary);
            border-radius: 9px;
            padding: 10px 14px;
            font-family: 'JetBrains Mono', monospace;
            font-size: 12.5px;
            font-weight: 700;
            color: var(--text-charcoal);
            margin: 18px 0 10px 0;
            box-shadow: var(--shadow-xs);
        }

        .cota-section-header span {
            color: var(--clay-primary);
            margin-right: 6px;
        }

        .cota-badge-container {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            align-items: center;
            justify-content: flex-end;
            padding-top: 4px;
        }

        .cota-badge {
            font-family: 'JetBrains Mono', monospace;
            font-size: 11px;
            font-weight: 600;
            padding: 5px 10px;
            border-radius: 7px;
            border: 1px solid var(--border-sand);
            background-color: var(--bg-white);
        }

        .cota-badge-pactado {
            color: var(--text-charcoal);
            background-color: var(--bg-stone);
        }

        .cota-badge-pagado {
            color: var(--clay-primary);
            border-color: var(--clay-border);
            background-color: var(--clay-soft);
        }

        .cota-badge-saldo-ok {
            color: var(--status-ok);
            border-color: rgba(74, 124, 89, 0.35);
            background-color: var(--status-ok-soft);
        }

        .cota-badge-saldo-error {
            color: var(--status-err);
            border-color: rgba(201, 59, 43, 0.35);
            background-color: var(--status-err-soft);
        }

        /* 7. FORMULARIOS, INPUTS, SELECTS Y MULTISELECT TAGS */
        div[data-testid="stForm"] {
            background-color: var(--bg-white) !important;
            border: 1px solid var(--border-sand) !important;
            border-radius: 12px !important;
            padding: 18px 20px !important;
            box-shadow: var(--shadow-sm) !important;
        }

        .stTextInput input, .stNumberInput input, .stTextArea textarea, .stDateInput input {
            background-color: var(--bg-white) !important;
            color: var(--text-charcoal) !important;
            border: 1px solid var(--border-sand) !important;
            border-radius: 8px !important;
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            min-height: 40px !important;
            transition: border-color 0.18s ease, box-shadow 0.18s ease, background-color 0.18s ease !important;
        }

        .stTextInput input:hover, .stNumberInput input:hover, .stTextArea textarea:hover, .stDateInput input:hover {
            border-color: #C9BFB0 !important;
        }

        .stTextInput input:focus, .stNumberInput input:focus, .stTextArea textarea:focus, .stDateInput input:focus {
            border-color: var(--clay-primary) !important;
            background-color: var(--bg-white) !important;
            box-shadow: 0 0 0 3px var(--clay-soft) !important;
        }

        div[data-baseweb="select"] > div {
            background-color: var(--bg-white) !important;
            color: var(--text-charcoal) !important;
            border: 1px solid var(--border-sand) !important;
            border-radius: 8px !important;
            min-height: 40px !important;
            transition: border-color 0.18s ease, box-shadow 0.18s ease !important;
        }

        div[data-baseweb="select"] > div:hover {
            border-color: #C9BFB0 !important;
        }

        div[data-baseweb="select"] > div:focus-within {
            border-color: var(--clay-primary) !important;
            box-shadow: 0 0 0 3px var(--clay-soft) !important;
        }

        /* Tags cálidos en Multiselect (reemplaza el rojo chillón por defecto de Streamlit) */
        span[data-baseweb="tag"] {
            background-color: var(--clay-soft) !important;
            border: 1px solid var(--clay-border) !important;
            border-radius: 6px !important;
            color: var(--clay-hover) !important;
            font-weight: 600 !important;
        }

        span[data-baseweb="tag"] span,
        span[data-baseweb="tag"] svg {
            color: var(--clay-hover) !important;
            fill: var(--clay-hover) !important;
        }

        /* 8. BOTONES, PILLS, SEGMENTED CONTROL Y POPOVERS */
        .stButton > button, .stFormSubmitButton > button, .stDownloadButton > button, div[data-testid="stPopover"] button {
            border-radius: 9px !important;
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            font-weight: 600 !important;
            font-size: 13px !important;
            letter-spacing: 0.015em !important;
            padding: 0.45rem 0.95rem !important;
            min-height: 40px !important;
            white-space: nowrap !important;
            overflow: hidden !important;
            text-overflow: ellipsis !important;
            transition: transform 0.16s var(--ease-fluid), box-shadow 0.16s var(--ease-fluid), background-color 0.16s ease, border-color 0.16s ease, color 0.16s ease !important;
            border: 1px solid var(--border-sand) !important;
            background-color: var(--bg-white) !important;
            color: var(--text-charcoal) !important;
            box-shadow: var(--shadow-xs) !important;
        }

        .stButton > button:hover, .stDownloadButton > button:hover, div[data-testid="stPopover"] button:hover {
            border-color: var(--clay-primary) !important;
            color: var(--clay-primary) !important;
            background-color: var(--bg-card) !important;
            transform: translateY(-1px) !important;
            box-shadow: var(--shadow-sm) !important;
        }

        .stButton > button:active, .stFormSubmitButton > button:active, .stDownloadButton > button:active {
            transform: translateY(0) scale(0.985) !important;
        }

        .stButton > button[kind="primary"], .stFormSubmitButton > button {
            background: linear-gradient(180deg, var(--clay-primary) 0%, var(--clay-hover) 100%) !important;
            color: #FFFFFF !important;
            border: 1px solid var(--clay-primary) !important;
            box-shadow: 0 4px 12px var(--clay-shadow) !important;
        }

        .stButton > button[kind="primary"] *, .stFormSubmitButton > button * {
            color: #FFFFFF !important;
        }

        .stButton > button[kind="primary"]:hover, .stFormSubmitButton > button:hover {
            filter: brightness(1.04);
            border-color: var(--clay-hover) !important;
            transform: translateY(-1px) !important;
            box-shadow: 0 7px 18px var(--clay-shadow-hover) !important;
        }

        /* Pills & Segmented Controls estilizados Warm Atelier */
        div[data-testid="stPills"] button,
        div[data-testid="stSegmentedControl"] button {
            border-radius: 999px !important;
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            font-size: 12px !important;
            font-weight: 600 !important;
            border: 1px solid var(--border-sand) !important;
            background-color: var(--bg-white) !important;
            color: var(--text-taupe) !important;
            transition: all 0.16s var(--ease-fluid) !important;
            box-shadow: var(--shadow-xs) !important;
        }

        div[data-testid="stPills"] button:hover,
        div[data-testid="stSegmentedControl"] button:hover {
            border-color: var(--clay-primary) !important;
            color: var(--clay-primary) !important;
            background-color: var(--bg-card) !important;
        }

        div[data-testid="stPills"] button[aria-pressed="true"],
        div[data-testid="stSegmentedControl"] button[aria-pressed="true"],
        div[data-testid="stPills"] button[kind="pillsActive"],
        div[data-testid="stSegmentedControl"] button[kind="segmented_controlActive"] {
            background: var(--clay-primary) !important;
            border-color: var(--clay-primary) !important;
            color: #FFFFFF !important;
            box-shadow: 0 3px 10px var(--clay-shadow) !important;
        }

        div[data-testid="stPills"] button[aria-pressed="true"] *,
        div[data-testid="stSegmentedControl"] button[aria-pressed="true"] *,
        div[data-testid="stPills"] button[kind="pillsActive"] *,
        div[data-testid="stSegmentedControl"] button[kind="segmented_controlActive"] * {
            color: #FFFFFF !important;
        }

        /* 9. PESTAÑAS (TABS ARQUITECTÓNICOS LIMPIOS SIN SUBRAYADO ROJO DEFAULT) */
        .stTabs [data-baseweb="tab-list"] {
            gap: 6px;
            flex-wrap: wrap;
            background: rgba(239, 236, 230, 0.90);
            padding: 6px;
            border-radius: 12px;
            border: 1px solid var(--border-sand);
            box-shadow: inset 0 1px 2px rgba(38, 35, 32, 0.04);
        }

        .stTabs [data-baseweb="tab-highlight"],
        .stTabs [data-baseweb="tab-border"] {
            display: none !important;
            background: transparent !important;
        }

        .stTabs [data-baseweb="tab"] {
            height: 36px;
            border-radius: 8px;
            padding: 0 14px;
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            font-weight: 600;
            font-size: 12px;
            letter-spacing: 0.02em;
            white-space: nowrap;
            color: var(--text-taupe) !important;
            background-color: transparent;
            border: 1px solid transparent !important;
            transition: background-color 0.16s ease, color 0.16s ease, box-shadow 0.16s ease !important;
        }

        .stTabs [data-baseweb="tab"]:hover {
            background-color: rgba(255, 255, 255, 0.62) !important;
            color: var(--text-charcoal) !important;
        }

        .stTabs [aria-selected="true"] {
            background-color: var(--bg-white) !important;
            color: var(--clay-primary) !important;
            border-color: rgba(223, 217, 206, 0.9) !important;
            font-weight: 700 !important;
            box-shadow: 0 2px 8px rgba(38, 35, 32, 0.08), inset 0 -2px 0 var(--clay-primary) !important;
        }

        /* 10. EXPANDERS, TABLAS, DIÁLOGOS, POPOVERS Y ALERTAS */
        div[data-testid="stExpander"] {
            background-color: var(--bg-white) !important;
            border: 1px solid var(--border-sand) !important;
            border-radius: 12px !important;
            box-shadow: var(--shadow-xs) !important;
            margin-bottom: 9px !important;
            transition: border-color 0.18s ease, box-shadow 0.18s var(--ease-fluid) !important;
            overflow: hidden;
        }

        div[data-testid="stExpander"]:hover {
            border-color: #CFC6B7 !important;
            box-shadow: var(--shadow-sm) !important;
        }

        div[data-testid="stExpander"] summary {
            display: flex !important;
            align-items: center !important;
            padding-top: 10px !important;
            padding-bottom: 10px !important;
            transition: background-color 0.15s ease !important;
        }

        div[data-testid="stExpander"] summary:hover {
            background-color: var(--bg-card) !important;
        }

        div[data-testid="stExpander"] summary div[data-testid="stMarkdownContainer"] {
            width: 100% !important;
            flex-grow: 1 !important;
        }

        div[data-testid="stExpander"] summary div[data-testid="stMarkdownContainer"] p {
            display: flex !important;
            align-items: center !important;
            justify-content: space-between !important;
            width: 100% !important;
            margin: 0 !important;
        }

        div[data-testid="stExpander"] summary code {
            margin-left: auto !important;
            font-family: 'JetBrains Mono', monospace !important;
            font-size: 11.5px !important;
            font-weight: 700 !important;
            background-color: var(--bg-card, #FAF8F5) !important;
            border: 1px solid var(--border-sand, #DFD9CE) !important;
            border-radius: 6px !important;
            padding: 2px 9px !important;
            color: var(--text-charcoal, #262320) !important;
            white-space: nowrap !important;
        }

        /* Botones de cabecera de acordeón de Estado */
        div[class*="st-key-btn_est_"] button {
            text-align: left !important;
            justify-content: flex-start !important;
            font-weight: 700 !important;
            font-size: 11.5px !important;
            letter-spacing: 0.03em !important;
            padding: 0.35rem 0.65rem !important;
            background-color: var(--bg-stone, #F5F3EF) !important;
            border: 1px solid var(--border-sand, #DFD9CE) !important;
            color: var(--text-charcoal, #262320) !important;
        }

        div[class*="st-key-btn_est_"] button:hover {
            border-color: var(--clay-primary, #C85A32) !important;
            background-color: var(--bg-card, #FAF8F5) !important;
            color: var(--clay-primary, #C85A32) !important;
        }

        div[data-testid="stDataFrame"], div[data-testid="stDataEditor"] {
            border: 1px solid var(--border-sand) !important;
            border-radius: 11px !important;
            overflow: hidden !important;
            background-color: var(--bg-white) !important;
            box-shadow: var(--shadow-xs) !important;
        }

        div[data-testid="stPopoverBody"] {
            background-color: var(--bg-white) !important;
            border: 1px solid var(--border-sand) !important;
            border-radius: 13px !important;
            box-shadow: var(--shadow-lg) !important;
        }

        div[data-testid="stDialog"] div[role="dialog"] {
            background-color: var(--bg-bone) !important;
            border: 1px solid var(--border-sand) !important;
            border-top: 4px solid var(--clay-primary) !important;
            border-radius: 16px !important;
            box-shadow: 0 22px 54px rgba(38, 35, 32, 0.22) !important;
        }

        div[data-testid="stAlert"] {
            border-radius: 10px !important;
            border-width: 1px !important;
        }

        div[data-testid="stToast"] {
            background-color: var(--bg-white) !important;
            border: 1px solid var(--border-sand) !important;
            border-left: 4px solid var(--clay-primary) !important;
            border-radius: 11px !important;
            box-shadow: var(--shadow-lg) !important;
        }

        /* 11. CALENDARIO TÉCNICO MENSUAL */
        .calendar-container {
            display: grid;
            grid-template-columns: repeat(7, 1fr);
            gap: 8px;
            margin-top: 14px;
        }

        .calendar-header-day {
            background-color: var(--bg-stone);
            border: 1px solid var(--border-sand);
            border-radius: 8px;
            padding: 8px;
            text-align: center;
            font-family: 'JetBrains Mono', monospace;
            font-size: 11px;
            font-weight: 700;
            color: var(--text-taupe);
            letter-spacing: 0.08em;
        }

        .calendar-cell {
            background-color: var(--bg-white);
            border: 1px solid var(--border-sand);
            border-radius: 10px;
            min-height: 98px;
            padding: 8px;
            display: flex;
            flex-direction: column;
            gap: 4px;
            transition: border-color 0.16s ease, box-shadow 0.16s ease, transform 0.16s var(--ease-fluid);
        }

        .calendar-cell:hover {
            border-color: #CFC6B7;
            box-shadow: var(--shadow-sm);
            transform: translateY(-1px);
        }

        .calendar-cell.today {
            border: 2px solid var(--clay-primary);
            background: linear-gradient(180deg, #FFFDFB 0%, #FAF5EE 100%);
            box-shadow: 0 4px 12px var(--clay-soft);
        }

        .calendar-cell-date {
            display: flex;
            align-items: center;
            justify-content: space-between;
            font-family: 'JetBrains Mono', monospace;
            font-size: 11px;
            font-weight: 600;
            color: var(--text-taupe);
            margin-bottom: 2px;
        }

        .calendar-cell.today .calendar-cell-date {
            color: var(--clay-primary);
            font-weight: 700;
        }

        .cal-today-pill {
            background: var(--clay-primary);
            color: #FFFFFF !important;
            font-size: 9px;
            font-weight: 700;
            padding: 1px 6px;
            border-radius: 999px;
            letter-spacing: 0.05em;
            text-transform: uppercase;
        }

        .cal-task-item {
            font-size: 10.5px;
            font-weight: 600;
            padding: 3px 6px;
            border-radius: 5px;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            transition: filter 0.12s ease;
        }

        .cal-task-item:hover {
            filter: brightness(0.95);
        }

        hr {
            border-color: var(--border-sand) !important;
            margin: 1rem 0 !important;
        }

        /* 12. TARJETA KPI CLICABLE (CAJA CHICA EN FINANZAS) */
        div[data-testid="stColumn"]:has(.st-key-btn_open_modulo_caja) div[data-testid="stVerticalBlock"] {
            position: relative !important;
            gap: 0px !important;
        }

        .st-key-btn_open_modulo_caja {
            position: absolute !important;
            top: 0 !important;
            left: 0 !important;
            right: 0 !important;
            width: 100% !important;
            height: 118px !important;
            z-index: 25 !important;
            margin: 0 !important;
            padding: 0 !important;
        }

        .st-key-btn_open_modulo_caja div[data-testid="stButton"],
        .st-key-btn_open_modulo_caja button {
            width: 100% !important;
            height: 118px !important;
            min-height: 118px !important;
            max-height: 118px !important;
            opacity: 0 !important;
            cursor: pointer !important;
            margin: 0 !important;
            padding: 0 !important;
            border: none !important;
            background: transparent !important;
            box-shadow: none !important;
        }

        div[data-testid="stColumn"]:has(.st-key-btn_open_modulo_caja):hover .metric-card {
            transform: translateY(-2px) !important;
            box-shadow: 0 8px 22px var(--clay-shadow) !important;
            border-color: var(--clay-primary) !important;
        }

        /* 13. CHIP DESPLEGABLE PARA SOCIO ACTIVO EN SIDEBAR */
        .st-key-sb_socio_activo_sidebar div[data-testid="stWidgetLabel"] p {
            font-size: 11px !important;
            font-weight: 700 !important;
            text-transform: uppercase !important;
            letter-spacing: 0.06em !important;
            color: var(--text-taupe) !important;
        }

        .st-key-sb_socio_activo_sidebar div[data-baseweb="select"] {
            width: fit-content !important;
            min-width: 152px !important;
            max-width: 100% !important;
        }

        .st-key-sb_socio_activo_sidebar div[data-baseweb="select"] > div {
            border-radius: 999px !important;
            background-color: var(--bg-white) !important;
            border: 1.5px solid var(--clay-border) !important;
            min-height: 34px !important;
            height: 34px !important;
            padding: 0 10px 0 6px !important;
            box-shadow: 0 1px 4px rgba(38, 35, 32, 0.05) !important;
            cursor: pointer !important;
            transition: all 0.15s ease !important;
        }

        .st-key-sb_socio_activo_sidebar div[data-baseweb="select"] > div:hover,
        .st-key-sb_socio_activo_sidebar div[data-baseweb="select"] > div:focus-within {
            border-color: var(--clay-primary) !important;
            background-color: var(--bg-card) !important;
            box-shadow: 0 0 0 3px var(--clay-soft) !important;
        }

        .st-key-sb_socio_activo_sidebar div[data-baseweb="select"] span,
        .st-key-sb_socio_activo_sidebar div[data-baseweb="select"] div[value] {
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            font-size: 12.5px !important;
            font-weight: 700 !important;
            color: var(--text-charcoal) !important;
            white-space: nowrap !important;
        }

        .st-key-sb_socio_activo_sidebar div[data-baseweb="select"] input {
            min-height: 0 !important;
            height: 24px !important;
            padding: 0 !important;
            cursor: pointer !important;
        }

        /* 14. VENTANA FLOTANTE DE ACCIONES DE TAREAS SELECCIONADAS */
        div[data-testid="stVerticalBlockBorderWrapper"]:has(.cota-floating-task-window) {
            position: fixed !important;
            bottom: 28px !important;
            left: 50% !important;
            transform: translateX(-50%) !important;
            z-index: 9990 !important;
            width: min(720px, 92vw) !important;
            background: rgba(255, 255, 255, 0.97) !important;
            border: 2px solid var(--clay-primary) !important;
            border-radius: 14px !important;
            box-shadow: 0 18px 42px rgba(38, 35, 32, 0.24), 0 4px 12px var(--clay-shadow) !important;
            padding: 12px 18px !important;
            backdrop-filter: blur(10px) !important;
            animation: cotaFadeUp 0.18s var(--ease-fluid);
        }

        /* 15. CONTROL DE VALOR DEL CONTRATO (CHECKBOX USAR PRESUPUESTO) */
        div[class*="st-key-"][class*="_usar_ppto_contrato_"] {
            background: var(--bg-card);
            border: 1px solid var(--border-sand);
            border-radius: 8px;
            padding: 4px 10px;
            margin-top: -6px;
            margin-bottom: 6px;
            transition: border-color 0.15s ease;
        }
        div[class*="st-key-"][class*="_usar_ppto_contrato_"]:hover {
            border-color: var(--clay-border);
        }
        div[class*="st-key-"][class*="_usar_ppto_contrato_"] label {
            margin-bottom: 0 !important;
        }
        div[class*="st-key-"][class*="_usar_ppto_contrato_"] label p {
            font-size: 11.5px !important;
            font-weight: 600 !important;
            color: var(--text-charcoal) !important;
        }

        /* 16. SISTEMA DE NOTAS INTERACTIVO TIPO CHAT (GLOBAL, INYECTADO 1 SOLA VEZ) */
        div[data-testid="stTextInput"]:has(input[aria-label^="CHAT_BRIDGE_"]) {
            position: absolute !important;
            width: 1px !important;
            height: 1px !important;
            opacity: 0 !important;
            overflow: hidden !important;
            pointer-events: none !important;
            margin: 0 !important;
            padding: 0 !important;
        }
        .cota-chat-container {
            background: #FFFFFF;
            border: 1px solid #DFD9CE;
            border-radius: 12px;
            padding: 12px;
            box-shadow: var(--shadow-xs);
        }
        .cota-chat-messages {
            display: flex;
            flex-direction: column;
            gap: 8px;
            max-height: 360px;
            overflow-y: auto;
            padding: 2px 4px 8px 2px;
        }
        .cota-chat-bubble {
            position: relative;
            background: #FAF8F5;
            border: 1px solid #DFD9CE;
            border-left: 4px solid var(--clay-primary);
            border-radius: 10px;
            padding: 8px 12px 10px 12px;
            transition: background-color 0.18s ease, box-shadow 0.18s ease;
        }
        .cota-chat-bubble:hover {
            background: #F6F1EA;
            box-shadow: var(--shadow-xs);
        }
        .cota-chat-bubble.cota-chat-highlight {
            background: #FDECE6 !important;
            box-shadow: 0 0 0 2px var(--clay-primary) !important;
        }
        .cota-chat-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 4px;
            gap: 8px;
        }
        .cota-chat-author {
            color: var(--clay-primary);
            font-weight: 700;
            font-size: 12.5px;
            display: inline-flex;
            align-items: center;
            gap: 5px;
        }
        .cota-chat-meta {
            display: inline-flex;
            align-items: center;
            gap: 6px;
        }
        .cota-chat-time {
            color: #8C8278;
            font-family: 'JetBrains Mono', monospace;
            font-size: 10.5px;
        }
        .cota-chat-edited {
            color: #8C8278;
            font-size: 10.5px;
            font-style: italic;
        }
        .cota-chat-dots-btn {
            cursor: pointer;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 24px;
            height: 24px;
            border-radius: 6px;
            color: #6E665E;
            font-size: 16px;
            font-weight: 800;
            line-height: 1;
            user-select: none;
            transition: background 0.15s ease, color 0.15s ease;
        }
        .cota-chat-dots-btn:hover {
            background: var(--clay-soft);
            color: var(--clay-primary);
        }
        .cota-chat-quote {
            background: #EFECE6;
            border-left: 3px solid var(--clay-primary);
            border-radius: 6px;
            padding: 5px 9px;
            margin-bottom: 6px;
            cursor: pointer;
            transition: background 0.15s ease;
        }
        .cota-chat-quote:hover {
            background: #E6E1D8;
        }
        .cota-chat-quote-author {
            color: var(--clay-primary);
            font-weight: 700;
            font-size: 11px;
            margin-bottom: 1px;
        }
        .cota-chat-quote-text {
            color: #5A534A;
            font-size: 11.5px;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            max-width: 100%;
        }
        .cota-chat-text {
            color: #262320;
            font-size: 13px;
            line-height: 1.48;
            white-space: pre-wrap;
            word-break: break-word;
        }
    </style>
    """
    return (
        css_template
        .replace("__PRIMARY_HOVER__", primary_hover)
        .replace("__PRIMARY_SOFTER__", primary_softer)
        .replace("__PRIMARY_SOFT__", primary_soft)
        .replace("__PRIMARY_BORDER__", primary_border)
        .replace("__PRIMARY_SHADOW_HOVER__", primary_shadow_hover)
        .replace("__PRIMARY_SHADOW__", primary_shadow)
        .replace("__PRIMARY__", primary)
    )
