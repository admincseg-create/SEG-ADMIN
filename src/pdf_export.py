from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from src.database import DIAS_SEMANA, obtener_bloque_almuerzo_curso, obtener_ciclo_curso

# Paleta oficial Fundación SEG
C_AZUL = colors.HexColor("#074891")
C_CELESTE = colors.HexColor("#1E9CD5")
C_VERDE = colors.HexColor("#89BC2B")
C_MORADO = colors.HexColor("#813A8D")
C_NARANJO = colors.HexColor("#EA7C19")

C_BG_RECREO = colors.HexColor("#F1F8E4")
C_TXT_RECREO = colors.HexColor("#3D5A0F")
C_BG_ALMUERZO = colors.HexColor("#FDF1E6")
C_TXT_ALMUERZO = colors.HexColor("#9A4D09")
C_BG_BLOQ = colors.HexColor("#F3F4F6")
C_TXT_BLOQ = colors.HexColor("#6B7280")
C_BG_ELECTIVO = colors.HexColor("#F4ECF7")
C_TXT_ELECTIVO = colors.HexColor("#5B2466")
C_BG_DISP = colors.HexColor("#ECFDF5")
C_GRID = colors.HexColor("#D5DFEC")
C_TEXTO = colors.HexColor("#1A2B42")
C_SUB = colors.HexColor("#55657A")


def _barra_institucional(ancho: float) -> Table:
    t = Table([["", "", "", ""]], colWidths=[ancho / 4.0] * 4, rowHeights=[4])
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), C_MORADO),
                ("BACKGROUND", (1, 0), (1, 0), C_VERDE),
                ("BACKGROUND", (2, 0), (2, 0), C_NARANJO),
                ("BACKGROUND", (3, 0), (3, 0), C_CELESTE),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return t


def _encabezado_pagina(
    titulo: str,
    subtitulo: str,
    logo_path: Optional[Path],
    ancho: float,
    styles: Dict,
) -> List:
    elementos = [_barra_institucional(ancho), Spacer(1, 6)]
    txt_col = [
        Paragraph(escape(titulo), styles["titulo"]),
        Paragraph(escape(subtitulo), styles["subtitulo"]),
    ]
    if logo_path and logo_path.exists():
        img = Image(str(logo_path), width=1.45 * cm, height=1.45 * cm, kind="proportional")
        t = Table([[img, txt_col]], colWidths=[1.8 * cm, ancho - 1.8 * cm])
        t.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        elementos.append(t)
    else:
        elementos.extend(txt_col)
    elementos.append(Spacer(1, 8))
    return elementos


