import streamlit as st
import pandas as pd
import os
from io import BytesIO
import unicodedata
import difflib
import sqlite3

st.set_page_config(page_title="SEMEDIC - Honorarios", layout="wide")
ARCHIVO = "honorarios.csv"
ARCHIVO_DB = "honorarios.db"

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

# ============ ARREGLO CLAVE: ASEGURAR COLUMNAS ============
def normalizar_columnas(df):
    if len(df) == 0:
        return df
    nuevas = {}
    for c in df.columns:
        nc = str(c).strip().upper().replace("_", " ")
        nc = " ".join(nc.split())
        nuevas[c] = nc
    df = df.rename(columns=nuevas)
    return df

def asegurar_columnas(df):
    # Si falta una columna importante, la crea para que NUNCA de KeyError
    if len(df) == 0:
        return df
    # Mapa de nombres que pueden venir diferentes en la DB vieja
    # Ej: VALOR TOTAL -> VALOR TOTAL A PAGAR, VALOR -> VALOR DE CODIGO, etc.
    if "VALOR TOTAL A PAGAR" not in df.columns:
        # Busca alguna columna que diga VALOR y TOTAL
        candidato = None
        for c in df.columns:
            if "VALOR" in c and "TOTAL" in c:
                candidato = c
                break
        if candidato is not None:
            df["VALOR TOTAL A PAGAR"] = df[candidato]
        elif "VALOR DE CODIGO" in df.columns:
            df["VALOR TOTAL A PAGAR"] = df["VALOR DE CODIGO"]
        else:
            df["VALOR TOTAL A PAGAR"] = 0
    if "VALOR DE CODIGO" not in df.columns:
        df["VALOR DE CODIGO"] = df["VALOR TOTAL A PAGAR"] if "VALOR TOTAL A PAGAR" in df.columns else 0
    if "VALOR OBJETADO" not in df.columns:
        df["VALOR OBJETADO"] = 0
    if "ESTADO DE PAGO TRAMITE PRIMERA VEZ" not in df.columns:
        # Busca cualquier columna de ESTADO
        candidato = None
        for c in df.columns:
            if "ESTADO" in c and "TRAMITE" in c:
                candidato = c
                break
        if candidato is not None:
            df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"] = df[candidato]
        else:
            df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"] = "PENDIENTE"
    if "ESTADO DE PAGO DE OBJECION" not in df.columns:
        df["ESTADO DE PAGO DE OBJECION"] = ""
    if "N TRAMITE" not in df.columns:
        df["N TRAMITE"] = ""
    if "SEGURO" not in df.columns:
        df["SEGURO"] = ""
    if "MES Y AÑO" not in df.columns:
        # Busca MES
        candidato = None
        for c in df.columns:
            if "MES" in c:
                candidato = c
                break
        df["MES Y AÑO"] = df[candidato] if candidato is not None else ""
    if "ESPECIALIDAD" not in df.columns:
        df["ESPECIALIDAD"] = ""
    if "DESCRIPCION" not in df.columns:
        df["DESCRIPCION"] = ""
    if "CODIGO PLANILLADO" not in df.columns:
        df["CODIGO PLANILLADO"] = ""
    if "FECHA" not in df.columns:
        df["FECHA"] = ""
    if "NOMBRES DEL PACIENTE" not in df.columns:
        # Busca PACIENTE
        candidato = None
        for c in df.columns:
            if "PACIENTE" in c:
                candidato = c
                break
        df["NOMBRES DEL PACIENTE"] = df[candidato] if candidato is not None else ""
    if "NOMBRE DEL MEDICO" not in df.columns:
        candidato = None
        for c in df.columns:
            if "MEDICO" in c:
                candidato = c
                break
        df["NOMBRE DEL MEDICO"] = df[candidato] if candidato is not None else ""
    return df

def quitar_tildes(texto):
    if pd.isna(texto):
        return ""
    texto = str(texto).strip().upper()
    texto = "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")
    texto = " ".join(texto.split())
    return texto

