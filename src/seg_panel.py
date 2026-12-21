"""
SEG-Panel nativo integrado en SEG-Admin.
Lee directamente las vistas materializadas y tablas del esquema `public` en Supabase
(Evaluaciones, Lectura, Asistencia y Cruce 360° por Estudiante).
Diseño ejecutivo de ancho completo con semáforo semántico (Verde = Bueno, Ámbar = Alerta, Rojo = Crítico)
y tarjetas de hallazgos clave.
"""

from typing import Tuple

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.database import _abrir_pg_en_esquema, usando_supabase

# Paleta institucional y semántica (Verde = Bueno, Ámbar = Alerta, Rojo = Crítico)
SEG_AZUL = "#074891"
SEG_CELESTE = "#1E9CD5"
SEG_MORADO = "#813A8D"

VERDE_FUERTE = "#15803D"
VERDE_OK = "#16A34A"
VERDE_SUAVE = "#22C55E"
AMBAR_ALERTA = "#F59E0B"
NARANJO_ALERTA = "#EA580C"
ROJO_CRITICO = "#DC2626"

TRAMO_COLORS = {
    "Muy Bueno": "#15803D",     # Verde oscuro (excelente)
    "Bueno": "#4ADE80",         # Verde claro (bueno)
    "Aceptable": "#F59E0B",     # Ámbar (alerta / intermedio)
    "Insuficiente": "#DC2626",  # Rojo intenso (crítico)
}

# Escala semántica para mapas de calor (calibrada al rango real escolar 35% - 85%)
HEATMAP_COLORSCALE = [
    [0.00, "#B91C1C"],  # Rojo oscuro (muy crítico)
    [0.25, "#EF4444"],  # Rojo
    [0.50, "#F59E0B"],  # Ámbar / amarillo-naranjo (alerta)
    [0.75, "#4ADE80"],  # Verde claro (bueno)
    [1.00, "#15803D"],  # Verde fuerte (excelente)
]


def _acortar_etiqueta(texto: str, max_len: int = 34) -> str:
    """Acorta nombres muy largos en los ejes de gráficos manteniendo el nombre oficial en el hover."""
    s = str(texto or "").strip()
    reemplazos = [
        ("Colegio Bicentenario De Excelencia Politecnico Aleman Albert Einstein", "Politécnico Albert Einstein"),
        ("Colegio Bicentenario de Excelencia Politécnico Alemán Albert Einstein", "Politécnico Albert Einstein"),
        ("Colegio Politécnico Alemán Albert Einstein", "Politécnico Albert Einstein"),
        ("Chilean Eagles College Las Vizcachas", "CEC Las Vizcachas"),
        ("Chilean Eagles College La Cisterna", "CEC La Cisterna"),
        ("Chilean Eagles College La Pintana", "CEC La Pintana"),
        ("Escuela Básica Campos de Maipú - Cerrillos", "Campos de Maipú"),
        ("Escuela Básica Campos de Maipú", "Campos de Maipú"),
    ]
    for largo, corto in reemplazos:
        if s.lower() == largo.lower():
            return corto
    if len(s) > max_len:
        return s[: max_len - 1].rstrip() + "…"
    return s


def _query_public_df(sql: str) -> Tuple[pd.DataFrame, str]:
    """Ejecuta una consulta SELECT en el esquema public de Supabase y retorna (DataFrame, error_msg)."""
    if not usando_supabase():
        return pd.DataFrame(), "no_supabase"
    try:
        with _abrir_pg_en_esquema("public") as conn:
            rows = conn.execute(sql).fetchall()
            if not rows:
                return pd.DataFrame(), ""
            return pd.DataFrame([dict(r) for r in rows]), ""
    except Exception as ex:
        return pd.DataFrame(), str(ex)


@st.cache_data(ttl=300, show_spinner=False)
def cargar_mv_evaluaciones() -> Tuple[pd.DataFrame, str]:
    df, err = _query_public_df("SELECT * FROM public.mv_resumen_evaluaciones")
    if err and err != "no_supabase":
        df2, err2 = _query_public_df(
            """
            SELECT
                anio, colegio, nivel, curso,
                'Sin grupo' AS grupo,
                tipo_evaluacion, asignatura,
                total_registros, total_rindio,
                0 AS total_con_puntaje,
                total_no_rindio, total_sin_dato,
                COALESCE(promedio_acierto, 0) * COALESCE(total_rindio, 0) AS sum_acierto,
                COALESCE(total_rindio, 0) AS cnt_acierto,
                COALESCE(promedio_puntaje, 0) * COALESCE(total_rindio, 0) AS sum_puntaje,
                CASE WHEN promedio_puntaje IS NOT NULL THEN COALESCE(total_rindio, 0) ELSE 0 END AS cnt_puntaje,
                cnt_muy_bueno, cnt_bueno, cnt_aceptable, cnt_insuficiente, cnt_sin_tramo
            FROM public.vw_resumen_evaluaciones
            """
        )
        if not err2:
            return df2, ""
        return pd.DataFrame(), err
    return df, err


@st.cache_data(ttl=300, show_spinner=False)
def cargar_mv_lectura() -> Tuple[pd.DataFrame, str]:
    return _query_public_df("SELECT * FROM public.mv_resumen_lectura")


@st.cache_data(ttl=300, show_spinner=False)
def cargar_mv_asistencia() -> Tuple[pd.DataFrame, str]:
    return _query_public_df("SELECT * FROM public.mv_resumen_asistencia")


@st.cache_data(ttl=300, show_spinner=False)
def cargar_mv_cruce_360() -> Tuple[pd.DataFrame, str]:
    return _query_public_df("SELECT * FROM public.mv_cruce_estudiantes_360")


def _refrescar_vistas_seg_panel() -> Tuple[bool, str]:
    if not usando_supabase():
        return False, "No conectado a Supabase."
    try:
        with _abrir_pg_en_esquema("public") as conn:
            conn.execute("SELECT public.refresh_seg_panel_views()")
        cargar_mv_evaluaciones.clear()
        cargar_mv_lectura.clear()
        cargar_mv_asistencia.clear()
        cargar_mv_cruce_360.clear()
        return True, "Vistas actualizadas correctamente."
    except Exception as ex:
        cargar_mv_evaluaciones.clear()
        cargar_mv_lectura.clear()
        cargar_mv_asistencia.clear()
        cargar_mv_cruce_360.clear()
        return False, str(ex)


def _kpi_card(label: str, value: str, color: str, subtitle: str = "") -> str:
    sub_html = f'<div style="font-size:0.78rem; color:#475569; margin-top:3px;">{subtitle}</div>' if subtitle else ""
    return (
        f'<div class="seg-kpi" style="border-top:5px solid {color}; padding:14px 16px;">'
        f'<div class="seg-kpi-label" style="font-size:0.78rem;">{label}</div>'
        f'<div class="seg-kpi-val" style="font-size:1.75rem; color:{color};">{value}</div>'
        f"{sub_html}</div>"
    )


def _insight_card(titulo: str, valor: str, detalle: str, bg: str, border_color: str, title_color: str) -> str:
    return (
        f'<div style="background:{bg}; border:1px solid {border_color}40; border-left:5px solid {border_color}; '
        f'border-radius:10px; padding:12px 15px; height:100%;">'
        f'<div style="font-size:0.76rem; font-weight:700; text-transform:uppercase; color:{title_color}; letter-spacing:0.03em;">{titulo}</div>'
        f'<div style="font-size:1.05rem; font-weight:800; color:#0F172A; margin-top:4px; line-height:1.25;">{valor}</div>'
        f'<div style="font-size:0.83rem; color:#334155; margin-top:4px;">{detalle}</div>'
        f"</div>"
    )


def _to_numeric_cols(df: pd.DataFrame, cols: list) -> pd.DataFrame:
    out = df.copy()
    for c in cols:
        if c in out.columns:
            out[c] = pd.to_numeric(out[c], errors="coerce").fillna(0.0)
    return out


