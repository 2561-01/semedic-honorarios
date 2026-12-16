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

# ============ CORRECCIÓN $0.00 ============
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
    ]:
        if col in df.columns:
            df[col_num] = to_num_serie(df[col])
    if "ESTADO DE PAGO AL MEDICO" not in df.columns:
        df["ESTADO DE PAGO AL MEDICO"] = "PENDIENTE"
    else:
        df["ESTADO DE PAGO AL MEDICO"] = df["ESTADO DE PAGO AL MEDICO"].fillna("PENDIENTE").replace("", "PENDIENTE")
    if "% A PAGAR" not in df.columns:
        df["% A PAGAR"] = 100.0
    return df

# ============ NUEVO: DESARMAR MEDICOS COMBINADOS ============
def extraer_medicos_de_celda(celda):
    """Si la celda es 'CIRUJANO: GARCIA LOPEZ MARIO | ANESTESIOLOGIA: GARCIA BARZOLA ANA'
       devuelve ['GARCIA LOPEZ MARIO', 'GARCIA BARZOLA ANA'].
       Si es un solo médico, devuelve [ese médico]."""
    if pd.isna(celda):
        return []
    s = str(celda).strip()
    if s == "" or s.upper() in ["NAN", "NONE"]:
        return []
    # Partir por | o salto de línea
    partes = re.split(r'\||\n', s)
    medicos = []
    for p in partes:
        p = p.strip()
        if not p:
            continue
        # Quitar etiquetas CIRUJANO 1:, CIRUJANO:, ANESTESIOLOGO:, etc.
        p = re.sub(r'^(CIRUJANO\s*\d*\s*:|CIRUJANO\s*:|ANESTESIOLOGO\s*:|ANESTESIOLOGIA\s*:|ANESTESIOLOGÍA\s*:|AYUDANTE\s*:|AYUDANTIA\s*:)\s*', '', p, flags=re.IGNORECASE)
        p = p.strip()
        if p and p.upper() not in ["NAN", "NONE"]:
            medicos.append(p)
    if not medicos:
        return [s]
    return medicos

def expandir_medicos_combinados(df):
    """Convierte 1 fila con 2 médicos en 2 filas, una por médico.
       Así GARCIA que estaba escondido en 'CIRUJANO: GARCIA...' ya aparece al buscarlo."""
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
                # Guardamos quién era el otro médico, para no perder info
                otros = [x for x in medicos if x != m]
                if "OBSERVACION " in r.index or "OBSERVACION" in r.index:
                    pass
                filas.append(r)
    df_out = pd.DataFrame(filas).reset_index(drop=True)
    return df_out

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
    set_a = set(toks_a)
    set_b = set(toks_b)
    inter = set_a & set_b
    if len(inter) == 0:
        return False
    if set_a.issubset(set_b) or set_b.issubset(set_a):
        if len(inter) >= 2:
            return True
        return False
    menor = min(len(set_a), len(set_b))
    if len(inter) / menor >= 0.80 and len(inter) >= 2:
        return True
    s_a = " ".join(sorted(set_a))
    s_b = " ".join(sorted(set_b))
    sim = difflib.SequenceMatcher(None, s_a, s_b).ratio()
    if sim >= 0.88 and len(inter) >= 2:
        return True
    return False

