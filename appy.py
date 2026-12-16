import streamlit as st
import pandas as pd
import os
from io import BytesIO
import unicodedata
import difflib
import re
from collections import defaultdict

st.set_page_config(page_title="SEMEDIC - Honorarios", layout="wide")
ARCHIVO = "honorarios.csv"

USUARIOS = {
    "admin": {"clave": "semedic2026", "rol": "admin"},
    "consulta": {"clave": "consulta2026", "rol": "consulta"},
}

if "login" not in st.session_state:
    st.session_state.login = False
    st.session_state.rol = None
    st.session_state.usuario = None

if not st.session_state.login:
    st.title("SEMEDIC - Ingreso")
    u = st.text_input("Usuario")
    p = st.text_input("Clave", type="password")
    if st.button("Ingresar"):
        if u in USUARIOS and p == USUARIOS[u]["clave"]:
            st.session_state.login = True
            st.session_state.rol = USUARIOS[u]["rol"]
            st.session_state.usuario = u
            st.rerun()
        else:
            st.error("Usuario o clave incorrecta")
    st.stop()

ES_CONSULTA = st.session_state.rol == "consulta"

# ============ CORRECCIÓN $0.00 + BASE FACTURACIÓN ============
def limpiar_valor(x):
    if pd.isna(x):
        return 0.0
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip()
    if s == "" or s.lower() in ["nan", "none", "null", "-", "na"]:
        return 0.0
    s = s.replace("$", "").replace("USD", "").replace(" ", "").strip()
    if "." in s and "," in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        partes = s.split(",")
        if len(partes) == 2 and len(partes[1]) == 2:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    try:
        return float(s)
    except:
        return 0.0

def to_num_serie(serie):
    if serie is None:
        return pd.Series([], dtype=float)
    return serie.apply(limpiar_valor)

def agregar_columnas_num(df):
    if len(df) == 0:
        return df
    df = df.copy()
    for col, col_num in [
        ("VALOR DE CODIGO", "VALOR DE CODIGO_NUM"),
        ("VALOR TOTAL A PAGAR", "VALOR TOTAL A PAGAR_NUM"),
        ("VALOR OBJETADO", "VALOR OBJETADO_NUM"),
        ("VALOR PAGADO", "VALOR PAGADO_NUM"),
        ("VALOR PENDIENTE", "VALOR PENDIENTE_NUM"),
        ("VALOR TOTAL A PAGAR POR FACTURACION", "VALOR TOTAL A PAGAR POR FACTURACION_NUM"),
    ]:
        if col in df.columns:
            df[col_num] = to_num_serie(df[col])
    # Si la columna de facturación viene con otro nombre parecido, la buscamos
    if "VALOR TOTAL A PAGAR POR FACTURACION_NUM" not in df.columns:
        for c in df.columns:
            if "FACTURACION" in str(c).upper() and "PAGAR" in str(c).upper():
                df["VALOR TOTAL A PAGAR POR FACTURACION_NUM"] = to_num_serie(df[c])
                break
    if "ESTADO DE PAGO AL MEDICO" not in df.columns:
        df["ESTADO DE PAGO AL MEDICO"] = "PENDIENTE"
    else:
        df["ESTADO DE PAGO AL MEDICO"] = df["ESTADO DE PAGO AL MEDICO"].fillna("PENDIENTE").replace("", "PENDIENTE")
    if "% A PAGAR" not in df.columns:
        df["% A PAGAR"] = 100.0
    if "VALOR PAGADO" not in df.columns:
        df["VALOR PAGADO"] = 0.0
        df["VALOR PAGADO_NUM"] = 0.0
    if "VALOR TOTAL A PAGAR_NUM" in df.columns and "VALOR PAGADO_NUM" in df.columns:
        df["VALOR PENDIENTE"] = (df["VALOR TOTAL A PAGAR_NUM"] - df["VALOR PAGADO_NUM"]).round(2)
        df["VALOR PENDIENTE"] = df["VALOR PENDIENTE"].clip(lower=0)
        df["VALOR PENDIENTE_NUM"] = df["VALOR PENDIENTE"]
    return df

# ============ DESARMAR MEDICOS COMBINADOS ============
def extraer_medicos_de_celda(celda):
    if pd.isna(celda):
        return []
    s = str(celda).strip()
    if s == "" or s.upper() in ["NAN", "NONE"]:
        return []
    partes = re.split(r'\||\n', s)
    medicos = []
    for p in partes:
        p = p.strip()
        if not p:
            continue
        p = re.sub(r'^(CIRUJANO\s*\d*\s*:|CIRUJANO\s*:|ANESTESIOLOGO\s*:|ANESTESIOLOGIA\s*:|ANESTESIOLOGÍA\s*:|AYUDANTE\s*:|AYUDANTIA\s*:)\s*', '', p, flags=re.IGNORECASE)
        p = p.strip()
        if p and p.upper() not in ["NAN", "NONE"]:
            medicos.append(p)
    if not medicos:
        return [s]
    return medicos

def expandir_medicos_combinados(df):
    if len(df) == 0 or "NOMBRE DEL MEDICO" not in df.columns:
        return df
    filas = []
    for _, row in df.iterrows():
        medicos = extraer_medicos_de_celda(row["NOMBRE DEL MEDICO"])
        if len(medicos) == 0:
            filas.append(row)
        elif len(medicos) == 1:
            r = row.copy()
            r["NOMBRE DEL MEDICO"] = medicos[0]
            filas.append(r)
        else:
            for m in medicos:
                r = row.copy()
                r["NOMBRE DEL MEDICO"] = m
                filas.append(r)
    return pd.DataFrame(filas).reset_index(drop=True)

# ============ UNIFICAR MEDICOS - V2 ============
PALABRAS_BASURA = {"DR", "DRA", "DR.", "DRA.", "MD", "MEDICO", "MEDICA", "SR", "SRA", "SR.", "SRA.", "LIC", "LIC.", "ING", "ING."}
def quitar_tildes(texto):
    if pd.isna(texto):
        return ""
    texto = str(texto).strip().upper()
    texto = "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")
    texto = re.sub(r'[^A-Z ]', ' ', texto)
    texto = " ".join(texto.split())
    return texto