def _render_tab_evaluaciones() -> None:
    df_raw, err = cargar_mv_evaluaciones()
    if err == "no_supabase":
        st.warning("Conecta Supabase (`DATABASE_URL` en Secrets) para ver los datos de SEG-Panel.")
        return
    if err:
        st.error(f"No se pudo leer `public.mv_resumen_evaluaciones`: {err}")
        return
    if df_raw.empty:
        st.info("No hay datos de evaluaciones cargados aún en `public.resultados_evaluaciones`.")
        return

    num_cols = [
        "anio", "total_registros", "total_rindio", "total_no_rindio", "total_sin_dato",
        "sum_acierto", "cnt_acierto", "sum_puntaje", "cnt_puntaje",
        "cnt_muy_bueno", "cnt_bueno", "cnt_aceptable", "cnt_insuficiente", "cnt_sin_tramo",
    ]
    df = _to_numeric_cols(df_raw, num_cols)
    df["anio"] = df["anio"].astype(int)

    # Filtros combinables
    with st.container(border=True):
        f1, f2, f3, f4 = st.columns(4)
        anios_opts = sorted(df["anio"].unique().tolist(), reverse=True)
        sel_anios = f1.multiselect("Año", anios_opts, default=anios_opts[:1], key="sp_ev_anio")
        df_f = df[df["anio"].isin(sel_anios)] if sel_anios else df

        tipos_opts = sorted(df_f["tipo_evaluacion"].dropna().unique().tolist())
        sel_tipos = f2.multiselect("Tipo de evaluación", tipos_opts, key="sp_ev_tipo")
        if sel_tipos:
            df_f = df_f[df_f["tipo_evaluacion"].isin(sel_tipos)]

        col_opts = sorted(df_f["colegio"].dropna().unique().tolist())
        sel_cols = f3.multiselect("Colegio", col_opts, key="sp_ev_col")
        if sel_cols:
            df_f = df_f[df_f["colegio"].isin(sel_cols)]

        asig_opts = sorted(df_f["asignatura"].dropna().unique().tolist())
        sel_asig = f4.multiselect("Asignatura", asig_opts, key="sp_ev_asig")
        if sel_asig:
            df_f = df_f[df_f["asignatura"].isin(sel_asig)]

        f5, f6, f7, f8 = st.columns([1.4, 1.4, 1.1, 1.1])
        niv_opts = sorted(df_f["nivel"].dropna().unique().tolist())
        sel_niv = f5.multiselect("Nivel", niv_opts, key="sp_ev_niv")
        if sel_niv:
            df_f = df_f[df_f["nivel"].isin(sel_niv)]

        cur_opts = sorted(df_f["curso"].dropna().unique().tolist())
        sel_cur = f6.multiselect("Curso", cur_opts, key="sp_ev_cur")
        if sel_cur:
            df_f = df_f[df_f["curso"].isin(sel_cur)]

        meta_acierto = f7.number_input("Meta % Acierto", min_value=10, max_value=100, value=60, step=5, key="sp_meta_ac")
        max_insuf = f8.number_input("Máx % Insuficiente", min_value=5, max_value=100, value=25, step=5, key="sp_max_ins")

    if df_f.empty:
        st.info("No hay registros para la combinación de filtros seleccionada.")
        return

    # 1. KPIs PRINCIPALES (grandes y claros)
    tot_reg = int(df_f["total_registros"].sum())
    tot_rind = int(df_f["total_rindio"].sum())
    tot_no_rind = int(df_f["total_no_rindio"].sum())
    pct_cob = (100.0 * tot_rind / tot_reg) if tot_reg > 0 else 0.0

    cnt_ac = df_f["cnt_acierto"].sum()
    prom_ac = (df_f["sum_acierto"].sum() / cnt_ac) if cnt_ac > 0 else None
    cnt_pt = df_f["cnt_puntaje"].sum()
    prom_pt = (df_f["sum_puntaje"].sum() / cnt_pt) if cnt_pt > 0 else None

    cnt_mb = df_f["cnt_muy_bueno"].sum()
    cnt_b = df_f["cnt_bueno"].sum()
    cnt_ac_t = df_f["cnt_aceptable"].sum()
    cnt_in = df_f["cnt_insuficiente"].sum()
    tot_con_tramo = cnt_mb + cnt_b + cnt_ac_t + cnt_in

    pct_insuf = (100.0 * cnt_in / tot_con_tramo) if tot_con_tramo > 0 else None
    pct_logro_alto = (100.0 * (cnt_mb + cnt_b) / tot_con_tramo) if tot_con_tramo > 0 else None

    color_ac = VERDE_OK if (prom_ac is not None and prom_ac >= meta_acierto) else (
        AMBAR_ALERTA if (prom_ac is not None and prom_ac >= meta_acierto - 10) else ROJO_CRITICO
    )
    color_ins = VERDE_OK if (pct_insuf is not None and pct_insuf <= max_insuf) else (
        AMBAR_ALERTA if (pct_insuf is not None and pct_insuf <= max_insuf + 10) else ROJO_CRITICO
    )
    color_alto = VERDE_OK if (pct_logro_alto is not None and pct_logro_alto >= 50) else (
        AMBAR_ALERTA if (pct_logro_alto is not None and pct_logro_alto >= 35) else ROJO_CRITICO
    )

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.markdown(
        _kpi_card(
            "% Acierto Red",
            f"{prom_ac:.1f}%" if prom_ac is not None else "—",
            color_ac,
            f"Meta: ≥ {meta_acierto}%",
        ),
        unsafe_allow_html=True,
    )
    k2.markdown(
        _kpi_card(
            "Muy Bueno + Bueno",
            f"{pct_logro_alto:.1f}%" if pct_logro_alto is not None else "—",
            color_alto,
            f"{int(cnt_mb + cnt_b):,} evaluaciones".replace(",", "."),
        ),
        unsafe_allow_html=True,
    )
    k3.markdown(
        _kpi_card(
            "% Insuficiente",
            f"{pct_insuf:.1f}%" if pct_insuf is not None else "—",
            color_ins,
            f"Tope ideal: ≤ {max_insuf}% ({int(cnt_in):,})".replace(",", "."),
        ),
        unsafe_allow_html=True,
    )
    k4.markdown(
        _kpi_card(
            "Cobertura / Rendición",
            f"{pct_cob:.1f}%",
            VERDE_OK if pct_cob >= 85 else (AMBAR_ALERTA if pct_cob >= 70 else ROJO_CRITICO),
            f"{tot_rind:,} rindieron · {tot_no_rind:,} ausentes".replace(",", "."),
        ),
        unsafe_allow_html=True,
    )
    # Desglose de puntaje por tipo de evaluación (evita mezclar escalas incompatibles como PAES + SIMCE + notas)
    pt_por_tipo = (
        df_f.groupby("tipo_evaluacion", as_index=False)
        .agg(sum_pt=("sum_puntaje", "sum"), cnt_pt=("cnt_puntaje", "sum"), sum_ac=("sum_acierto", "sum"), cnt_ac=("cnt_acierto", "sum"))
    )
    pt_por_tipo = pt_por_tipo[pt_por_tipo["cnt_pt"] > 0].copy()
    if not pt_por_tipo.empty:
        pt_por_tipo["prom_pt"] = pt_por_tipo["sum_pt"] / pt_por_tipo["cnt_pt"]
        pt_por_tipo["prom_ac"] = pt_por_tipo.apply(
            lambda r: (r["sum_ac"] / r["cnt_ac"]) if r["cnt_ac"] > 0 else None, axis=1
        )
        pt_por_tipo = pt_por_tipo.sort_values("cnt_pt", ascending=False)

    if len(pt_por_tipo) == 0:
        pt_val_txt = "N/A"
        pt_sub_txt = "Escala solo % Acierto"
    elif len(pt_por_tipo) == 1:
        r0 = pt_por_tipo.iloc[0]
        pt_val_txt = f"{r0['prom_pt']:.0f} pts"
        pt_sub_txt = f"{r0['tipo_evaluacion']} ({int(r0['cnt_pt']):,})".replace(",", ".")
    else:
        pt_val_txt = f"{len(pt_por_tipo)} escalas"
        pt_sub_txt = "Desglosado abajo por evaluación"

    k5.markdown(
        _kpi_card(
            "Puntaje Promedio",
            pt_val_txt,
            SEG_AZUL,
            pt_sub_txt,
        ),
        unsafe_allow_html=True,
    )

    if len(pt_por_tipo) > 1:
        with st.expander(
            f"🎯 Puntaje promedio separado por tipo de evaluación ({len(pt_por_tipo)} escalas distintas — no se mezclan)",
            expanded=True,
        ):
            n_cols_pt = min(4, len(pt_por_tipo))
            cols_pt = st.columns(n_cols_pt)
            for idx_pt, (_, rp) in enumerate(pt_por_tipo.iterrows()):
                ac_txt = f" · {rp['prom_ac']:.1f}% acierto" if pd.notna(rp["prom_ac"]) else ""
                cols_pt[idx_pt % n_cols_pt].markdown(
                    _kpi_card(
                        str(rp["tipo_evaluacion"]),
                        f"{rp['prom_pt']:.1f} pts",
                        SEG_CELESTE,
                        f"{int(rp['cnt_pt']):,} con puntaje{ac_txt}".replace(",", "."),
                    ),
                    unsafe_allow_html=True,
                )

    # Detectar si estamos en Modo Zoom Colegio (1 colegio) vs Modo Red (2+ colegios)
    colegios_unicos = df_f["colegio"].dropna().unique().tolist()
    es_un_colegio = len(colegios_unicos) == 1
    nombre_col_zoom = colegios_unicos[0] if es_un_colegio else ""

    if es_un_colegio:
        st.info(
            f"🏫 **Vista Detallada del Colegio: {nombre_col_zoom}** — Los gráficos y mapas de calor se adaptaron a **Cursos, Asignaturas y Evaluaciones** de este establecimiento. Selecciona 2 o más colegios (o limpia el filtro) para volver a la vista comparativa de la red."
        )

    # 2. HALLAZGOS CLAVE (adaptados a Cursos si es 1 colegio, o a Colegios si es vista de Red)
    eje_resumen = "curso" if es_un_colegio else "colegio"
    eje_resumen_lbl = "Curso" if es_un_colegio else "Colegio"

    col_agg = df_f.groupby(eje_resumen, as_index=False).agg(
        total_reg=("total_registros", "sum"),
        total_rind=("total_rindio", "sum"),
        total_no=("total_no_rindio", "sum"),
        sum_ac=("sum_acierto", "sum"),
        cnt_ac=("cnt_acierto", "sum"),
        mb=("cnt_muy_bueno", "sum"),
        b=("cnt_bueno", "sum"),
        ac=("cnt_aceptable", "sum"),
        ins=("cnt_insuficiente", "sum"),
    )
    col_agg["acierto_pct"] = col_agg.apply(lambda r: (r["sum_ac"] / r["cnt_ac"]) if r["cnt_ac"] > 0 else None, axis=1)
    col_agg["con_tramo"] = col_agg["mb"] + col_agg["b"] + col_agg["ac"] + col_agg["ins"]
    col_agg["pct_insuf"] = col_agg.apply(lambda r: (100.0 * r["ins"] / r["con_tramo"]) if r["con_tramo"] > 0 else None, axis=1)
    col_agg["pct_mb_b"] = col_agg.apply(lambda r: (100.0 * (r["mb"] + r["b"]) / r["con_tramo"]) if r["con_tramo"] > 0 else None, axis=1)

    valid_cols = col_agg.dropna(subset=["acierto_pct"]).sort_values("acierto_pct", ascending=False)
    if not valid_cols.empty:
        mejor = valid_cols.iloc[0]
        peor = valid_cols.iloc[-1]
        brecha_pp = mejor["acierto_pct"] - peor["acierto_pct"]
        bajo_meta_cnt = int((valid_cols["acierto_pct"] < meta_acierto).sum())

        # Asignatura más crítica
        asig_agg = df_f.groupby("asignatura", as_index=False).agg(sum_ac=("sum_acierto", "sum"), cnt_ac=("cnt_acierto", "sum"))
        asig_agg = asig_agg[asig_agg["cnt_ac"] > 0]
        asig_crit_txt = "—"
        asig_crit_det = "Sin datos por asignatura"
        if not asig_agg.empty:
            asig_agg["ac_pct"] = asig_agg["sum_ac"] / asig_agg["cnt_ac"]
            asig_peor = asig_agg.sort_values("ac_pct", ascending=True).iloc[0]
            asig_crit_txt = f"{asig_peor['asignatura']} ({asig_peor['ac_pct']:.1f}%)"
            asig_crit_det = f"Diferencia vs meta ({meta_acierto}%): {asig_peor['ac_pct'] - meta_acierto:+.1f} pts"

        st.markdown(
            f"#### 📌 Hallazgos Clave {'del Colegio' if es_un_colegio else 'de la Red'}"
        )
        i1, i2, i3, i4 = st.columns(4)
        i1.markdown(
            _insight_card(
                f"🏆 Mejor {eje_resumen_lbl}",
                _acortar_etiqueta(mejor[eje_resumen], 28),
                f"<b>{mejor['acierto_pct']:.1f}% acierto</b> · {mejor['pct_insuf']:.1f}% insuficiente"
                if pd.notna(mejor["pct_insuf"])
                else f"<b>{mejor['acierto_pct']:.1f}% acierto</b>",
                "#F0FDF4",
                VERDE_OK,
                VERDE_FUERTE,
            ),
            unsafe_allow_html=True,
        )
        i2.markdown(
            _insight_card(
                f"🚨 {eje_resumen_lbl} Más Crítico",
                _acortar_etiqueta(peor[eje_resumen], 28),
                f"<b>{peor['acierto_pct']:.1f}% acierto</b> · {peor['pct_insuf']:.1f}% insuficiente"
                if pd.notna(peor["pct_insuf"])
                else f"<b>{peor['acierto_pct']:.1f}% acierto</b>",
                "#FEF2F2",
                ROJO_CRITICO,
                ROJO_CRITICO,
            ),
            unsafe_allow_html=True,
        )
        i3.markdown(
            _insight_card(
                "📉 Asignatura Más Baja",
                asig_crit_txt,
                asig_crit_det,
                "#FFFBEB",
                AMBAR_ALERTA,
                "#B45309",
            ),
            unsafe_allow_html=True,
        )
        i4.markdown(
            _insight_card(
                "↔️ Brecha Interna" if es_un_colegio else "↔️ Brecha en la Red",
                f"{brecha_pp:.1f} pts porcentuales",
                f"{bajo_meta_cnt} de {len(valid_cols)} {'curso(s)' if es_un_colegio else 'colegio(s)'} bajo la meta de {meta_acierto}%",
                "#EFF6FF",
                SEG_AZUL,
                SEG_AZUL,
            ),
            unsafe_allow_html=True,
        )

    st.markdown("<div style='height:14px'></div>", unsafe_allow_html=True)

    # 3. TABLA RESUMEN EJECUTIVA (por Curso si es 1 colegio, por Colegio si es Red)
    if not valid_cols.empty:
        st.markdown(f"#### 📋 Resumen Ejecutivo por {eje_resumen_lbl}")
        res_tbl = valid_cols.copy()
        res_tbl["Semáforo"] = res_tbl.apply(
            lambda r: "🔴 Crítico"
            if (r["acierto_pct"] < meta_acierto - 10 or (pd.notna(r["pct_insuf"]) and r["pct_insuf"] > max_insuf + 10))
            else (
                "🟡 Alerta"
                if (r["acierto_pct"] < meta_acierto or (pd.notna(r["pct_insuf"]) and r["pct_insuf"] > max_insuf))
                else "🟢 OK"
            ),
            axis=1,
        )
        res_tbl["Brecha Meta"] = (res_tbl["acierto_pct"] - meta_acierto).round(1)
        res_tbl["% Acierto"] = res_tbl["acierto_pct"].round(1)
        res_tbl["% Bueno/MB"] = res_tbl["pct_mb_b"].round(1)
        res_tbl["% Insuficiente"] = res_tbl["pct_insuf"].round(1)
        res_tbl = res_tbl.rename(
            columns={eje_resumen: eje_resumen_lbl, "total_rind": "Rindieron", "total_no": "No Rindieron"}
        )[["Semáforo", eje_resumen_lbl, "% Acierto", "Brecha Meta", "% Bueno/MB", "% Insuficiente", "Rindieron", "No Rindieron"]]

        st.dataframe(
            res_tbl,
            use_container_width=True,
            hide_index=True,
            column_config={
                "% Acierto": st.column_config.ProgressColumn(
                    "% Acierto", format="%.1f%%", min_value=0, max_value=100
                ),
                "% Bueno/MB": st.column_config.ProgressColumn(
                    "% Muy Bueno + Bueno", format="%.1f%%", min_value=0, max_value=100
                ),
                "% Insuficiente": st.column_config.ProgressColumn(
                    "% Insuficiente", format="%.1f%%", min_value=0, max_value=100
                ),
                "Brecha Meta": st.column_config.NumberColumn("vs Meta", format="%+.1f pts"),
            },
        )

    st.divider()

    # 4. GRÁFICOS DE ANCHO COMPLETO (adaptados al modo Colegio vs Red)
    dim_opts = ["curso", "asignatura", "nivel", "tipo_evaluacion"] if es_un_colegio else ["colegio", "asignatura", "nivel", "curso"]
    dim_labels = {
        "colegio": "🏫 Colegio",
        "asignatura": "📚 Asignatura",
        "nivel": "🎓 Nivel",
        "curso": "📋 Curso",
        "tipo_evaluacion": "📝 Tipo de Evaluación",
    }
    dim = st.radio(
        "Dimensión de comparación en gráficos:",
        options=dim_opts,
        format_func=lambda k: dim_labels[k],
        horizontal=True,
        key="sp_ev_dim_col" if es_un_colegio else "sp_ev_dim_red",
    )

    agg = df_f.groupby(dim, as_index=False).agg(
        total_rindio=("total_rindio", "sum"),
        sum_acierto=("sum_acierto", "sum"),
        cnt_acierto=("cnt_acierto", "sum"),
        cnt_muy_bueno=("cnt_muy_bueno", "sum"),
        cnt_bueno=("cnt_bueno", "sum"),
        cnt_aceptable=("cnt_aceptable", "sum"),
        cnt_insuficiente=("cnt_insuficiente", "sum"),
    )
    agg["etiqueta"] = agg[dim].apply(lambda x: _acortar_etiqueta(x, 32))
    agg["acierto_pct"] = agg.apply(lambda r: (r["sum_acierto"] / r["cnt_acierto"]) if r["cnt_acierto"] > 0 else None, axis=1)
    agg["con_tramo"] = agg["cnt_muy_bueno"] + agg["cnt_bueno"] + agg["cnt_aceptable"] + agg["cnt_insuficiente"]
    agg["pct_insuf"] = agg.apply(lambda r: (100.0 * r["cnt_insuficiente"] / r["con_tramo"]) if r["con_tramo"] > 0 else 0.0, axis=1)

    # GRÁFICO 1: Ranking % Acierto (ANCHO COMPLETO, eje 0-100 fijo, semáforo verde/ámbar/rojo)
    st.markdown("### 📊 Ranking de % Acierto (ordenado de menor a mayor)")
    st.caption(
        f"Verde = cumple meta (≥ {meta_acierto}%) · Ámbar = cerca de meta ({meta_acierto - 10}% a {meta_acierto - 0.1:.1f}%) · Rojo = crítico (< {meta_acierto - 10}%)."
    )
    agg_rank = agg.dropna(subset=["acierto_pct"]).sort_values("acierto_pct", ascending=True).tail(25).copy()
    if not agg_rank.empty:
        agg_rank["Estado"] = agg_rank["acierto_pct"].apply(
            lambda v: "🟢 Sobre Meta" if v >= meta_acierto else ("🟡 Alerta" if v >= meta_acierto - 10 else "🔴 Crítico")
        )
        fig_rank = px.bar(
            agg_rank,
            x="acierto_pct",
            y="etiqueta",
            orientation="h",
            color="Estado",
            color_discrete_map={
                "🟢 Sobre Meta": VERDE_OK,
                "🟡 Alerta": AMBAR_ALERTA,
                "🔴 Crítico": ROJO_CRITICO,
            },
            text=agg_rank["acierto_pct"].map(lambda v: f"  {v:.1f}%"),
            custom_data=[dim, "total_rindio", "pct_insuf"],
        )
        fig_rank.update_traces(
            textposition="outside",
            textfont=dict(size=13, color="#0F172A"),
            cliponaxis=False,
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "% Acierto: <b>%{x:.1f}%</b><br>"
                "% Insuficiente: <b>%{customdata[2]:.1f}%</b><br>"
                "Rindieron: %{customdata[1]:,}<extra></extra>"
            ),
        )
        fig_rank.add_vline(
            x=meta_acierto,
            line_dash="dash",
            line_width=2,
            line_color=SEG_AZUL,
            annotation_text=f"Meta {meta_acierto}%",
            annotation_position="top right",
            annotation_font=dict(size=12, color=SEG_AZUL),
        )
        fig_rank.update_layout(
            height=max(360, min(720, 48 * len(agg_rank) + 110)),
            margin=dict(l=10, r=70, t=40, b=35),
            xaxis=dict(range=[0, 108], title="% Acierto", ticksuffix="%", gridcolor="#E2E8F0"),
            yaxis=dict(title="", tickfont=dict(size=13)),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=""),
            plot_bgcolor="#FFFFFF",
            bargap=0.28,
        )
        st.plotly_chart(fig_rank, use_container_width=True)
    else:
        st.info("Sin datos de % Acierto para graficar.")

    # GRÁFICO 2: Distribución 100% por Tramo (ANCHO COMPLETO, Verde -> Ámbar -> Rojo)
    st.markdown("### 🚦 Distribución 100% por Tramo de Logro")
    st.caption(
        "Ordenado poniendo arriba los grupos con mayor % en tramo Insuficiente (rojo) para detectar focos de intervención al instante."
    )
    agg_tr = agg[agg["con_tramo"] > 0].copy()
    if not agg_tr.empty:
        for col_t, lbl_t in [
            ("cnt_muy_bueno", "Muy Bueno"),
            ("cnt_bueno", "Bueno"),
            ("cnt_aceptable", "Aceptable"),
            ("cnt_insuficiente", "Insuficiente"),
        ]:
            agg_tr[lbl_t] = 100.0 * agg_tr[col_t] / agg_tr["con_tramo"]
        agg_tr = agg_tr.sort_values("Insuficiente", ascending=True).tail(25)

        fig_tr = go.Figure()
        for lbl_t in ["Muy Bueno", "Bueno", "Aceptable", "Insuficiente"]:
            txt_color = "#FFFFFF" if lbl_t in ("Muy Bueno", "Insuficiente") else "#0F172A"
            fig_tr.add_trace(
                go.Bar(
                    y=agg_tr["etiqueta"],
                    x=agg_tr[lbl_t],
                    name=lbl_t,
                    orientation="h",
                    marker_color=TRAMO_COLORS[lbl_t],
                    text=agg_tr[lbl_t].map(lambda v: f"{v:.0f}%" if v >= 6 else ""),
                    textposition="inside",
                    insidetextanchor="middle",
                    textfont=dict(size=12, color=txt_color),
                    customdata=agg_tr[[dim, "con_tramo"]],
                    hovertemplate=(
                        f"<b>%{{customdata[0]}}</b><br>{lbl_t}: <b>%{{x:.1f}}%</b><br>"
                        "Total con tramo: %{customdata[1]:,}<extra></extra>"
                    ),
                )
            )
        fig_tr.update_layout(
            barmode="stack",
            height=max(360, min(720, 48 * len(agg_tr) + 110)),
            margin=dict(l=10, r=25, t=40, b=35),
            xaxis=dict(range=[0, 100], title="% de Estudiantes", ticksuffix="%", gridcolor="#E2E8F0"),
            yaxis=dict(title="", tickfont=dict(size=13)),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
            plot_bgcolor="#FFFFFF",
            bargap=0.28,
        )
        st.plotly_chart(fig_tr, use_container_width=True)
    else:
        st.info("Sin datos de Tramo para graficar.")

    # GRÁFICO 3: Mapa de calor (específico del colegio si hay 1 colegio; comparativo de red si hay 2+)
    if es_un_colegio:
        st.markdown(f"### 🔥 Mapa de Calor del Colegio · Cursos × Asignatura × Evaluación")
        st.caption(
            "Rojo = bajo 50% · Ámbar = alrededor de 60% · Verde = sobre 70%. "
            "Cambia la vista para analizar el cruce exacto por curso, asignatura y evaluación."
        )
        modo_hm_col = st.radio(
            "Cruce del mapa de calor:",
            options=["curso_asig_eval", "curso_asig", "nivel_eval", "asig_eval"],
            format_func=lambda k: {
                "curso_asig_eval": "📋 Curso × (Asignatura · Evaluación)",
                "curso_asig": "📋 Curso × Asignatura",
                "nivel_eval": "🎓 Nivel × Evaluación",
                "asig_eval": "📚 Asignatura × Evaluación",
            }[k],
            horizontal=True,
            key="sp_hm_modo_col",
        )
        if modo_hm_col == "curso_asig_eval":
            hm_agg = df_f.groupby(["curso", "asignatura", "tipo_evaluacion"], as_index=False).agg(
                sum_acierto=("sum_acierto", "sum"), cnt_acierto=("cnt_acierto", "sum")
            )
            hm_agg = hm_agg[hm_agg["cnt_acierto"] > 0].copy()
            if not hm_agg.empty:
                hm_agg["col_eje"] = hm_agg["asignatura"].astype(str) + " · " + hm_agg["tipo_evaluacion"].astype(str)
                hm_agg["acierto_pct"] = (hm_agg["sum_acierto"] / hm_agg["cnt_acierto"]).round(1)
                piv = hm_agg.pivot(index="curso", columns="col_eje", values="acierto_pct")
                x_lbl = "Asignatura · Evaluación"
        elif modo_hm_col == "curso_asig":
            hm_agg = df_f.groupby(["curso", "asignatura"], as_index=False).agg(
                sum_acierto=("sum_acierto", "sum"), cnt_acierto=("cnt_acierto", "sum")
            )
            hm_agg = hm_agg[hm_agg["cnt_acierto"] > 0].copy()
            if not hm_agg.empty:
                hm_agg["acierto_pct"] = (hm_agg["sum_acierto"] / hm_agg["cnt_acierto"]).round(1)
                piv = hm_agg.pivot(index="curso", columns="asignatura", values="acierto_pct")
                x_lbl = "Asignatura"
        elif modo_hm_col == "nivel_eval":
            hm_agg = df_f.groupby(["nivel", "tipo_evaluacion"], as_index=False).agg(
                sum_acierto=("sum_acierto", "sum"), cnt_acierto=("cnt_acierto", "sum")
            )
            hm_agg = hm_agg[hm_agg["cnt_acierto"] > 0].copy()
            if not hm_agg.empty:
                hm_agg["acierto_pct"] = (hm_agg["sum_acierto"] / hm_agg["cnt_acierto"]).round(1)
                piv = hm_agg.pivot(index="nivel", columns="tipo_evaluacion", values="acierto_pct")
                x_lbl = "Tipo de Evaluación"
        else:
            hm_agg = df_f.groupby(["asignatura", "tipo_evaluacion"], as_index=False).agg(
                sum_acierto=("sum_acierto", "sum"), cnt_acierto=("cnt_acierto", "sum")
            )
            hm_agg = hm_agg[hm_agg["cnt_acierto"] > 0].copy()
            if not hm_agg.empty:
                hm_agg["acierto_pct"] = (hm_agg["sum_acierto"] / hm_agg["cnt_acierto"]).round(1)
                piv = hm_agg.pivot(index="asignatura", columns="tipo_evaluacion", values="acierto_pct")
                x_lbl = "Tipo de Evaluación"

        if not hm_agg.empty:
            fig_hm = px.imshow(
                piv,
                text_auto=".1f",
                color_continuous_scale=HEATMAP_COLORSCALE,
                zmin=35,
                zmax=85,
                aspect="auto",
            )
            fig_hm.update_traces(textfont=dict(size=12, color="#FFFFFF"))
            fig_hm.update_layout(
                height=max(360, min(920, 38 * len(piv.index) + 140)),
                margin=dict(l=10, r=20, t=25, b=60),
                xaxis=dict(title=x_lbl, tickfont=dict(size=11), tickangle=-25),
                yaxis=dict(title="", tickfont=dict(size=12)),
                coloraxis_colorbar=dict(title="% Acierto", ticksuffix="%"),
            )
            st.plotly_chart(fig_hm, use_container_width=True)
    else:
        st.markdown("### 🔥 Mapa de Calor de la Red · % Acierto por Colegio × Asignatura")
        st.caption("Rojo = bajo 50% · Ámbar = alrededor de 60% · Verde = sobre 70%.")
        hm_agg = df_f.groupby(["colegio", "asignatura"], as_index=False).agg(
            sum_acierto=("sum_acierto", "sum"),
            cnt_acierto=("cnt_acierto", "sum"),
        )
        hm_agg = hm_agg[hm_agg["cnt_acierto"] > 0].copy()
        if not hm_agg.empty:
            hm_agg["colegio_corto"] = hm_agg["colegio"].apply(lambda x: _acortar_etiqueta(x, 30))
            hm_agg["acierto_pct"] = (hm_agg["sum_acierto"] / hm_agg["cnt_acierto"]).round(1)
            piv = hm_agg.pivot(index="colegio_corto", columns="asignatura", values="acierto_pct")
            fig_hm = px.imshow(
                piv,
                text_auto=".1f",
                color_continuous_scale=HEATMAP_COLORSCALE,
                zmin=35,
                zmax=85,
                aspect="auto",
            )
            fig_hm.update_traces(textfont=dict(size=14, color="#FFFFFF"))
            fig_hm.update_layout(
                height=max(320, 62 * len(piv.index) + 100),
                margin=dict(l=10, r=20, t=25, b=35),
                xaxis=dict(title="Asignatura", tickfont=dict(size=12)),
                yaxis=dict(title="", tickfont=dict(size=13)),
                coloraxis_colorbar=dict(title="% Acierto", ticksuffix="%"),
            )
            st.plotly_chart(fig_hm, use_container_width=True)

    # 5. SECCIÓN VISUAL DE FOCOS CRÍTICOS (para priorizar cuando hay muchos cursos críticos)
    st.divider()
    st.markdown("### 🚨 Radar Visual de Focos Críticos (Colegio · Curso · Asignatura)")
    st.caption(
        "Resumen visual para detectar dónde se concentran los cursos críticos, qué 15 focos requieren intervención inmediata "
        "y explorar el detalle filtrado."
    )
    focos_raw = df_f.groupby(["colegio", "nivel", "curso", "asignatura", "tipo_evaluacion"], as_index=False).agg(
        Rindieron=("total_rindio", "sum"),
        sum_ac=("sum_acierto", "sum"),
        cnt_ac=("cnt_acierto", "sum"),
        insuf=("cnt_insuficiente", "sum"),
        mb=("cnt_muy_bueno", "sum"),
        b=("cnt_bueno", "sum"),
        ac=("cnt_aceptable", "sum"),
    )
    focos_raw["% Acierto"] = focos_raw.apply(lambda r: round(r["sum_ac"] / r["cnt_ac"], 1) if r["cnt_ac"] > 0 else None, axis=1)
    focos_raw["con_t"] = focos_raw["mb"] + focos_raw["b"] + focos_raw["ac"] + focos_raw["insuf"]
    focos_raw["% Insuficiente"] = focos_raw.apply(lambda r: round(100.0 * r["insuf"] / r["con_t"], 1) if r["con_t"] > 0 else None, axis=1)

    def _semaforo_fila(r):
        ac_v = r["% Acierto"]
        in_v = r["% Insuficiente"]
        if (ac_v is not None and ac_v < meta_acierto - 10) or (in_v is not None and in_v > max_insuf + 10):
            return "🔴 Crítico"
        if (ac_v is not None and ac_v < meta_acierto) or (in_v is not None and in_v > max_insuf):
            return "🟡 Alerta"
        return "🟢 OK"

    focos_raw["Semáforo"] = focos_raw.apply(_semaforo_fila, axis=1)
    focos_raw["colegio_corto"] = focos_raw["colegio"].apply(lambda x: _acortar_etiqueta(x, 22))
    if es_un_colegio:
        focos_raw["foco_label"] = (
            focos_raw["curso"].astype(str) + " · " + focos_raw["asignatura"].astype(str) + " (" + focos_raw["tipo_evaluacion"].astype(str) + ")"
        )
    else:
        focos_raw["foco_label"] = (
            focos_raw["colegio_corto"] + " · " + focos_raw["curso"].astype(str) + " · " + focos_raw["asignatura"].astype(str)
        )

    # 5A. Contadores visuales de Semáforo
    n_tot_f = len(focos_raw)
    n_crit_f = int((focos_raw["Semáforo"] == "🔴 Crítico").sum())
    n_aler_f = int((focos_raw["Semáforo"] == "🟡 Alerta").sum())
    n_ok_f = int((focos_raw["Semáforo"] == "🟢 OK").sum())

    fc1, fc2, fc3 = st.columns(3)
    fc1.markdown(
        _kpi_card(
            "🔴 Cursos-Ramo en Crítico",
            f"{n_crit_f:,}".replace(",", "."),
            ROJO_CRITICO,
            f"{(100.0 * n_crit_f / max(1, n_tot_f)):.1f}% del total ({n_tot_f} combinaciones)",
        ),
        unsafe_allow_html=True,
    )
    fc2.markdown(
        _kpi_card(
            "🟡 Cursos-Ramo en Alerta",
            f"{n_aler_f:,}".replace(",", "."),
            AMBAR_ALERTA,
            f"{(100.0 * n_aler_f / max(1, n_tot_f)):.1f}% del total",
        ),
        unsafe_allow_html=True,
    )
    fc3.markdown(
        _kpi_card(
            "🟢 Cursos-Ramo OK",
            f"{n_ok_f:,}".replace(",", "."),
            VERDE_OK,
            f"{(100.0 * n_ok_f / max(1, n_tot_f)):.1f}% del total",
        ),
        unsafe_allow_html=True,
    )

    # 5B. Concentración de focos críticos (por Asignatura si es 1 colegio; por Colegio si es vista de Red)
    eje_conc = "asignatura" if es_un_colegio else "colegio_corto"
    tit_conc = (
        "#### 📚 ¿En qué asignaturas se concentran los cursos críticos de este colegio?"
        if es_un_colegio
        else "#### 🏫 ¿Dónde se concentran los cursos críticos? (Cantidad de cursos-ramo por colegio)"
    )
    st.markdown(tit_conc)
    conc = focos_raw.groupby([eje_conc, "Semáforo"], as_index=False).size().rename(columns={"size": "Cantidad"})
    piv_conc = conc.pivot(index=eje_conc, columns="Semáforo", values="Cantidad").fillna(0)
    for col_s in ["🔴 Crítico", "🟡 Alerta", "🟢 OK"]:
        if col_s not in piv_conc.columns:
            piv_conc[col_s] = 0
    piv_conc = piv_conc.sort_values("🔴 Crítico", ascending=True)
    fig_conc = go.Figure()
    for col_s, clr_s, txt_c in [
        ("🔴 Crítico", ROJO_CRITICO, "#FFFFFF"),
        ("🟡 Alerta", AMBAR_ALERTA, "#0F172A"),
        ("🟢 OK", VERDE_OK, "#FFFFFF"),
    ]:
        fig_conc.add_trace(
            go.Bar(
                y=piv_conc.index,
                x=piv_conc[col_s],
                name=col_s,
                orientation="h",
                marker_color=clr_s,
                text=piv_conc[col_s].map(lambda v: f"{int(v)}" if v > 0 else ""),
                textposition="inside",
                textfont=dict(size=12, color=txt_c),
            )
        )
    fig_conc.update_layout(
        barmode="stack",
        height=max(260, 48 * len(piv_conc.index) + 90),
        margin=dict(l=10, r=25, t=35, b=30),
        xaxis=dict(title="Cantidad de Cursos × Evaluación" if es_un_colegio else "Cantidad de Cursos × Asignatura × Evaluación", gridcolor="#E2E8F0"),
        yaxis=dict(title="", tickfont=dict(size=13)),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        plot_bgcolor="#FFFFFF",
    )
    st.plotly_chart(fig_conc, use_container_width=True)

    # 5C. Matriz de Cuadrantes de Riesgo (% Acierto vs % Insuficiente)
    df_quad = focos_raw.dropna(subset=["% Acierto", "% Insuficiente"]).copy()
    if not df_quad.empty:
        st.markdown("#### 🎯 Matriz de Priorización: % Acierto vs % Insuficiente")
        st.caption(
            "Cada burbuja es un curso-asignatura (tamaño = cantidad de estudiantes). "
            "Los puntos en la zona roja superior izquierda son los focos más urgentes de intervenir."
        )
        fig_q = px.scatter(
            df_quad,
            x="% Acierto",
            y="% Insuficiente",
            size="Rindieron",
            size_max=28,
            color="Semáforo",
            color_discrete_map={"🔴 Crítico": ROJO_CRITICO, "🟡 Alerta": AMBAR_ALERTA, "🟢 OK": VERDE_OK},
            custom_data=["colegio", "curso", "asignatura", "tipo_evaluacion", "Rindieron"],
            opacity=0.82,
        )
        # Sombrear cuadrante crítico (arriba-izquierda) y cuadrante meta (abajo-derecha)
        fig_q.add_shape(
            type="rect",
            x0=0,
            x1=meta_acierto,
            y0=max_insuf,
            y1=100,
            fillcolor="rgba(220, 38, 38, 0.08)",
            line_width=0,
            layer="below",
        )
        fig_q.add_shape(
            type="rect",
            x0=meta_acierto,
            x1=100,
            y0=0,
            y1=max_insuf,
            fillcolor="rgba(22, 163, 74, 0.08)",
            line_width=0,
            layer="below",
        )
        fig_q.add_vline(x=meta_acierto, line_dash="dash", line_color=SEG_AZUL, annotation_text=f"Meta Acierto {meta_acierto}%")
        fig_q.add_hline(y=max_insuf, line_dash="dash", line_color=ROJO_CRITICO, annotation_text=f"Máx Insuf. {max_insuf}%")
        fig_q.update_traces(
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "Curso: <b>%{customdata[1]}</b> · %{customdata[2]}<br>"
                "Evaluación: %{customdata[3]}<br>"
                "% Acierto: <b>%{x:.1f}%</b> · % Insuficiente: <b>%{y:.1f}%</b><br>"
                "Rindieron: %{customdata[4]:,}<extra></extra>"
            )
        )
        fig_q.update_layout(
            height=480,
            margin=dict(l=10, r=20, t=35, b=35),
            xaxis=dict(range=[0, 102], title="% Acierto (más alto es mejor →)", ticksuffix="%", gridcolor="#E2E8F0"),
            yaxis=dict(range=[0, 102], title="% Insuficiente (más alto es más crítico ↑)", ticksuffix="%", gridcolor="#E2E8F0"),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=""),
            plot_bgcolor="#FFFFFF",
        )
        st.plotly_chart(fig_q, use_container_width=True)

    # 5D. Top 15 Focos Más Urgentes (gráfico directo para acción inmediata)
    top_crit = (
        focos_raw[focos_raw["Semáforo"].isin(["🔴 Crítico", "🟡 Alerta"])]
        .dropna(subset=["% Acierto"])
        .sort_values(by=["% Acierto", "% Insuficiente"], ascending=[True, False])
        .head(15)
        .copy()
    )
    if not top_crit.empty:
        st.markdown("#### 🔥 Top 15 Cursos-Asignatura Más Urgentes (menor % Acierto)")
        top_plot = top_crit.sort_values("% Acierto", ascending=False)
        fig_top = px.bar(
            top_plot,
            x="% Acierto",
            y="foco_label",
            orientation="h",
            color="Semáforo",
            color_discrete_map={"🔴 Crítico": ROJO_CRITICO, "🟡 Alerta": AMBAR_ALERTA},
            text=top_plot.apply(
                lambda r: f"  {r['% Acierto']:.1f}% acierto · {r['% Insuficiente']:.0f}% insuf."
                if pd.notna(r["% Insuficiente"])
                else f"  {r['% Acierto']:.1f}% acierto",
                axis=1,
            ),
            custom_data=["colegio", "curso", "asignatura", "tipo_evaluacion", "Rindieron", "% Insuficiente"],
        )
        fig_top.update_traces(
            textposition="outside",
            textfont=dict(size=12, color="#0F172A"),
            cliponaxis=False,
            hovertemplate=(
                "<b>%{customdata[0]}</b> · %{customdata[1]} · %{customdata[2]}<br>"
                "Evaluación: %{customdata[3]}<br>"
                "% Acierto: <b>%{x:.1f}%</b> · % Insuficiente: <b>%{customdata[5]}%</b><br>"
                "Rindieron: %{customdata[4]:,}<extra></extra>"
            ),
        )
        fig_top.add_vline(x=meta_acierto, line_dash="dash", line_color=SEG_AZUL, annotation_text=f"Meta {meta_acierto}%")
        fig_top.update_layout(
            height=max(420, 38 * len(top_plot) + 100),
            margin=dict(l=10, r=155, t=35, b=30),
            xaxis=dict(range=[0, 105], title="% Acierto", ticksuffix="%", gridcolor="#E2E8F0"),
            yaxis=dict(title="", tickfont=dict(size=12)),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=""),
            plot_bgcolor="#FFFFFF",
        )
        st.plotly_chart(fig_top, use_container_width=True)

    # 5E. Explorador filtrado por Colegio y Semáforo (tabla ordenada y descargable)
    st.markdown("#### 📋 Explorador Detallado por Colegio y Semáforo")
    cf1, cf2 = st.columns([2, 1.5])
    cols_foc = ["Todos los colegios"] + sorted(focos_raw["colegio"].dropna().unique().tolist())
    sel_col_foc = cf1.selectbox("Filtrar detalle por colegio:", options=cols_foc, key="sp_foc_col_sel")
    sel_sem_foc = cf2.multiselect(
        "Estado del semáforo:",
        options=["🔴 Crítico", "🟡 Alerta", "🟢 OK"],
        default=["🔴 Crítico", "🟡 Alerta"],
        key="sp_foc_sem_sel",
    )

    focos = focos_raw.copy()
    if sel_col_foc != "Todos los colegios":
        focos = focos[focos["colegio"] == sel_col_foc]
    if sel_sem_foc:
        focos = focos[focos["Semáforo"].isin(sel_sem_foc)]

    focos = focos.rename(
        columns={
            "colegio": "Colegio",
            "nivel": "Nivel",
            "curso": "Curso",
            "asignatura": "Asignatura",
            "tipo_evaluacion": "Evaluación",
        }
    )[["Semáforo", "Colegio", "Nivel", "Curso", "Asignatura", "Evaluación", "Rindieron", "% Acierto", "% Insuficiente"]]
    focos = focos.sort_values(by=["% Acierto", "% Insuficiente"], ascending=[True, False], na_position="last")
    st.dataframe(
        focos,
        use_container_width=True,
        hide_index=True,
        height=400,
        column_config={
            "% Acierto": st.column_config.ProgressColumn("% Acierto", format="%.1f%%", min_value=0, max_value=100),
            "% Insuficiente": st.column_config.ProgressColumn("% Insuficiente", format="%.1f%%", min_value=0, max_value=100),
        },
    )
    st.download_button(
        "⬇️ Descargar Focos Críticos filtrados (CSV)",
        data=focos.to_csv(index=False).encode("utf-8-sig"),
        file_name="seg_panel_focos_criticos.csv",
        mime="text/csv",
    )


