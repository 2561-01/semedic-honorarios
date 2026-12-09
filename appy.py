import streamlit as st
import pandas as pd
import os

st.set_page_config(page_title="SEMEDIC - Honorarios", layout="wide")
ARCHIVO = "honorarios.csv"

if "login" not in st.session_state:
    st.session_state.login = False
if not st.session_state.login:
    st.title("SEMEDIC - Ingreso")
    u = st.text_input("Usuario")
    p = st.text_input("Clave", type="password")
    if st.button("Ingresar"):
        if u == "admin" and p == "semedic2026":
            st.session_state.login = True
            st.rerun()
        else:
            st.error("Usuario o clave incorrecta")
    st.stop()

def cargar_datos():
    if os.path.exists(ARCHIVO):
        try:
            return pd.read_csv(ARCHIVO)
        except:
            return pd.DataFrame()
    return pd.DataFrame()

def guardar_datos(df):
    df.to_csv(ARCHIVO, index=False)

if "df" not in st.session_state:
    st.session_state.df = cargar_datos()
df = st.session_state.df

st.sidebar.title("SEMEDIC")
st.sidebar.write(f"Total registros: **{len(df)}**")
if st.sidebar.button("Cerrar sesión"):
    st.session_state.login = False
    st.rerun()

tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
    "Directorio Médico", "Honorarios Médicos", "Sin Médico Asignado",
    "Importar Archivos", "Actualizar Estados por Excel",
    "Gestión", "Verificación - Mes/Año"
])

with tab1:
    st.header("Directorio Médico")
    if len(df) > 0 and "NOMBRE DEL MEDICO" in df.columns:
        d = df[["NOMBRE DEL MEDICO","ESPECIALIDAD"]].drop_duplicates().sort_values("NOMBRE DEL MEDICO")
        st.dataframe(d, use_container_width=True)
        st.write(f"Médicos: {len(d)}")
    else:
        st.info("Sin datos.")

with tab2:
    st.header("Honorarios Médicos")
    if len(df) == 0:
        st.info("Sin registros.")
    else:
        c1, c2 = st.columns(2)
        med = c1.selectbox("Médico", ["TODOS"] + sorted(df["NOMBRE DEL MEDICO"].dropna().unique().tolist()) if "NOMBRE DEL MEDICO" in df.columns else ["TODOS"])
        est = c2.selectbox("Estado", ["TODOS"] + sorted(df["ESTADO DE PAGO TRAMITE PRIMERA VEZ"].dropna().unique().tolist()) if "ESTADO DE PAGO TRAMITE PRIMERA VEZ" in df.columns else ["TODOS"])
        df_f = df.copy()
        if med != "TODOS":
            df_f = df_f[df_f["NOMBRE DEL MEDICO"] == med]
        if est != "TODOS":
            df_f = df_f[df_f["ESTADO DE PAGO TRAMITE PRIMERA VEZ"] == est]
        st.write(f"Mostrando {len(df_f)} registros")
        st.dataframe(df_f, use_container_width=True)

with tab3:
    st.header("Sin Médico Asignado")
    if len(df) > 0:
        sin = df[df["NOMBRE DEL MEDICO"].isna() | (df["NOMBRE DEL MEDICO"].astype(str).str.strip() == "")]
        st.write(f"Sin médico: {len(sin)}")
        st.dataframe(sin, use_container_width=True)