def tokens_nombre(nombre_norm):
    toks = [t for t in nombre_norm.split() if t not in PALABRAS_BASURA and len(t) > 1]
    vistos = []
    for t in toks:
        if t not in vistos:
            vistos.append(t)
    return vistos
def son_mismo_medico(toks_a, toks_b):
    if not toks_a or not toks_b:
        return False
    set_a = set(toks_a); set_b = set(toks_b); inter = set_a & set_b
    if len(inter) == 0:
        return False
    if set_a.issubset(set_b) or set_b.issubset(set_a):
        return len(inter) >= 2
    menor = min(len(set_a), len(set_b))
    if len(inter) / menor >= 0.80 and len(inter) >= 2:
        return True
    s_a = " ".join(sorted(set_a)); s_b = " ".join(sorted(set_b))
    sim = difflib.SequenceMatcher(None, s_a, s_b).ratio()
    return sim >= 0.88 and len(inter) >= 2
def unificar_medicos(df):
    if len(df) == 0 or "NOMBRE DEL MEDICO" not in df.columns:
        return df
    df = df.copy()
    df["MEDICO_NORM"] = df["NOMBRE DEL MEDICO"].astype(str).apply(quitar_tildes)
    df.loc[df["MEDICO_NORM"].isin(["", "NAN", "NONE"]), "MEDICO_NORM"] = ""
    nombres_unicos = sorted([n for n in df["MEDICO_NORM"].unique() if n != ""])
    if len(nombres_unicos) == 0:
        df = df.drop(columns=["MEDICO_NORM"]); return df
    tokens_por_nombre = {n: tokens_nombre(n) for n in nombres_unicos}
    padre = {n: n for n in nombres_unicos}
    def find(x):
        while padre[x] != x:
            padre[x] = padre[padre[x]]; x = padre[x]
        return x
    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb: padre[rb] = ra
    for i in range(len(nombres_unicos)):
        for j in range(i+1, len(nombres_unicos)):
            if son_mismo_medico(tokens_por_nombre[nombres_unicos[i]], tokens_por_nombre[nombres_unicos[j]]):
                union(nombres_unicos[i], nombres_unicos[j])
    grupos = defaultdict(list)
    for n in nombres_unicos: grupos[find(n)].append(n)
    mapa = {}
    for _, miembros in grupos.items():
        canonico_norm = sorted(miembros, key=lambda x: (len(tokens_por_nombre[x]), len(x)), reverse=True)[0]
        for m in miembros: mapa[m] = canonico_norm
    original_por_canonico = {}
    for _, row in df.iterrows():
        norm = row["MEDICO_NORM"]
        if norm == "": continue
        can = mapa.get(norm, norm); orig = str(row["NOMBRE DEL MEDICO"]).strip()
        if can not in original_por_canonico or (len(tokens_nombre(quitar_tildes(orig))), len(orig)) > (len(tokens_nombre(quitar_tildes(original_por_canonico[can]))), len(original_por_canonico[can])):
            original_por_canonico[can] = orig
    def a_canonico(norm):
        if norm == "": return ""
        can = mapa.get(norm, norm); return original_por_canonico.get(can, can.title())
    df["NOMBRE DEL MEDICO"] = df["MEDICO_NORM"].apply(a_canonico)
    df.loc[df["MEDICO_NORM"] == "", "NOMBRE DEL MEDICO"] = ""
    df = df.drop(columns=["MEDICO_NORM"]); return df

def cargar_datos():
    if os.path.exists(ARCHIVO):
        try:
            df = pd.read_csv(ARCHIVO)
            df.columns = [str(c).strip().upper() for c in df.columns]
            df = expandir_medicos_combinados(df)
            df = unificar_medicos(df)
            df = agregar_columnas_num(df)
            return df
        except:
            return pd.DataFrame()
    return pd.DataFrame()

def guardar_datos(df):
    df_guardar = df.copy()
    for c in ["VALOR DE CODIGO_NUM", "VALOR TOTAL A PAGAR_NUM", "VALOR OBJETADO_NUM", "VALOR PAGADO_NUM", "VALOR PENDIENTE_NUM", "VALOR TOTAL A PAGAR POR FACTURACION_NUM"]:
        if c in df_guardar.columns:
            df_guardar = df_guardar.drop(columns=[c])
    df_guardar.to_csv(ARCHIVO, index=False)

def descargar_excel(df, nombre):
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Honorarios")
    return output.getvalue()