def _render_tab_lectura() -> None:
    df_raw, err = cargar_mv_lectura()
    if err == "no_supabase":
        st.warning("Conecta Supabase para ver los datos de Lectura.")
        return
    if err:
        st.error(f"No se pudo leer `public.mv_resumen_lectura`: {err}")
        return
    if df_raw.empty:
        st.info("No hay datos de Lectura cargados en Supabase todavía.")
        return

    df = _to_numeric_cols(df_raw, ["anio", "total_evaluados", "promedio_ppm", "promedio_precision", "total_en_riesgo", "pct_en_riesgo"])
    df["anio"] = df["anio"].astype(int)

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns(4)
        anios = sorted(df["anio"].unique().tolist(), reverse=True)
        sel_a = c1.multiselect("Año", anios, default=anios[:1], key="sp_lec_anio")
        df_f = df[df["anio"].isin(sel_a)] if sel_a else df
        sel_c = c2.multiselect("Colegio", sorted(df_f["colegio"].dropna().unique().tolist()), key="sp_lec_col")
        if sel_c:
            df_f = df_f[df_f["colegio"].isin(sel_c)]
        sel_cu = c3.multiselect("Curso", sorted(df_f["curso"].dropna().unique().tolist()), key="sp_lec_cur")
        if sel_cu:
            df_f = df_f[df_f["curso"].isin(sel_cu)]
        sel_t = c4.multiselect("Toma", sorted(df_f["toma"].dropna().unique().tolist()), key="sp_lec_toma")
        if sel_t:
            df_f = df_f[df_f["toma"].isin(sel_t)]

    if df_f.empty:
        st.info("No hay registros de lectura para los filtros seleccionados.")
        return

    tot_ev = int(df_f["total_evaluados"].sum())
    tot_riesgo = int(df_f["total_en_riesgo"].sum())
    pct_riesgo = (100.0 * tot_riesgo / tot_ev) if tot_ev > 0 else 0.0
    prom_ppm = (df_f["promedio_ppm"] * df_f["total_evaluados"]).sum() / tot_ev if tot_ev > 0 else 0.0
    prom_prec = (df_f["promedio_precision"] * df_f["total_evaluados"]).sum() / tot_ev if tot_ev > 0 else 0.0

    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(_kpi_card("Evaluados en Lectura", f"{tot_ev:,}".replace(",", "."), SEG_AZUL), unsafe_allow_html=True)
    k2.markdown(_kpi_card("Promedio PPM", f"{prom_ppm:.1f}", SEG_CELESTE, "Palabras por minuto"), unsafe_allow_html=True)
    k3.markdown(
        _kpi_card("Precisión Promedio", f"{prom_prec:.1f}%", VERDE_OK if prom_prec >= 90 else AMBAR_ALERTA),
        unsafe_allow_html=True,
    )
    k4.markdown(
        _kpi_card(
            "En Riesgo Lector",
            f"{pct_riesgo:.1f}%",
            ROJO_CRITICO if pct_riesgo >= 25 else (AMBAR_ALERTA if pct_riesgo >= 15 else VERDE_OK),
            f"{tot_riesgo:,} estudiantes".replace(",", "."),
        ),
        unsafe_allow_html=True,
    )

    es_un_col_lec = df_f["colegio"].nunique() == 1
    eje_lec = "curso" if es_un_col_lec else "colegio"
    eje_lec_lbl = "Curso" if es_un_col_lec else "Colegio"

    agg_col = df_f.groupby(eje_lec, as_index=False).apply(
        lambda g: pd.Series(
            {
                "Evaluados": int(g["total_evaluados"].sum()),
                "PPM Promedio": round((g["promedio_ppm"] * g["total_evaluados"]).sum() / max(1, g["total_evaluados"].sum()), 1),
                "Precisión %": round((g["promedio_precision"] * g["total_evaluados"]).sum() / max(1, g["total_evaluados"].sum()), 1),
                "En Riesgo": int(g["total_en_riesgo"].sum()),
                "% En Riesgo": round(100.0 * g["total_en_riesgo"].sum() / max(1, g["total_evaluados"].sum()), 1),
            }
        ),
        include_groups=False,
    )
    agg_col["etiqueta"] = agg_col[eje_lec].apply(lambda x: _acortar_etiqueta(x, 30))

    # Hallazgos clave Lectura
    if not agg_col.empty:
        peor_r = agg_col.sort_values("% En Riesgo", ascending=False).iloc[0]
        mejor_r = agg_col.sort_values("% En Riesgo", ascending=True).iloc[0]
        h1, h2 = st.columns(2)
        h1.markdown(
            _insight_card(
                f"🏆 {eje_lec_lbl} con Menor Riesgo Lector",
                _acortar_etiqueta(mejor_r[eje_lec], 34),
                f"<b>{mejor_r['% En Riesgo']:.1f}% en riesgo</b> · {mejor_r['PPM Promedio']:.1f} PPM promedio",
                "#F0FDF4",
                VERDE_OK,
                VERDE_FUERTE,
            ),
            unsafe_allow_html=True,
        )
        h2.markdown(
            _insight_card(
                f"🚨 {eje_lec_lbl} con Mayor Riesgo Lector",
                _acortar_etiqueta(peor_r[eje_lec], 34),
                f"<b>{peor_r['% En Riesgo']:.1f}% en riesgo</b> ({int(peor_r['En Riesgo'])} estudiantes) · {peor_r['PPM Promedio']:.1f} PPM",
                "#FEF2F2",
                ROJO_CRITICO,
                ROJO_CRITICO,
            ),
            unsafe_allow_html=True,
        )

    st.markdown(f"### 🚨 % de Estudiantes en Riesgo Lector por {eje_lec_lbl}")
    df_r_ord = agg_col.sort_values("% En Riesgo", ascending=True).copy()
    df_r_ord["Nivel"] = df_r_ord["% En Riesgo"].apply(
        lambda v: "🔴 Crítico (≥25%)" if v >= 25 else ("🟡 Alerta (15-24%)" if v >= 15 else "🟢 OK (<15%)")
    )
    fig_r = px.bar(
        df_r_ord,
        x="% En Riesgo",
        y="etiqueta",
        orientation="h",
        color="Nivel",
        color_discrete_map={
            "🟢 OK (<15%)": VERDE_OK,
            "🟡 Alerta (15-24%)": AMBAR_ALERTA,
            "🔴 Crítico (≥25%)": ROJO_CRITICO,
        },
        text=df_r_ord["% En Riesgo"].map(lambda v: f"  {v:.1f}%"),
        custom_data=[eje_lec, "En Riesgo", "Evaluados", "PPM Promedio"],
    )
    fig_r.update_traces(
        textposition="outside",
        textfont=dict(size=13, color="#0F172A"),
        cliponaxis=False,
        hovertemplate="<b>%{customdata[0]}</b><br>% En Riesgo: <b>%{x:.1f}%</b> (%{customdata[1]} de %{customdata[2]})<br>PPM: %{customdata[3]}<extra></extra>",
    )
    fig_r.update_layout(
        height=max(340, min(720, 44 * len(df_r_ord) + 100)),
        margin=dict(l=10, r=70, t=35, b=30),
        xaxis=dict(range=[0, max(50, float(df_r_ord["% En Riesgo"].max()) + 15)], title="% En Riesgo", ticksuffix="%", gridcolor="#E2E8F0"),
        yaxis=dict(title="", tickfont=dict(size=13)),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=""),
        plot_bgcolor="#FFFFFF",
    )
    st.plotly_chart(fig_r, use_container_width=True)

    if es_un_col_lec and df_f["toma"].nunique() > 1:
        st.markdown("### 🔥 Mapa de Calor del Colegio · % En Riesgo Lector (Curso × Toma)")
        st.caption("Verde = bajo riesgo lector · Ámbar = alerta · Rojo = alto % en riesgo.")
        piv_lec = df_f.pivot_table(index="curso", columns="toma", values="pct_en_riesgo", aggfunc="mean").round(1)
        fig_hm_l = px.imshow(
            piv_lec,
            text_auto=".1f",
            color_continuous_scale=[[0.0, "#15803D"], [0.35, "#4ADE80"], [0.6, "#F59E0B"], [1.0, "#DC2626"]],
            zmin=0,
            zmax=50,
            aspect="auto",
        )
        fig_hm_l.update_traces(textfont=dict(size=12, color="#FFFFFF"))
        fig_hm_l.update_layout(
            height=max(320, min(780, 38 * len(piv_lec.index) + 110)),
            margin=dict(l=10, r=20, t=25, b=35),
            xaxis=dict(title="Toma", tickfont=dict(size=12)),
            yaxis=dict(title="", tickfont=dict(size=12)),
            coloraxis_colorbar=dict(title="% Riesgo", ticksuffix="%"),
        )
        st.plotly_chart(fig_hm_l, use_container_width=True)

    st.markdown(f"### 📖 Velocidad Lectora Promedio (PPM) por {eje_lec_lbl}")
    df_ppm_ord = agg_col.sort_values("PPM Promedio", ascending=True)
    fig_ppm = px.bar(
        df_ppm_ord,
        x="PPM Promedio",
        y="etiqueta",
        orientation="h",
        text=df_ppm_ord["PPM Promedio"].map(lambda v: f"  {v:.1f} PPM"),
        color="PPM Promedio",
        color_continuous_scale=[[0.0, ROJO_CRITICO], [0.5, AMBAR_ALERTA], [1.0, VERDE_OK]],
        custom_data=[eje_lec, "Precisión %", "Evaluados"],
    )
    fig_ppm.update_traces(
        textposition="outside",
        textfont=dict(size=13, color="#0F172A"),
        cliponaxis=False,
        hovertemplate="<b>%{customdata[0]}</b><br>PPM: <b>%{x:.1f}</b><br>Precisión: %{customdata[1]}%<br>Evaluados: %{customdata[2]}<extra></extra>",
    )
    fig_ppm.update_layout(
        height=max(340, min(720, 44 * len(df_ppm_ord) + 100)),
        margin=dict(l=10, r=85, t=30, b=30),
        xaxis=dict(range=[0, float(df_ppm_ord["PPM Promedio"].max()) * 1.18], title="Palabras por minuto (PPM)", gridcolor="#E2E8F0"),
        yaxis=dict(title="", tickfont=dict(size=13)),
        coloraxis_showscale=False,
        plot_bgcolor="#FFFFFF",
    )
    st.plotly_chart(fig_ppm, use_container_width=True)

    df_show = df_f.rename(
        columns={
            "anio": "Año",
            "colegio": "Colegio",
            "curso": "Curso",
            "toma": "Toma",
            "total_evaluados": "Evaluados",
            "promedio_ppm": "PPM Promedio",
            "promedio_precision": "Precisión %",
            "total_en_riesgo": "En Riesgo",
            "pct_en_riesgo": "% Riesgo",
        }
    ).sort_values("% Riesgo", ascending=False)
    st.dataframe(
        df_show,
        use_container_width=True,
        hide_index=True,
        height=360,
        column_config={
            "% Riesgo": st.column_config.ProgressColumn("% Riesgo", format="%.1f%%", min_value=0, max_value=100),
            "Precisión %": st.column_config.ProgressColumn("Precisión %", format="%.1f%%", min_value=0, max_value=100),
        },
    )
    st.download_button(
        "⬇️ Descargar resumen de Lectura (CSV)",
        data=df_show.to_csv(index=False).encode("utf-8-sig"),
        file_name="seg_panel_lectura.csv",
        mime="text/csv",
    )