def _tabla_horario(
    matriz_celdas: Dict[int, Dict[int, Tuple[str, str]]],
    info_jornada: Dict,
    ancho: float,
    styles: Dict,
    es_disponibilidad: bool = False,
    incluir_extra_docente: bool = False,
    bloque_almuerzo: Optional[int] = None,
    etiqueta_almuerzo: str = "Almuerzo",
    es_vista_docente: bool = False,
    bloques_ocultos: Optional[set] = None,
) -> Table:
    """
    matriz_celdas[dia_idx][bloque] = (texto_celda, tipo_celda)
    tipo_celda in {'normal', 'electivo', 'bloqueado', 'vacio', 'disponible', 'no_lectivo'}
    """
    col_hora = 3.2 * cm
    col_dia = (ancho - col_hora) / len(DIAS_SEMANA)
    col_widths = [col_hora] + [col_dia] * len(DIAS_SEMANA)

    data = [
        [Paragraph("<b>Horario</b>", styles["th"])]
        + [Paragraph(f"<b>{d}</b>", styles["th"]) for d in DIAS_SEMANA]
    ]
    comandos_estilo = [
        ("BACKGROUND", (0, 0), (-1, 0), C_AZUL),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, C_GRID),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]

    row_idx = 1
    for item in info_jornada["jornada"]:
        hi = str(item.get("hora_inicio") or "").strip()
        hf = str(item.get("hora_fin") or "").strip()
        hora_txt = f"{hi} - {hf}" if (hi and hf) else (hi or hf)
        if item["tipo"] != "clase":
            etq = escape(item["etiqueta"])
            lbl_col0 = f"<b>{etq}</b><br/>{escape(hora_txt)}" if hora_txt else f"<b>{etq}</b>"
            fila = [Paragraph(lbl_col0, styles["hora"])] + [
                Paragraph(f"<b>{etq}</b>", styles["pausa"]) for _ in DIAS_SEMANA
            ]
            data.append(fila)
            bg = C_BG_RECREO if item["tipo"] == "recreo" else C_BG_ALMUERZO
            comandos_estilo.append(("BACKGROUND", (0, row_idx), (-1, row_idx), bg))
            row_idx += 1
            continue

        b = item["numero_bloque"]
        if bloques_ocultos and b in bloques_ocultos:
            continue
        if bloque_almuerzo is not None and b == bloque_almuerzo:
            etq_a = escape(etiqueta_almuerzo)
            lbl_a = f"<b>{etq_a}</b><br/>Bloque {b}" + (f" · {escape(hora_txt)}" if hora_txt else "")
            fila = [Paragraph(lbl_a, styles["hora"])] + [
                Paragraph(f"<b>{etq_a}</b>", styles["pausa"]) for _ in DIAS_SEMANA
            ]
            data.append(fila)
            comandos_estilo.append(("BACKGROUND", (0, row_idx), (-1, row_idx), C_BG_ALMUERZO))
            row_idx += 1
            continue

        nota_turno = ""
        if es_vista_docente and info_jornada.get("almuerzo_diferenciado"):
            if b == info_jornada.get("bloque_almuerzo_basica"):
                nota_turno = "<br/>Alm. Básica / Media"
            elif b == info_jornada.get("bloque_almuerzo_media"):
                nota_turno = "<br/>Alm. Media / Básica"
            elif b == info_jornada.get("bloque_solo_media"):
                nota_turno = "<br/>Solo Media"
        lbl_b = (f"<b>Bloque {b}</b><br/>{escape(hora_txt)}" if hora_txt else f"<b>Bloque {b}</b>") + nota_turno
        fila = [Paragraph(lbl_b, styles["hora"])]
        for d_idx in range(len(DIAS_SEMANA)):
            txt, tipo_c = matriz_celdas.get(d_idx, {}).get(b, ("", "vacio"))
            if tipo_c == "bloqueado":
                fila.append(Paragraph("Bloqueado", styles["bloq"]))
                comandos_estilo.append(("BACKGROUND", (d_idx + 1, row_idx), (d_idx + 1, row_idx), C_BG_BLOQ))
            elif tipo_c == "electivo":
                fila.append(Paragraph(escape(txt).replace("\n", "<br/>"), styles["electivo"]))
                comandos_estilo.append(("BACKGROUND", (d_idx + 1, row_idx), (d_idx + 1, row_idx), C_BG_ELECTIVO))
            elif tipo_c == "disponible":
                estilo_c = styles["celda_sm"] if es_disponibilidad else styles["celda"]
                fila.append(Paragraph(escape(txt).replace("\n", "<br/>"), estilo_c))
                if txt.strip():
                    comandos_estilo.append(("BACKGROUND", (d_idx + 1, row_idx), (d_idx + 1, row_idx), C_BG_DISP))
            else:
                fila.append(Paragraph(escape(txt).replace("\n", "<br/>"), styles["celda"]))
        data.append(fila)
        row_idx += 1

    if incluir_extra_docente:
        for b_ex in info_jornada.get("bloques_extra_docente", []):
            lbl_ex = f"<b>Bloque {b_ex}</b><br/>Post-clases"
            fila = [Paragraph(lbl_ex, styles["hora"])]
            for d_idx in range(len(DIAS_SEMANA)):
                txt, tipo_c = matriz_celdas.get(d_idx, {}).get(b_ex, ("", "vacio"))
                if tipo_c == "bloqueado":
                    fila.append(Paragraph("Fuera de jornada", styles["bloq"]))
                    comandos_estilo.append(("BACKGROUND", (d_idx + 1, row_idx), (d_idx + 1, row_idx), C_BG_BLOQ))
                elif tipo_c == "no_lectivo":
                    fila.append(Paragraph(escape(txt), styles["celda"]))
                    comandos_estilo.append(("BACKGROUND", (d_idx + 1, row_idx), (d_idx + 1, row_idx), colors.HexColor("#EDF5FC")))
                else:
                    fila.append(Paragraph(escape(txt), styles["celda"]))
            data.append(fila)
            row_idx += 1

    tabla = Table(data, colWidths=col_widths, repeatRows=1)
    tabla.setStyle(TableStyle(comandos_estilo))
    return tabla


