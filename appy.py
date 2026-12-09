import streamlit as st
import pandas as pd
import os

st.set_page_config(page_title="SEMEDIC - Honorarios", layout="wide")

ARCHIVO = "honorarios.csv"

# ============ LOGIN ============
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

# ============ CARGAR DATOS ============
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

# ============ MENU ============
st.sidebar.title("SEMEDIC")
st.sidebar.write(f"Total registros: **{len(df)}**")
if st.sidebar.button("Cerrar sesión"):
    st.session_state.login = False
    st.rerun()

tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
    "Directorio Médico",
    "Honorarios Médicos",
    "Sin Médico Asignado",
    "Importar Archivos",
    "Actualizar Estados por Excel",
    "Gestión",
    "Verificación - Mes/Año"
])

# ============ 1. DIRECTORIO ============
with tab1:
    st.header("Directorio Médico")
    if len(df) > 0 and "MEDICO" in df.columns:
        col_med = "MEDICO" if "MEDICO" in df.columns else df.columns[2]
        col_esp = "ESPECIALIDAD" if "ESPECIALIDAD" in df.columns else df.columns[3]
        dir_df = df[[col_med, col_esp]].drop_duplicates().sort_values(col_med)
        st.dataframe(dir_df, use_container_width=True)
        st.write(f"Médicos: {len(dir_df)}")
    else:
        st.info("Sin datos todavía.")

# ============ 2. HONORARIOS ============
with tab2:
    st.header("Honorarios Médicos")
    if len(df) == 0:
        st.info("Sin registros.")
    else:
        st.dataframe(df, use_container_width=True)
        if "VALOR" in df.columns:
            st.metric("Total", f"${pd.to_numeric(df['VALOR'], errors='coerce').sum():,.2f}")

# ============ 3. SIN MEDICO ============
with tab3:
    st.header("Sin Médico Asignado")
    if len(df) > 0:
        # busca la columna de medico
        col_m = [c for c in df.columns if "MEDICO" in str(c).upper() or "DOCTOR" in str(c).upper()]
        if col_m:
            sin = df[df[col_m[0]].isna() | (df[col_m[0]].astype(str).str.strip() == "") | (df[col_m[0]].astype(str) == "nan")]
            st.write(f"Registros sin médico: {len(sin)}")
            st.dataframe(sin, use_container_width=True)
        else:
            st.info("No se encontró columna de médico.")
    else:
        st.info("Sin datos.")

# ============ 4. IMPORTAR ============
with tab4:
    st.header("Importar Archivos")
    uploaded = st.file_uploader("Sube tu Excel", type=["xlsx", "xls", "csv"])
    if uploaded is not None:
        try:
            if uploaded.name.endswith(".csv"):
                df_new = pd.read_csv(uploaded)
            else:
                df_new = pd.read_excel(uploaded)
        except Exception as e:
            st.error(str(e))
            st.stop()
        
        df_new.columns = [str(c).strip().upper() for c in df_new.columns]
        st.write(f"Archivo leído: {len(df_new)} filas")
        st.dataframe(df_new.head())
        
        if st.button("Importar"):
            # Une con lo que ya hay
            if len(df) > 0:
                df_final = pd.concat([df, df_new], ignore_index=True)
            else:
                df_final = df_new
            st.session_state.df = df_final
            guardar_datos(df_final)
            st.success(f"Importado. Total ahora: {len(df_final)}")
            st.rerun()

# ============ 5. ACTUALIZAR ESTADOS ============
with tab5:
    st.header("Actualizar Estados por Excel")
    st.info("Sube un Excel con HISTORIA + ESTADO")
    up2 = st.file_uploader("Excel de estados", type=["xlsx", "csv"], key="estados")
    if up2 is not None:
        try:
            df_est = pd.read_excel(up2) if up2.name.endswith("xlsx") else pd.read_csv(up2)
            df_est.columns = [str(c).strip().upper() for c in df_est.columns]
            st.dataframe(df_est.head())
            if st.button("Actualizar estados"):
                # Actualiza por HISTORIA si existe
                if "HISTORIA" in df_est.columns and "ESTADO" in df.columns and "HISTORIA" in df.columns:
                    mapa = dict(zip(df_est["HISTORIA"].astype(str), df_est["ESTADO"].astype(str)))
                    df["ESTADO"] = df["HISTORIA"].astype(str).map(mapa).fillna(df["ESTADO"])
                    st.session_state.df = df
                    guardar_datos(df)
                    st.success("Estados actualizados")
                    st.rerun()
                else:
                    st.error("No se encontraron columnas HISTORIA / ESTADO")
        except Exception as e:
            st.error(str(e))

# ============ 6. GESTION ============
with tab6:
    st.header("Gestión")
    medicos_n = 0
    if len(df) > 0:
        col_m = [c for c in df.columns if "MEDICO" in str(c).upper()]
        if col_m:
            medicos_n = df[col_m[0]].nunique()
    st.write(f"Total registros: **{len(df)}** | Médicos: **{medicos_n}**")
    st.divider()
    if st.button("🗑️ Borrar TODOS los honorarios y empezar de cero"):
        st.session_state.df = pd.DataFrame()
        if os.path.exists(ARCHIVO):
            os.remove(ARCHIVO)
        st.success("Borrado todo. Total ahora: 0")
        st.rerun()

# ============ 7. VERIFICACION ============
with tab7:
    st.header("Verificación - Mes/Año")
    if len(df) == 0:
        st.info("Sin datos.")
    else:
        st.dataframe(df, use_container_width=True)