def unificar_medicos(df):
    if len(df) == 0 or "NOMBRE DEL MEDICO" not in df.columns:
        return df
    df = df.copy()
    df["MEDICO_NORM"] = df["NOMBRE DEL MEDICO"].astype(str).apply(quitar_tildes)
    df.loc[df["MEDICO_NORM"].isin(["", "NAN", "NONE"]), "MEDICO_NORM"] = ""
    nombres_unicos = sorted([n for n in df["MEDICO_NORM"].unique() if n != ""], key=len, reverse=True)
    mapa = {}
    canonicos = []
    for nombre in nombres_unicos:
        encontrado = None
        for can in canonicos:
            sim = difflib.SequenceMatcher(None, nombre, can).ratio()
            if nombre in can or can in nombre or sim >= 0.90:
                encontrado = can
                break
        if encontrado is None:
            canonicos.append(nombre)
            mapa[nombre] = nombre
        else:
            mapa[nombre] = encontrado
    original_por_canonico = {}
    for _, row in df.iterrows():
        norm = row["MEDICO_NORM"]
        can = mapa.get(norm, norm)
        orig = str(row["NOMBRE DEL MEDICO"]).strip()
        if can not in original_por_canonico or len(orig) > len(original_por_canonico[can]):
            original_por_canonico[can] = orig
    df["NOMBRE DEL MEDICO"] = df["MEDICO_NORM"].map(mapa).map(original_por_canonico)
    df = df.drop(columns=["MEDICO_NORM"])
    return df

def asegurar_estado_pago_medico(df):
    if len(df) == 0:
        return df
    if "ESTADO DE PAGO MEDICO" not in df.columns:
        df["ESTADO DE PAGO MEDICO"] = "PENDIENTE"
    df["ESTADO DE PAGO MEDICO"] = df["ESTADO DE PAGO MEDICO"].fillna("PENDIENTE").replace("", "PENDIENTE")
    df["ESTADO DE PAGO MEDICO"] = df["ESTADO DE PAGO MEDICO"].astype(str).str.strip().str.upper()
    df.loc[~df["ESTADO DE PAGO MEDICO"].isin(["PAGADO", "PENDIENTE"]), "ESTADO DE PAGO MEDICO"] = "PENDIENTE"
    return df

def crear_llave(df):
    if len(df) == 0:
        return df
    df = asegurar_columnas(df)
    df["LLAVE"] = (
        df["NOMBRES DEL PACIENTE"].astype(str).str.strip().str.upper() + "|" +
        df["FECHA"].astype(str).str.strip() + "|" +
        df["CODIGO PLANILLADO"].astype(str).str.strip() + "|" +
        df["NOMBRE DEL MEDICO"].astype(str).str.strip().str.upper() + "|" +
        df["VALOR DE CODIGO"].astype(str).str.strip()
    )
    return df

def quitar_duplicados(df):
    if len(df) == 0:
        return df
    df = crear_llave(df)
    df = df.drop_duplicates(subset=["LLAVE"], keep="first")
    return df

def cargar_desde_db():
    if not os.path.exists(ARCHIVO_DB):
        return pd.DataFrame()
    try:
        con = sqlite3.connect(ARCHIVO_DB)
        tablas = pd.read_sql("SELECT name FROM sqlite_master WHERE type='table'", con)
        if len(tablas) == 0:
            con.close()
            return pd.DataFrame()
        nombre_tabla = None
        for t in tablas["name"].tolist():
            if "honorario" in t.lower():
                nombre_tabla = t
                break
        if nombre_tabla is None:
            nombre_tabla = tablas["name"].iloc[0]
        df = pd.read_sql(f'SELECT * FROM "{nombre_tabla}"', con)
        con.close()
        return df
    except:
        return pd.DataFrame()

def cargar_datos():
    df_db = cargar_desde_db()
    df_csv = pd.DataFrame()
    if os.path.exists(ARCHIVO):
        try:
            df_csv = pd.read_csv(ARCHIVO)
        except:
            df_csv = pd.DataFrame()
    if len(df_db) >= len(df_csv):
        df = df_db
    else:
        df = df_csv
    if len(df) > 0:
        df = normalizar_columnas(df)
        for col_basura in ["INDEX", "LEVEL 0", "ID"]:
            if col_basura in df.columns:
                df = df.drop(columns=[col_basura])
        df = asegurar_columnas(df)
        df = unificar_medicos(df)
        df = asegurar_estado_pago_medico(df)
        df = quitar_duplicados(df)
    return df