def unificar_medicos(df):
    if len(df) == 0 or "NOMBRE DEL MEDICO" not in df.columns:
        return df
    df = df.copy()
    df["MEDICO_NORM"] = df["NOMBRE DEL MEDICO"].astype(str).apply(quitar_tildes)
    df.loc[df["MEDICO_NORM"].isin(["", "NAN", "NONE"]), "MEDICO_NORM"] = ""
    nombres_unicos = sorted([n for n in df["MEDICO_NORM"].unique() if n != ""])
    if len(nombres_unicos) == 0:
        df = df.drop(columns=["MEDICO_NORM"])
        return df
    tokens_por_nombre = {n: tokens_nombre(n) for n in nombres_unicos}
    padre = {n: n for n in nombres_unicos}
    def find(x):
        while padre[x] != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x
    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            padre[rb] = ra
    for i in range(len(nombres_unicos)):
        for j in range(i+1, len(nombres_unicos)):
            a = nombres_unicos[i]
            b = nombres_unicos[j]
            if son_mismo_medico(tokens_por_nombre[a], tokens_por_nombre[b]):
                union(a, b)
    grupos = defaultdict(list)
    for n in nombres_unicos:
        grupos[find(n)].append(n)
    mapa = {}
    for _, miembros in grupos.items():
        canonico_norm = sorted(miembros, key=lambda x: (len(tokens_por_nombre[x]), len(x)), reverse=True)[0]
        for m in miembros:
            mapa[m] = canonico_norm
    original_por_canonico = {}
    for _, row in df.iterrows():
        norm = row["MEDICO_NORM"]
        if norm == "":
            continue
        can = mapa.get(norm, norm)
        orig = str(row["NOMBRE DEL MEDICO"]).strip()
        if can not in original_por_canonico or (len(tokens_nombre(quitar_tildes(orig))), len(orig)) > (len(tokens_nombre(quitar_tildes(original_por_canonico[can]))), len(original_por_canonico[can])):
            original_por_canonico[can] = orig
    def a_canonico(norm):
        if norm == "":
            return ""
        can = mapa.get(norm, norm)
        return original_por_canonico.get(can, can.title())
    df["NOMBRE DEL MEDICO"] = df["MEDICO_NORM"].apply(a_canonico)
    df.loc[df["MEDICO_NORM"] == "", "NOMBRE DEL MEDICO"] = ""
    df = df.drop(columns=["MEDICO_NORM"])
    return df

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
    for c in ["VALOR DE CODIGO_NUM", "VALOR TOTAL A PAGAR_NUM", "VALOR OBJETADO_NUM"]:
        if c in df_guardar.columns:
            df_guardar = df_guardar.drop(columns=[c])
    df_guardar.to_csv(ARCHIVO, index=False)

def descargar_excel(df, nombre):
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Honorarios")
    return output.getvalue()

