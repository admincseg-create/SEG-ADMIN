"""
SEG-Panel nativo integrado en SEG-Admin.
Lee directamente las vistas materializadas y tablas del esquema `public` en Supabase
(Evaluaciones, Lectura, Asistencia y Cruce 360° por Estudiante).
"""

from typing import Tuple

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.database import _abrir_pg_en_esquema, usando_supabase

SEG_AZUL = "#074891"
SEG_CELESTE = "#1E9CD5"
SEG_VERDE = "#89BC2B"
SEG_MORADO = "#813A8D"
SEG_NARANJO = "#EA7C19"
SEG_ROJO = "#DC2626"

TRAMO_COLORS = {
    "Muy Bueno": "#15803D",
    "Bueno": "#1E9CD5",
    "Aceptable": "#F59E0B",
    "Insuficiente": "#DC2626",
}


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
        # Fallback si solo existe la vista vw_resumen_evaluaciones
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
    sub_html = f'<div style="font-size:0.74rem; color:#64748B; margin-top:2px;">{subtitle}</div>' if subtitle else ""
    return (
        f'<div class="seg-kpi" style="border-top:4px solid {color};">'
        f'<div class="seg-kpi-label">{label}</div>'
        f'<div class="seg-kpi-val">{value}</div>'
        f"{sub_html}</div>"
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

    # KPIs globales
    tot_reg = int(df_f["total_registros"].sum())
    tot_rind = int(df_f["total_rindio"].sum())
    cnt_ac = df_f["cnt_acierto"].sum()
    prom_ac = (df_f["sum_acierto"].sum() / cnt_ac) if cnt_ac > 0 else None
    cnt_pt = df_f["cnt_puntaje"].sum()
    prom_pt = (df_f["sum_puntaje"].sum() / cnt_pt) if cnt_pt > 0 else None

    tot_con_tramo = (
        df_f["cnt_muy_bueno"].sum()
        + df_f["cnt_bueno"].sum()
        + df_f["cnt_aceptable"].sum()
        + df_f["cnt_insuficiente"].sum()
    )
    pct_insuf = (100.0 * df_f["cnt_insuficiente"].sum() / tot_con_tramo) if tot_con_tramo > 0 else None

    color_ac = SEG_VERDE if (prom_ac is not None and prom_ac >= meta_acierto) else (
        SEG_NARANJO if (prom_ac is not None and prom_ac >= meta_acierto - 10) else SEG_ROJO
    )
    color_ins = SEG_VERDE if (pct_insuf is not None and pct_insuf <= max_insuf) else (
        SEG_NARANJO if (pct_insuf is not None and pct_insuf <= max_insuf + 10) else SEG_ROJO
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.markdown(_kpi_card("Rindieron / Registros", f"{tot_rind:,} / {tot_reg:,}".replace(",", "."), SEG_AZUL), unsafe_allow_html=True)
    k2.markdown(
        _kpi_card(
            "% Acierto Promedio",
            f"{prom_ac:.1f}%" if prom_ac is not None else "—",
            color_ac,
            f"Meta: ≥ {meta_acierto}%",
        ),
        unsafe_allow_html=True,
    )
    k3.markdown(
        _kpi_card(
            "% Insuficiente",
            f"{pct_insuf:.1f}%" if pct_insuf is not None else "—",
            color_ins,
            f"Tope ideal: ≤ {max_insuf}%",
        ),
        unsafe_allow_html=True,
    )
    k4.markdown(
        _kpi_card(
            "Puntaje Promedio",
            f"{prom_pt:.0f} pts" if prom_pt is not None else "N/A",
            SEG_MORADO,
            f"{int(cnt_pt):,} con puntaje".replace(",", ".") if cnt_pt > 0 else "Evaluaciones sin escala puntaje",
        ),
        unsafe_allow_html=True,
    )

    dim = st.radio(
        "Comparar gráficos por:",
        options=["colegio", "asignatura", "nivel", "curso"],
        format_func=lambda k: {"colegio": "🏫 Colegio", "asignatura": "📚 Asignatura", "nivel": "🎓 Nivel", "curso": "📋 Curso"}[k],
        horizontal=True,
        key="sp_ev_dim",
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
    agg["acierto_pct"] = agg.apply(lambda r: (r["sum_acierto"] / r["cnt_acierto"]) if r["cnt_acierto"] > 0 else None, axis=1)
    agg["con_tramo"] = agg["cnt_muy_bueno"] + agg["cnt_bueno"] + agg["cnt_aceptable"] + agg["cnt_insuficiente"]

    g1, g2 = st.columns(2)
    with g1:
        st.markdown("#### Ranking % Acierto (menor a mayor)")
        agg_rank = agg.dropna(subset=["acierto_pct"]).sort_values("acierto_pct", ascending=True).tail(30)
        if not agg_rank.empty:
            agg_rank["estado"] = agg_rank["acierto_pct"].apply(
                lambda v: "OK" if v >= meta_acierto else ("Alerta" if v >= meta_acierto - 10 else "Crítico")
            )
            fig_rank = px.bar(
                agg_rank,
                x="acierto_pct",
                y=dim,
                orientation="h",
                color="estado",
                color_discrete_map={"OK": SEG_VERDE, "Alerta": SEG_NARANJO, "Crítico": SEG_ROJO},
                text=agg_rank["acierto_pct"].map(lambda v: f"{v:.1f}%"),
            )
            fig_rank.add_vline(x=meta_acierto, line_dash="dash", line_color=SEG_AZUL, annotation_text=f"Meta {meta_acierto}%")
            fig_rank.update_layout(
                height=max(320, min(620, 32 * len(agg_rank) + 90)),
                margin=dict(l=10, r=20, t=20, b=20),
                xaxis_title="% Acierto",
                yaxis_title="",
                legend_title="Semáforo",
            )
            st.plotly_chart(fig_rank, use_container_width=True)
        else:
            st.info("Sin datos de % Acierto para graficar.")

    with g2:
        st.markdown("#### Distribución 100% por Tramo")
        agg_tr = agg[agg["con_tramo"] > 0].copy()
        if not agg_tr.empty:
            for col_t, lbl_t in [
                ("cnt_muy_bueno", "Muy Bueno"),
                ("cnt_bueno", "Bueno"),
                ("cnt_aceptable", "Aceptable"),
                ("cnt_insuficiente", "Insuficiente"),
            ]:
                agg_tr[lbl_t] = 100.0 * agg_tr[col_t] / agg_tr["con_tramo"]
            agg_tr = agg_tr.sort_values("Insuficiente", ascending=True).tail(30)
            fig_tr = go.Figure()
            for lbl_t in ["Muy Bueno", "Bueno", "Aceptable", "Insuficiente"]:
                fig_tr.add_trace(
                    go.Bar(
                        y=agg_tr[dim],
                        x=agg_tr[lbl_t],
                        name=lbl_t,
                        orientation="h",
                        marker_color=TRAMO_COLORS[lbl_t],
                        text=agg_tr[lbl_t].map(lambda v: f"{v:.0f}%" if v >= 8 else ""),
                        textposition="inside",
                    )
                )
            fig_tr.update_layout(
                barmode="stack",
                height=max(320, min(620, 32 * len(agg_tr) + 90)),
                margin=dict(l=10, r=20, t=20, b=20),
                xaxis_title="% Estudiantes",
                xaxis=dict(range=[0, 100]),
                yaxis_title="",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            )
            st.plotly_chart(fig_tr, use_container_width=True)
        else:
            st.info("Sin datos de Tramo para graficar.")

    # Mapa de calor Colegio × Asignatura
    st.markdown("#### Mapa de Calor · % Acierto por Colegio × Asignatura")
    hm_agg = df_f.groupby(["colegio", "asignatura"], as_index=False).agg(
        sum_acierto=("sum_acierto", "sum"),
        cnt_acierto=("cnt_acierto", "sum"),
    )
    hm_agg = hm_agg[hm_agg["cnt_acierto"] > 0]
    if not hm_agg.empty:
        hm_agg["acierto_pct"] = (hm_agg["sum_acierto"] / hm_agg["cnt_acierto"]).round(1)
        piv = hm_agg.pivot(index="colegio", columns="asignatura", values="acierto_pct")
        fig_hm = px.imshow(
            piv,
            text_auto=".1f",
            color_continuous_scale=[[0.0, "#DC2626"], [0.5, "#F59E0B"], [1.0, "#15803D"]],
            zmin=0,
            zmax=100,
            aspect="auto",
        )
        fig_hm.update_layout(
            height=max(260, 48 * len(piv.index) + 90),
            margin=dict(l=10, r=10, t=20, b=20),
            xaxis_title="Asignatura",
            yaxis_title="Colegio",
            coloraxis_colorbar_title="% Acierto",
        )
        st.plotly_chart(fig_hm, use_container_width=True)

    # Tabla de focos críticos
    st.markdown("#### Tabla de Focos Críticos (Colegio · Curso · Asignatura)")
    focos = df_f.groupby(["colegio", "nivel", "curso", "asignatura", "tipo_evaluacion"], as_index=False).agg(
        Rindieron=("total_rindio", "sum"),
        sum_ac=("sum_acierto", "sum"),
        cnt_ac=("cnt_acierto", "sum"),
        insuf=("cnt_insuficiente", "sum"),
        mb=("cnt_muy_bueno", "sum"),
        b=("cnt_bueno", "sum"),
        ac=("cnt_aceptable", "sum"),
    )
    focos["% Acierto"] = focos.apply(lambda r: round(r["sum_ac"] / r["cnt_ac"], 1) if r["cnt_ac"] > 0 else None, axis=1)
    focos["con_t"] = focos["mb"] + focos["b"] + focos["ac"] + focos["insuf"]
    focos["% Insuficiente"] = focos.apply(lambda r: round(100.0 * r["insuf"] / r["con_t"], 1) if r["con_t"] > 0 else None, axis=1)

    def _semaforo_fila(r):
        ac_v = r["% Acierto"]
        in_v = r["% Insuficiente"]
        if (ac_v is not None and ac_v < meta_acierto - 10) or (in_v is not None and in_v > max_insuf + 10):
            return "🔴 Crítico"
        if (ac_v is not None and ac_v < meta_acierto) or (in_v is not None and in_v > max_insuf):
            return "🟡 Alerta"
        return "🟢 OK"

    focos["Semáforo"] = focos.apply(_semaforo_fila, axis=1)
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
    st.dataframe(focos, use_container_width=True, hide_index=True, height=380)
    st.download_button(
        "⬇️ Descargar Focos Críticos (CSV)",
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
    k3.markdown(_kpi_card("Precisión Promedio", f"{prom_prec:.1f}%", SEG_VERDE), unsafe_allow_html=True)
    k4.markdown(
        _kpi_card(
            "En Riesgo Lector",
            f"{pct_riesgo:.1f}%",
            SEG_ROJO if pct_riesgo >= 25 else (SEG_NARANJO if pct_riesgo >= 15 else SEG_VERDE),
            f"{tot_riesgo:,} estudiantes".replace(",", "."),
        ),
        unsafe_allow_html=True,
    )

    agg_col = df_f.groupby("colegio", as_index=False).apply(
        lambda g: pd.Series(
            {
                "Evaluados": int(g["total_evaluados"].sum()),
                "PPM Promedio": round((g["promedio_ppm"] * g["total_evaluados"]).sum() / max(1, g["total_evaluados"].sum()), 1),
                "% En Riesgo": round(100.0 * g["total_en_riesgo"].sum() / max(1, g["total_evaluados"].sum()), 1),
            }
        ),
        include_groups=False,
    )

    g1, g2 = st.columns(2)
    with g1:
        fig_ppm = px.bar(
            agg_col.sort_values("PPM Promedio"),
            x="PPM Promedio",
            y="colegio",
            orientation="h",
            text="PPM Promedio",
            color_discrete_sequence=[SEG_AZUL],
            title="Velocidad lectora promedio (PPM) por Colegio",
        )
        fig_ppm.update_layout(height=340, margin=dict(l=10, r=20, t=40, b=20), yaxis_title="")
        st.plotly_chart(fig_ppm, use_container_width=True)
    with g2:
        fig_r = px.bar(
            agg_col.sort_values("% En Riesgo", ascending=False),
            x="% En Riesgo",
            y="colegio",
            orientation="h",
            text=agg_col.sort_values("% En Riesgo", ascending=False)["% En Riesgo"].map(lambda v: f"{v:.1f}%"),
            color_discrete_sequence=[SEG_ROJO],
            title="% Estudiantes en Riesgo Lector por Colegio",
        )
        fig_r.update_layout(height=340, margin=dict(l=10, r=20, t=40, b=20), yaxis_title="")
        st.plotly_chart(fig_r, use_container_width=True)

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
    st.dataframe(df_show, use_container_width=True, hide_index=True, height=340)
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
            SEG_VERDE if prom_asist >= 85 else SEG_ROJO,
            "Meta MINEDUC: ≥ 85%",
        ),
        unsafe_allow_html=True,
    )
    k3.markdown(_kpi_card("Promedio Inasistencias", f"{prom_inas:.1f} días", SEG_MORADO), unsafe_allow_html=True)
    k4.markdown(
        _kpi_card(
            "Asistencia Crítica (<85%)",
            f"{pct_crit:.1f}%",
            SEG_ROJO if pct_crit >= 20 else (SEG_NARANJO if pct_crit >= 10 else SEG_VERDE),
            f"{tot_crit:,} estudiantes".replace(",", "."),
        ),
        unsafe_allow_html=True,
    )

    agg_col = df_f.groupby("colegio", as_index=False).apply(
        lambda g: pd.Series(
            {
                "% Asistencia": round((g["promedio_asistencia"] * g["total_estudiantes"]).sum() / max(1, g["total_estudiantes"].sum()), 1),
                "% Crítica (<85%)": round(100.0 * g["total_critica_lt85"].sum() / max(1, g["total_estudiantes"].sum()), 1),
            }
        ),
        include_groups=False,
    )

    fig_as = px.bar(
        agg_col.sort_values("% Asistencia"),
        x="% Asistencia",
        y="colegio",
        orientation="h",
        text=agg_col.sort_values("% Asistencia")["% Asistencia"].map(lambda v: f"{v:.1f}%"),
        color_discrete_sequence=[SEG_CELESTE],
        title="% Asistencia Promedio por Colegio",
    )
    fig_as.add_vline(x=85, line_dash="dash", line_color=SEG_ROJO, annotation_text="Umbral 85%")
    fig_as.update_layout(height=340, margin=dict(l=10, r=20, t=40, b=20), yaxis_title="", xaxis=dict(range=[0, 100]))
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
    st.dataframe(df_show, use_container_width=True, hide_index=True, height=340)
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
    k2.markdown(
        _kpi_card("Con ≥ 2 alertas", f"{int((df_f['n_alertas'] >= 2).sum()):,}".replace(",", "."), SEG_ROJO),
        unsafe_allow_html=True,
    )
    ac_m = df_f["promedio_acierto"].mean()
    as_m = df_f["asistencia_pct"].mean()
    k3.markdown(_kpi_card("Prom. % Acierto", f"{ac_m:.1f}%" if pd.notna(ac_m) else "—", SEG_VERDE), unsafe_allow_html=True)
    k4.markdown(_kpi_card("Prom. % Asistencia", f"{as_m:.1f}%" if pd.notna(as_m) else "—", SEG_CELESTE), unsafe_allow_html=True)

    df_sc = df_f.dropna(subset=["asistencia_pct", "promedio_acierto"]).copy()
    if not df_sc.empty:
        df_sc["Riesgo Lector"] = df_sc["riesgo_lector"].map({True: "En riesgo", False: "Sin riesgo"}).fillna("Sin dato")
        fig_sc = px.scatter(
            df_sc.head(2500),
            x="asistencia_pct",
            y="promedio_acierto",
            color="Riesgo Lector",
            color_discrete_map={"En riesgo": SEG_ROJO, "Sin riesgo": SEG_VERDE, "Sin dato": SEG_AZUL},
            hover_data=["estudiante", "colegio", "curso", "palabras_por_minuto"],
            title="Cruce Asistencia (%) vs % Acierto Académico",
            labels={"asistencia_pct": "% Asistencia", "promedio_acierto": "% Acierto"},
        )
        fig_sc.add_vline(x=85, line_dash="dash", line_color=SEG_ROJO)
        fig_sc.add_hline(y=60, line_dash="dash", line_color=SEG_AZUL)
        fig_sc.update_layout(height=380, margin=dict(l=10, r=20, t=40, b=20))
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
    st.dataframe(df_tbl.head(500), use_container_width=True, hide_index=True, height=400)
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