# ===== IMPORTAR - ARREGLADO FORMATO FINAL =====
with tab4:
    st.header("Importar Archivos - FORMATO FINAL")
    st.info("Esta versión SIEMPRE lee la hoja FORMATO FINAL. Si el registro ya existe, solo ACTUALIZA el estado, NO duplica.")
    uploaded = st.file_uploader("Sube tu Excel", type=["xlsx","xls"], key="imp")
    if uploaded is not None:
        # 1. Leer SOLO FORMATO FINAL, no la primera hoja
        try:
            xls = pd.ExcelFile(uploaded)
            hoja = "FORMATO FINAL  "
            if hoja not in xls.sheet_names:
                # buscar por nombre parecido
                hoja = [s for s in xls.sheet_names if "FORMATO" in s.upper()][0]
            st.write(f"Hojas encontradas: {xls.sheet_names}")
            st.write(f"Hoja que se usará: **{hoja}**")
            df_new = pd.read_excel(uploaded, sheet_name=hoja)
        except Exception as e:
            st.error(f"No se encontró FORMATO FINAL: {e}")
            st.stop()

        # 2. Limpiar nombres de columnas
        df_new.columns = [str(c).strip().upper() for c in df_new.columns]
        st.write(f"Filas en bruto en FORMATO FINAL: {len(df_new)}")

        # 3. Quitar filas vacías (sin paciente)
        df_new = df_new[df_new["NOMBRES DEL PACIENTE"].notna() & (df_new["NOMBRES DEL PACIENTE"].astype(str).str.strip() != "")]
        st.write(f"Filas con paciente real: {len(df_new)}")

        # 4. Crear llave única para NO duplicar
        # Llave = PACIENTE + FECHA + CODIGO PLANILLADO + MEDICO + VALOR
        df_new["LLAVE"] = (
            df_new["NOMBRES DEL PACIENTE"].astype(str).str.strip().str.upper() + "|" +
            df_new["FECHA"].astype(str).str.strip() + "|" +
            df_new["CODIGO PLANILLADO"].astype(str).str.strip() + "|" +
            df_new["NOMBRE DEL MEDICO"].astype(str).str.strip().str.upper() + "|" +
            df_new["VALOR DE CODIGO"].astype(str).str.strip()
        )
        # 5. Quitar duplicados DENTRO del mismo archivo
        antes = len(df_new)
        df_new = df_new.drop_duplicates(subset=["LLAVE"], keep="first")
        st.write(f"Duplicados dentro del archivo eliminados: {antes - len(df_new)}")
        st.write(f"Listos para cargar/actualizar: **{len(df_new)}**")

        st.dataframe(df_new.head())

        if st.button("✅ CARGAR / ACTUALIZAR - SIN DUPLICAR", type="primary"):
            if len(df) == 0:
                df_final = df_new
                nuevos = len(df_new)
                actualizados = 0
            else:
                df_ex = df.copy()
                df_ex.columns = [str(c).strip().upper() for c in df_ex.columns]
                # Si la base vieja no tiene LLAVE, la crea
                if "LLAVE" not in df_ex.columns:
                    df_ex["LLAVE"] = (
                        df_ex["NOMBRES DEL PACIENTE"].astype(str).str.strip().str.upper() + "|" +
                        df_ex["FECHA"].astype(str).str.strip() + "|" +
                        df_ex["CODIGO PLANILLADO"].astype(str).str.strip() + "|" +
                        df_ex["NOMBRE DEL MEDICO"].astype(str).str.strip().str.upper() + "|" +
                        df_ex["VALOR DE CODIGO"].astype(str).str.strip()
                    )
                # Separar: nuevos vs ya existen
                llaves_existentes = set(df_ex["LLAVE"].tolist())
                es_nuevo = ~df_new["LLAVE"].isin(llaves_existentes)
                df_nuevos = df_new[es_nuevo]
                df_actualizar = df_new[~es_nuevo]

                # ACTUALIZAR los que ya existen: solo cambia ESTADO y demás campos nuevos, no crea fila nueva
                if len(df_actualizar) > 0:
                    df_ex = df_ex.set_index("LLAVE")
                    df_actualizar_idx = df_actualizar.set_index("LLAVE")
                    # Actualiza todas las columnas que vienen en el nuevo archivo
                    for col in df_actualizar_idx.columns:
                        if col in df_ex.columns:
                            df_ex.loc[df_actualizar_idx.index, col] = df_actualizar_idx[col]
                    df_ex = df_ex.reset_index()
                
                df_final = pd.concat([df_ex, df_nuevos], ignore_index=True)
                nuevos = len(df_nuevos)
                actualizados = len(df_actualizar)

            st.session_state.df = df_final
            guardar_datos(df_final)
            st.success(f"Listo ✅ Nuevos agregados: {nuevos} | Actualizados (sin duplicar): {actualizados} | Total en base: {len(df_final)}")
            st.rerun()

with tab5:
    st.header("Actualizar Estados por Excel")
    st.info("Si subes aquí un Excel, también usa FORMATO FINAL y solo actualiza, no duplica. Usa la pestaña Importar, es lo mismo.")
    up2 = st.file_uploader("Excel de estados", type=["xlsx"], key="est")
    if up2 is not None:
        st.warning("Mejor usa la pestaña 'Importar Archivos' para actualizar. Esa ya no duplica.")

with tab6:
    st.header("Gestión")
    med_n = df["NOMBRE DEL MEDICO"].nunique() if len(df) > 0 and "NOMBRE DEL MEDICO" in df.columns else 0
    st.write(f"Total registros: **{len(df)}** | Médicos: **{med_n}**")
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
        st.dataframe(df_v, use_container_width=True)