def _render_tab_asistencia() -> None:
    df_raw, err = cargar_mv_asistencia()
    if err == "no_supabase":
        st.warning("Conecta Supabase para ver los datos de Asistencia.")
        return
    if err:
        st.error(f"No se pudo leer `public.mv_resumen_asistencia`: {err}")
        return
    if df_raw.empty:
        st.info("No hay datos de Asistencia cargados en Supabase todavía.")
        return

    df = _to_numeric_cols(
        df_raw,
        ["anio", "total_estudiantes", "promedio_asistencia", "promedio_inasistencias", "total_critica_lt85", "pct_critica_lt85"],
    )
    df["anio"] = df["anio"].astype(int)

    with st.container(border=True):
        c1, c2, c3 = st.columns(3)
        anios = sorted(df["anio"].unique().tolist(), reverse=True)
        sel_a = c1.multiselect("Año", anios, default=anios[:1], key="sp_as_anio")
        df_f = df[df["anio"].isin(sel_a)] if sel_a else df
        sel_c = c2.multiselect("Colegio", sorted(df_f["colegio"].dropna().unique().tolist()), key="sp_as_col")
        if sel_c:
            df_f = df_f[df_f["colegio"].isin(sel_c)]
        sel_cu = c3.multiselect("Curso", sorted(df_f["curso"].dropna().unique().tolist()), key="sp_as_cur")
        if sel_cu:
            df_f = df_f[df_f["curso"].isin(sel_cu)]

    if df_f.empty:
        st.info("No hay registros de asistencia para los filtros seleccionados.")
        return

    tot_est = int(df_f["total_estudiantes"].sum())
    tot_crit = int(df_f["total_critica_lt85"].sum())
    pct_crit = (100.0 * tot_crit / tot_est) if tot_est > 0 else 0.0
    prom_asist = (df_f["promedio_asistencia"] * df_f["total_estudiantes"]).sum() / tot_est if tot_est > 0 else 0.0
    prom_inas = (df_f["promedio_inasistencias"] * df_f["total_estudiantes"]).sum() / tot_est if tot_est > 0 else 0.0

    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(_kpi_card("Total Estudiantes", f"{tot_est:,}".replace(",", "."), SEG_AZUL), unsafe_allow_html=True)
    k2.markdown(
        _kpi_card(
            "% Asistencia Promedio",
            f"{prom_asist:.1f}%",
            VERDE_OK if prom_asist >= 85 else ROJO_CRITICO,
            "Meta MINEDUC: ≥ 85%",
        ),
        unsafe_allow_html=True,
    )
    k3.markdown(_kpi_card("Promedio Inasistencias", f"{prom_inas:.1f} días", SEG_MORADO), unsafe_allow_html=True)
    k4.markdown(
        _kpi_card(
            "Asistencia Crítica (<85%)",
            f"{pct_crit:.1f}%",
            ROJO_CRITICO if pct_crit >= 20 else (AMBAR_ALERTA if pct_crit >= 10 else VERDE_OK),
            f"{tot_crit:,} estudiantes".replace(",", "."),
        ),
        unsafe_allow_html=True,
    )

    es_un_col_as = df_f["colegio"].nunique() == 1
    eje_as = "curso" if es_un_col_as else "colegio"
    eje_as_lbl = "Curso" if es_un_col_as else "Colegio"

    agg_col = df_f.groupby(eje_as, as_index=False).apply(
        lambda g: pd.Series(
            {
                "Estudiantes": int(g["total_estudiantes"].sum()),
                "% Asistencia": round((g["promedio_asistencia"] * g["total_estudiantes"]).sum() / max(1, g["total_estudiantes"].sum()), 1),
                "Crítica (<85%)": int(g["total_critica_lt85"].sum()),
                "% Crítica (<85%)": round(100.0 * g["total_critica_lt85"].sum() / max(1, g["total_estudiantes"].sum()), 1),
            }
        ),
        include_groups=False,
    )
    agg_col["etiqueta"] = agg_col[eje_as].apply(lambda x: _acortar_etiqueta(x, 30))
    agg_col["Estado"] = agg_col["% Asistencia"].apply(
        lambda v: "🟢 Sobre 85%" if v >= 85 else ("🟡 Alerta (80-84.9%)" if v >= 80 else "🔴 Crítico (<80%)")
    )

    st.markdown(f"### 📅 % Asistencia Promedio por {eje_as_lbl} (Meta MINEDUC 85%)")
    df_as_ord = agg_col.sort_values("% Asistencia", ascending=True)
    fig_as = px.bar(
        df_as_ord,
        x="% Asistencia",
        y="etiqueta",
        orientation="h",
        color="Estado",
        color_discrete_map={
            "🟢 Sobre 85%": VERDE_OK,
            "🟡 Alerta (80-84.9%)": AMBAR_ALERTA,
            "🔴 Crítico (<80%)": ROJO_CRITICO,
        },
        text=df_as_ord["% Asistencia"].map(lambda v: f"  {v:.1f}%"),
        custom_data=[eje_as, "Crítica (<85%)", "% Crítica (<85%)", "Estudiantes"],
    )
    fig_as.update_traces(
        textposition="outside",
        textfont=dict(size=13, color="#0F172A"),
        cliponaxis=False,
        hovertemplate="<b>%{customdata[0]}</b><br>% Asistencia: <b>%{x:.1f}%</b><br>En asistencia crítica: %{customdata[1]} (%{customdata[2]}%) de %{customdata[3]}<extra></extra>",
    )
    fig_as.add_vline(
        x=85,
        line_dash="dash",
        line_width=2,
        line_color=ROJO_CRITICO,
        annotation_text="Meta 85%",
        annotation_position="top right",
        annotation_font=dict(size=12, color=ROJO_CRITICO),
    )
    fig_as.update_layout(
        height=max(340, min(720, 44 * len(df_as_ord) + 100)),
        margin=dict(l=10, r=70, t=35, b=30),
        xaxis=dict(range=[0, 108], title="% Asistencia", ticksuffix="%", gridcolor="#E2E8F0"),
        yaxis=dict(title="", tickfont=dict(size=13)),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=""),
        plot_bgcolor="#FFFFFF",
    )
    st.plotly_chart(fig_as, use_container_width=True)

    df_show = df_f.rename(
        columns={
            "anio": "Año",
            "colegio": "Colegio",
            "curso": "Curso",
            "total_estudiantes": "Estudiantes",
            "promedio_asistencia": "% Asistencia",
            "promedio_inasistencias": "Prom. Inasistencias",
            "total_critica_lt85": "Crítica (<85%)",
            "pct_critica_lt85": "% Crítica",
        }
    ).sort_values("% Asistencia", ascending=True)
    st.dataframe(
        df_show,
        use_container_width=True,
        hide_index=True,
        height=360,
        column_config={
            "% Asistencia": st.column_config.ProgressColumn("% Asistencia", format="%.1f%%", min_value=0, max_value=100),
            "% Crítica": st.column_config.ProgressColumn("% Crítica", format="%.1f%%", min_value=0, max_value=100),
        },
    )
    st.download_button(
        "⬇️ Descargar resumen de Asistencia (CSV)",
        data=df_show.to_csv(index=False).encode("utf-8-sig"),
        file_name="seg_panel_asistencia.csv",
        mime="text/csv",
    )


