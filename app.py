import base64
from collections import defaultdict
from datetime import date
from io import BytesIO
import os
from pathlib import Path
import sys
from typing import Dict

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.ai_rules import TIPOS_REGLAS_SOPORTADOS, traducir_restriccion_con_ia
from src.database import (
    DIAS_SEMANA,
    FRANJA_LABELS,
    INTENSIDAD_LABELS,
    actualizar_asignatura,
    actualizar_asignaturas_masivo,
    actualizar_celda_horario,
    actualizar_ciclo_curso,
    actualizar_colegio,
    actualizar_electivo,
    actualizar_panel_admin,
    actualizar_profesor,
    aplicar_jornada_a_matriz_profesor,
    aplicar_jornada_almuerzos_turnos,
    cargar_datos_ejemplo,
    crear_asignatura,
    crear_colegio,
    crear_curso,
    crear_electivo,
    crear_panel_admin,
    crear_profesor,
    db_esta_vacia,
    eliminar_asignatura,
    eliminar_carga_academica,
    eliminar_curso,
    eliminar_electivo,
    eliminar_panel_admin,
    eliminar_profesor,
    eliminar_regla,
    establecer_colegio_activo,
    guardar_bloques_extra_docente,
    guardar_bloqueos_curso,
    guardar_carga_academica,
    guardar_config_almuerzos,
    guardar_cursos_profesor,
    guardar_horario,
    guardar_indisponibilidades_profesor,
    guardar_jornada,
    guardar_jornada_profesor,
    guardar_regla,
    importar_malla_mineduc_nivel,
    init_db,
    init_master_db,
    intercambiar_bloques_curso,
    limpiar_horas_jornada,
    listar_asignaturas,
    listar_carga_academica,
    listar_colegios,
    listar_cursos,
    listar_electivos,
    listar_paneles_admin,
    listar_profesores,
    listar_reemplazos,
    listar_reglas,
    mover_bloque_electivo,
    obtener_bloque_almuerzo_curso,
    obtener_bloqueos_curso,
    obtener_bloqueos_efectivos_cursos,
    obtener_ciclo_curso,
    obtener_config_almuerzos,
    obtener_cursos_profesor,
    obtener_esquema_activo,
    obtener_horario,
    obtener_horario_electivos,
    obtener_indisponibilidades,
    obtener_info_bloques_clase,
    obtener_jornada_profesor,
    obtener_resumen_red_colegios,
    registrar_reemplazo,
    registrar_reemplazo_electivo,
    toggle_regla,
    usando_supabase,
    verificar_estado_bd,
)
from src.excel_importer import (
    analizar_excel_carga,
    importar_analisis_a_db,
    listar_hojas_excel,
)
from src.mineduc import MALLAS_MINEDUC, obtener_niveles_mineduc
from src.pdf_export import generar_pdf_entregable
from src.replacements import (
    buscar_reemplazos_disponibles,
    construir_matriz_disponibles_reemplazos,
)
from src.schedule_importer import (
    analizar_excel_horarios_docentes,
    importar_horarios_docentes_a_db,
)
from src.solver import generar_horario_ortools

# --- Identidad visual institucional Fundación SEG ---
LOGO_PATH = BASE_DIR / "assets" / "logo_seg.png"

SEG_AZUL = "#074891"
SEG_CELESTE = "#1E9CD5"
SEG_VERDE = "#89BC2B"
SEG_MORADO = "#813A8D"
SEG_NARANJO = "#EA7C19"

st.set_page_config(
    page_title="Fundación SEG | Horarios y Reemplazos",
    page_icon=str(LOGO_PATH) if LOGO_PATH.exists() else "🏫",
    layout="wide",
)


def _logo_base64() -> str:
    if LOGO_PATH.exists():
        return base64.b64encode(LOGO_PATH.read_bytes()).decode("utf-8")
    return ""