def generar_pdf_entregable(
    modo: str,
    cursos: List[Dict],
    profesores: List[Dict],
    horario: List[Dict],
    horario_electivos: List[Dict],
    info_jornada: Dict,
    bloqueos_cursos_all: List[Tuple[int, int, int]],
    indisp_all: List[Tuple[int, int, int]],
    jornadas_profesores: Dict[int, Dict[int, Dict]],
    matriz_disponibles: Dict[int, Dict[int, List[Dict]]],
    logo_path: Optional[Path] = None,
    cursos_profesor: Optional[Dict[int, List[int]]] = None,
) -> bytes:
    """
    Genera un entregable PDF profesional de Fundación SEG en formato horizontal.
    modo: 'completo' | 'cursos' | 'docentes' | 'disponibles'
    """
    buffer = BytesIO()
    margen = 1.1 * cm
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        leftMargin=margen,
        rightMargin=margen,
        topMargin=0.9 * cm,
        bottomMargin=0.9 * cm,
        title="Fundación SEG - Horarios y Disponibilidad Docente",
    )
    ancho = landscape(letter)[0] - 2 * margen

    base = getSampleStyleSheet()
    styles = {
        "titulo": ParagraphStyle(
            "SegTitulo",
            parent=base["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=18,
            textColor=C_AZUL,
            spaceAfter=2,
        ),
        "subtitulo": ParagraphStyle(
            "SegSub",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.8,
            leading=11,
            textColor=C_SUB,
        ),
        "th": ParagraphStyle(
            "SegTH",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=10,
            textColor=colors.white,
            alignment=1,
        ),
        "hora": ParagraphStyle(
            "SegHora",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.4,
            leading=9,
            textColor=C_TEXTO,
            alignment=1,
        ),
        "celda": ParagraphStyle(
            "SegCelda",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.4,
            leading=9.2,
            textColor=C_TEXTO,
        ),
        "celda_sm": ParagraphStyle(
            "SegCeldaSm",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=6.8,
            leading=8.5,
            textColor=C_TEXTO,
        ),
        "electivo": ParagraphStyle(
            "SegElectivo",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7.2,
            leading=9,
            textColor=C_TXT_ELECTIVO,
        ),
        "bloq": ParagraphStyle(
            "SegBloq",
            parent=base["Normal"],
            fontName="Helvetica-Oblique",
            fontSize=7.2,
            leading=9,
            textColor=C_TXT_BLOQ,
            alignment=1,
        ),
        "pausa": ParagraphStyle(
            "SegPausa",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7.3,
            leading=9,
            textColor=C_TXT_RECREO,
            alignment=1,
        ),
        "info_bar": ParagraphStyle(
            "SegInfoBar",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.0,
            leading=10.5,
            textColor=C_TEXTO,
            spaceAfter=6,
        ),
    }

    story: List = []
    fecha_hoy = date.today().strftime("%d/%m/%Y")
    incluir_cursos = modo in ("completo", "cursos")
    incluir_docentes = modo in ("completo", "docentes")
    incluir_disponibles = modo in ("completo", "disponibles")

    primera_pagina = True

    # 1. Horarios por Curso
    if incluir_cursos:
        for c in cursos:
            if not primera_pagina:
                story.append(PageBreak())
            primera_pagina = False

            cid = c["id"]
            bloq_c = {(d, b) for (c_id, d, b) in bloqueos_cursos_all if c_id == cid}
            matriz: Dict[int, Dict[int, Tuple[str, str]]] = {
                d: {} for d in range(len(DIAS_SEMANA))
            }
            for d, b in bloq_c:
                if 0 <= d < len(DIAS_SEMANA):
                    matriz[d][b] = ("Bloqueado", "bloqueado")

            total_h = 0
            for h in horario:
                if h["curso_id"] == cid:
                    matriz[h["dia"]][h["bloque"]] = (
                        f"{h['asignatura_nombre']}\n({h['profesor_nombre']})",
                        "normal",
                    )
                    total_h += 1
            for he in horario_electivos:
                if cid in he["curso_ids"]:
                    matriz[he["dia"]][he["bloque"]] = (
                        he["electivo_nombre"],
                        "electivo",
                    )
                    total_h += 1

            ciclo_c = obtener_ciclo_curso(c)
            b_alm_c = obtener_bloque_almuerzo_curso(c, info_jornada)
            etq_alm_c = "Almuerzo Media" if ciclo_c == "media" else "Almuerzo Básica"
            b_solo_m = info_jornada.get("bloque_solo_media")
            bloq_oc = {b_solo_m} if (ciclo_c == "basica" and b_solo_m is not None) else None
            ciclo_txt = "Enseñanza Media" if ciclo_c == "media" else "Enseñanza Básica"
            sub = f"Fundación SEG · Horario de Curso ({ciclo_txt}) · {total_h} bloques semanales · Emitido el {fecha_hoy}"
            story.extend(_encabezado_pagina(f"Horario — {c['nombre']}", sub, logo_path, ancho, styles))
            story.append(
                _tabla_horario(
                    matriz, info_jornada, ancho, styles,
                    bloque_almuerzo=b_alm_c, etiqueta_almuerzo=etq_alm_c,
                    bloques_ocultos=bloq_oc,
                )
            )

    # 2. Horarios por Docente (con jornada de llegada y salida diaria)
    if incluir_docentes:
        for p in profesores:
            if not primera_pagina:
                story.append(PageBreak())
            primera_pagina = False

            pid = p["id"]
            bloq_p = {(d, b) for (p_id, d, b) in indisp_all if p_id == pid}
            matriz = {d: {} for d in range(len(DIAS_SEMANA))}
            for d, b in bloq_p:
                if 0 <= d < len(DIAS_SEMANA):
                    matriz[d][b] = ("Bloqueado", "bloqueado")

            total_h = 0
            for h in horario:
                if h["profesor_id"] == pid:
                    matriz[h["dia"]][h["bloque"]] = (
                        f"{h['curso_nombre']}\n({h['asignatura_nombre']})",
                        "normal",
                    )
                    total_h += 1
            for he in horario_electivos:
                if pid in he["profesor_ids"]:
                    doc_info = next((d for d in he["docentes"] if d["profesor_id"] == pid), {})
                    sec = doc_info.get("etiqueta_seccion", "")
                    cursos_txt = " + ".join(cu["curso_nombre"] for cu in he["cursos"])
                    sec_txt = f" ({sec})" if sec else ""
                    matriz[he["dia"]][he["bloque"]] = (
                        f"{he['electivo_nombre']}{sec_txt}\n({cursos_txt})",
                        "electivo",
                    )
                    total_h += 1

            cursos_id_nom = {c["id"]: c["nombre"] for c in cursos}
            c_ids_p = (cursos_profesor or {}).get(pid, [])
            cursos_asig_txt = (
                ", ".join(cursos_id_nom[cid_p] for cid_p in c_ids_p if cid_p in cursos_id_nom)
                if c_ids_p
                else "Todos"
            )
            sub = (
                f"Fundación SEG · Horario Docente · Asignaturas: {p['especialidades'] or 'General'} · "
                f"Cursos: {cursos_asig_txt} · Contrato: {p['horas_contrato']}h | Clases asignadas: {total_h} bloq. | "
                f"No lectivas: {p['horas_no_lectivas']}h · Emitido el {fecha_hoy}"
            )
            story.extend(_encabezado_pagina(f"Docente — {p['nombre']}", sub, logo_path, ancho, styles))

            # Resumen de llegada/salida por día (en bloques genéricos)
            j_prof = jornadas_profesores.get(pid, {})
            partes_j = []
            for d_idx, d_nom in enumerate(DIAS_SEMANA):
                jd = j_prof.get(d_idx)
                if jd is None:
                    partes_j.append(f"<b>{d_nom[:3]}:</b> Jornada completa")
                elif not jd.get("asiste", True):
                    partes_j.append(f"<b>{d_nom[:3]}:</b> No asiste")
                else:
                    bl = jd.get("bloque_llegada", 1)
                    bs = jd.get("bloque_salida", 8)
                    partes_j.append(f"<b>{d_nom[:3]}:</b> B{bl}-B{bs}")
            # Completar bloques post-clases / no lectivos para este docente
            for b_ex in info_jornada.get("bloques_extra_docente", []):
                for d_idx in range(len(DIAS_SEMANA)):
                    if (d_idx, b_ex) in bloq_p:
                        matriz[d_idx][b_ex] = ("Fuera de jornada", "bloqueado")
                    else:
                        jd = j_prof.get(d_idx)
                        if jd is not None and (not jd.get("asiste", True) or b_ex > int(jd.get("bloque_salida", 99)) or b_ex < int(jd.get("bloque_llegada", 1))):
                            matriz[d_idx][b_ex] = ("Fuera de jornada", "bloqueado")
                        else:
                            matriz[d_idx][b_ex] = ("No lectivo / En colegio", "no_lectivo")

            story.append(
                Paragraph(
                    "<b>Jornada de llegada y salida:</b> " + "  |  ".join(partes_j),
                    styles["info_bar"],
                )
            )
            story.append(_tabla_horario(matriz, info_jornada, ancho, styles, incluir_extra_docente=True, es_vista_docente=True))

    # 3. Horario de Docentes Disponibles para Reemplazos
    if incluir_disponibles:
        if not primera_pagina:
            story.append(PageBreak())
        primera_pagina = False

        matriz_disp: Dict[int, Dict[int, Tuple[str, str]]] = {
            d: {} for d in range(len(DIAS_SEMANA))
        }
        for d_idx in range(len(DIAS_SEMANA)):
            for b, lista_p in matriz_disponibles.get(d_idx, {}).items():
                if lista_p:
                    nombres = "\n".join(f"• {c['nombre']}" for c in lista_p)
                    matriz_disp[d_idx][b] = (nombres, "disponible")
                else:
                    matriz_disp[d_idx][b] = ("Sin disponibles", "bloqueado")

        sub = (
            f"Fundación SEG · Guía de Reemplazos · Docentes presentes en el colegio (según llegada/salida y matriz) "
            f"sin clase asignada en cada bloque · Emitido el {fecha_hoy}"
        )
        story.extend(
            _encabezado_pagina(
                "Docentes Disponibles por Bloque (Reemplazos)", sub, logo_path, ancho, styles
            )
        )
        story.append(_tabla_horario(matriz_disp, info_jornada, ancho, styles, es_disponibilidad=True))

    doc.build(story)
    return buffer.getvalue()