def _render_tab_cruce_360() -> None:
    df_raw, err = cargar_mv_cruce_360()
    if err == "no_supabase":
        st.warning("Conecta Supabase para ver el Cruce 360°.")
        return
    if err:
        st.error(f"No se pudo leer `public.mv_cruce_estudiantes_360`: {err}")
        return
    if df_raw.empty:
        st.info("No hay estudiantes cruzados en `public.mv_cruce_estudiantes_360` todavía.")
        return

    df = df_raw.copy()
    for c in ["anio", "promedio_acierto", "promedio_puntaje", "eval_insuficientes", "total_evaluaciones", "palabras_por_minuto", "precision_pct", "asistencia_pct", "nro_inasistencias"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([1, 1.3, 1.2, 1.5])
        anios = sorted(df["anio"].dropna().astype(int).unique().tolist(), reverse=True)
        sel_a = c1.multiselect("Año", anios, default=anios[:1], key="sp_360_anio")
        df_f = df[df["anio"].isin(sel_a)] if sel_a else df
        sel_c = c2.multiselect("Colegio", sorted(df_f["colegio"].dropna().unique().tolist()), key="sp_360_col")
        if sel_c:
            df_f = df_f[df_f["colegio"].isin(sel_c)]
        sel_cu = c3.multiselect("Curso", sorted(df_f["curso"].dropna().unique().tolist()), key="sp_360_cur")
        if sel_cu:
            df_f = df_f[df_f["curso"].isin(sel_cu)]
        busq = c4.text_input("Buscar estudiante o RUT", placeholder="Nombre o RUT...", key="sp_360_q").strip().lower()
        if busq:
            mask_q = (
                df_f["estudiante"].fillna("").str.lower().str.contains(busq, regex=False)
                | df_f["rut_normalizado"].fillna("").str.lower().str.contains(busq, regex=False)
            )
            df_f = df_f[mask_q]

        solo_crit = st.checkbox(
            "Mostrar solo estudiantes con alguna alerta (Asistencia < 85%, Riesgo Lector o Acierto < 60%)",
            value=False,
            key="sp_360_crit",
        )

    def _contar_alertas(r):
        a = 0
        if pd.notna(r.get("asistencia_pct")) and r["asistencia_pct"] < 85:
            a += 1
        if r.get("riesgo_lector") is True:
            a += 1
        if pd.notna(r.get("promedio_acierto")) and r["promedio_acierto"] < 60:
            a += 1
        return a

    df_f = df_f.copy()
    df_f["n_alertas"] = df_f.apply(_contar_alertas, axis=1)
    if solo_crit:
        df_f = df_f[df_f["n_alertas"] > 0]

    if df_f.empty:
        st.info("No hay estudiantes que cumplan los filtros seleccionados.")
        return

    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(_kpi_card("Estudiantes 360°", f"{len(df_f):,}".replace(",", "."), SEG_AZUL), unsafe_allow_html=True)
    n_doble = int((df_f["n_alertas"] >= 2).sum())
    k2.markdown(
        _kpi_card("Con ≥ 2 Alertas", f"{n_doble:,}".replace(",", "."), ROJO_CRITICO if n_doble > 0 else VERDE_OK),
        unsafe_allow_html=True,
    )
    ac_m = df_f["promedio_acierto"].mean()
    as_m = df_f["asistencia_pct"].mean()
    k3.markdown(
        _kpi_card("Prom. % Acierto", f"{ac_m:.1f}%" if pd.notna(ac_m) else "—", VERDE_OK if (pd.notna(ac_m) and ac_m >= 60) else ROJO_CRITICO),
        unsafe_allow_html=True,
    )
    k4.markdown(
        _kpi_card("Prom. % Asistencia", f"{as_m:.1f}%" if pd.notna(as_m) else "—", VERDE_OK if (pd.notna(as_m) and as_m >= 85) else ROJO_CRITICO),
        unsafe_allow_html=True,
    )

    df_sc = df_f.dropna(subset=["asistencia_pct", "promedio_acierto"]).copy()
    if not df_sc.empty:
        st.markdown("### 🎯 Cruce Asistencia (%) vs % Acierto Académico")
        st.caption("Cuadrante inferior izquierdo = estudiantes con baja asistencia (<85%) y bajo acierto (<60%).")
        df_sc["Riesgo Lector"] = df_sc["riesgo_lector"].map({True: "🔴 Riesgo Lector", False: "🟢 Sin Riesgo"}).fillna("⚪ Sin dato lectura")
        fig_sc = px.scatter(
            df_sc.head(2500),
            x="asistencia_pct",
            y="promedio_acierto",
            color="Riesgo Lector",
            color_discrete_map={
                "🔴 Riesgo Lector": ROJO_CRITICO,
                "🟢 Sin Riesgo": VERDE_OK,
                "⚪ Sin dato lectura": "#64748B",
            },
            hover_data=["estudiante", "colegio", "curso", "palabras_por_minuto"],
            labels={"asistencia_pct": "% Asistencia", "promedio_acierto": "% Acierto"},
            opacity=0.75,
        )
        fig_sc.add_vline(x=85, line_dash="dash", line_color=ROJO_CRITICO, annotation_text="Asistencia 85%")
        fig_sc.add_hline(y=60, line_dash="dash", line_color=AMBAR_ALERTA, annotation_text="Acierto 60%")
        fig_sc.update_layout(
            height=460,
            margin=dict(l=10, r=20, t=30, b=30),
            xaxis=dict(range=[0, 102], ticksuffix="%", gridcolor="#E2E8F0"),
            yaxis=dict(range=[0, 102], ticksuffix="%", gridcolor="#E2E8F0"),
            plot_bgcolor="#FFFFFF",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title=""),
        )
        st.plotly_chart(fig_sc, use_container_width=True)

    df_tbl = df_f.sort_values(["n_alertas", "promedio_acierto", "asistencia_pct"], ascending=[False, True, True]).rename(
        columns={
            "n_alertas": "Alertas",
            "colegio": "Colegio",
            "curso": "Curso",
            "estudiante": "Estudiante",
            "rut_normalizado": "RUT",
            "promedio_acierto": "% Acierto",
            "eval_insuficientes": "Insuf.",
            "asistencia_pct": "% Asistencia",
            "palabras_por_minuto": "PPM",
            "riesgo_lector": "Riesgo Lector",
        }
    )[["Alertas", "Colegio", "Curso", "Estudiante", "RUT", "% Acierto", "Insuf.", "% Asistencia", "PPM", "Riesgo Lector"]]
    st.dataframe(
        df_tbl.head(500),
        use_container_width=True,
        hide_index=True,
        height=420,
        column_config={
            "% Acierto": st.column_config.ProgressColumn("% Acierto", format="%.1f%%", min_value=0, max_value=100),
            "% Asistencia": st.column_config.ProgressColumn("% Asistencia", format="%.1f%%", min_value=0, max_value=100),
        },
    )
    if len(df_tbl) > 500:
        st.caption(f"Mostrando los primeros 500 de {len(df_tbl):,} estudiantes (usa el botón para descargar todos).".replace(",", "."))
    st.download_button(
        "⬇️ Descargar Cruce 360° completo (CSV)",
        data=df_tbl.to_csv(index=False).encode("utf-8-sig"),
        file_name="seg_panel_cruce_360.csv",
        mime="text/csv",
    )


def render_seg_panel_nativo() -> None:
    """Renderiza SEG-Panel de forma 100% nativa leyendo directo desde public.* en Supabase."""
    c_tit, c_btn = st.columns([3.5, 1.3])
    c_tit.markdown("### 📈 SEG-Panel · Seguimiento Educativo (datos en vivo desde Supabase)")
    if c_btn.button("🔄 Actualizar vistas", use_container_width=True, key="btn_refresh_seg_panel"):
        with st.spinner("Refrescando vistas de SEG-Panel..."):
            ok, msg = _refrescar_vistas_seg_panel()
            if ok:
                st.success(msg)
            else:
                st.info("Caché recargada con los últimos datos disponibles.")
            st.rerun()

    sub_ev, sub_lec, sub_as, sub_360 = st.tabs(
        ["📊 Evaluaciones", "📖 Lectura", "📅 Asistencia", "🎯 Cruce 360° Estudiantes"]
    )
    with sub_ev:
        _render_tab_evaluaciones()
    with sub_lec:
        _render_tab_lectura()
    with sub_as:
        _render_tab_asistencia()
    with sub_360:
        _render_tab_cruce_360()