def descargar_informe_medico(df_f):
    columnas_detalle = ["MES Y AÑO", "N TRAMITE", "NOMBRES DEL PACIENTE", "FECHA", "CODIGO PLANILLADO", "DESCRIPCION", "VALOR DE CODIGO", "VALOR TOTAL A PAGAR POR FACTURACION", "% A PAGAR", "VALOR OBJETADO", "VALOR TOTAL A PAGAR", "VALOR PAGADO", "VALOR PENDIENTE", "SEGURO", "NOMBRE DEL MEDICO", "ESPECIALIDAD", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO AL MEDICO"]
    columnas_detalle = [c for c in columnas_detalle if c in df_f.columns]
    df_detalle = df_f[columnas_detalle].copy()
    df_resumen = pd.DataFrame()
    if "CODIGO PLANILLADO" in df_f.columns:
        df_temp = agregar_columnas_num(df_f.copy())
        df_resumen = df_temp.groupby(["CODIGO PLANILLADO", "DESCRIPCION", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO AL MEDICO"], dropna=False).agg(Cantidad=("CODIGO PLANILLADO", "count"), Valor_Codigo_Total=("VALOR DE CODIGO_NUM", "sum"), Valor_Facturacion_Total=("VALOR TOTAL A PAGAR POR FACTURACION_NUM", "sum") if "VALOR TOTAL A PAGAR POR FACTURACION_NUM" in df_temp.columns else ("VALOR DE CODIGO_NUM", "sum"), Valor_Objetado_Total=("VALOR OBJETADO_NUM", "sum"), VALOR_TOTAL_A_PAGAR=("VALOR TOTAL A PAGAR_NUM", "sum"), VALOR_PAGADO=("VALOR PAGADO_NUM", "sum"), VALOR_PENDIENTE=("VALOR PENDIENTE_NUM", "sum")).reset_index().sort_values("VALOR_TOTAL_A_PAGAR", ascending=False)
        total_row = pd.DataFrame([{"CODIGO PLANILLADO": "TOTAL GENERAL", "DESCRIPCION": "", "ESTADO DE PAGO TRAMITE PRIMERA VEZ": "", "ESTADO DE PAGO DE OBJECION": "", "ESTADO DE PAGO AL MEDICO": "", "Cantidad": df_resumen["Cantidad"].sum(), "Valor_Codigo_Total": df_resumen["Valor_Codigo_Total"].sum(), "Valor_Facturacion_Total": df_resumen["Valor_Facturacion_Total"].sum(), "Valor_Objetado_Total": df_resumen["Valor_Objetado_Total"].sum(), "VALOR_TOTAL_A_PAGAR": df_resumen["VALOR_TOTAL_A_PAGAR"].sum(), "VALOR_PAGADO": df_resumen["VALOR_PAGADO"].sum(), "VALOR_PENDIENTE": df_resumen["VALOR_PENDIENTE"].sum()}])
        df_resumen = pd.concat([df_resumen, total_row], ignore_index=True)
    df_tramite = pd.DataFrame(); df_pacientes_tramite = pd.DataFrame()
    if "N TRAMITE" in df_f.columns:
        df_t = agregar_columnas_num(df_f.copy()); df_t["N TRAMITE"] = df_t["N TRAMITE"].astype(str)
        df_tramite_resumen = df_t.groupby(["N TRAMITE", "MES Y AÑO", "SEGURO", "NOMBRE DEL MEDICO", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO AL MEDICO"], dropna=False).agg(Cantidad_Registros=("NOMBRES DEL PACIENTE", "count"), Cantidad_Pacientes_Distintos=("NOMBRES DEL PACIENTE", "nunique"), VALOR_TOTAL_A_PAGAR=("VALOR TOTAL A PAGAR_NUM", "sum"), Valor_Codigo_Total=("VALOR DE CODIGO_NUM", "sum"), Valor_Facturacion_Total=("VALOR TOTAL A PAGAR POR FACTURACION_NUM", "sum") if "VALOR TOTAL A PAGAR POR FACTURACION_NUM" in df_t.columns else ("VALOR DE CODIGO_NUM", "sum")).reset_index().sort_values(["N TRAMITE"], ascending=True, key=lambda s: s.astype(str))
        lista_pacientes = df_t.groupby("N TRAMITE")["NOMBRES DEL PACIENTE"].apply(lambda x: " ; ".join(sorted([str(v) for v in x.dropna().unique()]))).reset_index().rename(columns={"NOMBRES DEL PACIENTE": "PACIENTES EN EL TRAMITE"})
        df_tramite = pd.merge(df_tramite_resumen, lista_pacientes, on="N TRAMITE", how="left")
        columnas_pacientes = ["N TRAMITE", "MES Y AÑO", "NOMBRES DEL PACIENTE", "FECHA", "CODIGO PLANILLADO", "DESCRIPCION", "VALOR DE CODIGO", "VALOR TOTAL A PAGAR POR FACTURACION", "% A PAGAR", "VALOR TOTAL A PAGAR", "VALOR PAGADO", "VALOR PENDIENTE", "NOMBRE DEL MEDICO", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO AL MEDICO"]
        columnas_pacientes = [c for c in columnas_pacientes if c in df_f.columns]
        df_pacientes_tramite = df_f[columnas_pacientes].copy(); df_pacientes_tramite["N TRAMITE"] = df_pacientes_tramite["N TRAMITE"].astype(str); df_pacientes_tramite = df_pacientes_tramite.sort_values(["N TRAMITE", "NOMBRES DEL PACIENTE"], key=lambda s: s.astype(str))
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_detalle.to_excel(writer, index=False, sheet_name="Detalle General")
        if len(df_resumen) > 0: df_resumen.to_excel(writer, index=False, sheet_name="Resumen por Codigo")
        if len(df_tramite) > 0: df_tramite.to_excel(writer, index=False, sheet_name="Pacientes por Tramite")
        if len(df_pacientes_tramite) > 0: df_pacientes_tramite.to_excel(writer, index=False, sheet_name="Detalle Pacientes Tramite")
        for hoja in writer.sheets:
            ws = writer.sheets[hoja]
            for col in ws.columns:
                max_len = max(len(str(c.value)) if c.value else 0 for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 50)
    return output.getvalue()

if "df" not in st.session_state:
    st.session_state.df = cargar_datos()
df = st.session_state.df
if len(df) > 0:
    df.columns = [str(c).strip().upper() for c in df.columns]
    df = expandir_medicos_combinados(df)
    df = unificar_medicos(df)
    df = agregar_columnas_num(df)
    st.session_state.df = df

st.sidebar.title("SEMEDIC")
st.sidebar.write(f"Usuario: **{st.session_state.usuario}** ({st.session_state.rol})")
if not ES_CONSULTA:
    st.sidebar.write(f"Total registros: **{len(df)}**")
    if len(df) > 0 and "VALOR DE CODIGO_NUM" in df.columns:
        st.sidebar.metric("Valor Código", f"${df['VALOR DE CODIGO_NUM'].sum():,.2f}")
        if "VALOR TOTAL A PAGAR POR FACTURACION_NUM" in df.columns:
            st.sidebar.metric("Total Facturación", f"${df['VALOR TOTAL A PAGAR POR FACTURACION_NUM'].sum():,.2f}")
        if "VALOR TOTAL A PAGAR_NUM" in df.columns:
            st.sidebar.metric("Total a Pagar Médico", f"${df['VALOR TOTAL A PAGAR_NUM'].sum():,.2f}")
            st.sidebar.metric("Pagado", f"${df['VALOR PAGADO_NUM'].sum():,.2f}" if "VALOR PAGADO_NUM" in df.columns else "$0.00")
            st.sidebar.metric("Pendiente", f"${df['VALOR PENDIENTE_NUM'].sum():,.2f}" if "VALOR PENDIENTE_NUM" in df.columns else "$0.00")
else:
    st.sidebar.info("Modo Consulta: Solo buscar y descargar.")
if st.sidebar.button("Cerrar sesión"):
    st.session_state.login = False; st.session_state.rol = None; st.session_state.usuario = None; st.rerun()

if ES_CONSULTA:
    tab2, = st.tabs(["Honorarios Médicos"])
    tab1 = tab3 = tab4 = tab5 = tab6 = tab7 = None
else:
    tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs(["Directorio Médico", "Honorarios Médicos", "Sin Médico Asignado", "Importar Archivos", "Actualizar Estados por Excel", "Gestión", "Verificación - Mes/Año"])

if not ES_CONSULTA:
    with tab1:
        st.header("Directorio Médico")
        st.info("Nombres ya unificados: sin tildes, sin duplicados por escritura diferente, aunque venga al revés o combinado.")
        if len(df) > 0 and "NOMBRE DEL MEDICO" in df.columns:
            d = df[["NOMBRE DEL MEDICO","ESPECIALIDAD"]].drop_duplicates().sort_values("NOMBRE DEL MEDICO")
            d_group = d.groupby("NOMBRE DEL MEDICO")["ESPECIALIDAD"].apply(lambda x: " / ".join(sorted([str(v) for v in x.dropna().unique() if str(v).strip() not in ["", "nan"]]))).reset_index()
            st.dataframe(d_group, use_container_width=True)
            st.write(f"Médicos unificados: {len(d_group)}")
            st.download_button("⬇️ Descargar Directorio en Excel", descargar_excel(d_group, "directorio.xlsx"), "directorio_medico.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        else:
            st.info("Sin datos.")

with tab2:
    st.header("Honorarios Médicos")
    if ES_CONSULTA:
        st.info("Busca por médico y descarga el informe.")
    if len(df) == 0:
        st.info("Sin registros. Importa en FORMATO FINAL.")
    else:
        st.subheader("🔍 Buscar Médico")
        buscar_medico = st.text_input("Escribe parte del nombre del médico", placeholder="Ej: GARCIA LOPEZ MARIO, MARIO GARCIA, GARCIA, GIOVANNY...")
        c1, c2, c3, c4 = st.columns(4)
        lista_medicos = ["TODOS"] + sorted(df["NOMBRE DEL MEDICO"].dropna().unique().tolist()) if "NOMBRE DEL MEDICO" in df.columns else ["TODOS"]
        medico_sel = c1.selectbox("O elige de la lista (ya unificado)", lista_medicos)
        lista_estados = ["TODOS"] + sorted(df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"].dropna().unique().tolist()) if "ESTADO DE PAGO TRAMITE PRIMERA VEZ" in df.columns else ["TODOS"]
        estado_sel = c2.selectbox("Estado de Trámite", lista_estados)
        lista_seguros = ["TODOS"] + sorted(df["SEGURO"].dropna().unique().tolist()) if "SEGURO" in df.columns else ["TODOS"]
        seguro_sel = c3.selectbox("Seguro", lista_seguros)
        buscar = c4.text_input("Buscar Paciente / Trámite")
        c5, c6 = st.columns(2)
        estado_pago_medico_filtro = c5.selectbox("Estado de Pago al Médico", ["TODOS", "PENDIENTE", "PAGO PARCIAL", "PAGADO"])
        c6.write("")
        df_f = df.copy()
        if buscar_medico and buscar_medico.strip() != "":
            texto_buscar = quitar_tildes(buscar_medico.strip()); tokens_buscar = tokens_nombre(texto_buscar)
            def coincide_medico(nombre):
                if pd.isna(nombre): return False
                norm = quitar_tildes(str(nombre)); toks = tokens_nombre(norm)
                if tokens_buscar and all(t in toks for t in tokens_buscar): return True
                if texto_buscar in norm: return True
                return False
            df_f = df_f[df_f["NOMBRE DEL MEDICO"].apply(coincide_medico)]
            if len(df_f) > 0: st.success(f"Encontrados {len(df_f)} registros para '{buscar_medico}'. Médicos: {', '.join(sorted(df_f['NOMBRE DEL MEDICO'].unique().tolist()))}")
            else: st.warning(f"No se encontró ningún médico con '{buscar_medico}'.")
        elif medico_sel != "TODOS":
            df_f = df_f[df_f["NOMBRE DEL MEDICO"] == medico_sel]
        if estado_sel != "TODOS": df_f = df_f[df_f["ESTADO DE PAGO TRAMITE PRIMERA VEZ"] == estado_sel]
        if seguro_sel != "TODOS": df_f = df_f[df_f["SEGURO"] == seguro_sel]
        if estado_pago_medico_filtro != "TODOS": df_f = df_f[df_f["ESTADO DE PAGO AL MEDICO"] == estado_pago_medico_filtro]
        if buscar:
            df_f = df_f[df_f["NOMBRES DEL PACIENTE"].astype(str).str.contains(buscar, case=False, na=False) | df_f["N TRAMITE"].astype(str).str.contains(buscar, case=False, na=False)]
        # ===== MÉTRICAS CON BASE FACTURACIÓN =====
        df_f = agregar_columnas_num(df_f)
        valor_codigo = df_f["VALOR DE CODIGO_NUM"].sum() if "VALOR DE CODIGO_NUM" in df_f.columns else 0
        valor_fact = df_f["VALOR TOTAL A PAGAR POR FACTURACION_NUM"].sum() if "VALOR TOTAL A PAGAR POR FACTURACION_NUM" in df_f.columns else 0
        valor_pagar = df_f["VALOR TOTAL A PAGAR_NUM"].sum() if "VALOR TOTAL A PAGAR_NUM" in df_f.columns else 0
        valor_pagado = df_f["VALOR PAGADO_NUM"].sum() if "VALOR PAGADO_NUM" in df_f.columns else 0
        valor_pend = df_f["VALOR PENDIENTE_NUM"].sum() if "VALOR PENDIENTE_NUM" in df_f.columns else 0
        valor_objetado = df_f["VALOR OBJETADO_NUM"].sum() if "VALOR OBJETADO_NUM" in df_f.columns else 0
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Registros", len(df_f))
        m2.metric("Valor Código (info)", f"${valor_codigo:,.2f}")
        m3.metric("Total Facturación", f"${valor_fact:,.2f}")
        m4.metric("Total a Pagar Médico", f"${valor_pagar:,.2f}")
        m5.metric("✅ Pagado", f"${valor_pagado:,.2f}")
        st.caption(f"⏳ Pendiente: ${valor_pend:,.2f} | Valor Objetado: ${valor_objetado:,.2f} | Fórmula: Total a Pagar Médico = Facturación x %  |  Pendiente = Total a Pagar - Pagado")
        if "ESTADO DE PAGO AL MEDICO" in df_f.columns:
            st.subheader("Resumen por Estado de Pago al Médico")
            resumen_pago_med = df_f.groupby("ESTADO DE PAGO AL MEDICO").agg(Cantidad=("VALOR DE CODIGO_NUM", "size"), Valor_Facturacion=("VALOR TOTAL A PAGAR POR FACTURACION_NUM", "sum"), Total_a_Pagar=("VALOR TOTAL A PAGAR_NUM", "sum"), Pagado=("VALOR PAGADO_NUM", "sum"), Pendiente=("VALOR PENDIENTE_NUM", "sum")).reset_index()
            st.dataframe(resumen_pago_med, use_container_width=True)
        # ===== SELECCIONAR ÍTEMS Y APLICAR PAGO =====
        if not ES_CONSULTA:
            st.divider()
            st.subheader("💰 PASO 1: Selecciona los ítems que vas a pagar")
            st.info("Marca ✅ solo los ítems que vas a pagar ahora. No se aplica a todos, solo a los que marques.")
            cols_tabla = ["N TRAMITE", "NOMBRES DEL PACIENTE", "FECHA", "CODIGO PLANILLADO", "DESCRIPCION", "VALOR DE CODIGO", "VALOR TOTAL A PAGAR POR FACTURACION", "VALOR TOTAL A PAGAR", "VALOR PAGADO", "VALOR PENDIENTE", "NOMBRE DEL MEDICO", "ESTADO DE PAGO AL MEDICO"]
            cols_tabla = [c for c in cols_tabla if c in df_f.columns]
            df_editor = df_f[cols_tabla].copy(); df_editor.insert(0, "SELECCIONAR", False); df_editor["_IDX_ORIG"] = df_f.index.tolist()
            df_editado = st.data_editor(df_editor, use_container_width=True, hide_index=True, disabled=[c for c in df_editor.columns if c not in ["SELECCIONAR"]], key="editor_pagos")
            seleccionados = df_editado[df_editado["SELECCIONAR"] == True] if "SELECCIONAR" in df_editado.columns else pd.DataFrame()
            n_sel = len(seleccionados)
            if n_sel > 0:
                total_sel_fact = sum([limpiar_valor(v) for v in seleccionados["VALOR TOTAL A PAGAR POR FACTURACION"]]) if "VALOR TOTAL A PAGAR POR FACTURACION" in seleccionados.columns else 0
                st.success(f"Has seleccionado **{n_sel} ítems** - Facturación seleccionada: **${total_sel_fact:,.2f}**")
            else:
                st.warning("No has seleccionado ningún ítem todavía. Marca ✅ los que vas a pagar.")
            st.subheader("💰 PASO 2: ¿Qué vas a hacer con los seleccionados?")
            col_pct, col_pago, col_btn = st.columns(3)
            with col_pct:
                pct_nuevo = st.number_input("% a Pagar sobre VALOR TOTAL A PAGAR POR FACTURACIÓN", min_value=0.0, max_value=100.0, value=70.0, step=5.0, help="Ej: Facturación $100 x 70% = $70 al médico.")
                bc1, bc2, bc3, bc4 = st.columns(4)
                if bc1.button("20%"): st.session_state.pct_temp = 20.0
                if bc2.button("50%"): st.session_state.pct_temp = 50.0
                if bc3.button("80%"): st.session_state.pct_temp = 80.0
                if bc4.button("100%"): st.session_state.pct_temp = 100.0
                if "pct_temp" in st.session_state: pct_nuevo = st.session_state.pct_temp
            with col_pago:
                tipo_pago = st.radio("¿Cuánto le pagas a esos seleccionados?", ["Pagar TODO lo que falta (quedan en PAGADO)", "Pagar solo UNA PARTE (quedan en PAGO PARCIAL)", "Volver a PENDIENTE (pagado = $0)"])
                monto_parcial = 0.0
                if "UNA PARTE" in tipo_pago:
                    monto_parcial = st.number_input("Monto que pagaste en total por esos seleccionados ($)", min_value=0.0, value=0.0, step=100.0)
            with col_btn:
                st.write("Vista previa - SOBRE FACTURACIÓN:")
                if n_sel > 0:
                    ej_fact = limpiar_valor(seleccionados.iloc[0]["VALOR TOTAL A PAGAR POR FACTURACION"]) if "VALOR TOTAL A PAGAR POR FACTURACION" in seleccionados.columns else 0
                    ej_total = ej_fact * pct_nuevo / 100
                    st.write(f"Ej: Facturación ${ej_fact:,.2f} x {pct_nuevo}% = **${ej_total:,.2f}** a pagar")
                    if "Pagar TODO" in tipo_pago: st.write(f"→ Pagado = ${ej_total:,.2f} | Pendiente = $0.00 | Estado = **PAGADO**")
                    elif "UNA PARTE" in tipo_pago: st.write(f"→ Pagado = parte de ${monto_parcial:,.2f} | Pendiente = Total - Pagado | Estado = **PAGO PARCIAL**")
                    else: st.write(f"→ Pagado = $0.00 | Pendiente = ${ej_total:,.2f} | Estado = **PENDIENTE**")
                if st.button("✅ APLICAR PAGO A LOS SELECCIONADOS", type="primary"):
                    if n_sel == 0: st.warning("Primero marca ✅ los ítems en la tabla.")
                    else:
                        idxs = seleccionados["_IDX_ORIG"].tolist()
                        valores_sel = {}
                        total_a_pagar_sel = 0
                        for i in idxs:
                            base_fact = 0.0
                            if "VALOR TOTAL A PAGAR POR FACTURACION_NUM" in df.columns and pd.notna(df.at[i, "VALOR TOTAL A PAGAR POR FACTURACION_NUM"]):
                                base_fact = float(df.at[i, "VALOR TOTAL A PAGAR POR FACTURACION_NUM"])
                            elif "VALOR TOTAL A PAGAR POR FACTURACION" in df.columns:
                                base_fact = limpiar_valor(df.at[i, "VALOR TOTAL A PAGAR POR FACTURACION"])
                            nuevo_total = round(base_fact * pct_nuevo / 100, 2)
                            valores_sel[i] = nuevo_total; total_a_pagar_sel += nuevo_total
                        for i in idxs:
                            nuevo_total = valores_sel[i]
                            df.at[i, "% A PAGAR"] = pct_nuevo
                            df.at[i, "VALOR TOTAL A PAGAR"] = nuevo_total
                            if "Pagar TODO" in tipo_pago:
                                df.at[i, "VALOR PAGADO"] = nuevo_total; df.at[i, "VALOR PENDIENTE"] = 0.0; df.at[i, "ESTADO DE PAGO AL MEDICO"] = "PAGADO"
                            elif "UNA PARTE" in tipo_pago:
                                pagado_i = round(monto_parcial * nuevo_total / total_a_pagar_sel, 2) if total_a_pagar_sel > 0 else 0.0
                                pagado_i = min(pagado_i, nuevo_total)
                                df.at[i, "VALOR PAGADO"] = pagado_i; df.at[i, "VALOR PENDIENTE"] = round(nuevo_total - pagado_i, 2)
                                df.at[i, "ESTADO DE PAGO AL MEDICO"] = "PAGO PARCIAL" if 0 < pagado_i < nuevo_total else ("PAGADO" if pagado_i >= nuevo_total else "PENDIENTE")
                            else:
                                df.at[i, "VALOR PAGADO"] = 0.0; df.at[i, "VALOR PENDIENTE"] = nuevo_total; df.at[i, "ESTADO DE PAGO AL MEDICO"] = "PENDIENTE"
                        df = agregar_columnas_num(df); st.session_state.df = df; guardar_datos(df)
                        st.success(f"Listo ✅ Aplicado {pct_nuevo}% SOBRE FACTURACIÓN a {n_sel} ítems. Ya quedó guardado Pagado y Pendiente.")
                        st.rerun()
            st.divider()
        else:
            cols_mostrar = [c for c in df_f.columns if not c.endswith("_NUM")]
            st.dataframe(df_f[cols_mostrar], use_container_width=True)
        if len(df_f) > 0:
            nombre_archivo = f"honorarios_{medico_sel.replace(' ','_') if medico_sel!='TODOS' else 'todos'}.xlsx"
            st.download_button(f"⬇️ DESCARGAR INFORME EN EXCEL - {medico_sel}", descargar_informe_medico(df_f), nombre_archivo, mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")
            st.caption("El Excel trae: Facturación, % a Pagar, Total a Pagar Médico, Pagado, Pendiente y Estado.")
        else:
            st.warning("No hay registros con ese filtro.")

if not ES_CONSULTA:
    with tab3:
        st.header("Sin Médico Asignado")
        if len(df) > 0:
            sin = df[df["NOMBRE DEL MEDICO"].isna() | (df["NOMBRE DEL MEDICO"].astype(str).str.strip() == "") | (df["NOMBRE DEL MEDICO"].astype(str) == "nan")]
            st.write(f"Registros sin médico: {len(sin)}")
            cols_sin = [c for c in sin.columns if not c.endswith("_NUM")]
            st.dataframe(sin[cols_sin], use_container_width=True)
            if len(sin) > 0: st.download_button("⬇️ Descargar Sin Médico en Excel", descargar_excel(sin[cols_sin], "sin_medico.xlsx"), "sin_medico.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        else: st.info("Sin datos.")
    with tab4:
        st.header("Importar Archivos - FORMATO FINAL")
        st.info("Lee SIEMPRE la hoja FORMATO FINAL. Desarma CIRUJANO | ANESTESIOLOGO, unifica nombres y si el registro ya existe, solo ACTUALIZA, NO duplica.")
        uploaded = st.file_uploader("Sube tu Excel", type=["xlsx","xls"], key="imp")
        if uploaded is not None:
            try:
                xls = pd.ExcelFile(uploaded)
                hoja = "FORMATO FINAL  "
                if hoja not in xls.sheet_names: hoja = [s for s in xls.sheet_names if "FORMATO" in s.upper()][0]
                st.write(f"Hoja que se usará: **{hoja}**")
                df_new = pd.read_excel(uploaded, sheet_name=hoja)
            except Exception as e:
                st.error(f"No se encontró FORMATO FINAL: {e}"); st.stop()
            df_new.columns = [str(c).strip().upper() for c in df_new.columns]
            st.write(f"Filas en bruto: {len(df_new)}")
            df_new = df_new[df_new["NOMBRES DEL PACIENTE"].notna() & (df_new["NOMBRES DEL PACIENTE"].astype(str).str.strip() != "") & (df_new["NOMBRES DEL PACIENTE"].astype(str).str.strip().str.upper() != "NAN")]
            df_new = expandir_medicos_combinados(df_new); df_new = unificar_medicos(df_new); df_new = agregar_columnas_num(df_new)
            st.write(f"Filas con paciente real (después de desarmar combinados): {len(df_new)}")
            if len(df_new) > 0:
                n_garcia = (df_new["NOMBRE DEL MEDICO"].astype(str).str.contains("GARCIA LOPEZ MARIO", case=False, na=False)).sum()
                st.write(f"Registros de GARCIA LOPEZ MARIO encontrados: **{n_garcia}**")
            df_new["LLAVE"] = (df_new["NOMBRES DEL PACIENTE"].astype(str).str.strip().str.upper() + "|" + df_new["FECHA"].astype(str).str.strip() + "|" + df_new["CODIGO PLANILLADO"].astype(str).str.strip() + "|" + df_new["NOMBRE DEL MEDICO"].astype(str).str.strip().str.upper() + "|" + df_new["VALOR DE CODIGO"].astype(str).str.strip())
            antes = len(df_new); df_new = df_new.drop_duplicates(subset=["LLAVE"], keep="first")
            st.write(f"Duplicados dentro del archivo eliminados: {antes - len(df_new)}")
            st.write(f"Listos para cargar/actualizar: **{len(df_new)}**")
            st.dataframe(df_new.head())
            if st.button("✅ CARGAR / ACTUALIZAR - SIN DUPLICAR", type="primary"):
                if len(df) == 0: df_final = df_new; nuevos, actualizados = len(df_new), 0
                else:
                    df_ex = df.copy(); df_ex.columns = [str(c).strip().upper() for c in df_ex.columns]
                    if "LLAVE" not in df_ex.columns: df_ex["LLAVE"] = (df_ex["NOMBRES DEL PACIENTE"].astype(str).str.strip().str.upper() + "|" + df_ex["FECHA"].astype(str).str.strip() + "|" + df_ex["CODIGO PLANILLADO"].astype(str).str.strip() + "|" + df_ex["NOMBRE DEL MEDICO"].astype(str).str.strip().str.upper() + "|" + df_ex["VALOR DE CODIGO"].astype(str).str.strip())
                    llaves = set(df_ex["LLAVE"].tolist()); es_nuevo = ~df_new["LLAVE"].isin(llaves); df_nuevos = df_new[es_nuevo]; df_act = df_new[~es_nuevo]
                    if len(df_act) > 0:
                        df_ex = df_ex.set_index("LLAVE"); df_act_i = df_act.set_index("LLAVE")
                        for col in df_act_i.columns:
                            if col in df_ex.columns: df_ex.loc[df_act_i.index, col] = df_act_i[col]
                        df_ex = df_ex.reset_index()
                    df_final = pd.concat([df_ex, df_nuevos], ignore_index=True); nuevos, actualizados = len(df_nuevos), len(df_act)
                df_final = expandir_medicos_combinados(df_final); df_final = unificar_medicos(df_final); df_final = agregar_columnas_num(df_final)
                st.session_state.df = df_final; guardar_datos(df_final)
                st.success(f"Listo ✅ Nuevos: {nuevos} | Actualizados: {actualizados} | Total: {len(df_final)} | Médicos: {df_final['NOMBRE DEL MEDICO'].nunique() if len(df_final)>0 else 0}"); st.rerun()
    with tab5:
        st.header("Actualizar Estados por Excel")
        st.info("Sube Excel con N TRAMITE + ESTADO. Solo actualiza, no duplica.")
        up2 = st.file_uploader("Excel de estados", type=["xlsx","csv"], key="est")
        if up2 is not None:
            try:
                df_est = pd.read_excel(up2) if up2.name.endswith("xlsx") else pd.read_csv(up2)
                df_est.columns = [str(c).strip().upper() for c in df_est.columns]; st.dataframe(df_est.head())
                if st.button("Actualizar estados"):
                    if len(df) > 0:
                        col_estado = [c for c in df_est.columns if "ESTADO" in c]
                        if col_estado and "N TRAMITE" in df_est.columns and "N TRAMITE" in df.columns:
                            mapa = dict(zip(df_est["N TRAMITE"].astype(str), df_est[col_estado[0]].astype(str)))
                            df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"] = df["N TRAMITE"].astype(str).map(mapa).fillna(df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"])
                            st.session_state.df = df; guardar_datos(df); st.success("Estados actualizados por N TRAMITE"); st.rerun()
                        else: st.error("Necesito columnas N TRAMITE y ESTADO DE PAGO en tu Excel de estados")
            except Exception as e: st.error(str(e))
    with tab6:
        st.header("Consolidado Médico")
        st.info("Listado general por médico, ya unificado. Si un médico venía como GARCIA LOPEZ MARIO y MARIO GARCIA, aquí sale solo 1 vez, con todo sumado. Base: VALOR TOTAL A PAGAR POR FACTURACIÓN.")
        df_g = agregar_columnas_num(df.copy())
        if len(df_g) > 0: df_g = unificar_medicos(df_g); df_g = agregar_columnas_num(df_g)
        med_n = df_g["NOMBRE DEL MEDICO"].nunique() if len(df_g) > 0 and "NOMBRE DEL MEDICO" in df_g.columns else 0
        st.write(f"Total registros: **{len(df_g)}** | Médicos unificados en Consolidado: **{med_n}**")
        buscar_consol = st.text_input("🔍 Buscar médico en el Consolidado", placeholder="Ej: GARCIA, MARIO, SOLIS...")
        st.divider()
        if len(df_g) > 0:
            st.subheader("Consolidado Médico - Todos los médicos unificados")
            if "VALOR TOTAL A PAGAR_NUM" in df_g.columns:
                consolidado = df_g.groupby("NOMBRE DEL MEDICO").agg(Registros=("NOMBRES DEL PACIENTE", "count"), Pacientes_Distintos=("NOMBRES DEL PACIENTE", "nunique"), Valor_Codigo=("VALOR DE CODIGO_NUM", "sum"), Valor_Facturacion=("VALOR TOTAL A PAGAR POR FACTURACION_NUM", "sum"), Valor_Objetado=("VALOR OBJETADO_NUM", "sum"), Total_a_Pagar_Medico=("VALOR TOTAL A PAGAR_NUM", "sum"), Pagado=("VALOR PAGADO_NUM", "sum"), Pendiente=("VALOR PENDIENTE_NUM", "sum")).reset_index()
                consolidado["%_Pagado"] = (consolidado["Pagado"] / consolidado["Total_a_Pagar_Medico"].replace(0, 1) * 100).round(1)
                def estado_medico(row):
                    if row["Total_a_Pagar_Medico"] == 0: return "SIN VALOR"
                    if row["Pendiente"] == 0 and row["Pagado"] > 0: return "PAGADO"
                    if row["Pagado"] == 0: return "PENDIENTE"
                    return "PAGO PARCIAL"
                consolidado["Estado_Pago_Medico"] = consolidado.apply(estado_medico, axis=1)
                consolidado = consolidado.sort_values("Pendiente", ascending=False)
                total_row = pd.DataFrame([{"NOMBRE DEL MEDICO": "TOTAL GENERAL - TODOS LOS MÉDICOS", "Registros": consolidado["Registros"].sum(), "Pacientes_Distintos": consolidado["Pacientes_Distintos"].sum(), "Valor_Codigo": consolidado["Valor_Codigo"].sum(), "Valor_Facturacion": consolidado["Valor_Facturacion"].sum(), "Valor_Objetado": consolidado["Valor_Objetado"].sum(), "Total_a_Pagar_Medico": consolidado["Total_a_Pagar_Medico"].sum(), "Pagado": consolidado["Pagado"].sum(), "Pendiente": consolidado["Pendiente"].sum(), "%_Pagado": round(consolidado["Pagado"].sum() / consolidado["Total_a_Pagar_Medico"].sum() * 100, 1) if consolidado["Total_a_Pagar_Medico"].sum() != 0 else 0, "Estado_Pago_Medico": ""}])
                consolidado_mostrar = pd.concat([consolidado, total_row], ignore_index=True)
            else:
                consolidado_mostrar = df_g.groupby("NOMBRE DEL MEDICO").size().reset_index(name="Registros")
            if buscar_consol and buscar_consol.strip() != "":
                texto = quitar_tildes(buscar_consol.strip()); toks = tokens_nombre(texto)
                def coincide_consol(nombre):
                    if nombre == "TOTAL GENERAL - TODOS LOS MÉDICOS": return True
                    norm = quitar_tildes(str(nombre)); toks_med = tokens_nombre(norm)
                    if toks and all(t in toks_med for t in toks): return True
                    if texto in norm: return True
                    return False
                consolidado_mostrar = consolidado_mostrar[consolidado_mostrar["NOMBRE DEL MEDICO"].apply(coincide_consol)]
                st.success(f"Encontrados {len(consolidado_mostrar)} médicos para '{buscar_consol}'")
            if len(consolidado_mostrar) > 0 and "Total_a_Pagar_Medico" in consolidado_mostrar.columns:
                df_met = consolidado_mostrar[consolidado_mostrar["NOMBRE DEL MEDICO"] != "TOTAL GENERAL - TODOS LOS MÉDICOS"]
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Médicos en Consolidado", len(df_met)); m2.metric("Total Facturación", f"${df_met['Valor_Facturacion'].sum():,.2f}"); m3.metric("Total a Pagar Médico", f"${df_met['Total_a_Pagar_Medico'].sum():,.2f}"); m4.metric("⏳ Pendiente", f"${df_met['Pendiente'].sum():,.2f}")
            st.dataframe(consolidado_mostrar, use_container_width=True)
            st.download_button("⬇️ Descargar CONSOLIDADO MÉDICO en Excel", descargar_excel(consolidado_mostrar, "consolidado.xlsx"), "consolidado_medico.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")
            st.caption("Consolidado Médico: 1 fila por médico unificado, con Facturación, Total a Pagar Médico, Pagado, Pendiente y Estado.")
            st.divider()
            st.subheader("Resumen por Estado de Pago al Médico")
            resumen_estado_pago = df_g.groupby("ESTADO DE PAGO AL MEDICO").agg(Registros=("NOMBRES DEL PACIENTE","count"), Total_a_Pagar=("VALOR TOTAL A PAGAR_NUM", "sum"), Pagado=("VALOR PAGADO_NUM", "sum"), Pendiente=("VALOR PENDIENTE_NUM", "sum")).reset_index()
            st.dataframe(resumen_estado_pago, use_container_width=True)
        else: st.info("Sin datos.")
        st.divider()
        if st.button("🗑️ Borrar TODOS los honorarios y empezar de cero"):
            st.session_state.df = pd.DataFrame()
            if os.path.exists(ARCHIVO): os.remove(ARCHIVO)
            st.success("Borrado todo. Total: 0"); st.rerun()
    with tab7:
        st.header("Verificación - Mes/Año")
        if len(df) == 0: st.info("Sin datos.")
        else:
            mes = st.selectbox("Mes y Año", ["TODOS"] + sorted(df["MES Y AÑO"].dropna().unique().tolist()) if "MES Y AÑO" in df.columns else ["TODOS"])
            df_v = df if mes == "TODOS" else df[df["MES Y AÑO"] == mes]
            st.write(f"Registros: {len(df_v)}")
            cols_v = [c for c in df_v.columns if not c.endswith("_NUM")]
            st.dataframe(df_v[cols_v], use_container_width=True)
            if len(df_v) > 0: st.download_button(f"⬇️ Descargar Verificación {mes} en Excel", descargar_excel(df_v[cols_v], "verif.xlsx"), f"verificacion_{mes}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")