def aplicar_estilos_institucionales() -> None:
    st.markdown(
        f"""
        <style>
        .seg-color-bar {{
            height: 6px;
            width: 100%;
            border-radius: 6px;
            background: linear-gradient(
                90deg,
                {SEG_MORADO} 0%, {SEG_MORADO} 25%,
                {SEG_VERDE} 25%, {SEG_VERDE} 50%,
                {SEG_NARANJO} 50%, {SEG_NARANJO} 75%,
                {SEG_CELESTE} 75%, {SEG_CELESTE} 100%
            );
            margin-bottom: 14px;
        }}
        .seg-header {{
            display: flex;
            align-items: center;
            gap: 18px;
            background: #FFFFFF;
            border: 1px solid #E3EAF3;
            border-left: 6px solid {SEG_AZUL};
            border-radius: 12px;
            padding: 14px 22px;
            margin-bottom: 18px;
            box-shadow: 0 2px 8px rgba(7, 72, 145, 0.06);
        }}
        .seg-header img {{
            height: 66px;
            width: auto;
            object-fit: contain;
        }}
        .seg-header-title {{
            font-size: 1.55rem;
            font-weight: 800;
            color: {SEG_AZUL};
            margin: 0;
            line-height: 1.15;
        }}
        .seg-header-sub {{
            font-size: 0.92rem;
            color: #4A5B70;
            margin: 3px 0 0 0;
        }}
        .seg-pill {{
            display: inline-block;
            font-size: 0.72rem;
            font-weight: 700;
            padding: 2px 9px;
            border-radius: 999px;
            margin-right: 6px;
            margin-top: 6px;
            color: #FFFFFF;
        }}
        .seg-kpi {{
            background: #FFFFFF;
            border: 1px solid #E3EAF3;
            border-radius: 10px;
            padding: 10px 12px;
            margin-bottom: 8px;
            box-shadow: 0 1px 4px rgba(7, 72, 145, 0.04);
        }}
        .seg-kpi-label {{
            font-size: 0.76rem;
            font-weight: 600;
            color: #55657A;
            text-transform: uppercase;
            letter-spacing: 0.03em;
        }}
        .seg-kpi-val {{
            font-size: 1.45rem;
            font-weight: 800;
            color: #1A2433;
            line-height: 1.2;
        }}
        h1, h2, h3 {{
            color: {SEG_AZUL} !important;
        }}
        .stTabs [data-baseweb="tab-list"] {{
            gap: 6px;
            border-bottom: 2px solid #E3EAF3;
        }}
        .stTabs [data-baseweb="tab"] {{
            background-color: #F4F7FB;
            border-radius: 8px 8px 0 0;
            padding: 8px 16px;
            font-weight: 600;
            color: #2B3B4E;
        }}
        .stTabs [aria-selected="true"] {{
            background-color: {SEG_AZUL} !important;
            color: #FFFFFF !important;
        }}
        .stButton > button[kind="primary"],
        .stFormSubmitButton > button[kind="primary"] {{
            background-color: {SEG_AZUL} !important;
            border-color: {SEG_AZUL} !important;
            color: #FFFFFF !important;
            font-weight: 600 !important;
            border-radius: 8px !important;
        }}
        .stButton > button[kind="primary"]:hover,
        .stFormSubmitButton > button[kind="primary"]:hover {{
            background-color: {SEG_CELESTE} !important;
            border-color: {SEG_CELESTE} !important;
        }}
        .stDownloadButton > button {{
            background-color: {SEG_VERDE} !important;
            border-color: {SEG_VERDE} !important;
            color: #FFFFFF !important;
            font-weight: 700 !important;
            border-radius: 8px !important;
        }}
        .stDownloadButton > button:hover {{
            opacity: 0.92;
        }}
        section[data-testid="stSidebar"] {{
            background-color: #F4F7FB;
            border-right: 1px solid #DCE5F0;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


aplicar_estilos_institucionales()


def _limpiar_estado_sesion_colegio():
    """Limpia cachés de formularios/matrices al cambiar de colegio para evitar mezclar datos en pantalla."""
    for k in list(st.session_state.keys()):
        if any(
            str(k).startswith(pref)
            for pref in ("prof_chk_", "curso_chk_", "ed_jp_", "jp_msg_", "ed_ciclos_")
        ):
            del st.session_state[k]


def _render_gestion_colegios_admin(colegios: list, key_prefix: str = "adm") -> None:
    """Bloque reutilizable para renombrar colegios, configurar PIN o crear un colegio nuevo."""
    mapa_col = {c["nombre"]: c for c in colegios}
    nombres_col = list(mapa_col.keys())
    st.caption(
        "Cada colegio tiene su propio esquema aislado en Supabase (`seg_admin_<colegio>`). "
        "Renombrar un colegio o cambiar su clave **no borra ni mueve sus datos**."
    )
    tab_ren, tab_new = st.tabs(["✏️ Renombrar / Clave", "➕ Nuevo colegio"])
    with tab_ren:
        with st.form(f"form_editar_colegio_{key_prefix}"):
            c_edit_nom = st.selectbox("Colegio a editar", options=nombres_col, key=f"sel_edit_col_{key_prefix}")
            c_obj = mapa_col[c_edit_nom]
            nuevo_nom = st.text_input("Nombre oficial del colegio", value=c_obj["nombre"])
            nuevo_pin = st.text_input(
                "Clave / PIN de acceso (déjalo vacío para acceso sin clave)",
                value=c_obj.get("pin_acceso") or "",
                type="password",
            )
            st.caption(f"Esquema de base de datos: `seg_admin_{c_obj['slug']}`")
            if st.form_submit_button("💾 Guardar cambios del colegio", use_container_width=True):
                if not nuevo_nom.strip():
                    st.error("El nombre no puede estar vacío.")
                else:
                    try:
                        actualizar_colegio(c_obj["id"], nuevo_nom.strip(), nuevo_pin.strip())
                        st.session_state.pop("_estado_bd_cache", None)
                        st.session_state.pop("_resumen_red_cache", None)
                        st.success(f"Colegio actualizado: **{nuevo_nom.strip()}**.")
                        st.rerun()
                    except Exception as ex:
                        st.error(f"No se pudo actualizar: {ex}")
    with tab_new:
        with st.form(f"form_nuevo_colegio_{key_prefix}"):
            nom_nuevo_c = st.text_input("Nombre del nuevo colegio", placeholder="Ej. Colegio San Alberto")
            pin_nuevo_c = st.text_input(
                "Clave / PIN inicial (opcional)",
                type="password",
                placeholder="Ej. 2027",
            )
            if st.form_submit_button("➕ Crear colegio con base independiente", use_container_width=True):
                if not nom_nuevo_c.strip():
                    st.error("Escribe un nombre para el colegio.")
                else:
                    try:
                        creado = crear_colegio(nom_nuevo_c.strip(), pin_nuevo_c.strip())
                        st.session_state.pop("_estado_bd_cache", None)
                        st.session_state.pop("_resumen_red_cache", None)
                        st.success(
                            f"Colegio **{creado['nombre']}** creado (esquema `seg_admin_{creado['slug']}`)."
                        )
                        st.rerun()
                    except Exception as ex:
                        st.error(f"No se pudo crear: {ex}")


def _render_portal_inicio(estado_bd: Dict) -> None:
    """Pantalla de inicio unificada: Gestión de Colegios vs Administración."""
    st.markdown('<div class="seg-color-bar"></div>', unsafe_allow_html=True)
    logo_b64 = _logo_base64()
    img_html = (
        f'<img src="data:image/png;base64,{logo_b64}" style="height:68px; margin-bottom:6px;" />'
        if logo_b64
        else ""
    )
    _, col_c, _ = st.columns([0.5, 3.2, 0.5])
    with col_c:
        st.markdown(
            f"""
            <div style="text-align:center; background:#FFFFFF; border:1px solid #E3EAF3;
                        border-top:5px solid {SEG_AZUL}; border-radius:14px; padding:24px 26px 18px 26px;
                        box-shadow:0 4px 14px rgba(7,72,145,0.08); margin-bottom:16px;">
                {img_html}
                <div style="font-size:1.65rem; font-weight:800; color:{SEG_AZUL};">Portal Fundación SEG</div>
                <div style="font-size:0.95rem; color:#4A5B70; margin-top:4px;">
                    Plataforma unificada de gestión diaria de colegios y paneles de administración de la red
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if estado_bd["usando_supabase"]:
            st.success(
                f"🟢 **Conectado a Supabase (PostgreSQL)** · {estado_bd['total_colegios']} colegio(s) activos en la red."
            )
        else:
            st.warning(
                "🟡 **Modo local (SQLite)** — No se detectó `DATABASE_URL` en Secrets."
            )

        c_col, c_adm = st.columns(2, gap="large")
        with c_col:
            with st.container(border=True):
                st.markdown(
                    f"""
                    <div style="border-top:5px solid {SEG_AZUL}; padding-top:12px; min-height:175px;">
                        <div style="font-size:1.3rem; font-weight:800; color:{SEG_AZUL}; margin-bottom:8px;">
                            🏫 Gestión de Colegios
                        </div>
                        <div style="font-size:0.92rem; color:#334155; line-height:1.45;">
                            Entra al perfil de cualquiera de los colegios de la red para trabajar en su base de datos independiente:
                            <b>horarios, mallas MINEDUC, docentes, disponibilidad, electivos y reemplazos del día a día</b>.
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                if st.button("🏫 Entrar a Gestión de Colegios", type="primary", use_container_width=True):
                    st.session_state["portal_modo"] = "colegios"
                    st.rerun()

        with c_adm:
            with st.container(border=True):
                st.markdown(
                    f"""
                    <div style="border-top:5px solid {SEG_VERDE}; padding-top:12px; min-height:175px;">
                        <div style="font-size:1.3rem; font-weight:800; color:{SEG_AZUL}; margin-bottom:8px;">
                            📊 Administración
                        </div>
                        <div style="font-size:0.92rem; color:#334155; line-height:1.45;">
                            Accede dentro de la misma página a todos los <b>paneles de gestión y seguimiento educativo (SEG-Panel)</b>,
                            el <b>resumen operativo de los 5 colegios</b> y la configuración de establecimientos y accesos.
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                if st.button("📊 Entrar a Administración", type="primary", use_container_width=True):
                    st.session_state["portal_modo"] = "administracion"
                    st.rerun()


def _render_modulo_administracion(estado_bd: Dict) -> None:
    """Módulo central de Administración con paneles embebidos (SEG-Panel y otros), resumen de red y gestión de colegios."""
    with st.sidebar:
        st.markdown('<div class="seg-color-bar"></div>', unsafe_allow_html=True)
        if LOGO_PATH.exists():
            cl, cc, cr = st.columns([1, 3, 1])
            cc.image(str(LOGO_PATH), use_container_width=True)
        st.markdown(
            f"<div style='text-align:center; margin-top:-4px; margin-bottom:10px;'>"
            f"<div style='font-size:1.05rem; font-weight:800; color:{SEG_AZUL};'>Administración SEG</div>"
            f"<div style='font-size:0.8rem; color:#55657A;'>Paneles y Vista de Red</div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        badge_bd = (
            "<span style='color:#15803D; font-weight:700;'>🟢 Supabase activo</span>"
            if estado_bd.get("usando_supabase") and estado_bd.get("conectado")
            else "<span style='color:#B45309; font-weight:700;'>🟡 SQLite local</span>"
        )
        st.markdown(
            f"<div style='background:#FFFFFF; border:1px solid #DCE5F0; border-left:4px solid {SEG_VERDE}; "
            f"border-radius:8px; padding:8px 10px; margin-bottom:10px; font-size:0.82rem;'>"
            f"{badge_bd}<br><b>{estado_bd.get('total_colegios', 0)}</b> colegios activos en la red"
            f"</div>",
            unsafe_allow_html=True,
        )
        if st.button("🏠 Volver al Inicio", use_container_width=True):
            st.session_state["portal_modo"] = "inicio"
            st.rerun()
        if st.button("🏫 Ir a Gestión de Colegios", type="primary", use_container_width=True):
            st.session_state["portal_modo"] = "colegios"
            st.rerun()

    st.markdown('<div class="seg-color-bar"></div>', unsafe_allow_html=True)
    logo_b64 = _logo_base64()
    img_hdr = f'<img src="data:image/png;base64,{logo_b64}" />' if logo_b64 else ""
    st.markdown(
        f"""
        <div class="seg-header">
            {img_hdr}
            <div>
                <div class="seg-header-title">Administración · Paneles Fundación SEG</div>
                <div class="seg-header-sub">
                    Acceso unificado a SEG-Panel, paneles de gestión, resumen operativo de la red y configuración de colegios
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_paneles, tab_red, tab_colegios = st.tabs(
        ["📈 Paneles (SEG-Panel y más)", "🏫 Resumen Operativo de la Red", "⚙️ Colegios y Accesos"]
    )

    with tab_paneles:
        paneles = listar_paneles_admin(solo_activos=True)
        if paneles:
            opciones_p = [f"{p.get('icono') or '📊'} {p['nombre']}" for p in paneles]
            idx_sel = 0
            if len(paneles) > 1:
                sel_lbl = st.radio(
                    "Selecciona el panel a visualizar:",
                    options=opciones_p,
                    horizontal=True,
                    key="radio_panel_admin",
                )
                idx_sel = opciones_p.index(sel_lbl)
            panel_act = paneles[idx_sel]
            url_panel = (panel_act.get("url") or "").strip()

            c_desc, c_alto, c_link = st.columns([3.2, 1.3, 1.3])
            with c_desc:
                st.markdown(f"### {panel_act.get('icono') or '📊'} {panel_act['nombre']}")
                if panel_act.get("descripcion"):
                    st.caption(panel_act["descripcion"])
            with c_alto:
                alto_panel = st.selectbox(
                    "Alto de vista",
                    options=[760, 900, 1100, 1300],
                    index=1,
                    format_func=lambda v: f"{v} px",
                    key="alto_iframe_panel",
                )
            with c_link:
                st.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
                if url_panel:
                    st.link_button("🔗 Abrir en pestaña nueva", url_panel, use_container_width=True)

            if url_panel:
                components.iframe(url_panel, height=alto_panel, scrolling=True)
            else:
                st.info(
                    f"Todavía no hay una dirección web configurada para **{panel_act['nombre']}**. "
                    "Pégala aquí una sola vez (por ejemplo tu enlace de Vercel de SEG-Panel) y quedará guardada en Supabase para todo el equipo."
                )
                with st.form(f"form_url_rapida_{panel_act['id']}"):
                    url_in = st.text_input(
                        "Dirección web pública del panel",
                        placeholder="Pega aquí el enlace completo de tu panel en Vercel o web",
                    )
                    if st.form_submit_button("💾 Guardar enlace y cargar panel", type="primary"):
                        u_clean = url_in.strip()
                        if not u_clean.startswith(("http://", "https://")):
                            st.error("El enlace debe comenzar con http:// o https://.")
                        else:
                            actualizar_panel_admin(
                                panel_act["id"],
                                panel_act["nombre"],
                                u_clean,
                                panel_act.get("descripcion", ""),
                                panel_act.get("icono", "📊"),
                            )
                            st.success("Enlace guardado. Cargando panel...")
                            st.rerun()

        st.divider()
        with st.expander("⚙️ Administrar paneles (editar enlaces o agregar nuevos paneles)", expanded=not paneles):
            t_ed_p, t_new_p = st.tabs(["✏️ Editar / Eliminar panel", "➕ Agregar nuevo panel"])
            with t_ed_p:
                if not paneles:
                    st.info("Aún no hay paneles registrados.")
                else:
                    mapa_p = {p["nombre"]: p for p in paneles}
                    nom_p_sel = st.selectbox("Panel a editar", options=list(mapa_p.keys()), key="sel_ed_panel")
                    p_obj = mapa_p[nom_p_sel]
                    with st.form("form_editar_panel_admin"):
                        c1, c2 = st.columns([3, 1])
                        n_nom = c1.text_input("Nombre del panel", value=p_obj["nombre"])
                        n_ico = c2.text_input("Ícono", value=p_obj.get("icono") or "📊")
                        n_url = st.text_input(
                            "Enlace del panel",
                            value=p_obj.get("url") or "",
                            placeholder="Pega aquí el enlace completo del panel",
                        )
                        n_desc = st.text_input("Descripción breve", value=p_obj.get("descripcion") or "")
                        b_g, b_e = st.columns([3, 1])
                        if b_g.form_submit_button("💾 Guardar panel", type="primary", use_container_width=True):
                            if not n_nom.strip():
                                st.error("El nombre no puede estar vacío.")
                            else:
                                actualizar_panel_admin(p_obj["id"], n_nom, n_url, n_desc, n_ico)
                                st.success("Panel actualizado.")
                                st.rerun()
                        if b_e.form_submit_button("🗑️ Eliminar", use_container_width=True):
                            eliminar_panel_admin(p_obj["id"])
                            st.success("Panel eliminado.")
                            st.rerun()
            with t_new_p:
                with st.form("form_nuevo_panel_admin"):
                    c1, c2 = st.columns([3, 1])
                    add_nom = c1.text_input("Nombre del nuevo panel", placeholder="Ej. Panel Financiero / Asistencia")
                    add_ico = c2.text_input("Ícono", value="📊")
                    add_url = st.text_input("Enlace público del panel", placeholder="Pega aquí el enlace completo")
                    add_desc = st.text_input("Descripción breve", placeholder="Ej. Reporte mensual de gestión")
                    if st.form_submit_button("➕ Agregar panel a Administración", type="primary", use_container_width=True):
                        if not add_nom.strip():
                            st.error("Escribe un nombre para el panel.")
                        else:
                            try:
                                crear_panel_admin(add_nom, add_url, add_desc, add_ico)
                                st.success(f"Panel **{add_nom.strip()}** agregado.")
                                st.rerun()
                            except Exception as ex:
                                st.error(f"No se pudo agregar: {ex}")

    with tab_red:
        c_tit_r, c_ref_r = st.columns([3.5, 1])
        c_tit_r.subheader("Estado operativo de los colegios de la red")
        if c_ref_r.button("🔄 Actualizar datos", use_container_width=True):
            st.session_state.pop("_resumen_red_cache", None)
            st.rerun()

        resumen = st.session_state.get("_resumen_red_cache")
        if resumen is None:
            with st.spinner("Consultando estado de los colegios en Supabase..."):
                resumen = obtener_resumen_red_colegios()
                st.session_state["_resumen_red_cache"] = resumen

        tot_cursos = sum(r["cursos"] for r in resumen)
        tot_profs = sum(r["profesores"] for r in resumen)
        tot_reemp = sum(r["reemplazos"] for r in resumen)

        k1, k2, k3, k4 = st.columns(4)
        k1.markdown(
            f'<div class="seg-kpi" style="border-top:4px solid {SEG_AZUL};">'
            f'<div class="seg-kpi-label">Colegios activos</div><div class="seg-kpi-val">{len(resumen)}</div></div>',
            unsafe_allow_html=True,
        )
        k2.markdown(
            f'<div class="seg-kpi" style="border-top:4px solid {SEG_VERDE};">'
            f'<div class="seg-kpi-label">Total cursos</div><div class="seg-kpi-val">{tot_cursos}</div></div>',
            unsafe_allow_html=True,
        )
        k3.markdown(
            f'<div class="seg-kpi" style="border-top:4px solid {SEG_MORADO};">'
            f'<div class="seg-kpi-label">Total docentes</div><div class="seg-kpi-val">{tot_profs}</div></div>',
            unsafe_allow_html=True,
        )
        k4.markdown(
            f'<div class="seg-kpi" style="border-top:4px solid {SEG_NARANJO};">'
            f'<div class="seg-kpi-label">Reemplazos reg.</div><div class="seg-kpi-val">{tot_reemp}</div></div>',
            unsafe_allow_html=True,
        )

        df_red = pd.DataFrame(
            [
                {
                    "Establecimiento": r["nombre"],
                    "Cursos": r["cursos"],
                    "Docentes": r["profesores"],
                    "Asignaturas": r["asignaturas"],
                    "Bloques programados": r["bloques_horario"],
                    "Reemplazos": r["reemplazos"],
                    "Clave": "🔒 Sí" if r["tiene_clave"] else "Abierto",
                    "Estado BD": "✅ Activa" if r["inicializado"] else "🆕 Sin inicializar",
                }
                for r in resumen
            ]
        )
        st.dataframe(df_red, use_container_width=True, hide_index=True)

        colegios_all = listar_colegios(solo_activos=True)
        mapa_jump = {c["nombre"]: c for c in colegios_all}
        if mapa_jump:
            st.markdown("#### Acceso rápido a un colegio")
            cj1, cj2 = st.columns([3, 1.3])
            nom_jump = cj1.selectbox(
                "Abrir directamente en Gestión de Colegios:",
                options=list(mapa_jump.keys()),
                key="sel_jump_colegio",
                label_visibility="collapsed",
            )
            if cj2.button("🏫 Abrir colegio", type="primary", use_container_width=True):
                col_obj = mapa_jump[nom_jump]
                _limpiar_estado_sesion_colegio()
                st.session_state["portal_modo"] = "colegios"
                st.session_state["colegio_activo"] = col_obj
                establecer_colegio_activo(col_obj["slug"])
                inited_slugs = st.session_state.setdefault("_db_inited_slugs", set())
                if col_obj["slug"] not in inited_slugs:
                    init_db()
                    inited_slugs.add(col_obj["slug"])
                st.rerun()

    with tab_colegios:
        st.subheader("Administrar establecimientos de la red")
        colegios_cfg = listar_colegios(solo_activos=True)
        _render_gestion_colegios_admin(colegios_cfg, key_prefix="adm_tab")


def _render_acceso_colegio() -> Dict:
    """Enrutador principal: Inicio unificado -> Gestión de Colegios o Administración."""
    try:
        if not st.session_state.get("_master_db_init_ok"):
            init_master_db()
            st.session_state["_master_db_init_ok"] = True
        estado_bd = st.session_state.get("_estado_bd_cache")
        if not estado_bd or not estado_bd.get("conectado"):
            estado_bd = verificar_estado_bd()
            st.session_state["_estado_bd_cache"] = estado_bd
    except Exception as e:
        st.error(f"Error al conectar con la base de datos: {e}")
        st.stop()

    if not estado_bd["conectado"]:
        st.error(
            f"No se pudo conectar a {estado_bd['motor']}: {estado_bd['error']}. "
            "Revisa `DATABASE_URL` en Settings → Secrets de Streamlit Cloud."
        )
        st.stop()

    modo = st.session_state.get("portal_modo", "inicio")

    if modo == "inicio":
        _render_portal_inicio(estado_bd)
        st.stop()

    if modo == "administracion":
        _render_modulo_administracion(estado_bd)
        st.stop()

    # Modo "colegios": si ya hay un colegio activo, continuar a la app del colegio
    colegio_activo = st.session_state.get("colegio_activo")
    if colegio_activo:
        slug_act = colegio_activo["slug"]
        establecer_colegio_activo(slug_act)
        inited_slugs = st.session_state.setdefault("_db_inited_slugs", set())
        if slug_act not in inited_slugs:
            init_db()
            inited_slugs.add(slug_act)
        estado_bd["esquema_colegio"] = obtener_esquema_activo() if estado_bd.get("usando_supabase") else f"seg_admin_{slug_act}.db"
        return colegio_activo

    # Pantalla centrada de selección de colegio dentro de Gestión de Colegios
    _, col_centro, _ = st.columns([1, 2.2, 1])
    with col_centro:
        st.markdown('<div class="seg-color-bar"></div>', unsafe_allow_html=True)
        nav_l, nav_r = st.columns(2)
        if nav_l.button("← Volver al Inicio", use_container_width=True):
            st.session_state["portal_modo"] = "inicio"
            st.rerun()
        if nav_r.button("📊 Ir a Administración", use_container_width=True):
            st.session_state["portal_modo"] = "administracion"
            st.rerun()

        logo_b64_login = _logo_base64()
        img_login = (
            f'<img src="data:image/png;base64,{logo_b64_login}" style="height:64px; margin-bottom:6px;" />'
            if logo_b64_login
            else ""
        )
        st.markdown(
            f"""
            <div style="text-align:center; background:#FFFFFF; border:1px solid #E3EAF3;
                        border-top:5px solid {SEG_AZUL}; border-radius:14px; padding:22px 24px 16px 24px;
                        box-shadow:0 4px 14px rgba(7,72,145,0.08); margin-bottom:14px; margin-top:8px;">
                {img_login}
                <div style="font-size:1.45rem; font-weight:800; color:{SEG_AZUL};">Gestión de Colegios · Red SEG</div>
                <div style="font-size:0.9rem; color:#4A5B70; margin-top:4px;">
                    Selecciona tu establecimiento para trabajar en su base de datos independiente
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if estado_bd["usando_supabase"]:
            st.success(
                f"🟢 **Conectado a Supabase (PostgreSQL)** · {estado_bd['total_colegios']} colegio(s) disponibles."
            )
        else:
            st.warning(
                "🟡 **Modo local (SQLite)** — No se detectó `DATABASE_URL` en Secrets."
            )

        colegios = listar_colegios(solo_activos=True)
        mapa_col = {c["nombre"]: c for c in colegios}
        nombres_col = list(mapa_col.keys())

        with st.form("form_login_colegio"):
            col_sel_nom = st.selectbox("🏫 Establecimiento", options=nombres_col)
            col_sel = mapa_col[col_sel_nom]
            requiere_pin = bool((col_sel.get("pin_acceso") or "").strip())
            pin_ingresado = st.text_input(
                "🔑 Clave / PIN del colegio" + ("" if requiere_pin else " (opcional — este colegio no tiene clave)"),
                type="password",
                placeholder="Ingresa la clave si tu colegio tiene una configurada",
            )
            btn_entrar = st.form_submit_button(
                f"Ingresar a {col_sel_nom}", type="primary", use_container_width=True
            )
            if btn_entrar:
                pin_real = (col_sel.get("pin_acceso") or "").strip()
                if pin_real and pin_ingresado.strip() != pin_real:
                    st.error("Clave incorrecta para este establecimiento.")
                else:
                    _limpiar_estado_sesion_colegio()
                    st.session_state["colegio_activo"] = col_sel
                    establecer_colegio_activo(col_sel["slug"])
                    init_db()
                    st.session_state.setdefault("_db_inited_slugs", set()).add(col_sel["slug"])
                    st.rerun()

        with st.expander("⚙️ Administrar colegios (renombrar, crear o configurar clave)", expanded=False):
            _render_gestion_colegios_admin(colegios, key_prefix="login")

    st.stop()


COLEGIO_ACTIVO = _render_acceso_colegio()
ESTADO_BD_ACTUAL = st.session_state.get("_estado_bd_cache") or verificar_estado_bd()


def obtener_api_key_gemini() -> str:
    try:
        if "GEMINI_API_KEY" in st.secrets and st.secrets["GEMINI_API_KEY"]:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    return st.session_state.get("gemini_api_key_input", "").strip()


def _limpiar_cache_matriz(prefix_key: str, entity_id: int = None):
    """Limpia el estado en caché de los checkboxes de una matriz para reflejar cambios guardados en BD."""
    pref = f"{prefix_key}_chk_{entity_id}_" if entity_id is not None else f"{prefix_key}_chk_"
    for k in [k for k in list(st.session_state.keys()) if str(k).startswith(pref)]:
        del st.session_state[k]


def render_matriz_disponibilidad(
    prefix_key: str,
    entity_id: int,
    bloqueados_actuales: set,
    info_jornada: dict,
    on_save_callback,
    titulo_ayuda: str,
    incluir_extra_docente: bool = False,
    bloque_almuerzo: int = None,
    etiqueta_almuerzo: str = "Almuerzo",
    bloques_ocultos: set = None,
    cursos_para_aplicar: list = None,
) -> int:
    """
    Componente reutilizable de matriz Días × Bloques (para Cursos y Docentes).
    Usa st.form para que marcar/desmarcar casillas sea instantáneo sin recargar la página en cada clic.
    Casilla marcada = ✅ PERMITIDO / DISPONIBLE; desmarcada = 🚫 BLOQUEADO.
    Retorna la cantidad de bloques DE CLASE habilitados actualmente guardados.
    """
    st.caption(titulo_ayuda)
    ocultos_set = set(bloques_ocultos or set())
    bloques_clase = info_jornada["bloques"]
    bloques_clase_editables = [b for b in bloques_clase if b != bloque_almuerzo and b not in ocultos_set]
    bloques_extra = info_jornada.get("bloques_extra_docente", []) if incluir_extra_docente else []
    bloques_todos = bloques_clase_editables + bloques_extra
    bloques_manana = info_jornada["bloques_manana"]
    bloques_tarde = [b for b in bloques_todos if b not in bloques_manana]
    alm_dif = bool(info_jornada.get("almuerzo_diferenciado"))
    b_alm_b = info_jornada.get("bloque_almuerzo_basica")
    b_alm_m = info_jornada.get("bloque_almuerzo_media")
    b_solo_m = info_jornada.get("bloque_solo_media")

    # Botones rápidos de preset
    b_all, b_v_tarde, b_solo_m_btn, b_none = st.columns(4)
    if b_all.button("✅ Habilitar todos", key=f"{prefix_key}_all_{entity_id}", use_container_width=True):
        on_save_callback(entity_id, [])
        _limpiar_cache_matriz(prefix_key, entity_id)
        st.rerun()
    if b_v_tarde.button("🚫 Bloquear viernes tarde", key=f"{prefix_key}_vt_{entity_id}", use_container_width=True):
        nuevos = set(bloqueados_actuales)
        for b in bloques_tarde:
            nuevos.add((4, b))
        on_save_callback(entity_id, sorted(nuevos))
        _limpiar_cache_matriz(prefix_key, entity_id)
        st.rerun()
    if b_solo_m_btn.button("🌅 Solo mañana", key=f"{prefix_key}_sm_{entity_id}", use_container_width=True):
        nuevos = [(d, b) for d in range(len(DIAS_SEMANA)) for b in bloques_tarde]
        on_save_callback(entity_id, nuevos)
        _limpiar_cache_matriz(prefix_key, entity_id)
        st.rerun()
    if b_none.button("🧹 Bloquear todos", key=f"{prefix_key}_none_{entity_id}", use_container_width=True):
        nuevos = [(d, b) for d in range(len(DIAS_SEMANA)) for b in bloques_todos]
        on_save_callback(entity_id, nuevos)
        _limpiar_cache_matriz(prefix_key, entity_id)
        st.rerun()

    # Formulario: marcar/desmarcar casillas NO recarga la página hasta presionar Guardar
    with st.form(f"{prefix_key}_form_{entity_id}"):
        cols_header = st.columns([2.2] + [1] * len(DIAS_SEMANA))
        cols_header[0].markdown("**Bloque / Horario**")
        for idx, d_nom in enumerate(DIAS_SEMANA):
            cols_header[idx + 1].markdown(f"**{d_nom}**")

        nuevos_bloqueados = []
        habilitados_count = 0

        for item in info_jornada["jornada"]:
            hi = str(item.get("hora_inicio") or "").strip()
            hf = str(item.get("hora_fin") or "").strip()
            hora_txt = f"{hi} - {hf}" if (hi and hf) else (hi or hf)
            suf_hora = f" ({hora_txt})" if hora_txt else ""
            if item["tipo"] != "clase":
                icono = "☕" if item["tipo"] == "recreo" else "🍽️"
                st.markdown(
                    f"<div style='background:#F4F7FB; border-left:4px solid "
                    f"{SEG_VERDE if item['tipo']=='recreo' else SEG_NARANJO}; "
                    f"padding:3px 10px; border-radius:4px; font-size:0.82rem; color:#4A5B70; margin:3px 0;'>"
                    f"{icono} <strong>{item['etiqueta']}</strong>{suf_hora}</div>",
                    unsafe_allow_html=True,
                )
                continue

            b = item["numero_bloque"]
            if b in ocultos_set:
                st.markdown(
                    f"<div style='background:#F3F4F6; border-left:4px solid #9CA3AF; "
                    f"padding:4px 10px; border-radius:4px; font-size:0.82rem; color:#6B7280; margin:3px 0;'>"
                    f"🏁 <strong>Bloque {b}</strong>{suf_hora} — <em>Solo Enseñanza Media (Básica ya terminó su jornada)</em></div>",
                    unsafe_allow_html=True,
                )
                continue
            if bloque_almuerzo is not None and b == bloque_almuerzo:
                st.markdown(
                    f"<div style='background:#FDF1E6; border-left:4px solid {SEG_NARANJO}; "
                    f"padding:4px 10px; border-radius:4px; font-size:0.82rem; color:#9A4D09; margin:3px 0;'>"
                    f"🍽️ <strong>{etiqueta_almuerzo} (Bloque {b})</strong>{suf_hora} — <em>Turno automático (sin clases)</em></div>",
                    unsafe_allow_html=True,
                )
                continue

            turno_ico = "🌅" if item["es_manana"] else "🌇"
            nota_alm = ""
            if incluir_extra_docente and alm_dif:
                if b == b_alm_b:
                    nota_alm = " _(🍽️ Alm. Bás / Media)_"
                elif b == b_alm_m:
                    nota_alm = " _(🍽️ Alm. Med / Bás)_"
                elif b_solo_m is not None and b == b_solo_m:
                    nota_alm = " _(Solo Media)_"
            cols = st.columns([2.2] + [1] * len(DIAS_SEMANA))
            cols[0].write(f"{turno_ico} **Bloque {b}**{suf_hora}{nota_alm}")

            for d_idx in range(len(DIAS_SEMANA)):
                permitido = cols[d_idx + 1].checkbox(
                    "Permitido",
                    value=(d_idx, b) not in bloqueados_actuales,
                    key=f"{prefix_key}_chk_{entity_id}_{d_idx}_{b}",
                    label_visibility="collapsed",
                )
                if permitido:
                    habilitados_count += 1
                else:
                    nuevos_bloqueados.append((d_idx, b))

        hab_extra_count = 0
        if bloques_extra:
            st.markdown(
                f"<div style='background:#EDF5FC; border-left:4px solid {SEG_AZUL}; "
                f"padding:4px 10px; border-radius:4px; font-size:0.82rem; color:{SEG_AZUL}; margin:8px 0 4px 0;'>"
                f"📝 <strong>Bloques post-clases / No lectivos (solo docentes — salida más tarde)</strong></div>",
                unsafe_allow_html=True,
            )
            for b_ex in bloques_extra:
                cols = st.columns([2.2] + [1] * len(DIAS_SEMANA))
                cols[0].write(f"📝 **Bloque {b_ex}** _(Post-clases)_")
                for d_idx in range(len(DIAS_SEMANA)):
                    permitido = cols[d_idx + 1].checkbox(
                        "Presente",
                        value=(d_idx, b_ex) not in bloqueados_actuales,
                        key=f"{prefix_key}_chk_{entity_id}_{d_idx}_{b_ex}",
                        label_visibility="collapsed",
                    )
                    if permitido:
                        hab_extra_count += 1
                    else:
                        nuevos_bloqueados.append((d_idx, b_ex))

        total_posibles = len(DIAS_SEMANA) * len(bloques_clase_editables)
        extra_txt = (
            f" · Post-clases activos: **{hab_extra_count}**/{len(DIAS_SEMANA) * len(bloques_extra)}"
            if bloques_extra
            else ""
        )
        st.caption(
            f"Bloques de clase habilitados: **{habilitados_count}** de {total_posibles}{extra_txt} "
            f"(bloqueados: **{len(nuevos_bloqueados)}**). Marca o desmarca todos los que quieras y guarda de una sola vez."
        )
        alcance_copia = "Solo este curso"
        if cursos_para_aplicar:
            c_alc, c_btn = st.columns([2.2, 1.5])
            alcance_copia = c_alc.selectbox(
                "Aplicar esta matriz al guardar a:",
                options=[
                    "Solo este curso",
                    "Todos los cursos de Básica",
                    "Todos los cursos de Media",
                    "Todos los cursos del colegio",
                ],
                key=f"{prefix_key}_alc_{entity_id}",
            )
            c_btn.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
            submit_mat = c_btn.form_submit_button("💾 Guardar matriz", type="primary", use_container_width=True)
        else:
            submit_mat = st.form_submit_button("💾 Guardar matriz", type="primary", use_container_width=True)

        if submit_mat:
            if cursos_para_aplicar and alcance_copia != "Solo este curso":
                if alcance_copia == "Todos los cursos de Básica":
                    destinos = [c["id"] for c in cursos_para_aplicar if _es_curso_basica(c)]
                elif alcance_copia == "Todos los cursos de Media":
                    destinos = [c["id"] for c in cursos_para_aplicar if _es_curso_media(c)]
                else:
                    destinos = [c["id"] for c in cursos_para_aplicar]
                for cid_dest in destinos:
                    on_save_callback(cid_dest, nuevos_bloqueados)
                    _limpiar_cache_matriz(prefix_key, cid_dest)
                st.success(f"Matriz guardada en {len(destinos)} curso(s) a la vez.")
            else:
                on_save_callback(entity_id, nuevos_bloqueados)
                _limpiar_cache_matriz(prefix_key, entity_id)
                st.success("Matriz guardada.")
            st.rerun()

    return habilitados_count


def construir_grilla_horario(
    horario: list,
    info_jornada: dict,
    filtro_campo: str,
    filtro_id: int,
    modo: str,
    bloqueados_set: set = None,
    horario_electivos: list = None,
    jornada_prof: dict = None,
    bloque_almuerzo: int = None,
    etiqueta_almuerzo: str = "Almuerzo",
    bloques_ocultos: set = None,
) -> pd.DataFrame:
    ocultos_set = set(bloques_ocultos or set())
    bloques_clase = info_jornada["bloques"]
    matriz = {dia: {b: "" for b in bloques_clase} for dia in DIAS_SEMANA}
    alm_dif = bool(info_jornada.get("almuerzo_diferenciado"))
    b_alm_b = info_jornada.get("bloque_almuerzo_basica")
    b_alm_m = info_jornada.get("bloque_almuerzo_media")
    b_solo_m = info_jornada.get("bloque_solo_media")

    if bloqueados_set:
        for d_idx, b in bloqueados_set:
            if 0 <= d_idx < len(DIAS_SEMANA) and b in matriz[DIAS_SEMANA[d_idx]]:
                matriz[DIAS_SEMANA[d_idx]][b] = "🚫 Bloqueado"

    for h in horario:
        if h[filtro_campo] == filtro_id and h["bloque"] in matriz[DIAS_SEMANA[h["dia"]]]:
            dia_nom = DIAS_SEMANA[h["dia"]]
            if modo == "curso":
                celda = f"{h['asignatura_nombre']} ({h['profesor_nombre']})"
            else:
                celda = f"{h['curso_nombre']} ({h['asignatura_nombre']})"
            matriz[dia_nom][h["bloque"]] = celda

    for he in (horario_electivos or []):
        dia_nom = DIAS_SEMANA[he["dia"]]
        if he["bloque"] not in matriz[dia_nom]:
            continue
        if modo == "curso" and filtro_id in he["curso_ids"]:
            profs_txt = ", ".join(
                f"{d['etiqueta_seccion']}: {d['profesor_nombre']}"
                if d.get("etiqueta_seccion")
                else d["profesor_nombre"]
                for d in he["docentes"]
            )
            matriz[dia_nom][he["bloque"]] = f"🔀 {he['electivo_nombre']} ({profs_txt})"
        elif modo == "profesor" and filtro_id in he["profesor_ids"]:
            doc_info = next((d for d in he["docentes"] if d["profesor_id"] == filtro_id), {})
            sec = doc_info.get("etiqueta_seccion", "")
            cursos_txt = " + ".join(c["curso_nombre"] for c in he["cursos"])
            sec_txt = f" · {sec}" if sec else ""
            matriz[dia_nom][he["bloque"]] = f"🔀 {he['electivo_nombre']}{sec_txt} ({cursos_txt})"

    filas = []
    for item in info_jornada["jornada"]:
        hi = str(item.get("hora_inicio") or "").strip()
        hf = str(item.get("hora_fin") or "").strip()
        hora_txt = f"{hi} - {hf}" if (hi and hf) else (hi or hf)
        if item["tipo"] == "clase":
            b = item["numero_bloque"]
            if b in ocultos_set:
                continue
            if modo == "curso" and bloque_almuerzo is not None and b == bloque_almuerzo:
                lbl = f"{etiqueta_almuerzo} (B{b}) · {hora_txt}" if hora_txt else f"{etiqueta_almuerzo} (B{b})"
                fila = {"Horario": lbl}
                for dia_nom in DIAS_SEMANA:
                    fila[dia_nom] = f"🍽️ {etiqueta_almuerzo}"
            else:
                suf_doc = ""
                if modo == "profesor" and alm_dif:
                    if b == b_alm_b:
                        suf_doc = " · Alm. Bás / Media"
                    elif b == b_alm_m:
                        suf_doc = " · Alm. Med / Bás"
                    elif b_solo_m is not None and b == b_solo_m:
                        suf_doc = " · Solo Media"
                lbl = f"Bloque {b}{suf_doc} · {hora_txt}" if hora_txt else f"Bloque {b}{suf_doc}"
                fila = {"Horario": lbl}
                for dia_nom in DIAS_SEMANA:
                    val = matriz[dia_nom][b]
                    if modo == "profesor" and alm_dif and val == "" and b in (b_alm_b, b_alm_m):
                        otro_b = b_alm_m if b == b_alm_b else b_alm_b
                        val_otro = matriz[dia_nom].get(otro_b, "")
                        if val_otro and not val_otro.startswith("🚫"):
                            val = "🍽️ Almuerzo"
                    fila[dia_nom] = val
        else:
            icono = "☕" if item["tipo"] == "recreo" else "🍽️"
            etiqueta = f"{icono} {item['etiqueta']}"
            lbl = f"{item['etiqueta']} ({hora_txt})" if hora_txt else item["etiqueta"]
            fila = {"Horario": lbl}
            for dia_nom in DIAS_SEMANA:
                fila[dia_nom] = etiqueta
        filas.append(fila)

    if modo == "profesor":
        for b_ex in info_jornada.get("bloques_extra_docente", []):
            fila = {"Horario": f"Bloque {b_ex} · Post-clases"}
            for d_idx, dia_nom in enumerate(DIAS_SEMANA):
                if bloqueados_set and (d_idx, b_ex) in bloqueados_set:
                    fila[dia_nom] = "🚫 Fuera de jornada"
                elif jornada_prof and d_idx in jornada_prof:
                    jd = jornada_prof[d_idx]
                    if not jd.get("asiste", True) or b_ex > int(jd.get("bloque_salida", 99)) or b_ex < int(jd.get("bloque_llegada", 1)):
                        fila[dia_nom] = "🚫 Fuera de jornada"
                    else:
                        fila[dia_nom] = "📝 No lectivo / En colegio"
                else:
                    fila[dia_nom] = "📝 No lectivo / En colegio"
            filas.append(fila)

    return pd.DataFrame(filas)


def estilizar_grilla_horario(df: pd.DataFrame):
    def resaltar_fila(row):
        h = str(row.iloc[0]).lower()
        if "recreo" in h:
            return ["background-color: #F1F8E4; color: #3D5A0F; font-weight: 600;" for _ in row]
        if "almuerzo" in h:
            return ["background-color: #FDF1E6; color: #9A4D09; font-weight: 600;" for _ in row]
        estilos = []
        for val in row:
            sval = str(val)
            if sval.startswith("🚫"):
                estilos.append("background-color: #F3F4F6; color: #9CA3AF;")
            elif sval.startswith("🍽️"):
                estilos.append("background-color: #FDF1E6; color: #9A4D09; font-weight: 600;")
            elif sval.startswith("🔀"):
                estilos.append("background-color: #F4ECF7; color: #5B2466; font-weight: 600;")
            elif sval.startswith("📝"):
                estilos.append("background-color: #EDF5FC; color: #074891; font-weight: 500;")
            else:
                estilos.append("")
        return estilos

    return df.style.apply(resaltar_fila, axis=1)


def construir_grilla_disponibles(
    matriz_disponibles: dict,
    info_jornada: dict,
) -> pd.DataFrame:
    filas = []
    for item in info_jornada["jornada"]:
        hi = str(item.get("hora_inicio") or "").strip()
        hf = str(item.get("hora_fin") or "").strip()
        hora_txt = f"{hi} - {hf}" if (hi and hf) else (hi or hf)
        if item["tipo"] == "clase":
            b = item["numero_bloque"]
            lbl = f"Bloque {b} · {hora_txt}" if hora_txt else f"Bloque {b}"
            fila = {"Horario": lbl}
            for d_idx, dia_nom in enumerate(DIAS_SEMANA):
                profs = matriz_disponibles.get(d_idx, {}).get(b, [])
                if profs:
                    fila[dia_nom] = ", ".join(p["nombre"] for p in profs)
                else:
                    fila[dia_nom] = "🚫 Sin disponibles"
        else:
            icono = "☕" if item["tipo"] == "recreo" else "🍽️"
            etiqueta = f"{icono} {item['etiqueta']}"
            lbl = f"{item['etiqueta']} ({hora_txt})" if hora_txt else item["etiqueta"]
            fila = {"Horario": lbl}
            for dia_nom in DIAS_SEMANA:
                fila[dia_nom] = etiqueta
        filas.append(fila)
    return pd.DataFrame(filas)


def exportar_horarios_excel(
    horario: list,
    info_jornada: dict,
    cursos: list,
    profesores: list,
    bloqueos_cursos_all: list,
    indisp_all: list,
    horario_electivos: list = None,
    matriz_disponibles: dict = None,
    jornadas_profesores_all: dict = None,
) -> bytes:
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for c in cursos:
            bloq_c = {(d, b) for (cid, d, b) in bloqueos_cursos_all if cid == c["id"]}
            ciclo_c = obtener_ciclo_curso(c)
            b_alm_c = obtener_bloque_almuerzo_curso(c, info_jornada)
            etq_alm_c = "Almuerzo Media" if ciclo_c == "media" else "Almuerzo Básica"
            b_solo_m = info_jornada.get("bloque_solo_media")
            bloq_oc = {b_solo_m} if (ciclo_c == "basica" and b_solo_m is not None) else None
            df = construir_grilla_horario(
                horario, info_jornada, "curso_id", c["id"], "curso", bloq_c, horario_electivos,
                bloque_almuerzo=b_alm_c, etiqueta_almuerzo=etq_alm_c, bloques_ocultos=bloq_oc,
            )
            df.to_excel(writer, sheet_name=c["nombre"][:31], index=False)
        for p in profesores:
            bloq_p = {(d, b) for (pid, d, b) in indisp_all if pid == p["id"]}
            j_p = (jornadas_profesores_all or {}).get(p["id"], {})
            df = construir_grilla_horario(
                horario, info_jornada, "profesor_id", p["id"], "profesor", bloq_p, horario_electivos, j_p
            )
            df.to_excel(writer, sheet_name=f"Prof {p['nombre']}"[:31], index=False)
        if matriz_disponibles is not None:
            df_disp = construir_grilla_disponibles(matriz_disponibles, info_jornada)
            df_disp.to_excel(writer, sheet_name="Disponibles Reemplazos", index=False)
    return output.getvalue()


def validar_conflictos_celda(
    curso_id: int,
    dia: int,
    bloque: int,
    profesor_id: int,
    horario: list,
    horario_electivos: list,
    bloqueos_cursos_all: list,
    indisp_all: list,
    ignorar_celdas: set = None,
    cursos_profesor_all: dict = None,
    info_jornada: dict = None,
) -> list:
    alertas = []
    ignorar = ignorar_celdas or set()
    if cursos_profesor_all:
        permitidos = cursos_profesor_all.get(profesor_id, [])
        if permitidos and curso_id not in permitidos:
            alertas.append("Este docente no tiene asignado este curso/ciclo en su perfil.")
    if (curso_id, dia, bloque) in set(bloqueos_cursos_all):
        alertas.append(f"El curso tiene bloqueado el {DIAS_SEMANA[dia]} B{bloque} en su matriz (o turno de almuerzo).")
    if (profesor_id, dia, bloque) in set(indisp_all):
        alertas.append(f"El docente está marcado como no disponible el {DIAS_SEMANA[dia]} B{bloque}.")
    for h in horario:
        if h["dia"] == dia and h["bloque"] == bloque and h["profesor_id"] == profesor_id:
            if (h["curso_id"], dia, bloque) not in ignorar:
                alertas.append(
                    f"Tope docente: {h['profesor_nombre']} ya hace {h['asignatura_nombre']} en {h['curso_nombre']} el {DIAS_SEMANA[dia]} B{bloque}."
                )
    for he in horario_electivos:
        if he["dia"] == dia and he["bloque"] == bloque:
            if profesor_id in he["profesor_ids"]:
                alertas.append(
                    f"Tope con electivo: el docente participa en '{he['electivo_nombre']}' el {DIAS_SEMANA[dia]} B{bloque}."
                )
            if curso_id in he["curso_ids"]:
                alertas.append(
                    f"Tope con electivo: el curso tiene '{he['electivo_nombre']}' el {DIAS_SEMANA[dia]} B{bloque}."
                )
    if info_jornada and info_jornada.get("almuerzo_diferenciado"):
        b_ab = info_jornada.get("bloque_almuerzo_basica")
        b_am = info_jornada.get("bloque_almuerzo_media")
        if b_ab is not None and b_am is not None and b_ab != b_am and bloque in (b_ab, b_am):
            otro_b = b_am if bloque == b_ab else b_ab
            ocupa_otro = any(
                h["dia"] == dia and h["bloque"] == otro_b and h["profesor_id"] == profesor_id
                and (h["curso_id"], dia, otro_b) not in ignorar
                for h in horario
            ) or any(
                he["dia"] == dia and he["bloque"] == otro_b and profesor_id in he["profesor_ids"]
                for he in horario_electivos
            )
            if ocupa_otro:
                alertas.append(
                    f"Sin almuerzo docente: el docente ya tiene clase el {DIAS_SEMANA[dia]} en B{otro_b}; quedaría sin bloque libre para almorzar."
                )
    return alertas


def _es_curso_basica(c: dict) -> bool:
    return obtener_ciclo_curso(c) == "basica"


def _es_curso_media(c: dict) -> bool:
    return obtener_ciclo_curso(c) == "media"


def _resolver_cursos_por_ciclo(ciclo_sel: str, cursos_manual: list, cursos_todos: list) -> list:
    if ciclo_sel == "Todos los cursos":
        return []
    if ciclo_sel == "Solo Básica":
        return [c["id"] for c in cursos_todos if _es_curso_basica(c)]
    if ciclo_sel == "Solo Media":
        return [c["id"] for c in cursos_todos if _es_curso_media(c)]
    return [c["id"] for c in cursos_manual]


# --- Carga de datos globales ---
info_jornada = obtener_info_bloques_clase()
cursos = listar_cursos()
asignaturas = listar_asignaturas()
profesores = listar_profesores()
cargas = listar_carga_academica()
electivos = listar_electivos()
reglas_todas = listar_reglas(solo_activas=False)
reglas_activas = [r for r in reglas_todas if r["activa"]]
horario_actual = obtener_horario()
horario_electivos_actual = obtener_horario_electivos()
bloqueos_cursos_all = obtener_bloqueos_curso()
bloqueos_cursos_efectivos = obtener_bloqueos_efectivos_cursos(cursos, bloqueos_cursos_all, info_jornada)
indisp_all = obtener_indisponibilidades()
jornadas_profesores_all = obtener_jornada_profesor()
cursos_profesor_all = obtener_cursos_profesor()
curso_id_to_nom = {c["id"]: c["nombre"] for c in cursos}
matriz_disponibles = (
    construir_matriz_disponibles_reemplazos(
        profesores=profesores,
        horario=horario_actual,
        horario_electivos=horario_electivos_actual,
        indisponibilidades=indisp_all,
        jornadas_profesores=jornadas_profesores_all,
        info_jornada=info_jornada,
    )
    if (horario_actual or horario_electivos_actual)
    else {}
)

# --- Sidebar institucional ---
with st.sidebar:
    st.markdown('<div class="seg-color-bar"></div>', unsafe_allow_html=True)
    if LOGO_PATH.exists():
        col_l, col_c, col_r = st.columns([1, 3, 1])
        col_c.image(str(LOGO_PATH), use_container_width=True)
    st.markdown(
        f"<div style='text-align:center; margin-top:-4px; margin-bottom:10px;'>"
        f"<div style='font-size:1.05rem; font-weight:800; color:{SEG_AZUL};'>SEG-Admin</div>"
        f"<div style='font-size:0.8rem; color:#55657A;'>Red de Colegios · Horarios y Reemplazos</div>"
        f"</div>",
        unsafe_allow_html=True,
    )

    badge_bd = (
        f"<span style='color:#15803D; font-weight:700;'>🟢 Supabase</span> · <code>{ESTADO_BD_ACTUAL['esquema_colegio']}</code>"
        if ESTADO_BD_ACTUAL.get("usando_supabase") and ESTADO_BD_ACTUAL.get("conectado")
        else f"<span style='color:#B45309; font-weight:700;'>🟡 SQLite local</span> · <code>{ESTADO_BD_ACTUAL['esquema_colegio']}</code>"
    )
    st.markdown(
        f"<div style='background:#FFFFFF; border:1px solid #DCE5F0; border-left:4px solid {SEG_AZUL}; "
        f"border-radius:8px; padding:8px 10px; margin-bottom:8px;'>"
        f"<div style='font-size:0.72rem; color:#55657A; text-transform:uppercase; font-weight:700;'>Colegio activo</div>"
        f"<div style='font-size:0.98rem; font-weight:800; color:{SEG_AZUL}; margin-bottom:3px;'>🏫 {COLEGIO_ACTIVO['nombre']}</div>"
        f"<div style='font-size:0.74rem; color:#334155;'>{badge_bd}</div>"
        f"</div>",
        unsafe_allow_html=True,
    )
    if st.button("🔄 Cambiar colegio", use_container_width=True):
        _limpiar_estado_sesion_colegio()
        st.session_state.pop("colegio_activo", None)
        st.session_state["portal_modo"] = "colegios"
        st.rerun()

    b_adm, b_ini = st.columns(2)
    if b_adm.button("📊 Admin", use_container_width=True, help="Ir a Administración y Paneles"):
        st.session_state["portal_modo"] = "administracion"
        st.rerun()
    if b_ini.button("🏠 Inicio", use_container_width=True, help="Volver al Portal Inicio"):
        st.session_state["portal_modo"] = "inicio"
        st.rerun()

    k1, k2 = st.columns(2)
    k1.markdown(
        f'<div class="seg-kpi" style="border-top:4px solid {SEG_AZUL};">'
        f'<div class="seg-kpi-label">Cursos</div><div class="seg-kpi-val">{len(cursos)}</div></div>',
        unsafe_allow_html=True,
    )
    k2.markdown(
        f'<div class="seg-kpi" style="border-top:4px solid {SEG_VERDE};">'
        f'<div class="seg-kpi-label">Docentes</div><div class="seg-kpi-val">{len(profesores)}</div></div>',
        unsafe_allow_html=True,
    )
    k3, k4 = st.columns(2)
    k3.markdown(
        f'<div class="seg-kpi" style="border-top:4px solid {SEG_MORADO};">'
        f'<div class="seg-kpi-label">Bloques</div><div class="seg-kpi-val">{len(horario_actual) + len(horario_electivos_actual)}</div></div>',
        unsafe_allow_html=True,
    )
    k4.markdown(
        f'<div class="seg-kpi" style="border-top:4px solid {SEG_NARANJO};">'
        f'<div class="seg-kpi-label">Reglas IA</div><div class="seg-kpi-val">{len(reglas_activas)}</div></div>',
        unsafe_allow_html=True,
    )

    st.divider()
    with st.expander("🔑 API Key de Gemini (Reglas IA)", expanded=False):
        st.caption(
            "Traduce restricciones en español a reglas matemáticas OR-Tools. "
            "En Streamlit Cloud puedes guardarla en Secrets como `GEMINI_API_KEY`."
        )
        st.text_input(
            "GEMINI_API_KEY",
            type="password",
            key="gemini_api_key_input",
            placeholder="AQ... o AIza...",
        )
        if obtener_api_key_gemini():
            st.success("API Key lista.")
        else:
            st.info("Sin API Key (puedes usar el constructor manual).")

    st.divider()
    if st.button(
        "🔄 Cargar datos de ejemplo MINEDUC",
        use_container_width=True,
        help="Reemplaza los datos SOLO del colegio activo por un colegio de ejemplo.",
    ):
        cargar_datos_ejemplo()
        _limpiar_estado_sesion_colegio()
        st.toast(f"Datos de ejemplo cargados en {COLEGIO_ACTIVO['nombre']}.")
        st.rerun()

# --- Encabezado institucional principal ---
logo_b64 = _logo_base64()
img_tag = f'<img src="data:image/png;base64,{logo_b64}" alt="Logo Fundación SEG" />' if logo_b64 else ""
st.markdown('<div class="seg-color-bar"></div>', unsafe_allow_html=True)
st.markdown(
    f"""
    <div class="seg-header">
        {img_tag}
        <div>
            <div class="seg-header-title">Fundación SEG · {COLEGIO_ACTIVO['nombre']}</div>
            <div class="seg-header-sub">Horarios, operación diaria y reemplazos en tiempo real · Base aislada ({ESTADO_BD_ACTUAL['esquema_colegio']})</div>
            <div>
                <span class="seg-pill" style="background:{SEG_AZUL};">Cursos y Matrices</span>
                <span class="seg-pill" style="background:{SEG_VERDE};">Malla MINEDUC</span>
                <span class="seg-pill" style="background:{SEG_MORADO};">Prioridades Flexibles + IA</span>
                <span class="seg-pill" style="background:{SEG_NARANJO};">Reemplazos</span>
            </div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- Menú principal guiado paso a paso ---
tab_admin, tab_generar, tab_horarios, tab_reemplazos, tab_reglas_ia = st.tabs(
    [
        "🗂️ 1. Configuración Base",
        "⚙️ 2. Generar Horarios",
        "📅 3. Ver, Editar y Exportar",
        "🔁 4. Reemplazos",
        "🤖 5. Reglas con IA",
    ]
)

# ==============================================================================
# TAB 1: CONFIGURACIÓN BASE (PASO A PASO: DOCENTES · ASIGNATURAS · CURSOS · ELECTIVOS · JORNADA)
# ==============================================================================
with tab_admin:
    sub_importar, sub_docentes, sub_asig, sub_cursos, sub_electivos, sub_jornada = st.tabs(
        [
            "📥 0) Importar desde Excel",
            "👩‍🏫 1) Docentes (Llegada/Salida y Matriz)",
            "📚 2) Asignaturas y Prioridades",
            "🎓 3) Cursos (Matriz y Carga Docente)",
            "🔀 4) Electivos (Cursos Mezclados)",
            "⏰ 5) Jornada y Recreos",
        ]
    )

    # --------------------------------------------------------------------------
    # 0. IMPORTADOR DE EXCEL DE CARGA HORARIA (FÓRMULAS EN W + COLORES + JEFATURA + ELECTIVOS)
    # --------------------------------------------------------------------------
    with sub_importar:
        st.subheader("Importar base desde Excel de Carga Horaria (.xlsx)")
        st.write(
            "Sube la planilla del colegio (formato **Asignaturas en col. A**, **Cursos en cols. B–S**, "
            "**Docentes en col. V** y **fórmulas de horas lectivas en col. W**). "
            "SEG-Admin lee las fórmulas de la columna W, usa los colores de celda y la hoja **JEFATURA** como respaldo, "
            "y deduce automáticamente las asignaturas y los **cursos semi-asignados** de cada docente."
        )

        archivo_xlsx = st.file_uploader(
            "Selecciona tu archivo Excel (.xlsx)",
            type=["xlsx"],
            key="uploader_carga_excel",
        )

        if archivo_xlsx is not None:
            file_bytes = archivo_xlsx.getvalue()
            try:
                hojas_disponibles, idx_sugerido = listar_hojas_excel(file_bytes)
                ci1, ci2, ci3 = st.columns([1.4, 1.8, 1.8])
                hoja_sel = ci1.selectbox(
                    "Hoja principal de carga:",
                    options=hojas_disponibles,
                    index=idx_sugerido,
                    key="imp_hoja_sel",
                )
                usar_jef = ci2.checkbox(
                    "Usar hoja JEFATURA (Orientación, Consejo y Parvulario)",
                    value=True,
                    key="imp_usar_jef",
                )
                sep_el = ci3.checkbox(
                    "Separar electivos e importar hoja ELECTIVOS",
                    value=True,
                    key="imp_sep_el",
                )

                analisis = analizar_excel_carga(
                    file_bytes=file_bytes,
                    sheet_name=hoja_sel,
                    usar_jefatura_hoja=usar_jef,
                    separar_electivos=sep_el,
                )

                m1, m2, m3, m4, m5 = st.columns(5)
                m1.metric("Cursos", len(analisis["cursos"]))
                m2.metric("Asignaturas", len(analisis["asignaturas"]))
                m3.metric("Docentes", len(analisis["profesores"]))
                m4.metric("Cargas Profe→Curso", len(analisis["cargas"]))
                m5.metric("Electivos compartidos", len(analisis["electivos"]))

                if analisis["sin_asignar"]:
                    st.warning(
                        f"⚠️ Hay **{len(analisis['sin_asignar'])}** celda(s) con horas que no tenían fórmula, color único ni jefatura asociada. "
                        "Puedes revisarlas en la pestaña **Avisos** y asignarlas luego en **3) Cursos**."
                    )
                if analisis["conflictos_formula"]:
                    st.info(
                        f"ℹ️ Se detectaron **{len(analisis['conflictos_formula'])}** detalle(s) resueltos automáticamente (ej. celdas repetidas en dos fórmulas desempatadas por color)."
                    )

                pv_prof, pv_cargas, pv_el, pv_av = st.tabs(
                    [
                        f"👩‍🏫 Docentes ({len(analisis['profesores'])})",
                        f"📋 Cargas ({len(analisis['cargas'])})",
                        f"🔀 Electivos ({len(analisis['electivos'])})",
                        f"⚠️ Avisos ({len(analisis['sin_asignar']) + len(analisis['conflictos_formula'])})",
                    ]
                )
                with pv_prof:
                    df_pv_p = pd.DataFrame(
                        [
                            {
                                "Docente": p["nombre"],
                                "Asignaturas detectadas": p["especialidades"],
                                "Cursos semi-asignados": ", ".join(p["cursos_asignados"]) or "Todos",
                                "Contrato (h)": p["horas_contrato"],
                                "Lectivas (sala)": p["horas_en_sala"],
                                "No lectivas": p["horas_no_lectivas"],
                            }
                            for p in analisis["profesores"]
                        ]
                    )
                    st.dataframe(df_pv_p, use_container_width=True, hide_index=True)
                with pv_cargas:
                    if analisis["cargas"]:
                        st.dataframe(pd.DataFrame(analisis["cargas"]), use_container_width=True, hide_index=True)
                    else:
                        st.info("No se detectaron cargas regulares en esta hoja.")
                with pv_el:
                    if analisis["electivos"]:
                        df_pv_e = pd.DataFrame(
                            [
                                {
                                    "Electivo": e["nombre"],
                                    "Horas/sem": e["horas_semanales"],
                                    "Cursos mezclados": ", ".join(e["cursos"]),
                                    "Docentes y secciones": " · ".join(f"{d[0]} ({d[1]})" for d in e["docentes"]),
                                }
                                for e in analisis["electivos"]
                            ]
                        )
                        st.dataframe(df_pv_e, use_container_width=True, hide_index=True)
                    else:
                        st.info("No se separaron electivos compartidos (o no existe hoja ELECTIVOS).")
                with pv_av:
                    if analisis["sin_asignar"]:
                        st.markdown("##### Celdas con horas sin docente detectado")
                        st.dataframe(pd.DataFrame(analisis["sin_asignar"]), use_container_width=True, hide_index=True)
                    if analisis["conflictos_formula"]:
                        st.markdown("##### Conflictos o notas de importación")
                        for cf in analisis["conflictos_formula"]:
                            st.caption(f"• {cf}")
                    if not analisis["sin_asignar"] and not analisis["conflictos_formula"]:
                        st.success("Sin advertencias: todas las celdas se asignaron limpiamente.")

                st.divider()
                imp_c1, imp_c2 = st.columns([2, 1.6])
                modo_imp = imp_c1.radio(
                    "¿Cómo deseas importar?",
                    options=["Reemplazar base actual (recomendado)", "Combinar con los datos existentes"],
                    horizontal=True,
                    key="imp_modo_radio",
                )
                if imp_c2.button("📥 Confirmar e importar a SEG-Admin", type="primary", use_container_width=True):
                    res_imp = importar_analisis_a_db(
                        analisis,
                        reemplazar_todo=(modo_imp == "Reemplazar base actual (recomendado)"),
                    )
                    st.success(
                        f"¡Base importada! {res_imp['cursos']} cursos, {res_imp['asignaturas']} asignaturas, "
                        f"{res_imp['profesores']} docentes, {res_imp['cargas']} cargas y {res_imp['electivos']} electivos."
                    )
                    st.rerun()
            except Exception as e:
                st.error(f"No se pudo analizar el Excel: {e}")

        st.divider()
        st.subheader("🕒 Importar Horarios de Docentes (Entrada y Salida por pestaña)")
        st.write(
            "Sube el Excel de **Distribución Horaria Docentes (.xlsx)** donde cada pestaña corresponde a un profesor. "
            "SEG-Admin lee el nombre desde la pestaña y `A7` (o `FUNCIONARIO`), y el horario semanal (`A13:H17`, "
            "usando **Columna B** como entrada y **Columna G** como salida — o **Columna C** cuando no trabaja en la tarde)."
        )
        archivo_horarios_doc = st.file_uploader(
            "Selecciona el Excel de horarios de docentes (.xlsx)",
            type=["xlsx"],
            key="uploader_horarios_docentes",
        )
        if archivo_horarios_doc is not None:
            try:
                analisis_hd = analizar_excel_horarios_docentes(
                    file_bytes=archivo_horarios_doc.getvalue(),
                    info_jornada=info_jornada,
                    profesores_db=profesores,
                )
                docs_hd = analisis_hd["docentes"]
                n_match = sum(1 for d in docs_hd if d["profesor_db_id"] is not None)
                n_sin_match = len(docs_hd) - n_match

                hm1, hm2, hm3 = st.columns(3)
                hm1.metric("Pestañas leídas", len(docs_hd))
                hm2.metric("Coinciden con docentes actuales", n_match)
                hm3.metric("No existen aún en SEG-Admin", n_sin_match)

                with st.expander("🕒 Ver tabla de equivalencia Hora → Bloque usada", expanded=False):
                    st.dataframe(pd.DataFrame(analisis_hd["intervalos_referencia"]), use_container_width=True, hide_index=True)

                filas_hd_prev = []
                for d in docs_hd:
                    fila = {
                        "Pestaña": d["hoja"],
                        "Nombre (A7)": d["nombre_a7"],
                        "Docente en SEG-Admin": d["profesor_db_nombre"] or "🆕 No existe aún",
                    }
                    for jd in d["jornada"]:
                        d_nom = DIAS_SEMANA[jd["dia"]][:3]
                        if jd["asiste"]:
                            fila[d_nom] = f"{jd['entrada_str']}-{jd['salida_str']} (B{jd['bloque_llegada']}-B{jd['bloque_salida']})"
                        else:
                            fila[d_nom] = "No asiste"
                    filas_hd_prev.append(fila)
                st.dataframe(pd.DataFrame(filas_hd_prev), use_container_width=True, hide_index=True)

                if analisis_hd["avisos"]:
                    with st.expander(f"ℹ️ Notas de lectura ({len(analisis_hd['avisos'])})", expanded=False):
                        for av_hd in analisis_hd["avisos"]:
                            st.caption(f"• {av_hd}")

                hd_c1, hd_c2, hd_c3 = st.columns([1.6, 1.8, 1.6])
                hd_aplicar_mat = hd_c1.checkbox(
                    "Bloquear automáticamente bloques fuera de jornada en la matriz",
                    value=True,
                    key="hd_aplicar_mat",
                )
                hd_crear_falt = hd_c2.checkbox(
                    "Crear también docentes del Excel que aún no existan",
                    value=(len(profesores) == 0),
                    key="hd_crear_falt",
                )
                if hd_c3.button("🕒 Importar horarios docentes", type="primary", use_container_width=True):
                    res_hd = importar_horarios_docentes_a_db(
                        analisis=analisis_hd,
                        info_jornada=info_jornada,
                        aplicar_a_matriz=hd_aplicar_mat,
                        crear_faltantes=hd_crear_falt,
                    )
                    _limpiar_cache_matriz("prof")
                    st.success(
                        f"¡Horarios importados! {res_hd['actualizados']} docente(s) actualizados "
                        f"({res_hd['creados']} nuevos creados, {res_hd['omitidos']} omitidos)."
                    )
                    st.rerun()
            except Exception as e:
                st.error(f"No se pudo analizar el Excel de horarios docentes: {e}")

    # --------------------------------------------------------------------------
    # 1A. CURSOS: crear curso, matriz de bloques permitidos/bloqueados, y horas por asignatura
    # --------------------------------------------------------------------------
    with sub_cursos:
        col_crear, col_gestion = st.columns([1.2, 2.8], gap="large")

        with col_crear:
            st.subheader("Crear o eliminar curso")
            with st.form("form_curso", clear_on_submit=True):
                nuevo_curso = st.text_input("Nombre del curso", placeholder="Ej. 2° Medio A")
                nivel_c = st.selectbox("Nivel MINEDUC (opcional)", [""] + obtener_niveles_mineduc())
                if st.form_submit_button("➕ Crear curso", type="primary", use_container_width=True):
                    if nuevo_curso.strip():
                        try:
                            crear_curso(nuevo_curso, nivel_c)
                            st.success(f"Curso {nuevo_curso} creado.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"No se pudo crear: {e}")

            st.markdown("##### Cursos actuales")
            for c in cursos:
                ca, cb = st.columns([3, 1])
                ca.write(f"**{c['nombre']}**")
                if cb.button("🗑️", key=f"del_c_{c['id']}", help="Eliminar curso"):
                    eliminar_curso(c["id"])
                    st.rerun()

        with col_gestion:
            if not cursos:
                st.info("Crea tu primer curso a la izquierda para configurar su matriz horaria y asignaturas.")
            else:
                with st.expander("⚡ Edición masiva de ciclos (guardar todos los cursos de una sola vez)", expanded=False):
                    with st.form("form_bulk_ciclos_cursos"):
                        df_cic_bulk = pd.DataFrame(
                            [
                                {
                                    "id": c["id"],
                                    "Curso": c["nombre"],
                                    "Ciclo": "Media" if obtener_ciclo_curso(c) == "media" else "Básica",
                                }
                                for c in cursos
                            ]
                        )
                        ed_cic_bulk = st.data_editor(
                            df_cic_bulk,
                            use_container_width=True,
                            hide_index=True,
                            disabled=["Curso"],
                            column_config={
                                "id": None,
                                "Curso": st.column_config.TextColumn("Curso"),
                                "Ciclo": st.column_config.SelectboxColumn(
                                    "Ciclo (Básica = 8B/día · Media = 9B/día)",
                                    options=["Básica", "Media"],
                                    required=True,
                                ),
                            },
                        )
                        if st.form_submit_button("💾 Guardar todos los ciclos de una vez", type="primary", use_container_width=True):
                            for _, row_c in ed_cic_bulk.iterrows():
                                actualizar_ciclo_curso(int(row_c["id"]), "media" if row_c["Ciclo"] == "Media" else "basica")
                            st.success(f"Ciclos actualizados para {len(ed_cic_bulk)} curso(s).")
                            st.rerun()

                curso_map = {c["nombre"]: c for c in cursos}
                curso_sel_nom = st.selectbox(
                    "Selecciona el curso que quieres configurar:",
                    list(curso_map.keys()),
                    key="admin_curso_sel",
                )
                curso_sel = curso_map[curso_sel_nom]
                cid = curso_sel["id"]

                st.markdown(f"### 1) Matriz horaria de **{curso_sel_nom}**")
                ciclo_actual_c = obtener_ciclo_curso(curso_sel)
                b_alm_c = obtener_bloque_almuerzo_curso(curso_sel, info_jornada)
                etq_alm_c = "Almuerzo Media" if ciclo_actual_c == "media" else "Almuerzo Básica"
                b_solo_m_c = info_jornada.get("bloque_solo_media")
                bloq_oc_c = {b_solo_m_c} if (ciclo_actual_c == "basica" and b_solo_m_c is not None) else None
                with st.form(f"form_ciclo_curso_{cid}"):
                    cc_cic1, cc_cic2 = st.columns([2.6, 1.4])
                    nuevo_ciclo_c = cc_cic1.selectbox(
                        "Ciclo y turno de almuerzo del curso:",
                        options=["basica", "media"],
                        index=0 if ciclo_actual_c == "basica" else 1,
                        format_func=lambda k: (
                            "Básica (2B · R · 2B · R · 2B · Almuerzo · 2B — 8 bloques/día)"
                            if k == "basica"
                            else "Media (2B · R · 2B · R · 3B · Almuerzo · 2B — 9 bloques/día)"
                        ),
                        key=f"ciclo_curso_{cid}",
                    )
                    cc_cic2.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
                    if cc_cic2.form_submit_button("💾 Guardar ciclo", use_container_width=True):
                        actualizar_ciclo_curso(cid, nuevo_ciclo_c)
                        st.success("Ciclo del curso actualizado.")
                        st.rerun()

                bloq_curso_actual = {(d, b) for (c_id, d, b) in bloqueos_cursos_all if c_id == cid}
                habilitados_curso = render_matriz_disponibilidad(
                    prefix_key="curso",
                    entity_id=cid,
                    bloqueados_actuales=bloq_curso_actual,
                    info_jornada=info_jornada,
                    on_save_callback=guardar_bloqueos_curso,
                    titulo_ayuda="Marca los bloques donde este curso SÍ tiene clases. Desmarca todos los que necesites (sin esperas) y guarda una sola vez — incluso puedes aplicar la misma matriz a toda Básica, toda Media o todo el colegio.",
                    bloque_almuerzo=b_alm_c,
                    etiqueta_almuerzo=etq_alm_c,
                    bloques_ocultos=bloq_oc_c,
                    cursos_para_aplicar=cursos,
                )

                st.divider()
                st.markdown(f"### 2) Asignaturas y horas semanales de **{curso_sel_nom}**")

                cargas_curso = listar_carga_academica(curso_id=cid)
                electivos_curso = [el for el in electivos if cid in el["curso_ids"]]
                horas_reg_curso = sum(x["horas_semanales"] for x in cargas_curso)
                horas_el_curso = sum(int(el["horas_semanales"]) for el in electivos_curso)
                total_horas_curso = horas_reg_curso + horas_el_curso
                detalle_el = f" ({horas_reg_curso} regulares + {horas_el_curso} electivos)" if horas_el_curso > 0 else ""
                if total_horas_curso > habilitados_curso:
                    st.error(
                        f"⚠️ Este curso tiene **{total_horas_curso} horas** asignadas{detalle_el}, pero solo **{habilitados_curso} bloques habilitados** en su matriz."
                    )
                else:
                    st.success(
                        f"Horas asignadas: **{total_horas_curso}**{detalle_el} / **{habilitados_curso}** bloques habilitados en la matriz del curso."
                    )

                if asignaturas and profesores:
                    profs_compatibles = [
                        p for p in profesores
                        if (not cursos_profesor_all.get(p["id"])) or (cid in cursos_profesor_all.get(p["id"], []))
                    ]
                    solo_compat = st.checkbox(
                        f"Filtrar solo docentes habilitados para {curso_sel_nom} ({len(profs_compatibles)}/{len(profesores)})",
                        value=bool(profs_compatibles),
                        key=f"filt_prof_c_{cid}",
                        help="Muestra solo docentes que tienen este curso semi-asignado o están habilitados para todos los cursos.",
                    )
                    opciones_prof_c = profs_compatibles if (solo_compat and profs_compatibles) else profesores

                    def _fmt_prof_curso(p_obj):
                        c_perm = cursos_profesor_all.get(p_obj["id"], [])
                        esp = f" ({p_obj['especialidades']})" if p_obj.get("especialidades") else ""
                        if c_perm and cid not in c_perm:
                            return f"⚠️ {p_obj['nombre']}{esp} [otro ciclo]"
                        return f"{p_obj['nombre']}{esp}"

                    with st.form(f"form_carga_curso_{cid}"):
                        f1, f2, f3, f4 = st.columns([2.0, 2.4, 1, 1.2])
                        a_sel = f1.selectbox("Asignatura", asignaturas, format_func=lambda x: x["nombre"])
                        p_sel = f2.selectbox("Docente", opciones_prof_c, format_func=_fmt_prof_curso)
                        h_sem = f3.number_input("Horas/sem", min_value=1, max_value=15, value=4)
                        f4.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
                        if f4.form_submit_button("Guardar", type="primary", use_container_width=True):
                            guardar_carga_academica(cid, a_sel["id"], p_sel["id"], int(h_sem))
                            st.rerun()
                else:
                    st.warning("Crea al menos una asignatura y un docente para asignar horas a este curso.")

                if cargas_curso:
                    for cg in cargas_curso:
                        rc1, rc2, rc3, rc4 = st.columns([2.4, 2.4, 1, 0.8])
                        franja_txt = FRANJA_LABELS.get(cg.get("preferencia_franja", "sin_preferencia"), "")
                        c_perm_cg = cursos_profesor_all.get(cg["profesor_id"], [])
                        aviso_ciclo = " ⚠️ _(fuera de sus cursos)_" if (c_perm_cg and cid not in c_perm_cg) else ""
                        rc1.write(f"**{cg['asignatura_nombre']}** · _{franja_txt}_")
                        rc2.write(f"👩‍🏫 {cg['profesor_nombre']}{aviso_ciclo}")
                        rc3.write(f"**{cg['horas_semanales']} h/sem**")
                        if rc4.button("🗑️", key=f"del_cg_{cg['id']}", help="Quitar asignatura del curso"):
                            eliminar_carga_academica(cg["id"])
                            st.rerun()
                else:
                    st.caption("Este curso aún no tiene asignaturas regulares asignadas.")

                if electivos_curso:
                    st.markdown("##### 🔀 Electivos compartidos donde participa este curso")
                    for el in electivos_curso:
                        otros = ", ".join(c["curso_nombre"] for c in el["cursos"])
                        st.caption(
                            f"• **{el['nombre']}** ({el['horas_semanales']} h/sem) — Cursos: {otros} · "
                            f"{len(el['docentes'])} docente(s) simultáneos (editable en **🔀 Electivos**)"
                        )

    # --------------------------------------------------------------------------
    # 1B-EL. ELECTIVOS: bloques compartidos donde se mezclan cursos y varios docentes a la vez
    # --------------------------------------------------------------------------
    with sub_electivos:
        st.subheader("Electivos y talleres compartidos (cursos mezclados + múltiples docentes)")
        st.caption(
            "Crea una franja electiva cuando varios cursos se mezclan en el **mismo bloque horario** "
            "y varios docentes dictan simultáneamente sus secciones a esa misma hora. "
            "El optimizador sincroniza todos los cursos y docentes elegidos sin topes."
        )

        col_el_izq, col_el_der = st.columns([1.45, 2.55], gap="large")

        with col_el_izq:
            st.markdown("#### ➕ Crear franja electiva")
            if not cursos or not profesores:
                st.warning("Necesitas crear al menos un curso y un docente primero.")
            else:
                with st.form("form_crear_electivo", clear_on_submit=True):
                    el_nombre = st.text_input(
                        "Nombre de la franja electiva",
                        placeholder="Ej. Electivo Plan Diferenciado 3° y 4° Medio",
                    )
                    el_horas = st.number_input("Horas semanales (bloques)", min_value=1, max_value=12, value=4)
                    el_cursos_sel = st.multiselect(
                        "Cursos que se mezclan en el mismo bloque",
                        options=cursos,
                        format_func=lambda x: x["nombre"],
                    )
                    el_profs_sel = st.multiselect(
                        "Docentes asignados a esta misma hora",
                        options=profesores,
                        format_func=lambda x: x["nombre"],
                    )
                    el_secciones_raw = st.text_input(
                        "Nombre del electivo/sección por docente (opcional, separado por coma)",
                        placeholder="Ej. Física Avanzada, Economía, Artes Visuales",
                        help="En el mismo orden en que seleccionaste los docentes. Puedes editarlo después uno por uno.",
                    )
                    el_franja = st.radio(
                        "Prioridad de horario (flexible por defecto):",
                        options=["temprano", "sin_preferencia", "tarde"],
                        format_func=lambda k: FRANJA_LABELS[k],
                        index=1,
                        horizontal=True,
                    )
                    el_intens = st.select_slider(
                        "¿Qué tan estricta es esta prioridad?",
                        options=[1, 2, 3, 4],
                        value=2,
                        format_func=lambda k: INTENSIDAD_LABELS[k],
                    )
                    el_doble = st.checkbox("Prefiere bloques dobles seguidos (90 min)", value=True)

                    if st.form_submit_button("➕ Guardar electivo", type="primary", use_container_width=True):
                        if not el_nombre.strip():
                            st.error("Ingresa un nombre para la franja electiva.")
                        elif not el_cursos_sel:
                            st.error("Selecciona al menos un curso.")
                        elif not el_profs_sel:
                            st.error("Selecciona al menos un docente.")
                        else:
                            secciones = [s.strip() for s in el_secciones_raw.split(",")] if el_secciones_raw.strip() else []
                            docentes_con_sec = [
                                (p["id"], secciones[idx] if idx < len(secciones) else "")
                                for idx, p in enumerate(el_profs_sel)
                            ]
                            try:
                                crear_electivo(
                                    nombre=el_nombre,
                                    horas_semanales=int(el_horas),
                                    curso_ids=[c["id"] for c in el_cursos_sel],
                                    docentes_con_seccion=docentes_con_sec,
                                    preferencia_franja=el_franja,
                                    intensidad_franja=int(el_intens),
                                    prefiere_bloque_doble=el_doble,
                                )
                                st.success(f"Electivo '{el_nombre}' creado.")
                                st.rerun()
                            except Exception as e:
                                st.error(f"No se pudo crear el electivo: {e}")

        with col_el_der:
            st.markdown(f"#### Electivos configurados ({len(electivos)})")
            if not electivos:
                st.info("Aún no tienes franjas electivas configuradas. Crea una a la izquierda.")
            else:
                bloq_c_set = set(bloqueos_cursos_efectivos)
                indisp_p_set = set(indisp_all)
                bloques_clase = info_jornada["bloques"]
                curso_id_map = {c["id"]: c for c in cursos}
                prof_id_map = {p["id"]: p for p in profesores}

                for el in electivos:
                    eid = el["id"]
                    comunes = 0
                    for d_idx in range(len(DIAS_SEMANA)):
                        for b in bloques_clase:
                            c_bloq = any((cid_e, d_idx, b) in bloq_c_set for cid_e in el["curso_ids"])
                            p_bloq = any((pid_e, d_idx, b) in indisp_p_set for pid_e in el["profesor_ids"])
                            if not c_bloq and not p_bloq:
                                comunes += 1

                    with st.container(border=True):
                        h1, h2 = st.columns([4, 1])
                        franja_lbl = FRANJA_LABELS.get(el.get("preferencia_franja", "sin_preferencia"), "")
                        intens_lbl = INTENSIDAD_LABELS.get(int(el.get("intensidad_franja", 2)), "")
                        h1.markdown(
                            f"**🔀 {el['nombre']}** · `{el['horas_semanales']} h/sem` · "
                            f"{franja_lbl} ({intens_lbl})"
                        )
                        if h2.button("🗑️ Eliminar", key=f"del_el_{eid}", use_container_width=True):
                            eliminar_electivo(eid)
                            st.rerun()

                        cursos_txt = ", ".join(c["curso_nombre"] for c in el["cursos"])
                        docentes_txt = " · ".join(
                            f"👩‍🏫 {d['profesor_nombre']}" + (f" (*{d['etiqueta_seccion']}*)" if d.get("etiqueta_seccion") else "")
                            for d in el["docentes"]
                        )
                        st.markdown(f"**Cursos mezclados:** {cursos_txt}")
                        st.markdown(f"**Docentes simultáneos:** {docentes_txt}")

                        if comunes < int(el["horas_semanales"]):
                            st.error(
                                f"⚠️ Solo hay **{comunes}** bloques disponibles en común entre estos cursos y docentes, "
                                f"pero el electivo necesita **{el['horas_semanales']}**."
                            )
                        else:
                            st.caption(
                                f"✅ Disponibilidad en común: **{comunes}** bloques libres simultáneos para todos los cursos y docentes."
                            )

                        with st.expander("✏️ Editar electivo, docentes y nombres de secciones", expanded=False):
                            with st.form(f"form_edit_el_{eid}"):
                                ed_nom = st.text_input("Nombre", value=el["nombre"])
                                ec1, ec2 = st.columns(2)
                                ed_horas = ec1.number_input("Horas/sem", 1, 12, int(el["horas_semanales"]))
                                ed_doble = ec2.checkbox("Bloques dobles", value=bool(el.get("prefiere_bloque_doble", 1)))
                                ed_cursos = st.multiselect(
                                    "Cursos mezclados",
                                    options=cursos,
                                    default=[curso_id_map[cid_e] for cid_e in el["curso_ids"] if cid_e in curso_id_map],
                                    format_func=lambda x: x["nombre"],
                                )
                                ed_profs = st.multiselect(
                                    "Docentes simultáneos",
                                    options=profesores,
                                    default=[prof_id_map[pid_e] for pid_e in el["profesor_ids"] if pid_e in prof_id_map],
                                    format_func=lambda x: x["nombre"],
                                )
                                sec_actual_map = {d["profesor_id"]: d.get("etiqueta_seccion", "") for d in el["docentes"]}
                                st.caption("Opcional: nombre del electivo/sección que dicta cada docente:")
                                sec_inputs = {}
                                for p_obj in ed_profs:
                                    sec_inputs[p_obj["id"]] = st.text_input(
                                        f"Sección de {p_obj['nombre']}",
                                        value=sec_actual_map.get(p_obj["id"], ""),
                                        key=f"sec_el_{eid}_{p_obj['id']}",
                                    )
                                ef1, ef2 = st.columns(2)
                                franja_act_e = el.get("preferencia_franja", "sin_preferencia")
                                ed_franja = ef1.selectbox(
                                    "Prioridad de horario",
                                    options=["temprano", "sin_preferencia", "tarde"],
                                    index=["temprano", "sin_preferencia", "tarde"].index(franja_act_e),
                                    format_func=lambda k: FRANJA_LABELS[k],
                                )
                                ed_intens = ef2.select_slider(
                                    "Exigencia",
                                    options=[1, 2, 3, 4],
                                    value=int(el.get("intensidad_franja", 2)),
                                    format_func=lambda k: {1: "Suave", 2: "Media", 3: "Alta", 4: "Estricta"}[k],
                                )
                                if st.form_submit_button("💾 Guardar cambios", type="primary", use_container_width=True):
                                    if ed_nom.strip() and ed_cursos and ed_profs:
                                        actualizar_electivo(
                                            electivo_id=eid,
                                            nombre=ed_nom,
                                            horas_semanales=int(ed_horas),
                                            curso_ids=[c["id"] for c in ed_cursos],
                                            docentes_con_seccion=[(p["id"], sec_inputs.get(p["id"], "")) for p in ed_profs],
                                            preferencia_franja=ed_franja,
                                            intensidad_franja=int(ed_intens),
                                            prefiere_bloque_doble=ed_doble,
                                        )
                                        st.success("Electivo actualizado.")
                                        st.rerun()

    # --------------------------------------------------------------------------
    # 1B. ASIGNATURAS: crear, importar MINEDUC y configurar prioridad temprano/tarde + exigencia
    # --------------------------------------------------------------------------
    with sub_asig:
        col_izq, col_der = st.columns([1.3, 2.7], gap="large")

        with col_izq:
            st.subheader("Nueva asignatura")
            with st.form("form_asig", clear_on_submit=True):
                nueva_asig = st.text_input("Nombre de asignatura", placeholder="Ej. Física")
                franja_new = st.radio(
                    "Prioridad de horario (no estricta por defecto):",
                    options=["temprano", "sin_preferencia", "tarde"],
                    format_func=lambda k: FRANJA_LABELS[k],
                    index=1,
                )
                intens_new = st.select_slider(
                    "¿Qué tan estricta es esta prioridad?",
                    options=[1, 2, 3, 4],
                    value=2,
                    format_func=lambda k: INTENSIDAD_LABELS[k],
                )
                doble_new = st.checkbox("Prefiere bloques dobles seguidos (90 min)", value=True)
                if st.form_submit_button("➕ Guardar asignatura", type="primary", use_container_width=True):
                    if nueva_asig.strip():
                        crear_asignatura(nueva_asig, franja_new, int(intens_new), doble_new)
                        st.success(f"Asignatura '{nueva_asig}' guardada.")
                        st.rerun()

            st.divider()
            st.subheader("🇨🇱 Importar malla MINEDUC")
            nivel_imp = st.selectbox("Nivel oficial JEC:", obtener_niveles_mineduc())
            st.caption(f"Total JEC: {MALLAS_MINEDUC[nivel_imp]['total_objetivo']} horas pedagógicas/sem.")
            if st.button("📥 Importar ramos de este nivel", use_container_width=True):
                n_add = importar_malla_mineduc_nivel(nivel_imp)
                st.success(f"Se agregaron {n_add} asignatura(s) nuevas.")
                st.rerun()

        with col_der:
            st.subheader("Prioridades por asignatura (Temprano / Tarde y nivel de exigencia)")
            st.caption(
                "Edita todas las asignaturas directo en la tabla (sin recargas por cada clic) y guarda todos los cambios de una sola vez. "
                "Suave, Media y Alta son flexibles; solo 'Estricta' es obligatoria."
            )

            if not asignaturas:
                st.info("No hay asignaturas registradas todavía.")
            else:
                franja_keys = ["temprano", "sin_preferencia", "tarde"]
                franja_label_to_key = {FRANJA_LABELS[k]: k for k in franja_keys}
                intens_key_to_label = {1: "Suave", 2: "Media", 3: "Alta", 4: "Estricta"}
                intens_label_to_key = {v: k for k, v in intens_key_to_label.items()}

                orig_by_id = {}
                filas_asig = []
                for a in asignaturas:
                    aid = int(a["id"])
                    franja_act = a.get("preferencia_franja") or (
                        "temprano" if a.get("prioridad_manana") else "sin_preferencia"
                    )
                    if franja_act not in franja_keys:
                        franja_act = "sin_preferencia"
                    intens_act = int(a.get("intensidad_franja", 2))
                    if intens_act not in intens_key_to_label:
                        intens_act = 2
                    doble_act = bool(a.get("prefiere_bloque_doble", 0))
                    orig_by_id[aid] = (franja_act, intens_act, doble_act)
                    filas_asig.append(
                        {
                            "aid": aid,
                            "Asignatura": a["nombre"],
                            "Franja horaria": FRANJA_LABELS[franja_act],
                            "Exigencia": intens_key_to_label[intens_act],
                            "Bloques dobles (90 min)": doble_act,
                        }
                    )

                with st.form("form_prioridades_asig"):
                    df_asig = pd.DataFrame(filas_asig)
                    altura_tbl = min(680, max(240, 38 + len(filas_asig) * 35))
                    df_edit = st.data_editor(
                        df_asig,
                        column_config={
                            "aid": None,
                            "Asignatura": st.column_config.TextColumn(
                                "Asignatura", disabled=True, width="medium"
                            ),
                            "Franja horaria": st.column_config.SelectboxColumn(
                                "Franja horaria",
                                options=[FRANJA_LABELS[k] for k in franja_keys],
                                required=True,
                                width="medium",
                            ),
                            "Exigencia": st.column_config.SelectboxColumn(
                                "Exigencia",
                                options=["Suave", "Media", "Alta", "Estricta"],
                                required=True,
                                width="small",
                            ),
                            "Bloques dobles (90 min)": st.column_config.CheckboxColumn(
                                "Bloques dobles (90 min)",
                                help="Prefiere bloques dobles de 90 min",
                                width="small",
                            ),
                        },
                        hide_index=True,
                        use_container_width=True,
                        height=altura_tbl,
                        key="editor_prioridades_asig",
                    )
                    if st.form_submit_button(
                        "💾 Guardar todas las prioridades",
                        type="primary",
                        use_container_width=True,
                    ):
                        cambios = []
                        for _, row in df_edit.iterrows():
                            aid = int(row["aid"])
                            nueva_franja = franja_label_to_key.get(
                                row["Franja horaria"], "sin_preferencia"
                            )
                            nueva_int = int(intens_label_to_key.get(row["Exigencia"], 2))
                            nuevo_doble = bool(row["Bloques dobles (90 min)"])
                            if orig_by_id.get(aid) != (nueva_franja, nueva_int, nuevo_doble):
                                cambios.append((aid, nueva_franja, nueva_int, nuevo_doble))
                        if cambios:
                            actualizar_asignaturas_masivo(cambios)
                            st.success(
                                f"Se guardaron los cambios en {len(cambios)} asignatura(s)."
                            )
                            st.rerun()
                        else:
                            st.info("No hubo cambios pendientes por guardar.")

                with st.expander("🗑️ Eliminar una asignatura", expanded=False):
                    asig_del_map = {a["nombre"]: int(a["id"]) for a in asignaturas}
                    c_sel_d, c_btn_d = st.columns([3, 1])
                    nom_del = c_sel_d.selectbox(
                        "Asignatura a eliminar:",
                        list(asig_del_map.keys()),
                        key="sel_del_asig",
                        label_visibility="collapsed",
                    )
                    if c_btn_d.button("🗑️ Eliminar", key="btn_del_asig", use_container_width=True):
                        eliminar_asignatura(asig_del_map[nom_del])
                        st.toast(f"Eliminada: {nom_del}")
                        st.rerun()

    # --------------------------------------------------------------------------
    # 1C. DOCENTES: base de datos (lectivas/no lectivas) + matriz de disponibilidad
    # --------------------------------------------------------------------------
    with sub_docentes:
        st.subheader("Resumen de carga docente")
        horas_asignadas_map = defaultdict(int)
        horas_electivos_prof = defaultdict(int)
        for cg in cargas:
            horas_asignadas_map[cg["profesor_id"]] += cg["horas_semanales"]
        for el in electivos:
            for d_el in el["docentes"]:
                horas_electivos_prof[d_el["profesor_id"]] += int(el["horas_semanales"])
                horas_asignadas_map[d_el["profesor_id"]] += int(el["horas_semanales"])

        if profesores:
            filas_p = []
            for p in profesores:
                asig_h = horas_asignadas_map[p["id"]]
                el_h = horas_electivos_prof[p["id"]]
                c_ids_p = cursos_profesor_all.get(p["id"], [])
                cursos_txt_p = (
                    ", ".join(curso_id_to_nom[cid_p] for cid_p in c_ids_p if cid_p in curso_id_to_nom)
                    if c_ids_p
                    else "Todos"
                )
                filas_p.append(
                    {
                        "Docente": p["nombre"],
                        "Asignaturas que dicta": p["especialidades"],
                        "Cursos asignables": cursos_txt_p,
                        "Contrato (h)": p["horas_contrato"],
                        "Asignadas (sala)": asig_h,
                        "Electivos (h)": el_h,
                        "No lectivas (h)": p["horas_no_lectivas"],
                        "Máx/día": p["max_horas_dia"],
                    }
                )
            st.dataframe(pd.DataFrame(filas_p), use_container_width=True, hide_index=True)

        nombres_asigs_disp = [a["nombre"] for a in asignaturas]
        col_d_izq, col_d_der = st.columns([1.3, 2.7], gap="large")

        with col_d_izq:
            st.markdown("#### Agregar nuevo docente")
            with st.form("form_prof", clear_on_submit=True):
                nom_p = st.text_input("Nombre completo", placeholder="Ej. Paula Contreras")
                asigs_p_sel = st.multiselect(
                    "Asignaturas que puede dictar (elige una o varias)",
                    options=nombres_asigs_disp,
                )
                otras_asigs_p = st.text_input(
                    "Otras asignaturas (opcional, separadas por coma)",
                    placeholder="Ej. Taller Robótica",
                )
                ciclo_new = st.selectbox(
                    "Cursos semi-asignados (atajo por ciclo)",
                    options=["Selección manual", "Solo Básica", "Solo Media", "Todos los cursos"],
                    help="Elige un ciclo rápido (ej. Solo Básica) o selecciona cursos exactos abajo.",
                )
                cursos_p_sel = st.multiselect(
                    "Cursos específicos (si usas Selección manual; vacío = todos)",
                    options=cursos,
                    format_func=lambda x: x["nombre"],
                )
                dc1, dc2, dc3 = st.columns(3)
                h_cont = dc1.number_input("Contrato (h)", 1, 44, 44)
                h_nolec = dc2.number_input("No lectivas (h)", 0, 30, 14)
                max_h = dc3.number_input("Máx/día", 1, 10, 6)
                if st.form_submit_button("➕ Agregar docente", type="primary", use_container_width=True):
                    if nom_p.strip():
                        extras = [x.strip() for x in otras_asigs_p.split(",") if x.strip()]
                        todas_esp = list(dict.fromkeys(asigs_p_sel + extras))
                        esp_final = ", ".join(todas_esp)
                        try:
                            nuevo_pid = crear_profesor(
                                nom_p, esp_final, int(h_cont), 44, int(h_nolec), int(max_h)
                            )
                            c_ids_new = _resolver_cursos_por_ciclo(ciclo_new, cursos_p_sel, cursos)
                            guardar_cursos_profesor(nuevo_pid, c_ids_new)
                            st.success(f"Docente {nom_p} agregado.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"No se pudo agregar: {e}")

        with col_d_der:
            if not profesores:
                st.info("Agrega tu primer docente a la izquierda para gestionar sus asignaturas, cursos, jornada y matriz.")
            else:
                p_map = {p["nombre"]: p for p in profesores}
                p_sel_nom = st.selectbox(
                    "Selecciona un docente para editar sus asignaturas, cursos asignables, llegada/salida y matriz:",
                    list(p_map.keys()),
                    key="admin_prof_sel",
                )
                p_sel = p_map[p_sel_nom]
                pid = p_sel["id"]

                with st.expander("✏️ Editar asignaturas, cursos semi-asignados, contrato y horas", expanded=False):
                    actuales_lista = [x.strip() for x in p_sel["especialidades"].split(",") if x.strip()]
                    opciones_edit = list(dict.fromkeys(nombres_asigs_disp + actuales_lista))
                    c_ids_actuales = set(cursos_profesor_all.get(pid, []))
                    cursos_default_p = [c for c in cursos if c["id"] in c_ids_actuales]
                    with st.form(f"form_edit_prof_{pid}"):
                        e_asigs_sel = st.multiselect(
                            "Asignaturas que puede dictar (una o varias)",
                            options=opciones_edit,
                            default=actuales_lista,
                        )
                        e_otras = st.text_input("Agregar otras (opcional, separadas por coma)", value="")
                        e_ciclo = st.selectbox(
                            "Atajo de cursos por ciclo",
                            options=["Selección manual", "Solo Básica", "Solo Media", "Todos los cursos"],
                            help="Deja 'Selección manual' para usar los cursos elegidos abajo, o elige 'Solo Básica' / 'Solo Media' / 'Todos los cursos'.",
                        )
                        e_cursos_sel = st.multiselect(
                            "Cursos semi-asignados que atiende este docente (vacío = todos)",
                            options=cursos,
                            default=cursos_default_p,
                            format_func=lambda x: x["nombre"],
                        )
                        ec1, ec2, ec3 = st.columns(3)
                        e_cont = ec1.number_input("Contrato (h)", 1, 44, int(p_sel["horas_contrato"]))
                        e_nolec = ec2.number_input("No lectivas (h)", 0, 30, int(p_sel["horas_no_lectivas"]))
                        e_maxd = ec3.number_input("Máx/día", 1, 10, int(p_sel["max_horas_dia"]))
                        b_save, b_del = st.columns([2, 1])
                        if b_save.form_submit_button("💾 Guardar cambios", type="primary", use_container_width=True):
                            extras_e = [x.strip() for x in e_otras.split(",") if x.strip()]
                            esp_e_final = ", ".join(list(dict.fromkeys(e_asigs_sel + extras_e)))
                            actualizar_profesor(pid, esp_e_final, int(e_cont), int(p_sel.get("horas_en_sala", 44)), int(e_nolec), int(e_maxd))
                            c_ids_upd = _resolver_cursos_por_ciclo(e_ciclo, e_cursos_sel, cursos)
                            guardar_cursos_profesor(pid, c_ids_upd)
                            st.success("Docente actualizado.")
                            st.rerun()
                        if b_del.form_submit_button("🗑️ Eliminar", use_container_width=True):
                            eliminar_profesor(pid)
                            st.rerun()

                bloques_clase_set = set(info_jornada["bloques"])
                bloques_disp_p = info_jornada.get("bloques_todos_docente") or info_jornada["bloques"] or [1, 2, 3, 4, 5, 6, 7, 8]
                b_min_p, b_max_p = min(bloques_disp_p), max(bloques_disp_p)

                def _lbl_bloque_doc(b_num: int) -> str:
                    return f"B{b_num}" if b_num in bloques_clase_set else f"B{b_num} (Post-clases)"

                def _parse_bloque_doc(txt: str) -> int:
                    return int(str(txt).split()[0].replace("B", ""))

                opciones_b_str = [_lbl_bloque_doc(b) for b in bloques_disp_p]

                st.markdown(f"### Bloque de llegada y salida por día — **{p_sel_nom}**")
                st.caption(
                    "Define desde qué bloque llega y hasta qué bloque se queda cada día, incluyendo **bloques post-clases / no lectivos** "
                    "(puedes ajustar cuántos bloques extra existen en **⏰ 5) Jornada y Recreos**)."
                )
                j_actual_p = jornadas_profesores_all.get(pid, {})
                filas_j_p = []
                for d_idx, d_nom in enumerate(DIAS_SEMANA):
                    jd = j_actual_p.get(d_idx, {"asiste": True, "bloque_llegada": b_min_p, "bloque_salida": b_max_p})
                    bl_val = int(jd.get("bloque_llegada", b_min_p))
                    bs_val = int(jd.get("bloque_salida", b_max_p))
                    if bl_val not in bloques_disp_p:
                        bl_val = b_min_p
                    if bs_val not in bloques_disp_p:
                        bs_val = b_max_p
                    filas_j_p.append(
                        {
                            "dia_idx": d_idx,
                            "Día": d_nom,
                            "Asiste": bool(jd.get("asiste", True)),
                            "Llega (Bloque)": _lbl_bloque_doc(bl_val),
                            "Se va (Bloque)": _lbl_bloque_doc(bs_val),
                        }
                    )
                edited_jp = st.data_editor(
                    pd.DataFrame(filas_j_p),
                    use_container_width=True,
                    hide_index=True,
                    key=f"ed_jp_{pid}",
                    disabled=["Día"],
                    column_config={
                        "dia_idx": None,
                        "Día": st.column_config.TextColumn("Día"),
                        "Asiste": st.column_config.CheckboxColumn("Asiste"),
                        "Llega (Bloque)": st.column_config.SelectboxColumn(
                            "Llega (Bloque)", options=opciones_b_str, required=True
                        ),
                        "Se va (Bloque)": st.column_config.SelectboxColumn(
                            "Se va (Bloque)", options=opciones_b_str, required=True
                        ),
                    },
                )
                estado_guardado_jp = [
                    (
                        int(f["dia_idx"]),
                        bool(f["Asiste"]),
                        _parse_bloque_doc(f["Llega (Bloque)"]),
                        max(_parse_bloque_doc(f["Llega (Bloque)"]), _parse_bloque_doc(f["Se va (Bloque)"])),
                    )
                    for f in filas_j_p
                ]
                filas_save = []
                estado_actual_jp = []
                for _, r in edited_jp.iterrows():
                    d_i = int(r["dia_idx"])
                    asist = bool(r["Asiste"])
                    b_l = _parse_bloque_doc(r["Llega (Bloque)"])
                    b_s = max(b_l, _parse_bloque_doc(r["Se va (Bloque)"]))
                    filas_save.append(
                        {
                            "dia": d_i,
                            "asiste": asist,
                            "bloque_llegada": b_l,
                            "bloque_salida": b_s,
                        }
                    )
                    estado_actual_jp.append((d_i, asist, b_l, b_s))

                if estado_actual_jp != estado_guardado_jp:
                    n_bloq = aplicar_jornada_a_matriz_profesor(pid, filas_save, info_jornada)
                    _limpiar_cache_matriz("prof", pid)
                    st.session_state.pop(f"ed_jp_{pid}", None)
                    st.session_state[f"jp_msg_{pid}"] = (
                        f"Llegada/salida guardada y matriz actualizada automáticamente ({n_bloq} bloque(s) bloqueados fuera de jornada)."
                    )
                    st.rerun()

                msg_jp = st.session_state.pop(f"jp_msg_{pid}", None)
                if msg_jp:
                    st.success(msg_jp)

                if st.button(
                    "🔄 Re-aplicar llegada/salida a la matriz",
                    key=f"apl_jp_{pid}",
                    use_container_width=True,
                    help="Cualquier cambio en la tabla ya actualiza la matriz automáticamente. Usa este botón si editaste casillas manualmente y quieres volver a sincronizarlas con la llegada y salida.",
                ):
                    n_bloq = aplicar_jornada_a_matriz_profesor(pid, filas_save, info_jornada)
                    _limpiar_cache_matriz("prof", pid)
                    st.session_state[f"jp_msg_{pid}"] = (
                        f"Matriz sincronizada con llegada y salida ({n_bloq} bloque(s) bloqueados fuera de jornada)."
                    )
                    st.rerun()

                st.divider()
                st.markdown(f"### Matriz de disponibilidad por bloque — **{p_sel_nom}**")
                bloq_prof_actual = {(d, b) for (p_id, d, b) in indisp_all if p_id == pid}
                hab_prof = render_matriz_disponibilidad(
                    prefix_key="prof",
                    entity_id=pid,
                    bloqueados_actuales=bloq_prof_actual,
                    info_jornada=info_jornada,
                    on_save_callback=guardar_indisponibilidades_profesor,
                    titulo_ayuda="Marca los bloques de clase donde SÍ puede dictar y los bloques post-clases en los que sigue trabajando en el colegio.",
                    incluir_extra_docente=True,
                )
                asig_p = horas_asignadas_map[pid]
                if asig_p > hab_prof:
                    st.error(
                        f"⚠️ {p_sel_nom} tiene **{asig_p} horas** asignadas en cursos, pero solo **{hab_prof} bloques de clase habilitados**."
                    )

    # --------------------------------------------------------------------------
    # 1D. JORNADA Y RECREOS
    # --------------------------------------------------------------------------
    with sub_jornada:
        st.subheader("Estructura diaria de bloques, recreos y almuerzo")
        st.write(
            "Define los bloques de clase, recreos y almuerzo. Las horas reloj son **opcionales** (si las dejas en blanco, "
            "la plataforma trabaja en modo genérico solo con nombres de bloques). "
            "Los bloques marcados como **¿Es mañana?** se usan para las prioridades de **Temprano** vs **Tarde**."
        )
        df_jornada = pd.DataFrame(
            [
                {
                    "tipo": it["tipo"],
                    "etiqueta": it["etiqueta"],
                    "hora_inicio": it["hora_inicio"] or "",
                    "hora_fin": it["hora_fin"] or "",
                    "es_manana": bool(it["es_manana"]),
                }
                for it in info_jornada["jornada"]
            ]
        )
        edited_j = st.data_editor(
            df_jornada,
            num_rows="dynamic",
            use_container_width=True,
            column_config={
                "tipo": st.column_config.SelectboxColumn(
                    "Tipo", options=["clase", "recreo", "almuerzo"], required=True
                ),
                "etiqueta": st.column_config.TextColumn("Etiqueta", required=True),
                "hora_inicio": st.column_config.TextColumn("Inicio (opcional)", required=False),
                "hora_fin": st.column_config.TextColumn("Fin (opcional)", required=False),
                "es_manana": st.column_config.CheckboxColumn("¿Es mañana?"),
            },
        )
        cj1, cj2 = st.columns([2, 1.5])
        if cj1.button("💾 Guardar estructura de jornada", type="primary", use_container_width=True):
            items_nuevos = edited_j.dropna(subset=["tipo", "etiqueta"]).to_dict("records")
            if not any(it["tipo"] == "clase" for it in items_nuevos):
                st.error("Debe haber al menos un bloque de tipo 'clase'.")
            else:
                guardar_jornada(items_nuevos)
                st.success("Jornada actualizada.")
                st.rerun()
        if cj2.button("🧹 Borrar todas las horas (modo genérico)", use_container_width=True):
            limpiar_horas_jornada()
            st.success("Horas eliminadas. La jornada quedó en modo genérico por bloques.")
            st.rerun()

        st.divider()
        st.subheader("🍽️ Turnos de Almuerzo Diferenciados (Básica vs. Media)")
        st.write(
            "Cuando Básica y Media se turnan el casino y Media tiene un bloque extra al cierre (**Básica: 2B · R · 2B · R · 2B · Almuerzo · 2B = 8B/día** "
            "y **Media: 2B · R · 2B · R · 3B · Almuerzo · 2B = 9B/día**), la jornada usa **10 bloques físicos**: el **Bloque 7** es "
            "Almuerzo Básica / 3er bloque Media, el **Bloque 8** es Almuerzo Media / 1er bloque post-almuerzo Básica, y el **Bloque 10** "
            "es exclusivo de Media (se oculta/bloquea automáticamente en Básica). Además, todos los docentes tienen **al menos 1 bloque libre para almorzar al día**."
        )
        cfg_alm = obtener_config_almuerzos()
        bloques_disp_alm = info_jornada["bloques"] or [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        alm_c1, alm_c2, alm_c3, alm_c4 = st.columns([1.4, 1.1, 1.1, 1.4])
        alm_on = alm_c1.checkbox(
            "Activar turnos diferenciados",
            value=bool(cfg_alm["activo"]),
            key="chk_alm_dif",
        )
        idx_ab = bloques_disp_alm.index(cfg_alm["bloque_basica"]) if cfg_alm["bloque_basica"] in bloques_disp_alm else min(6, len(bloques_disp_alm) - 1)
        idx_am = bloques_disp_alm.index(cfg_alm["bloque_media"]) if cfg_alm["bloque_media"] in bloques_disp_alm else min(7, len(bloques_disp_alm) - 1)
        sel_ab = alm_c2.selectbox("Almuerzo Básica", bloques_disp_alm, index=idx_ab, format_func=lambda x: f"Bloque {x}", disabled=not alm_on)
        sel_am = alm_c3.selectbox("Almuerzo Media", bloques_disp_alm, index=idx_am, format_func=lambda x: f"Bloque {x}", disabled=not alm_on)
        alm_c4.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        if alm_c4.button("💾 Guardar turnos", type="primary", use_container_width=True):
            if alm_on and sel_ab == sel_am:
                st.error("El bloque de almuerzo de Básica y Media debe ser distinto (ej. Bloque 7 y Bloque 8).")
            else:
                guardar_config_almuerzos(alm_on, int(sel_ab), int(sel_am))
                st.success("Turnos de almuerzo guardados.")
                st.rerun()

        if st.button("⚡ Aplicar estructura 2-2-2-Alm-2 (Básica, 8B) / 2-2-3-Alm-2 (Media, 9B)", use_container_width=True):
            aplicar_jornada_almuerzos_turnos()
            st.success("Jornada actualizada a 10 bloques físicos (Almuerzo Básica en B7, Almuerzo Media en B8 y B10 solo Media).")
            st.rerun()

        if info_jornada.get("almuerzo_diferenciado"):
            nota_b10 = f" · **Bloque {info_jornada['bloque_solo_media']}** solo Media (9B/día = 45/sem; Básica 8B/día = 40/sem)" if info_jornada.get("bloque_solo_media") else ""
            st.success(
                f"✅ Turnos activos: **Básica** almuerza en **Bloque {info_jornada['bloque_almuerzo_basica']}** · "
                f"**Media** almuerza en **Bloque {info_jornada['bloque_almuerzo_media']}**{nota_b10}."
            )
        elif cfg_alm["activo"]:
            st.warning(
                "⚠️ Los turnos diferenciados están marcados como activos, pero tu jornada actual no tiene ambos bloques configurados. "
                "Presiona el botón **⚡ Aplicar estructura 2-2-2-Alm-2 (Básica, 8B) / 2-2-3-Alm-2 (Media, 9B)** arriba para actualizarla en 1 clic."
            )

        st.divider()
        st.subheader("📝 Bloques adicionales post-clases para docentes (trabajo no lectivo)")
        st.write(
            "Los docentes suelen quedarse más tarde que los estudiantes para planificación, reuniones u horas no lectivas. "
            "Define cuántos bloques extra después del último bloque de clase aparecen en la **jornada de llegada/salida, matriz y PDF de docentes** "
            "(no se asignan clases de cursos en estos bloques)."
        )
        ex1, ex2 = st.columns([2, 1.5])
        n_extra_actual = info_jornada.get("num_bloques_extra_docente", 3)
        nuevo_n_extra = ex1.number_input(
            "Cantidad de bloques post-clases para docentes",
            min_value=0,
            max_value=10,
            value=int(n_extra_actual),
            step=1,
        )
        ex2.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        if ex2.button("💾 Guardar bloques extra docentes", type="primary", use_container_width=True):
            guardar_bloques_extra_docente(int(nuevo_n_extra))
            st.success(f"Configurados {int(nuevo_n_extra)} bloque(s) post-clases para docentes.")
            st.rerun()
        if info_jornada.get("bloques_extra_docente"):
            lista_ex = ", ".join(f"Bloque {b}" for b in info_jornada["bloques_extra_docente"])
            st.caption(f"Bloques post-clases activos actualmente: **{lista_ex}**.")

# ==============================================================================
# TAB 2: GENERAR HORARIOS (OR-TOOLS CP-SAT)
# ==============================================================================
with tab_generar:
    st.header("Paso 2 · Generador Automático de Horarios")
    st.caption("Verifica que hayas completado tu configuración base antes de generar. Luego podrás editar el horario manualmente y descargar el PDF.")
    chk1, chk2, chk3, chk4, chk5 = st.columns(5)
    chk1.metric("1. Docentes", len(profesores), "Listo" if profesores else "Falta")
    chk2.metric("2. Asignaturas", len(asignaturas), "Listo" if asignaturas else "Falta")
    chk3.metric("3. Cursos", len(cursos), "Listo" if cursos else "Falta")
    chk4.metric("4. Carga Profe→Curso", len(cargas), "Listo" if cargas else "Falta")
    chk5.metric("5. Electivos", len(electivos), "Opcional")
    st.write(
        f"El motor respeta automáticamente las **matrices de bloqueo de cada curso y docente**, **0 topes**, "
        f"**{len(electivos)} franja(s) de electivos compartidos**, las **prioridades temprano/tarde** y **{len(reglas_activas)} regla(s) IA activa(s)**."
    )

    c1, c2, c3, c4 = st.columns(4)
    factor_franja = c1.slider(
        "Peso prioridades temprano/tarde",
        min_value=0.0,
        max_value=2.0,
        value=1.0,
        step=0.25,
        help="Multiplica la importancia de las prioridades flexibles configuradas en Asignaturas y Electivos.",
    )
    peso_doble = c2.slider(
        "Bloques dobles seguidos (90 min)",
        0,
        20,
        6,
        help="Prioriza juntar 2 bloques seguidos de la misma asignatura sin recreo ni almuerzo entre medio.",
    )
    peso_compacto = c3.slider(
        "Compactar horario docente",
        0,
        20,
        4,
        help="Reduce las ventanas o bloques muertos entre la primera y la última clase del día de cada docente.",
    )
    tiempo_limite = c4.slider(
        "Tiempo límite de búsqueda (seg)",
        min_value=10,
        max_value=120,
        value=30,
        step=5,
        help="Si tienes muchos cursos y docentes, sube este límite a 60–120 s para dar más tiempo al optimizador.",
    )

    if st.button("🚀 Generar Horario Óptimo", type="primary"):
        with st.spinner("Calculando horario sin topes con OR-Tools (y diagnosticando si hay conflictos)..."):
            res = generar_horario_ortools(
                cargas=cargas,
                indisponibilidades=indisp_all,
                info_jornada=info_jornada,
                bloqueos_curso=bloqueos_cursos_efectivos,
                reglas_activas=reglas_activas,
                electivos=electivos,
                factor_prioridad_franja=factor_franja,
                peso_bloque_doble=peso_doble,
                peso_compacto_profesor=peso_compacto,
                tiempo_limite_seg=int(tiempo_limite),
            )

        if not res["ok"]:
            estado_f = res.get("estado_fallo", "infactible")
            if estado_f == "timeout":
                st.warning(res["mensaje"])
            else:
                st.error(res["mensaje"])
            diag = res.get("diagnostico") or []
            if diag:
                with st.container(border=True):
                    st.markdown("#### 🔍 Diagnóstico detallado de lo que está fallando")
                    for item_d in diag:
                        st.markdown(f"- {item_d}")
        else:
            guardar_horario(res["horario"], res.get("horario_electivos", []))
            m = res["metricas"]
            st.success(
                f"Horario generado ({res['estado']}) en {res['duracion']} s. "
                f"Bloques: {m['total_bloques']} ({m.get('bloques_electivos', 0)} electivos) | "
                f"Prioridades temprano/tarde cumplidas: **{m['pct_franja']}%** "
                f"({m['cumplidas_franja']}/{m['total_con_franja']}) | Reglas IA aplicadas: {m['reglas_aplicadas']}."
            )
            for av in res.get("avisos", []):
                st.warning(av)
            st.rerun()

# ==============================================================================
# TAB 3: VER Y EXPORTAR HORARIOS
# ==============================================================================
with tab_horarios:
    st.header("Paso 3 · Ver, Editar y Exportar Entregables")

    if not horario_actual and not horario_electivos_actual:
        st.info("Aún no has generado ningún horario. Ve a **⚙️ 2. Generar Horarios**.")
    else:
        sub_ver, sub_editar, sub_exportar = st.tabs(
            [
                "👀 Ver Horarios y Disponibles",
                "✏️ Editar Horario Manualmente",
                "📄 Entregables (PDF y Excel)",
            ]
        )

        # 3A. VER HORARIOS (CURSO, DOCENTE, DISPONIBLES PARA REEMPLAZOS)
        with sub_ver:
            vista = st.radio(
                "Ver horario por:",
                ["Curso", "Docente", "🟢 Disponibles para Reemplazos"],
                horizontal=True,
            )

            if vista == "Curso":
                curso_map = {c["nombre"]: c for c in cursos}
                curso_sel = st.selectbox("Selecciona un curso", list(curso_map.keys()), key="ver_curso_sel")
                c_obj_v = curso_map[curso_sel]
                cid = c_obj_v["id"]
                ciclo_v = obtener_ciclo_curso(c_obj_v)
                b_alm_v = obtener_bloque_almuerzo_curso(c_obj_v, info_jornada)
                etq_alm_v = "Almuerzo Media" if ciclo_v == "media" else "Almuerzo Básica"
                b_solo_m_v = info_jornada.get("bloque_solo_media")
                bloq_oc_v = {b_solo_m_v} if (ciclo_v == "basica" and b_solo_m_v is not None) else None
                bloq_c = {(d, b) for (c_id, d, b) in bloqueos_cursos_all if c_id == cid}
                df_grid = construir_grilla_horario(
                    horario_actual, info_jornada, "curso_id", cid, "curso", bloq_c, horario_electivos_actual,
                    bloque_almuerzo=b_alm_v, etiqueta_almuerzo=etq_alm_v, bloques_ocultos=bloq_oc_v,
                )
                st.dataframe(
                    estilizar_grilla_horario(df_grid),
                    use_container_width=True,
                    hide_index=True,
                    height=440,
                )
            elif vista == "Docente":
                prof_map = {p["nombre"]: p["id"] for p in profesores}
                prof_sel = st.selectbox("Selecciona un docente", list(prof_map.keys()), key="ver_prof_sel")
                pid = prof_map[prof_sel]
                j_p = jornadas_profesores_all.get(pid, {})
                resumen_j = []
                for d_idx, d_nom in enumerate(DIAS_SEMANA):
                    jd = j_p.get(d_idx)
                    if jd is None:
                        resumen_j.append(f"**{d_nom[:3]}:** Completo")
                    elif not jd.get("asiste", True):
                        resumen_j.append(f"**{d_nom[:3]}:** No asiste")
                    else:
                        bl = jd.get("bloque_llegada", 1)
                        bs = jd.get("bloque_salida", 8)
                        resumen_j.append(f"**{d_nom[:3]}:** B{bl}-B{bs}")
                st.caption("🕒 Jornada de llegada y salida: " + " · ".join(resumen_j))

                bloq_p = {(d, b) for (p_id, d, b) in indisp_all if p_id == pid}
                df_grid = construir_grilla_horario(
                    horario_actual, info_jornada, "profesor_id", pid, "profesor", bloq_p, horario_electivos_actual, j_p
                )
                st.dataframe(
                    estilizar_grilla_horario(df_grid),
                    use_container_width=True,
                    hide_index=True,
                    height=520,
                )
            else:
                st.caption(
                    "Docentes presentes en el colegio (según su horario de llegada/salida y matriz) "
                    "que están **sin clase asignada** en cada bloque, listos para reemplazos."
                )
                df_disp = construir_grilla_disponibles(matriz_disponibles, info_jornada)
                st.dataframe(
                    estilizar_grilla_horario(df_disp),
                    use_container_width=True,
                    hide_index=True,
                    height=460,
                )

        # 3B. EDITAR HORARIO MANUALMENTE (INTERCAMBIAR, REASIGNAR/VACIAR, MOVER ELECTIVOS)
        with sub_editar:
            st.subheader("Edición manual del horario generado")
            st.caption(
                "Ajusta bloques libremente después de generar. El sistema revisa automáticamente si el cambio provoca "
                "topes docentes o conflictos con las matrices de bloqueo."
            )
            curso_map_ed = {c["nombre"]: c for c in cursos}
            curso_ed_nom = st.selectbox("Curso a editar:", list(curso_map_ed.keys()), key="ed_curso_sel")
            c_obj_ed = curso_map_ed[curso_ed_nom]
            cid_ed = c_obj_ed["id"]
            ciclo_ed = obtener_ciclo_curso(c_obj_ed)
            b_alm_ed = obtener_bloque_almuerzo_curso(c_obj_ed, info_jornada)
            etq_alm_ed = "Almuerzo Media" if ciclo_ed == "media" else "Almuerzo Básica"
            b_solo_m_ed = info_jornada.get("bloque_solo_media")
            bloq_oc_ed = {b_solo_m_ed} if (ciclo_ed == "basica" and b_solo_m_ed is not None) else None
            bloq_c_ed = {(d, b) for (c_id, d, b) in bloqueos_cursos_all if c_id == cid_ed}
            df_ed_preview = construir_grilla_horario(
                horario_actual, info_jornada, "curso_id", cid_ed, "curso", bloq_c_ed, horario_electivos_actual,
                bloque_almuerzo=b_alm_ed, etiqueta_almuerzo=etq_alm_ed, bloques_ocultos=bloq_oc_ed,
            )
            st.dataframe(
                estilizar_grilla_horario(df_ed_preview),
                use_container_width=True,
                hide_index=True,
                height=340,
            )

            bloques_lista = info_jornada["bloques"]
            celda_map = {
                (h["dia"], h["bloque"]): h for h in horario_actual if h["curso_id"] == cid_ed
            }

            col_sw, col_asig_ed = st.columns(2, gap="large")
            with col_sw:
                with st.container(border=True):
                    st.markdown("#### 🔄 Intercambiar dos bloques del curso")
                    s1, s2 = st.columns(2)
                    d1_nom = s1.selectbox("Día 1", DIAS_SEMANA, key="sw_d1")
                    b1 = s2.selectbox("Bloque 1", bloques_lista, key="sw_b1")
                    d1 = DIAS_SEMANA.index(d1_nom)

                    s3, s4 = st.columns(2)
                    d2_nom = s3.selectbox("Día 2", DIAS_SEMANA, index=min(1, len(DIAS_SEMANA) - 1), key="sw_d2")
                    b2 = s4.selectbox("Bloque 2", bloques_lista, key="sw_b2")
                    d2 = DIAS_SEMANA.index(d2_nom)

                    h1 = celda_map.get((d1, b1))
                    h2 = celda_map.get((d2, b2))
                    txt1 = f"{h1['asignatura_nombre']} ({h1['profesor_nombre']})" if h1 else "Vacío"
                    txt2 = f"{h2['asignatura_nombre']} ({h2['profesor_nombre']})" if h2 else "Vacío"
                    st.caption(f"**{d1_nom} B{b1}:** {txt1}  ⇄  **{d2_nom} B{b2}:** {txt2}")

                    alertas_sw = []
                    ignorar_sw = {(cid_ed, d1, b1), (cid_ed, d2, b2)}
                    if h1:
                        alertas_sw.extend(
                            validar_conflictos_celda(
                                cid_ed, d2, b2, h1["profesor_id"], horario_actual, horario_electivos_actual,
                                bloqueos_cursos_efectivos, indisp_all, ignorar_sw, info_jornada=info_jornada
                            )
                        )
                    if h2:
                        alertas_sw.extend(
                            validar_conflictos_celda(
                                cid_ed, d1, b1, h2["profesor_id"], horario_actual, horario_electivos_actual,
                                bloqueos_cursos_efectivos, indisp_all, ignorar_sw, info_jornada=info_jornada
                            )
                        )
                    for al in alertas_sw:
                        st.warning(f"⚠️ {al}")

                    if st.button("🔄 Intercambiar bloques", type="primary", use_container_width=True):
                        if (d1, b1) == (d2, b2):
                            st.info("Elige dos bloques distintos.")
                        else:
                            intercambiar_bloques_curso(cid_ed, d1, b1, d2, b2)
                            st.success("Bloques intercambiados.")
                            st.rerun()

            with col_asig_ed:
                with st.container(border=True):
                    st.markdown("#### ✏️ Cambiar o vaciar un bloque")
                    e1, e2 = st.columns(2)
                    de_nom = e1.selectbox("Día", DIAS_SEMANA, key="ed_d")
                    be = e2.selectbox("Bloque", bloques_lista, key="ed_b")
                    de = DIAS_SEMANA.index(de_nom)

                    accion_ed = st.radio(
                        "Acción:", ["Asignar ramo y docente", "Vaciar bloque"], horizontal=True, key="ed_acc"
                    )
                    asig_ed_obj = None
                    prof_ed_obj = None
                    if accion_ed == "Asignar ramo y docente" and asignaturas and profesores:
                        asig_ed_obj = st.selectbox(
                            "Asignatura", asignaturas, format_func=lambda x: x["nombre"], key="ed_asig"
                        )
                        prof_ed_obj = st.selectbox(
                            "Docente", profesores, format_func=lambda x: x["nombre"], key="ed_prof"
                        )
                        alertas_ed = validar_conflictos_celda(
                            cid_ed, de, be, prof_ed_obj["id"], horario_actual, horario_electivos_actual,
                            bloqueos_cursos_efectivos, indisp_all, {(cid_ed, de, be)}, cursos_profesor_all, info_jornada
                        )
                        for al in alertas_ed:
                            st.warning(f"⚠️ {al}")

                    if st.button("💾 Aplicar cambio en bloque", type="primary", use_container_width=True):
                        if accion_ed == "Vaciar bloque":
                            actualizar_celda_horario(cid_ed, de, be, None, None)
                            st.success(f"Bloque {de_nom} B{be} vaciado.")
                            st.rerun()
                        elif asig_ed_obj and prof_ed_obj:
                            actualizar_celda_horario(cid_ed, de, be, asig_ed_obj["id"], prof_ed_obj["id"])
                            st.success(f"Bloque {de_nom} B{be} actualizado.")
                            st.rerun()

            if horario_electivos_actual:
                with st.expander("🔀 Mover un bloque de Electivo compartido", expanded=False):
                    he_opts = [
                        f"{he['electivo_nombre']} · {DIAS_SEMANA[he['dia']]} B{he['bloque']}"
                        for he in horario_electivos_actual
                    ]
                    sel_idx = st.selectbox("Bloque electivo a mover", range(len(he_opts)), format_func=lambda i: he_opts[i])
                    he_sel = horario_electivos_actual[sel_idx]
                    mc1, mc2 = st.columns(2)
                    nd_nom = mc1.selectbox("Nuevo día", DIAS_SEMANA, key="mv_el_d")
                    nb = mc2.selectbox("Nuevo bloque", bloques_lista, key="mv_el_b")
                    nd = DIAS_SEMANA.index(nd_nom)
                    if st.button("🔀 Mover bloque electivo", type="primary"):
                        mover_bloque_electivo(he_sel["electivo_id"], he_sel["dia"], he_sel["bloque"], nd, nb)
                        st.success("Bloque electivo movido.")
                        st.rerun()

        # 3C. ENTREGABLES DESCARGABLES (PDF INSTITUCIONAL Y EXCEL)
        with sub_exportar:
            st.subheader("Entregables listos para imprimir o compartir")
            st.write(
                "Descarga el **PDF institucional de Fundación SEG** (en formato horizontal) con los horarios de cursos, "
                "horarios de docentes (incluyendo llegada y salida por día) y la **guía semanal de docentes disponibles para reemplazos**."
            )

            modos_pdf = {
                "completo": "📘 Entregable Completo (Cursos + Docentes + Disponibles para Reemplazos)",
                "cursos": "🎓 Solo Horarios de Cursos",
                "docentes": "👩‍🏫 Solo Horarios de Docentes (con llegada/salida)",
                "disponibles": "🟢 Solo Guía de Docentes Disponibles (Reemplazos)",
            }
            modo_sel = st.selectbox(
                "¿Qué quieres incluir en el PDF?",
                options=list(modos_pdf.keys()),
                format_func=lambda k: modos_pdf[k],
            )
            pdf_bytes = generar_pdf_entregable(
                modo=modo_sel,
                cursos=cursos,
                profesores=profesores,
                horario=horario_actual,
                horario_electivos=horario_electivos_actual,
                info_jornada=info_jornada,
                bloqueos_cursos_all=bloqueos_cursos_all,
                indisp_all=indisp_all,
                jornadas_profesores=jornadas_profesores_all,
                matriz_disponibles=matriz_disponibles,
                logo_path=LOGO_PATH,
                cursos_profesor=cursos_profesor_all,
            )

            col_pdf, col_xls = st.columns(2)
            col_pdf.download_button(
                label="📄 Descargar Entregable PDF",
                data=pdf_bytes,
                file_name=f"entregable_seg_{modo_sel}.pdf",
                mime="application/pdf",
                type="primary",
                use_container_width=True,
            )

            excel_bytes = exportar_horarios_excel(
                horario_actual,
                info_jornada,
                cursos,
                profesores,
                bloqueos_cursos_all,
                indisp_all,
                horario_electivos_actual,
                matriz_disponibles,
                jornadas_profesores_all,
            )
            col_xls.download_button(
                label="📊 Descargar Excel completo (.xlsx)",
                data=excel_bytes,
                file_name="horarios_fundacion_seg.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )

# ==============================================================================
# TAB 4: GESTIÓN DE REEMPLAZOS
# ==============================================================================
with tab_reemplazos:
    st.header("Gestión de Reemplazos Docentes")

    if not horario_actual and not horario_electivos_actual:
        st.info("Todavía no hay un horario generado. Ve a **⚙️ Generar Horarios** para armar uno.")
    else:
        col1, col2, col3 = st.columns([2, 1, 1])
        prof_opciones = {p["nombre"]: p["id"] for p in profesores}
        prof_ausente_nom = col1.selectbox("Docente ausente", list(prof_opciones.keys()))
        prof_ausente_id = prof_opciones[prof_ausente_nom]

        fecha_reemplazo = col2.date_input("Fecha", value=date.today())
        dia_idx_default = fecha_reemplazo.weekday() if fecha_reemplazo.weekday() < 5 else 0
        dia_nom = col3.selectbox("Día de la semana", DIAS_SEMANA, index=dia_idx_default)
        dia_idx = DIAS_SEMANA.index(dia_nom)

        clases_afectadas = [
            {"es_electivo": False, **h}
            for h in horario_actual
            if h["profesor_id"] == prof_ausente_id and h["dia"] == dia_idx
        ]
        for he in horario_electivos_actual:
            if he["dia"] == dia_idx and prof_ausente_id in he["profesor_ids"]:
                doc_info = next((d for d in he["docentes"] if d["profesor_id"] == prof_ausente_id), {})
                sec = doc_info.get("etiqueta_seccion", "")
                cursos_txt = " + ".join(c["curso_nombre"] for c in he["cursos"])
                clases_afectadas.append(
                    {
                        "es_electivo": True,
                        "bloque": he["bloque"],
                        "electivo_id": he["electivo_id"],
                        "curso_ids_obj": he["curso_ids"],
                        "curso_nombre": f"🔀 {cursos_txt}",
                        "asignatura_nombre": f"{he['electivo_nombre']}" + (f" ({sec})" if sec else ""),
                        "especialidad_busqueda": sec or he["electivo_nombre"],
                    }
                )
        clases_afectadas.sort(key=lambda x: x["bloque"])

        st.subheader(f"Clases de {prof_ausente_nom} el {dia_nom}")
        if not clases_afectadas:
            st.success(f"{prof_ausente_nom} no tiene clases asignadas el {dia_nom}.")
        else:
            for idx_c, clase in enumerate(clases_afectadas):
                b = clase["bloque"]
                hora_txt = info_jornada["horarios"].get(b, "")
                lbl_b = f"Bloque {b} ({hora_txt})" if hora_txt else f"Bloque {b}"
                curso_ids_obj = clase.get("curso_ids_obj") or ([clase["curso_id"]] if clase.get("curso_id") else [])
                with st.expander(
                    f"{lbl_b} — {clase['curso_nombre']} · {clase['asignatura_nombre']}",
                    expanded=True,
                ):
                    candidatos = buscar_reemplazos_disponibles(
                        dia=dia_idx,
                        bloque=b,
                        profesores=profesores,
                        horario=horario_actual,
                        indisponibilidades=indisp_all,
                        asignatura_objetivo=clase.get("especialidad_busqueda", clase["asignatura_nombre"]),
                        profesor_ausente_id=prof_ausente_id,
                        horario_electivos=horario_electivos_actual,
                        jornadas_profesores=jornadas_profesores_all,
                        info_jornada=info_jornada,
                        cursos_profesor=cursos_profesor_all,
                        curso_objetivo_ids=curso_ids_obj,
                    )

                    if not candidatos:
                        st.error("No hay docentes disponibles en este bloque (según horario y jornada de llegada/salida).")
                    else:
                        df_cand = pd.DataFrame(
                            [
                                {
                                    "Docente": c["nombre"],
                                    "Asignaturas": c["especialidades"],
                                    "Atiende este curso": "Sí" if c.get("atiende_curso", True) else "Otro ciclo",
                                    "Misma asignatura": "Sí" if c["misma_asignatura"] else "No",
                                    "Jornada hoy": c.get("jornada_hoy", ""),
                                    "Bloques hoy": f"{c['horas_hoy']} / {c['max_horas_dia']}",
                                    "Bloques semana": c["horas_semana"],
                                }
                                for c in candidatos
                            ]
                        )
                        st.dataframe(df_cand, use_container_width=True, hide_index=True)

                        c_sel, c_mot, c_btn = st.columns([2, 2, 1])
                        key_suf = f"{dia_idx}_{b}_{idx_c}"
                        reemplazo_nom = c_sel.selectbox(
                            "Seleccionar reemplazo",
                            [c["nombre"] for c in candidatos],
                            key=f"sel_{key_suf}",
                        )
                        motivo = c_mot.text_input(
                            "Motivo (opcional)",
                            placeholder="Ej. Licencia médica",
                            key=f"mot_{key_suf}",
                        )
                        if c_btn.button(
                            "Asignar",
                            type="primary",
                            key=f"btn_{key_suf}",
                            use_container_width=True,
                        ):
                            reemp_id = next(
                                c["profesor_id"] for c in candidatos if c["nombre"] == reemplazo_nom
                            )
                            if clase["es_electivo"]:
                                registrar_reemplazo_electivo(
                                    fecha=fecha_reemplazo.isoformat(),
                                    dia=dia_idx,
                                    bloque=b,
                                    electivo_id=clase["electivo_id"],
                                    profesor_ausente_id=prof_ausente_id,
                                    profesor_reemplazo_id=reemp_id,
                                    motivo=motivo,
                                )
                            else:
                                registrar_reemplazo(
                                    fecha=fecha_reemplazo.isoformat(),
                                    dia=dia_idx,
                                    bloque=b,
                                    curso_id=clase["curso_id"],
                                    asignatura_id=clase["asignatura_id"],
                                    profesor_ausente_id=prof_ausente_id,
                                    profesor_reemplazo_id=reemp_id,
                                    motivo=motivo,
                                )
                            st.success(f"Reemplazo asignado a {reemplazo_nom}.")
                            st.rerun()

        st.divider()
        st.subheader("Historial de Reemplazos Registrados")
        reemplazos = listar_reemplazos()
        if reemplazos:
            df_rep = pd.DataFrame(
                [
                    {
                        "Fecha": r["fecha"],
                        "Día": DIAS_SEMANA[r["dia"]],
                        "Bloque": f"B{r['bloque']}",
                        "Curso": r["curso_nombre"],
                        "Asignatura": r["asignatura_nombre"],
                        "Ausente": r["profesor_ausente"],
                        "Reemplaza": r["profesor_reemplazo"],
                        "Motivo": r["motivo"],
                    }
                    for r in reemplazos
                ]
            )
            st.dataframe(df_rep, use_container_width=True, hide_index=True)
        else:
            st.caption("Aún no se han registrado reemplazos.")

# ==============================================================================
# TAB 5: REGLAS CON IA -> OR-TOOLS
# ==============================================================================
with tab_reglas_ia:
    st.header("Restricciones Personalizadas (Traductor IA → Matemáticas)")
    st.write(
        "Escribe cualquier restricción adicional en español normal. La IA la traduce a una regla estructurada "
        "que **OR-Tools** aplica al generar el horario."
    )

    st.caption(
        "Ejemplos: *\"Camila Rojas no puede los viernes después de almuerzo\"* · "
        "*\"Dejar 2 bloques libres en común para Camila Rojas y Diego Morales\"* · "
        "*\"Orientación de 7° Básico A fijo el lunes en el bloque 1\"*"
    )

    texto_regla = st.text_area(
        "Describe la restricción o cambio que necesitas:",
        placeholder="Ej. Educación Física nunca en el bloque 7 ni 8, y ojalá Camila Rojas tenga máximo 4 bloques los lunes.",
        height=90,
    )

    if st.button("✨ Traducir a regla matemática con IA", type="primary"):
        if not texto_regla.strip():
            st.warning("Escribe primero una restricción.")
        else:
            with st.spinner("Traduciendo restricción con Gemini..."):
                res_ia = traducir_restriccion_con_ia(
                    texto_usuario=texto_regla,
                    cursos=cursos,
                    asignaturas=asignaturas,
                    profesores=profesores,
                    info_jornada=info_jornada,
                    api_key=obtener_api_key_gemini(),
                )
            if not res_ia["ok"]:
                st.error(res_ia["error"])
            else:
                st.session_state["preview_reglas_ia"] = {
                    "texto_original": texto_regla,
                    "reglas": res_ia["reglas"],
                }

    preview = st.session_state.get("preview_reglas_ia")
    if preview:
        st.subheader("Vista previa de la traducción matemática")
        for idx, r in enumerate(preview["reglas"]):
            tipo_lbl = "🔒 DURA (obligatoria)" if r["es_dura"] else "⚖️ BLANDA (preferencia)"
            st.info(f"**{tipo_lbl}** · `{r['tipo_regla']}`\n\n{r['explicacion']}")
            with st.expander(f"Ver parámetros matemáticos JSON #{idx + 1}"):
                st.json(r["parametros"])

        col_ok, col_cancel = st.columns([1, 1])
        if col_ok.button("✅ Confirmar y guardar regla(s)", type="primary", use_container_width=True):
            for r in preview["reglas"]:
                guardar_regla(
                    texto_original=preview["texto_original"],
                    explicacion=r["explicacion"],
                    tipo_regla=r["tipo_regla"],
                    parametros=r["parametros"],
                    es_dura=r["es_dura"],
                    peso=r["peso"],
                )
            del st.session_state["preview_reglas_ia"]
            st.success("Regla(s) guardadas.")
            st.rerun()
        if col_cancel.button("Descartar", use_container_width=True):
            del st.session_state["preview_reglas_ia"]
            st.rerun()

    with st.expander("➕ Agregar regla manualmente (sin usar IA)", expanded=False):
        tipo_m = st.selectbox(
            "Tipo de regla",
            list(TIPOS_REGLAS_SOPORTADOS.keys()),
            format_func=lambda k: f"{k} — {TIPOS_REGLAS_SOPORTADOS[k]}",
        )
        es_dura_m = st.checkbox("Obligatoria (regla dura)", value=True, key="man_dura")
        bloques_lista = info_jornada["bloques"]

        params_m = {}
        expl_m = ""
        if tipo_m == "profesor_no_disponible" and profesores:
            p_m = st.selectbox("Docente", [p["nombre"] for p in profesores], key="m_p1")
            d_m = st.multiselect("Días", DIAS_SEMANA, default=["Viernes"], key="m_d1")
            b_m = st.multiselect("Bloques", bloques_lista, default=bloques_lista[-2:], key="m_b1")
            params_m = {"profesor": p_m, "dias": [DIAS_SEMANA.index(x) for x in d_m], "bloques": b_m}
            expl_m = f"{p_m} no disponible en {', '.join(d_m)} bloques {b_m}."
        elif tipo_m in ("asignatura_evitar_bloques", "asignatura_rango_bloques") and asignaturas:
            a_m = st.selectbox("Asignatura", [a["nombre"] for a in asignaturas], key="m_a2")
            c_opts = ["(Todos los cursos)"] + [c["nombre"] for c in cursos]
            c_m = st.selectbox("Curso", c_opts, key="m_c2")
            b_m = st.multiselect("Bloques", bloques_lista, default=[bloques_lista[-1]], key="m_b2")
            params_m = {
                "asignatura": a_m,
                "curso": None if c_m == "(Todos los cursos)" else c_m,
                "dias": [0, 1, 2, 3, 4],
                "bloques": b_m,
            }
            verbo = "evitar" if tipo_m == "asignatura_evitar_bloques" else "solo en"
            expl_m = f"{a_m} ({c_m}) {verbo} bloques {b_m}."
        elif tipo_m == "bloque_fijo" and cursos and asignaturas:
            c_m = st.selectbox("Curso", [c["nombre"] for c in cursos], key="m_c3")
            a_m = st.selectbox("Asignatura", [a["nombre"] for a in asignaturas], key="m_a3")
            d_m = st.selectbox("Día", DIAS_SEMANA, key="m_d3")
            b_m = st.selectbox("Bloque", bloques_lista, key="m_b3")
            params_m = {"curso": c_m, "asignatura": a_m, "dia": DIAS_SEMANA.index(d_m), "bloque": b_m}
            expl_m = f"Fijar {a_m} de {c_m} el {d_m} en bloque {b_m}."
        elif tipo_m == "mismo_bloque_libre_profesores" and len(profesores) >= 2:
            ps_m = st.multiselect("Docentes", [p["nombre"] for p in profesores], key="m_ps4")
            cant_m = st.number_input("Bloques libres en común / semana", 1, 6, 2, key="m_cant4")
            params_m = {"profesores": ps_m, "cantidad_bloques_semana": int(cant_m), "dias": [0, 1, 2, 3, 4]}
            expl_m = f"Dejar {cant_m} bloques libres en común para {', '.join(ps_m)}."
        elif tipo_m == "profesor_max_horas_dia_especifico" and profesores:
            p_m = st.selectbox("Docente", [p["nombre"] for p in profesores], key="m_p5")
            d_m = st.multiselect("Días", DIAS_SEMANA, default=["Lunes"], key="m_d5")
            mx_m = st.number_input("Máximo bloques ese día", 0, 8, 4, key="m_mx5")
            params_m = {"profesor": p_m, "dias": [DIAS_SEMANA.index(x) for x in d_m], "max_horas": int(mx_m)}
            expl_m = f"{p_m} máximo {mx_m} bloques en {', '.join(d_m)}."
        elif tipo_m == "curso_evitar_dia" and cursos:
            c_m = st.selectbox("Curso", [c["nombre"] for c in cursos], key="m_c6")
            a_opts = ["(Todas)"] + [a["nombre"] for a in asignaturas]
            a_m = st.selectbox("Asignatura", a_opts, key="m_a6")
            d_m = st.multiselect("Días a evitar", DIAS_SEMANA, default=["Viernes"], key="m_d6")
            params_m = {
                "curso": c_m,
                "asignatura": None if a_m == "(Todas)" else a_m,
                "dias": [DIAS_SEMANA.index(x) for x in d_m],
            }
            expl_m = f"{c_m} evitar {a_m} en {', '.join(d_m)}."

        if st.button("Guardar regla manual") and params_m:
            guardar_regla(expl_m, expl_m, tipo_m, params_m, es_dura=es_dura_m)
            st.success("Regla manual guardada.")
            st.rerun()

    st.divider()
    st.subheader(f"Reglas guardadas ({len(reglas_todas)})")
    if not reglas_todas:
        st.caption("No hay reglas personalizadas todavía.")
    else:
        for r in reglas_todas:
            c1, c2, c3 = st.columns([5, 1, 1])
            badge_color = SEG_MORADO if r["es_dura"] else SEG_NARANJO
            badge_txt = "DURA" if r["es_dura"] else "BLANDA"
            estado = "Activa" if r["activa"] else "Pausada"
            c1.markdown(
                f'<span class="seg-pill" style="background:{badge_color};">{badge_txt}</span> '
                f'<strong>{estado}</strong> — {r["explicacion"]}<br/>'
                f'<code style="font-size:0.82rem;">{r["texto_original"]}</code>',
                unsafe_allow_html=True,
            )
            nuevo_estado = c2.toggle("Activa", value=bool(r["activa"]), key=f"tog_r_{r['id']}")
            if nuevo_estado != bool(r["activa"]):
                toggle_regla(r["id"], nuevo_estado)
                st.rerun()
            if c3.button("Eliminar", key=f"del_r_{r['id']}"):
                eliminar_regla(r["id"])
                st.rerun()