def guardar_datos(df):
    df = quitar_duplicados(df)
    df.to_csv(ARCHIVO, index=False)
    try:
        con = sqlite3.connect(ARCHIVO_DB)
        df.to_sql("honorarios", con, if_exists="replace", index=False)
        con.close()
    except:
        pass

def descargar_excel(df, nombre):
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Honorarios")
    return output.getvalue()

def descargar_informe_medico(df_f):
    # BLINDADO: asegura columnas antes de usarlas
    df_f = df_f.copy()
    df_f = normalizar_columnas(df_f)
    df_f = asegurar_columnas(df_f)
    df_f = asegurar_estado_pago_medico(df_f)
    columnas_detalle = [
        "MES Y AÑO", "N TRAMITE", "NOMBRES DEL PACIENTE", "FECHA",
        "CODIGO PLANILLADO", "DESCRIPCION", "VALOR DE CODIGO",
        "VALOR OBJETADO", "VALOR TOTAL A PAGAR",
        "SEGURO", "NOMBRE DEL MEDICO", "ESPECIALIDAD",
        "ESTADO DE PAGO TRAMITE PRIMERA VEZ",
        "ESTADO DE PAGO DE OBJECION",
        "ESTADO DE PAGO MEDICO"
    ]
    columnas_detalle = [c for c in columnas_detalle if c in df_f.columns]
    df_detalle = df_f[columnas_detalle].copy()
    df_resumen = pd.DataFrame()
    if "CODIGO PLANILLADO" in df_f.columns:
        df_temp = df_f.copy()
        df_temp["VALOR DE CODIGO_NUM"] = pd.to_numeric(df_temp["VALOR DE CODIGO"], errors="coerce").fillna(0)
        df_temp["VALOR TOTAL A PAGAR_NUM"] = pd.to_numeric(df_temp["VALOR TOTAL A PAGAR"], errors="coerce").fillna(0)
        df_temp["VALOR OBJETADO_NUM"] = pd.to_numeric(df_temp["VALOR OBJETADO"], errors="coerce").fillna(0)
        cols_group = [c for c in ["CODIGO PLANILLADO", "DESCRIPCION", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO MEDICO"] if c in df_temp.columns]
        df_resumen = df_temp.groupby(cols_group, dropna=False).agg(
            Cantidad=("CODIGO PLANILLADO", "count"),
            Valor_Codigo_Total=("VALOR DE CODIGO_NUM", "sum"),
            Valor_Objetado_Total=("VALOR OBJETADO_NUM", "sum"),
            VALOR_TOTAL_A_PAGAR=("VALOR TOTAL A PAGAR_NUM", "sum")
        ).reset_index().sort_values("VALOR_TOTAL_A_PAGAR", ascending=False)
        total_dict = {c: "" for c in cols_group}
        total_dict["CODIGO PLANILLADO"] = "TOTAL GENERAL"
        total_dict["Cantidad"] = df_resumen["Cantidad"].sum()
        total_dict["Valor_Codigo_Total"] = df_resumen["Valor_Codigo_Total"].sum()
        total_dict["Valor_Objetado_Total"] = df_resumen["Valor_Objetado_Total"].sum()
        total_dict["VALOR_TOTAL_A_PAGAR"] = df_resumen["VALOR_TOTAL_A_PAGAR"].sum()
        total_row = pd.DataFrame([total_dict])
        df_resumen = pd.concat([df_resumen, total_row], ignore_index=True)
    df_tramite = pd.DataFrame()
    df_pacientes_tramite = pd.DataFrame()
    if "N TRAMITE" in df_f.columns:
        df_t = df_f.copy()
        df_t["VALOR TOTAL A PAGAR_NUM"] = pd.to_numeric(df_t["VALOR TOTAL A PAGAR"], errors="coerce").fillna(0)
        df_t["VALOR DE CODIGO_NUM"] = pd.to_numeric(df_t["VALOR DE CODIGO"], errors="coerce").fillna(0)
        df_t["N TRAMITE"] = df_t["N TRAMITE"].astype(str)
        cols_group2 = [c for c in ["N TRAMITE", "MES Y AÑO", "SEGURO", "NOMBRE DEL MEDICO", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO MEDICO"] if c in df_t.columns]
        df_tramite_resumen = df_t.groupby(cols_group2, dropna=False).agg(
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
            "CODIGO PLANILLADO", "DESCRIPCION", "VALOR TOTAL A PAGAR",
            "NOMBRE DEL MEDICO", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION", "ESTADO DE PAGO MEDICO"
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
    df = normalizar_columnas(df)
    df = asegurar_columnas(df)
    df = unificar_medicos(df)
    df = asegurar_estado_pago_medico(df)
    df = quitar_duplicados(df)
    st.session_state.df = df

st.sidebar.title("SEMEDIC")
st.sidebar.write(f"Usuario: **{st.session_state.usuario}** ({st.session_state.rol})")
if not ES_CONSULTA:
    st.sidebar.write(f"Total registros: **{len(df)}**")
    if len(df) > 0 and "VALOR DE CODIGO" in df.columns:
        st.sidebar.metric("Valor total", f"${pd.to_numeric(df['VALOR DE CODIGO'], errors='coerce').sum():,.2f}")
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
        if len(df) > 0 and "NOMBRE DEL MEDICO" in df.columns:
            d = df[["NOMBRE DEL MEDICO","ESPECIALIDAD"]].drop_duplicates().sort_values("NOMBRE DEL MEDICO") if "ESPECIALIDAD" in df.columns else df[["NOMBRE DEL MEDICO"]].drop_duplicates().sort_values("NOMBRE DEL MEDICO")
            if "ESPECIALIDAD" in df.columns:
                d_group = d.groupby("NOMBRE DEL MEDICO")["ESPECIALIDAD"].apply(lambda x: " / ".join(sorted([str(v) for v in x.dropna().unique() if str(v).strip() not in ["", "nan"]]))).reset_index()
            else:
                d_group = d
            st.dataframe(d_group, use_container_width=True)
            st.write(f"Médicos: {len(d_group)}")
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
        c1, c2, c3, c4, c5 = st.columns(5)
        lista_medicos = ["TODOS"] + sorted(df["NOMBRE DEL MEDICO"].dropna().unique().tolist()) if "NOMBRE DEL MEDICO" in df.columns else ["TODOS"]
        medico_sel = c1.selectbox("Filtrar por Médico", lista_medicos)
        lista_estados = ["TODOS"] + sorted(df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"].dropna().unique().tolist()) if "ESTADO DE PAGO TRAMITE PRIMERA VEZ" in df.columns else ["TODOS"]
        estado_sel = c2.selectbox("Estado de Trámite", lista_estados)
        lista_pago_med = ["TODOS", "PAGADO", "PENDIENTE"]
        pago_med_sel = c3.selectbox("Estado Pago Médico", lista_pago_med)
        lista_seguros = ["TODOS"] + sorted(df["SEGURO"].dropna().unique().tolist()) if "SEGURO" in df.columns else ["TODOS"]
        seguro_sel = c4.selectbox("Seguro", lista_seguros)
        buscar = c5.text_input("Buscar Paciente / Trámite")
        df_f = df.copy()
        df_f["_idx"] = df_f.index
        if medico_sel != "TODOS":
            df_f = df_f[df_f["NOMBRE DEL MEDICO"] == medico_sel]
        if estado_sel != "TODOS" and "ESTADO DE PAGO TRAMITE PRIMERA VEZ" in df_f.columns:
            df_f = df_f[df_f["ESTADO DE PAGO TRAMITE PRIMERA VEZ"] == estado_sel]
        if pago_med_sel != "TODOS":
            df_f = df_f[df_f["ESTADO DE PAGO MEDICO"] == pago_med_sel]
        if seguro_sel != "TODOS" and "SEGURO" in df_f.columns:
            df_f = df_f[df_f["SEGURO"] == seguro_sel]
        if buscar and "NOMBRES DEL PACIENTE" in df_f.columns:
            df_f = df_f[
                df_f["NOMBRES DEL PACIENTE"].astype(str).str.contains(buscar, case=False, na=False) |
                df_f["N TRAMITE"].astype(str).str.contains(buscar, case=False, na=False)
            ]
        if len(df_f) > 0:
            valor_codigo = pd.to_numeric(df_f["VALOR DE CODIGO"], errors="coerce").fillna(0).sum() if "VALOR DE CODIGO" in df_f.columns else 0
            valor_pagar = pd.to_numeric(df_f["VALOR TOTAL A PAGAR"], errors="coerce").fillna(0).sum() if "VALOR TOTAL A PAGAR" in df_f.columns else 0
            valor_objetado = pd.to_numeric(df_f["VALOR OBJETADO"], errors="coerce").fillna(0).sum() if "VALOR OBJETADO" in df_f.columns else 0
            resumen_pago = df_f.groupby("ESTADO DE PAGO MEDICO").agg(Cantidad=("ESTADO DE PAGO MEDICO","count"), Valor=("VALOR TOTAL A PAGAR", lambda x: pd.to_numeric(x, errors="coerce").sum())).reset_index() if "VALOR TOTAL A PAGAR" in df_f.columns else df_f.groupby("ESTADO DE PAGO MEDICO").size().reset_index(name="Cantidad")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Registros filtrados", len(df_f))
            m2.metric("Valor de Código", f"${valor_codigo:,.2f}")
            m3.metric("Valor Total a Pagar Médico", f"${valor_pagar:,.2f}")
            m4.metric("Valor Objetado", f"${valor_objetado:,.2f}")
            st.subheader("Resumen Estado Pago Médico")
            st.dataframe(resumen_pago, use_container_width=True)
            if "ESTADO DE PAGO TRAMITE PRIMERA VEZ" in df_f.columns:
                st.subheader("Resumen por Estado de Trámite")
                resumen = df_f.groupby("ESTADO DE PAGO TRAMITE PRIMERA VEZ").size().reset_index(name="Cantidad")
                if "VALOR TOTAL A PAGAR" in df_f.columns:
                    resumen["Valor Total"] = df_f.groupby("ESTADO DE PAGO TRAMITE PRIMERA VEZ")["VALOR TOTAL A PAGAR"].apply(lambda x: pd.to_numeric(x, errors="coerce").sum()).values
                st.dataframe(resumen, use_container_width=True)
            if not ES_CONSULTA:
                st.divider()
                st.subheader("✅ Seleccionar items que se le pagarán al médico")
                df_edit = df_f.copy()
                cols_mostrar = ["_idx", "MES Y AÑO", "N TRAMITE", "NOMBRES DEL PACIENTE", "FECHA", "CODIGO PLANILLADO", "DESCRIPCION", "VALOR DE CODIGO", "VALOR TOTAL A PAGAR", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO MEDICO"]
                cols_mostrar = [c for c in cols_mostrar if c in df_edit.columns]
                df_edit = df_edit[cols_mostrar].copy()
                df_edit.insert(0, "SELECCIONAR", False)
                df_editado = st.data_editor(
                    df_edit,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "SELECCIONAR": st.column_config.CheckboxColumn("✅ Seleccionar", help="Marca los que vas a pagar"),
                        "ESTADO DE PAGO MEDICO": st.column_config.SelectboxColumn("Estado Pago Médico", options=["PAGADO", "PENDIENTE"]),
                    },
                    disabled=[c for c in df_edit.columns if c not in ["SELECCIONAR", "ESTADO DE PAGO MEDICO"]],
                    key=f"editor_{medico_sel}_{estado_sel}_{pago_med_sel}_{seguro_sel}"
                )
                seleccionados = df_editado[df_editado["SELECCIONAR"] == True]
                st.write(f"Seleccionados: **{len(seleccionados)}** | Valor Total a Pagar de seleccionados: **${pd.to_numeric(seleccionados['VALOR TOTAL A PAGAR'], errors='coerce').fillna(0).sum():,.2f}**" if len(seleccionados) > 0 and "VALOR TOTAL A PAGAR" in seleccionados.columns else f"Seleccionados: **{len(seleccionados)}**")
                col_b1, col_b2, col_b3 = st.columns(3)
                if col_b1.button("✅ Marcar seleccionados como PAGADO", type="primary"):
                    if len(seleccionados) == 0:
                        st.warning("No seleccionaste ningún item. Marca con ✅ primero.")
                    else:
                        idxs = seleccionados["_idx"].tolist()
                        df.loc[idxs, "ESTADO DE PAGO MEDICO"] = "PAGADO"
                        st.session_state.df = df
                        guardar_datos(df)
                        st.success(f"Actualizados a PAGADO: {len(idxs)} items")
                        st.rerun()
                if col_b2.button("⏳ Marcar seleccionados como PENDIENTE"):
                    if len(seleccionados) == 0:
                        st.warning("No seleccionaste ningún item.")
                    else:
                        idxs = seleccionados["_idx"].tolist()
                        df.loc[idxs, "ESTADO DE PAGO MEDICO"] = "PENDIENTE"
                        st.session_state.df = df
                        guardar_datos(df)
                        st.success(f"Actualizados a PENDIENTE: {len(idxs)} items")
                        st.rerun()
                if col_b3.button("✅ Marcar TODOS los filtrados como PAGADO"):
                    idxs = df_f["_idx"].tolist()
                    df.loc[idxs, "ESTADO DE PAGO MEDICO"] = "PAGADO"
                    st.session_state.df = df
                    guardar_datos(df)
                    st.success(f"Actualizados a PAGADO: {len(idxs)} items filtrados")
                    st.rerun()
            else:
                st.dataframe(df_f.drop(columns=["_idx"], errors="ignore"), use_container_width=True)
            nombre_archivo = f"honorarios_{medico_sel.replace(' ','_') if medico_sel!='TODOS' else 'todos'}.xlsx"
            st.download_button(
                f"⬇️ DESCARGAR INFORME EN EXCEL - {medico_sel}",
                descargar_informe_medico(df_f.drop(columns=["_idx"], errors="ignore")),
                nombre_archivo,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary"
            )
        else:
            st.warning("No hay registros con ese filtro.")

if not ES_CONSULTA:
    with tab3:
        st.header("Sin Médico Asignado")
        if len(df) > 0 and "NOMBRE DEL MEDICO" in df.columns:
            sin = df[df["NOMBRE DEL MEDICO"].isna() | (df["NOMBRE DEL MEDICO"].astype(str).str.strip() == "") | (df["NOMBRE DEL MEDICO"].astype(str) == "nan")]
            st.write(f"Registros sin médico: {len(sin)}")
            st.dataframe(sin, use_container_width=True)
            if len(sin) > 0:
                st.download_button("⬇️ Descargar Sin Médico en Excel", descargar_excel(sin, "sin_medico.xlsx"), "sin_medico.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        else:
            st.info("Sin datos o sin columna NOMBRE DEL MEDICO.")
    with tab4:
        st.header("Importar Archivos - FORMATO FINAL")
        st.info("Lee SIEMPRE la hoja FORMATO FINAL. Unifica nombres y si el registro ya existe, solo ACTUALIZA, NO duplica.")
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
            df_new = normalizar_columnas(df_new)
            df_new = asegurar_columnas(df_new)
            st.write(f"Filas en bruto: {len(df_new)}")
            df_new = df_new[df_new["NOMBRES DEL PACIENTE"].notna() & (df_new["NOMBRES DEL PACIENTE"].astype(str).str.strip() != "")]
            df_new = unificar_medicos(df_new)
            df_new = asegurar_estado_pago_medico(df_new)
            df_new = quitar_duplicados(df_new)
            st.write(f"Filas con paciente real (sin duplicados): {len(df_new)}")
            st.dataframe(df_new.head())
            if st.button("✅ CARGAR / ACTUALIZAR - SIN DUPLICAR", type="primary"):
                if len(df) == 0:
                    df_final = df_new
                    nuevos, actualizados = len(df_new), 0
                else:
                    df_ex = df.copy()
                    df_ex = crear_llave(df_ex)
                    df_new = crear_llave(df_new)
                    llaves = set(df_ex["LLAVE"].tolist())
                    es_nuevo = ~df_new["LLAVE"].isin(llaves)
                    df_nuevos = df_new[es_nuevo]
                    df_act = df_new[~es_nuevo]
                    if len(df_act) > 0:
                        df_ex = df_ex.set_index("LLAVE")
                        df_act_i = df_act.set_index("LLAVE")
                        for col in df_act_i.columns:
                            if col in df_ex.columns and col != "ESTADO DE PAGO MEDICO":
                                df_ex.loc[df_act_i.index, col] = df_act_i[col]
                        df_ex = df_ex.reset_index()
                    df_final = pd.concat([df_ex, df_nuevos], ignore_index=True)
                    nuevos, actualizados = len(df_nuevos), len(df_act)
                df_final = unificar_medicos(df_final)
                df_final = asegurar_estado_pago_medico(df_final)
                df_final = quitar_duplicados(df_final)
                st.session_state.df = df_final
                guardar_datos(df_final)
                st.success(f"Listo ✅ Nuevos: {nuevos} | Actualizados: {actualizados} | Total sin duplicados: {len(df_final)}")
                st.rerun()
    with tab5:
        st.header("Actualizar Estados por Excel")
        st.info("Sube Excel con N TRAMITE + ESTADO. Solo actualiza, no duplica.")
        up2 = st.file_uploader("Excel de estados", type=["xlsx","csv"], key="est")
        if up2 is not None:
            try:
                df_est = pd.read_excel(up2) if up2.name.endswith("xlsx") else pd.read_csv(up2)
                df_est = normalizar_columnas(df_est)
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
        st.write(f"Total registros: **{len(df)}** | Médicos: **{med_n}**")
        st.info("Columnas que tiene tu base ahora:")
        if len(df) > 0:
            st.write(", ".join(df.columns.tolist()))
        if st.button("🧹 LIMPIAR DUPLICADOS AHORA", type="primary"):
            antes = len(df)
            df_limpio = quitar_duplicados(df)
            st.session_state.df = df_limpio
            guardar_datos(df_limpio)
            st.success(f"Limpio ✅ Antes: {antes} | Ahora: {len(df_limpio)} | Eliminados: {antes - len(df_limpio)}")
            st.rerun()
        if len(df) > 0 and "ESTADO DE PAGO MEDICO" in df.columns:
            st.subheader("Resumen Estado Pago Médico - General")
            st.dataframe(df.groupby("ESTADO DE PAGO MEDICO").agg(Cantidad=("ESTADO DE PAGO MEDICO","count"), Valor=("VALOR TOTAL A PAGAR", lambda x: pd.to_numeric(x, errors="coerce").sum())).reset_index(), use_container_width=True)
        st.divider()
        if len(df) > 0 and "NOMBRE DEL MEDICO" in df.columns:
            st.subheader("Resumen por Médico - Pagos")
            resumen_med = df.groupby("NOMBRE DEL MEDICO").agg(
                Registros=("NOMBRES DEL PACIENTE","count"),
                Valor_Total=("VALOR TOTAL A PAGAR", lambda x: pd.to_numeric(x, errors="coerce").sum())
            ).reset_index().sort_values("Valor_Total", ascending=False) if "VALOR TOTAL A PAGAR" in df.columns else df.groupby("NOMBRE DEL MEDICO").size().reset_index(name="Registros")
            st.dataframe(resumen_med, use_container_width=True)
            st.download_button("⬇️ Descargar Resumen por Médico", descargar_excel(resumen_med, "resumen.xlsx"), "resumen_por_medico.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        st.divider()
        st.subheader("⚠️ Zona peligrosa")
        st.download_button("⬇️ Descargar RESPALDO antes de borrar", descargar_excel(df, "respaldo.xlsx"), "respaldo_honorarios.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        confirmar = st.text_input("Para borrar escribe BORRAR aquí:")
        if st.button("🗑️ Borrar TODOS los honorarios"):
            if confirmar.strip().upper() != "BORRAR":
                st.error("Escribe BORRAR para confirmar. No se borró nada.")
            else:
                st.session_state.df = pd.DataFrame()
                if os.path.exists(ARCHIVO):
                    os.remove(ARCHIVO)
                if os.path.exists(ARCHIVO_DB):
                    os.remove(ARCHIVO_DB)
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
            st.dataframe(df_v, use_container_width=True)
            if len(df_v) > 0:
                st.download_button(f"⬇️ Descargar Verificación {mes} en Excel", descargar_excel(df_v, "verif.xlsx"), f"verificacion_{mes}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")