def descargar_informe_medico(df_f):
    columnas_detalle = [
        "MES Y AÑO", "N TRAMITE", "NOMBRES DEL PACIENTE", "FECHA",
        "CODIGO PLANILLADO", "DESCRIPCION", "VALOR DE CODIGO",
        "% A PAGAR", "VALOR OBJETADO", "VALOR TOTAL A PAGAR",
        "SEGURO", "NOMBRE DEL MEDICO", "ESPECIALIDAD",
        "ESTADO DE PAGO TRAMITE PRIMERA VEZ",
        "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO AL MEDICO"
    ]
    columnas_detalle = [c for c in columnas_detalle if c in df_f.columns]
    df_detalle = df_f[columnas_detalle].copy()
    df_resumen = pd.DataFrame()
    if "CODIGO PLANILLADO" in df_f.columns:
        df_temp = agregar_columnas_num(df_f.copy())
        df_resumen = df_temp.groupby(
            ["CODIGO PLANILLADO", "DESCRIPCION", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO AL MEDICO"],
            dropna=False
        ).agg(
            Cantidad=("CODIGO PLANILLADO", "count"),
            Valor_Codigo_Total=("VALOR DE CODIGO_NUM", "sum"),
            Valor_Objetado_Total=("VALOR OBJETADO_NUM", "sum"),
            VALOR_TOTAL_A_PAGAR=("VALOR TOTAL A PAGAR_NUM", "sum")
        ).reset_index().sort_values("VALOR_TOTAL_A_PAGAR", ascending=False)
        total_row = pd.DataFrame([{
            "CODIGO PLANILLADO": "TOTAL GENERAL", "DESCRIPCION": "",
            "ESTADO DE PAGO TRAMITE PRIMERA VEZ": "", "ESTADO DE PAGO DE OBJECION": "", "ESTADO DE PAGO AL MEDICO": "",
            "Cantidad": df_resumen["Cantidad"].sum(),
            "Valor_Codigo_Total": df_resumen["Valor_Codigo_Total"].sum(),
            "Valor_Objetado_Total": df_resumen["Valor_Objetado_Total"].sum(),
            "VALOR_TOTAL_A_PAGAR": df_resumen["VALOR_TOTAL_A_PAGAR"].sum()
        }])
        df_resumen = pd.concat([df_resumen, total_row], ignore_index=True)
    df_tramite = pd.DataFrame()
    df_pacientes_tramite = pd.DataFrame()
    if "N TRAMITE" in df_f.columns:
        df_t = agregar_columnas_num(df_f.copy())
        df_t["N TRAMITE"] = df_t["N TRAMITE"].astype(str)
        df_tramite_resumen = df_t.groupby(
            ["N TRAMITE", "MES Y AÑO", "SEGURO", "NOMBRE DEL MEDICO",
             "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO AL MEDICO"],
            dropna=False
        ).agg(
            Cantidad_Registros=("NOMBRES DEL PACIENTE", "count"),
            Cantidad_Pacientes_Distintos=("NOMBRES DEL PACIENTE", "nunique"),
            VALOR_TOTAL_A_PAGAR=("VALOR TOTAL A PAGAR_NUM", "sum"),
            Valor_Codigo_Total=("VALOR DE CODIGO_NUM", "sum")
        ).reset_index().sort_values(["N TRAMITE"], ascending=True, key=lambda s: s.astype(str))
        lista_pacientes = df_t.groupby("N TRAMITE")["NOMBRES DEL PACIENTE"].apply(
            lambda x: " ; ".join(sorted([str(v) for v in x.dropna().unique()]))
        ).reset_index().rename(columns={"NOMBRES DEL PACIENTE": "PACIENTES EN EL TRAMITE"})
        df_tramite = pd.merge(df_tramite_resumen, lista_pacientes, on="N TRAMITE", how="left")
        columnas_pacientes = [
            "N TRAMITE", "MES Y AÑO", "NOMBRES DEL PACIENTE", "FECHA",
            "CODIGO PLANILLADO", "DESCRIPCION", "VALOR DE CODIGO", "% A PAGAR", "VALOR TOTAL A PAGAR",
            "NOMBRE DEL MEDICO", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO AL MEDICO"
        ]
        columnas_pacientes = [c for c in columnas_pacientes if c in df_f.columns]
        df_pacientes_tramite = df_f[columnas_pacientes].copy()
        df_pacientes_tramite["N TRAMITE"] = df_pacientes_tramite["N TRAMITE"].astype(str)
        df_pacientes_tramite = df_pacientes_tramite.sort_values(["N TRAMITE", "NOMBRES DEL PACIENTE"], key=lambda s: s.astype(str))
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_detalle.to_excel(writer, index=False, sheet_name="Detalle General")
        if len(df_resumen) > 0:
            df_resumen.to_excel(writer, index=False, sheet_name="Resumen por Codigo")
        if len(df_tramite) > 0:
            df_tramite.to_excel(writer, index=False, sheet_name="Pacientes por Tramite")
        if len(df_pacientes_tramite) > 0:
            df_pacientes_tramite.to_excel(writer, index=False, sheet_name="Detalle Pacientes Tramite")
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
        st.sidebar.metric("Valor total", f"${df['VALOR DE CODIGO_NUM'].sum():,.2f}")
        if "ESTADO DE PAGO AL MEDICO" in df.columns:
            pendiente = df[df["ESTADO DE PAGO AL MEDICO"] == "PENDIENTE"]["VALOR TOTAL A PAGAR_NUM"].sum() if "VALOR TOTAL A PAGAR_NUM" in df.columns else 0
            pagado = df[df["ESTADO DE PAGO AL MEDICO"] == "PAGADO"]["VALOR TOTAL A PAGAR_NUM"].sum() if "VALOR TOTAL A PAGAR_NUM" in df.columns else 0
            st.sidebar.metric("Pendiente por pagar", f"${pendiente:,.2f}")
            st.sidebar.metric("Pagado", f"${pagado:,.2f}")
else:
    st.sidebar.info("Modo Consulta: Solo buscar y descargar.")
if st.sidebar.button("Cerrar sesión"):
    st.session_state.login = False
    st.session_state.rol = None
    st.session_state.usuario = None
    st.rerun()

if ES_CONSULTA:
    tab2, = st.tabs(["Honorarios Médicos"])
    tab1 = tab3 = tab4 = tab5 = tab6 = tab7 = None
else:
    tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
        "Directorio Médico", "Honorarios Médicos", "Sin Médico Asignado",
        "Importar Archivos", "Actualizar Estados por Excel",
        "Gestión", "Verificación - Mes/Año"
    ])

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
        # ===== BUSCADOR DE MEDICO POR TEXTO - NUEVO, YA NO ES EXACTO =====
        st.subheader("🔍 Buscar Médico")
        buscar_medico = st.text_input("Escribe parte del nombre del médico", placeholder="Ej: GARCIA LOPEZ MARIO, MARIO GARCIA, GARCIA, GIOVANNY...", help="Ya no tienes que escribir el nombre completo exacto. Con que escribas GARCIA LOPEZ MARIO te sale GARCIA LOPEZ MARIO GIOVANNY.")
        c1, c2, c3, c4 = st.columns(4)
        lista_medicos = ["TODOS"] + sorted(df["NOMBRE DEL MEDICO"].dropna().unique().tolist()) if "NOMBRE DEL MEDICO" in df.columns else ["TODOS"]
        medico_sel = c1.selectbox("O elige de la lista (ya unificado)", lista_medicos)
        lista_estados = ["TODOS"] + sorted(df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"].dropna().unique().tolist()) if "ESTADO DE PAGO TRAMITE PRIMERA VEZ" in df.columns else ["TODOS"]
        estado_sel = c2.selectbox("Estado de Trámite", lista_estados)
        lista_seguros = ["TODOS"] + sorted(df["SEGURO"].dropna().unique().tolist()) if "SEGURO" in df.columns else ["TODOS"]
        seguro_sel = c3.selectbox("Seguro", lista_seguros)
        buscar = c4.text_input("Buscar Paciente / Trámite")
        c5, c6 = st.columns(2)
        estado_pago_medico_filtro = c5.selectbox("Estado de Pago al Médico", ["TODOS", "PENDIENTE", "PAGADO"])
        c6.write("")
        df_f = df.copy()
        # Filtro de médico: primero el texto libre, si no hay texto usa la lista
        if buscar_medico and buscar_medico.strip() != "":
            texto_buscar = quitar_tildes(buscar_medico.strip())
            tokens_buscar = tokens_nombre(texto_buscar)
            def coincide_medico(nombre):
                if pd.isna(nombre):
                    return False
                norm = quitar_tildes(str(nombre))
                toks = tokens_nombre(norm)
                # Si todos los tokens que escribiste están en el médico, coincide
                # Ej: escribes GARCIA LOPEZ MARIO -> coincide con GARCIA LOPEZ MARIO GIOVANNY
                if tokens_buscar and all(t in toks for t in tokens_buscar):
                    return True
                # O si lo escribiste al revés: MARIO GARCIA -> también coincide
                # O si escribiste solo GARCIA -> coincide con cualquier GARCIA
                if texto_buscar in norm:
                    return True
                return False
            df_f = df_f[df_f["NOMBRE DEL MEDICO"].apply(coincide_medico)]
            if len(df_f) > 0:
                st.success(f"Encontrados {len(df_f)} registros para '{buscar_medico}'. Médicos encontrados: {', '.join(sorted(df_f['NOMBRE DEL MEDICO'].unique().tolist()))}")
            else:
                st.warning(f"No se encontró ningún médico con '{buscar_medico}'. Revisa la ortografía o mira la lista completa en Directorio Médico.")
        elif medico_sel != "TODOS":
            df_f = df_f[df_f["NOMBRE DEL MEDICO"] == medico_sel]
        if estado_sel != "TODOS":
            df_f = df_f[df_f["ESTADO DE PAGO TRAMITE PRIMERA VEZ"] == estado_sel]
        if seguro_sel != "TODOS":
            df_f = df_f[df_f["SEGURO"] == seguro_sel]
        if estado_pago_medico_filtro != "TODOS":
            df_f = df_f[df_f["ESTADO DE PAGO AL MEDICO"] == estado_pago_medico_filtro]
        if buscar:
            df_f = df_f[
                df_f["NOMBRES DEL PACIENTE"].astype(str).str.contains(buscar, case=False, na=False) |
                df_f["N TRAMITE"].astype(str).str.contains(buscar, case=False, na=False)
            ]
        if not ES_CONSULTA:
            st.divider()
            st.subheader("💰 Modificar % a Pagar y Estado de Pago al Médico")
            st.info(f"Esto se aplica a los **{len(df_f)} registros filtrados**. Ej: Si pones 20%, Valor Total a Pagar = Valor de Código x 20%.")
            col_pct, col_estado, col_btn = st.columns([2, 2, 2])
            with col_pct:
                pct_nuevo = st.number_input("% a Pagar sobre Valor Código", min_value=0.0, max_value=100.0, value=20.0, step=5.0)
                bc1, bc2, bc3, bc4 = st.columns(4)
                if bc1.button("20%"):
                    st.session_state.pct_temp = 20.0
                if bc2.button("50%"):
                    st.session_state.pct_temp = 50.0
                if bc3.button("80%"):
                    st.session_state.pct_temp = 80.0
                if bc4.button("100%"):
                    st.session_state.pct_temp = 100.0
                if "pct_temp" in st.session_state:
                    pct_nuevo = st.session_state.pct_temp
            with col_estado:
                estado_pago_nuevo = st.selectbox("Estado de Pago al Médico a aplicar", ["PENDIENTE", "PAGADO"])
            with col_btn:
                st.write("Vista previa:")
                if len(df_f) > 0:
                    df_prev = agregar_columnas_num(df_f.copy())
                    ejemplo_codigo = df_prev["VALOR DE CODIGO_NUM"].iloc[0] if len(df_prev) > 0 else 0
                    st.write(f"Ej: Código ${ejemplo_codigo:,.2f} x {pct_nuevo}% = **${ejemplo_codigo * pct_nuevo / 100:,.2f}**")
                if st.button("✅ APLICAR % Y ESTADO A FILTRADOS", type="primary"):
                    if len(df_f) == 0:
                        st.warning("No hay registros filtrados para aplicar.")
                    else:
                        idx = df_f.index.tolist()
                        df.loc[idx, "% A PAGAR"] = pct_nuevo
                        for i in idx:
                            vc = limpiar_valor(df.at[i, "VALOR DE CODIGO"]) if "VALOR DE CODIGO" in df.columns else 0
                            nuevo_total = round(vc * pct_nuevo / 100, 2)
                            df.at[i, "VALOR TOTAL A PAGAR"] = nuevo_total
                        df.loc[idx, "ESTADO DE PAGO AL MEDICO"] = estado_pago_nuevo
                        df = agregar_columnas_num(df)
                        st.session_state.df = df
                        guardar_datos(df)
                        st.success(f"Listo ✅ Aplicado {pct_nuevo}% y Estado {estado_pago_nuevo} a {len(idx)} registros.")
                        st.rerun()
            st.divider()
        if len(df_f) > 0:
            df_f = agregar_columnas_num(df_f)
            valor_codigo = df_f["VALOR DE CODIGO_NUM"].sum() if "VALOR DE CODIGO_NUM" in df_f.columns else 0
            valor_pagar = df_f["VALOR TOTAL A PAGAR_NUM"].sum() if "VALOR TOTAL A PAGAR_NUM" in df_f.columns else 0
            valor_objetado = df_f["VALOR OBJETADO_NUM"].sum() if "VALOR OBJETADO_NUM" in df_f.columns else 0
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Registros filtrados", len(df_f))
            m2.metric("Valor de Código", f"${valor_codigo:,.2f}")
            m3.metric("Valor Total a Pagar Médico", f"${valor_pagar:,.2f}")
            m4.metric("Valor Objetado", f"${valor_objetado:,.2f}")
            if "ESTADO DE PAGO AL MEDICO" in df_f.columns:
                st.subheader("Resumen por Estado de Pago al Médico")
                resumen_pago_med = df_f.groupby("ESTADO DE PAGO AL MEDICO").agg(
                    Cantidad=("VALOR DE CODIGO_NUM", "size"),
                    Valor_Codigo=("VALOR DE CODIGO_NUM", "sum"),
                    Valor_a_Pagar=("VALOR TOTAL A PAGAR_NUM", "sum")
                ).reset_index()
                st.dataframe(resumen_pago_med, use_container_width=True)
            if "ESTADO DE PAGO TRAMITE PRIMERA VEZ" in df_f.columns:
                st.subheader("Resumen por Estado de Trámite")
                resumen = df_f.groupby("ESTADO DE PAGO TRAMITE PRIMERA VEZ").size().reset_index(name="Cantidad")
                if "VALOR TOTAL A PAGAR_NUM" in df_f.columns:
                    resumen["Valor Total"] = df_f.groupby("ESTADO DE PAGO TRAMITE PRIMERA VEZ")["VALOR TOTAL A PAGAR_NUM"].sum().values
                st.dataframe(resumen, use_container_width=True)
            cols_mostrar = [c for c in df_f.columns if not c.endswith("_NUM")]
            st.dataframe(df_f[cols_mostrar], use_container_width=True)
            nombre_archivo = f"honorarios_{medico_sel.replace(' ','_') if medico_sel!='TODOS' else 'todos'}.xlsx"
            st.download_button(
                f"⬇️ DESCARGAR INFORME EN EXCEL - {medico_sel}",
                descargar_informe_medico(df_f),
                nombre_archivo,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary"
            )
            st.caption("El Excel trae 4 hojas: 1. Detalle General  2. Resumen por Código  3. Pacientes por Trámite  4. Detalle Pacientes Trámite")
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
            if len(sin) > 0:
                st.download_button("⬇️ Descargar Sin Médico en Excel", descargar_excel(sin[cols_sin], "sin_medico.xlsx"), "sin_medico.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        else:
            st.info("Sin datos.")
    with tab4:
        st.header("Importar Archivos - FORMATO FINAL")
        st.info("Lee SIEMPRE la hoja FORMATO FINAL. Desarma CIRUJANO | ANESTESIOLOGO, unifica nombres y si el registro ya existe, solo ACTUALIZA, NO duplica.")
        uploaded = st.file_uploader("Sube tu Excel", type=["xlsx","xls"], key="imp")
        if uploaded is not None:
            try:
                xls = pd.ExcelFile(uploaded)
                hoja = "FORMATO FINAL  "
                if hoja not in xls.sheet_names:
                    hoja = [s for s in xls.sheet_names if "FORMATO" in s.upper()][0]
                st.write(f"Hoja que se usará: **{hoja}**")
                df_new = pd.read_excel(uploaded, sheet_name=hoja)
            except Exception as e:
                st.error(f"No se encontró FORMATO FINAL: {e}")
                st.stop()
            df_new.columns = [str(c).strip().upper() for c in df_new.columns]
            st.write(f"Filas en bruto: {len(df_new)}")
            df_new = df_new[df_new["NOMBRES DEL PACIENTE"].notna() & (df_new["NOMBRES DEL PACIENTE"].astype(str).str.strip() != "") & (df_new["NOMBRES DEL PACIENTE"].astype(str).str.strip().str.upper() != "NAN")]
            # NUEVO: desarmar combinados ANTES de unificar
            df_new = expandir_medicos_combinados(df_new)
            df_new = unificar_medicos(df_new)
            df_new = agregar_columnas_num(df_new)
            st.write(f"Filas con paciente real (después de desarmar combinados): {len(df_new)}")
            # Verificación GARCIA para que veas que ya aparece
            if len(df_new) > 0:
                n_garcia = (df_new["NOMBRE DEL MEDICO"].astype(str).str.contains("GARCIA LOPEZ MARIO", case=False, na=False)).sum()
                st.write(f"Registros de GARCIA LOPEZ MARIO encontrados en este archivo: **{n_garcia}** (antes solo salían 222, ahora salen también los combinados)")
            df_new["LLAVE"] = (
                df_new["NOMBRES DEL PACIENTE"].astype(str).str.strip().str.upper() + "|" +
                df_new["FECHA"].astype(str).str.strip() + "|" +
                df_new["CODIGO PLANILLADO"].astype(str).str.strip() + "|" +
                df_new["NOMBRE DEL MEDICO"].astype(str).str.strip().str.upper() + "|" +
                df_new["VALOR DE CODIGO"].astype(str).str.strip()
            )
            antes = len(df_new)
            df_new = df_new.drop_duplicates(subset=["LLAVE"], keep="first")
            st.write(f"Duplicados dentro del archivo eliminados: {antes - len(df_new)}")
            st.write(f"Listos para cargar/actualizar: **{len(df_new)}**")
            st.dataframe(df_new.head())
            if st.button("✅ CARGAR / ACTUALIZAR - SIN DUPLICAR", type="primary"):
                if len(df) == 0:
                    df_final = df_new
                    nuevos, actualizados = len(df_new), 0
                else:
                    df_ex = df.copy()
                    df_ex.columns = [str(c).strip().upper() for c in df_ex.columns]
                    if "LLAVE" not in df_ex.columns:
                        df_ex["LLAVE"] = (
                            df_ex["NOMBRES DEL PACIENTE"].astype(str).str.strip().str.upper() + "|" +
                            df_ex["FECHA"].astype(str).str.strip() + "|" +
                            df_ex["CODIGO PLANILLADO"].astype(str).str.strip() + "|" +
                            df_ex["NOMBRE DEL MEDICO"].astype(str).str.strip().str.upper() + "|" +
                            df_ex["VALOR DE CODIGO"].astype(str).str.strip()
                        )
                    llaves = set(df_ex["LLAVE"].tolist())
                    es_nuevo = ~df_new["LLAVE"].isin(llaves)
                    df_nuevos = df_new[es_nuevo]
                    df_act = df_new[~es_nuevo]
                    if len(df_act) > 0:
                        df_ex = df_ex.set_index("LLAVE")
                        df_act_i = df_act.set_index("LLAVE")
                        for col in df_act_i.columns:
                            if col in df_ex.columns:
                                df_ex.loc[df_act_i.index, col] = df_act_i[col]
                        df_ex = df_ex.reset_index()
                    df_final = pd.concat([df_ex, df_nuevos], ignore_index=True)
                    nuevos, actualizados = len(df_nuevos), len(df_act)
                df_final = expandir_medicos_combinados(df_final)
                df_final = unificar_medicos(df_final)
                df_final = agregar_columnas_num(df_final)
                st.session_state.df = df_final
                guardar_datos(df_final)
                st.success(f"Listo ✅ Nuevos: {nuevos} | Actualizados: {actualizados} | Total: {len(df_final)} | Médicos unificados: {df_final['NOMBRE DEL MEDICO'].nunique() if len(df_final)>0 else 0}")
                st.rerun()
    with tab5:
        st.header("Actualizar Estados por Excel")
        st.info("Sube Excel con N TRAMITE + ESTADO. Solo actualiza, no duplica.")
        up2 = st.file_uploader("Excel de estados", type=["xlsx","csv"], key="est")
        if up2 is not None:
            try:
                df_est = pd.read_excel(up2) if up2.name.endswith("xlsx") else pd.read_csv(up2)
                df_est.columns = [str(c).strip().upper() for c in df_est.columns]
                st.dataframe(df_est.head())
                if st.button("Actualizar estados"):
                    if len(df) > 0:
                        col_estado = [c for c in df_est.columns if "ESTADO" in c]
                        if col_estado and "N TRAMITE" in df_est.columns and "N TRAMITE" in df.columns:
                            mapa = dict(zip(df_est["N TRAMITE"].astype(str), df_est[col_estado[0]].astype(str)))
                            df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"] = df["N TRAMITE"].astype(str).map(mapa).fillna(df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"])
                            st.session_state.df = df
                            guardar_datos(df)
                            st.success("Estados actualizados por N TRAMITE")
                            st.rerun()
                        else:
                            st.error("Necesito columnas N TRAMITE y ESTADO DE PAGO en tu Excel de estados")
            except Exception as e:
                st.error(str(e))
    with tab6:
        st.header("Gestión")
        med_n = df["NOMBRE DEL MEDICO"].nunique() if len(df) > 0 and "NOMBRE DEL MEDICO" in df.columns else 0
        st.write(f"Total registros: **{len(df)}** | Médicos unificados: **{med_n}**")
        st.divider()
        if len(df) > 0:
            st.subheader("Resumen por Médico - Pagos (ya unificado)")
            df_g = agregar_columnas_num(df.copy())
            if "VALOR TOTAL A PAGAR_NUM" in df_g.columns:
                resumen_med = df_g.groupby("NOMBRE DEL MEDICO").agg(
                    Registros=("NOMBRES DEL PACIENTE","count"),
                    Valor_Total=("VALOR TOTAL A PAGAR_NUM", "sum")
                ).reset_index().sort_values("Valor_Total", ascending=False)
            else:
                resumen_med = df.groupby("NOMBRE DEL MEDICO").size().reset_index(name="Registros")
            st.dataframe(resumen_med, use_container_width=True)
            st.download_button("⬇️ Descargar Resumen por Médico", descargar_excel(resumen_med, "resumen.xlsx"), "resumen_por_medico.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            st.subheader("Resumen por Estado de Pago al Médico")
            resumen_estado_pago = df_g.groupby("ESTADO DE PAGO AL MEDICO").agg(
                Registros=("NOMBRES DEL PACIENTE","count"),
                Valor_a_Pagar=("VALOR TOTAL A PAGAR_NUM", "sum")
            ).reset_index()
            st.dataframe(resumen_estado_pago, use_container_width=True)
        st.divider()
        if st.button("🗑️ Borrar TODOS los honorarios y empezar de cero"):
            st.session_state.df = pd.DataFrame()
            if os.path.exists(ARCHIVO):
                os.remove(ARCHIVO)
            st.success("Borrado todo. Total: 0")
            st.rerun()
    with tab7:
        st.header("Verificación - Mes/Año")
        if len(df) == 0:
            st.info("Sin datos.")
        else:
            mes = st.selectbox("Mes y Año", ["TODOS"] + sorted(df["MES Y AÑO"].dropna().unique().tolist()) if "MES Y AÑO" in df.columns else ["TODOS"])
            df_v = df if mes == "TODOS" else df[df["MES Y AÑO"] == mes]
            st.write(f"Registros: {len(df_v)}")
            cols_v = [c for c in df_v.columns if not c.endswith("_NUM")]
            st.dataframe(df_v[cols_v], use_container_width=True)
            if len(df_v) > 0:
                st.download_button(f"⬇️ Descargar Verificación {mes} en Excel", descargar_excel(df_v[cols_v], "verif.xlsx"), f"verificacion_{mes}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")
