import streamlit as st
import pandas as pd
import os
from io import BytesIO
import unicodedata
import difflib
import re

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

# ============ CORRECCIÓN $0.00 - NUEVO ============
def limpiar_valor(x):
    """Convierte $1.200,50 / 1,200.50 / ' 1200 ' / 1200 a float. Si no puede, 0.0"""
    if pd.isna(x):
        return 0.0
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip()
    if s == "" or s.lower() in ["nan", "none", "null", "-", "na"]:
        return 0.0
    s = s.replace("$", "").replace("USD", "").replace(" ", "").strip()
    if "." in s and "," in s:
        # El último separador es el decimal: 1.200,50 -> 1200.50 | 1,200.50 -> 1200.50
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
    """Reemplazo seguro de pd.to_numeric para valores de dinero"""
    if serie is None:
        return pd.Series([], dtype=float)
    return serie.apply(limpiar_valor)

def agregar_columnas_num(df):
    """Crea VALOR DE CODIGO_NUM, VALOR TOTAL A PAGAR_NUM, VALOR OBJETADO_NUM ya limpios"""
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
    return df

# ============ UNIFICAR MEDICOS ============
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

def cargar_datos():
    if os.path.exists(ARCHIVO):
        try:
            df = pd.read_csv(ARCHIVO)
            df.columns = [str(c).strip().upper() for c in df.columns]
            df = unificar_medicos(df)
            df = agregar_columnas_num(df)
            return df
        except:
            return pd.DataFrame()
    return pd.DataFrame()

def guardar_datos(df):
    # Guardamos sin las columnas _NUM para no ensuciar el CSV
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
        "VALOR OBJETADO", "VALOR TOTAL A PAGAR",
        "SEGURO", "NOMBRE DEL MEDICO", "ESPECIALIDAD",
        "ESTADO DE PAGO TRAMITE PRIMERA VEZ",
        "ESTADO DE PAGO DE OBJECION"
    ]
    columnas_detalle = [c for c in columnas_detalle if c in df_f.columns]
    df_detalle = df_f[columnas_detalle].copy()
    df_resumen = pd.DataFrame()
    if "CODIGO PLANILLADO" in df_f.columns:
        df_temp = agregar_columnas_num(df_f.copy())
        df_resumen = df_temp.groupby(
            ["CODIGO PLANILLADO", "DESCRIPCION", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION"],
            dropna=False
        ).agg(
            Cantidad=("CODIGO PLANILLADO", "count"),
            Valor_Codigo_Total=("VALOR DE CODIGO_NUM", "sum"),
            Valor_Objetado_Total=("VALOR OBJETADO_NUM", "sum"),
            VALOR_TOTAL_A_PAGAR=("VALOR TOTAL A PAGAR_NUM", "sum")
        ).reset_index().sort_values("VALOR_TOTAL_A_PAGAR", ascending=False)
        total_row = pd.DataFrame([{
            "CODIGO PLANILLADO": "TOTAL GENERAL", "DESCRIPCION": "",
            "ESTADO DE PAGO TRAMITE PRIMERA VEZ": "", "ESTADO DE PAGO DE OBJECION": "",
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
             "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION"],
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
            "CODIGO PLANILLADO", "DESCRIPCION", "VALOR TOTAL A PAGAR",
            "NOMBRE DEL MEDICO", "ESTADO DE PAGO TRAMITE PRIMERA VEZ", "ESTADO DE PAGO DE OBJECION"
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
    df = unificar_medicos(df)
    df = agregar_columnas_num(df)
    st.session_state.df = df

st.sidebar.title("SEMEDIC")
st.sidebar.write(f"Usuario: **{st.session_state.usuario}** ({st.session_state.rol})")
if not ES_CONSULTA:
    st.sidebar.write(f"Total registros: **{len(df)}**")
    if len(df) > 0 and "VALOR DE CODIGO_NUM" in df.columns:
        st.sidebar.metric("Valor total", f"${df['VALOR DE CODIGO_NUM'].sum():,.2f}")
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
        st.info("Nombres ya unificados: sin tildes, sin duplicados por escritura diferente.")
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
        c1, c2, c3, c4 = st.columns(4)
        lista_medicos = ["TODOS"] + sorted(df["NOMBRE DEL MEDICO"].dropna().unique().tolist()) if "NOMBRE DEL MEDICO" in df.columns else ["TODOS"]
        medico_sel = c1.selectbox("Filtrar por Médico (ya unificado)", lista_medicos)
        lista_estados = ["TODOS"] + sorted(df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"].dropna().unique().tolist()) if "ESTADO DE PAGO TRAMITE PRIMERA VEZ" in df.columns else ["TODOS"]
        estado_sel = c2.selectbox("Estado de Trámite", lista_estados)
        lista_seguros = ["TODOS"] + sorted(df["SEGURO"].dropna().unique().tolist()) if "SEGURO" in df.columns else ["TODOS"]
        seguro_sel = c3.selectbox("Seguro", lista_seguros)
        buscar = c4.text_input("Buscar Paciente / Trámite")
        df_f = df.copy()
        if medico_sel != "TODOS":
            df_f = df_f[df_f["NOMBRE DEL MEDICO"] == medico_sel]
        if estado_sel != "TODOS":
            df_f = df_f[df_f["ESTADO DE PAGO TRAMITE PRIMERA VEZ"] == estado_sel]
        if seguro_sel != "TODOS":
            df_f = df_f[df_f["SEGURO"] == seguro_sel]
        if buscar:
            df_f = df_f[
                df_f["NOMBRES DEL PACIENTE"].astype(str).str.contains(buscar, case=False, na=False) |
                df_f["N TRAMITE"].astype(str).str.contains(buscar, case=False, na=False)
            ]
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
            if "ESTADO DE PAGO TRAMITE PRIMERA VEZ" in df_f.columns:
                st.subheader("Resumen por Estado de Trámite")
                resumen = df_f.groupby("ESTADO DE PAGO TRAMITE PRIMERA VEZ").size().reset_index(name="Cantidad")
                if "VALOR TOTAL A PAGAR_NUM" in df_f.columns:
                    resumen["Valor Total"] = df_f.groupby("ESTADO DE PAGO TRAMITE PRIMERA VEZ")["VALOR TOTAL A PAGAR_NUM"].sum().values
                st.dataframe(resumen, use_container_width=True)
            # Mostrar sin las columnas _NUM para que la tabla se vea limpia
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
        st.info("Lee SIEMPRE la hoja FORMATO FINAL. Unifica nombres de médicos y si el registro ya existe, solo ACTUALIZA, NO duplica.")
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
            df_new = df_new[df_new["NOMBRES DEL PACIENTE"].notna() & (df_new["NOMBRES DEL PACIENTE"].astype(str).str.strip() != "")]
            df_new = unificar_medicos(df_new)
            st.write(f"Filas con paciente real: {len(df_new)}")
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
