import streamlit as st
import pandas as pd
import os
from io import BytesIO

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

# ============ FUNCIONES ============
def cargar_datos():
    if os.path.exists(ARCHIVO):
        try:
            return pd.read_csv(ARCHIVO)
        except:
            return pd.DataFrame()
    return pd.DataFrame()

def guardar_datos(df):
    df.to_csv(ARCHIVO, index=False)

def descargar_excel(df, nombre):
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Honorarios")
    return output.getvalue()

if "df" not in st.session_state:
    st.session_state.df = cargar_datos()
df = st.session_state.df

# Normalizar columnas para que siempre funcione
if len(df) > 0:
    df.columns = [str(c).strip().upper() for c in df.columns]
    st.session_state.df = df

# ============ SIDEBAR ============
st.sidebar.title("SEMEDIC")
st.sidebar.write(f"Total registros: **{len(df)}**")
if len(df) > 0 and "VALOR DE CODIGO" in df.columns:
    total_val = pd.to_numeric(df["VALOR DE CODIGO"], errors="coerce").sum()
    st.sidebar.metric("Valor total", f"${total_val:,.2f}")
if st.sidebar.button("Cerrar sesión"):
    st.session_state.login = False
    st.rerun()

tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
    "Directorio Médico", "Honorarios Médicos", "Sin Médico Asignado",
    "Importar Archivos", "Actualizar Estados por Excel",
    "Gestión", "Verificación - Mes/Año"
])

# ============ 1. DIRECTORIO ============
with tab1:
    st.header("Directorio Médico")
    if len(df) > 0 and "NOMBRE DEL MEDICO" in df.columns:
        d = df[["NOMBRE DEL MEDICO","ESPECIALIDAD"]].drop_duplicates().sort_values("NOMBRE DEL MEDICO")
        st.dataframe(d, use_container_width=True)
        st.write(f"Médicos: {len(d)}")
        # Descargar directorio
        st.download_button("⬇️ Descargar Directorio en Excel", descargar_excel(d, "directorio.xlsx"), "directorio_medico.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    else:
        st.info("Sin datos.")

# ============ 2. HONORARIOS - ESTA ES LA QUE TENIAS ============
with tab2:
    st.header("Honorarios Médicos")
    if len(df) == 0:
        st.info("Sin registros. Importa en FORMATO FINAL.")
    else:
        c1, c2, c3, c4 = st.columns(4)
        lista_medicos = ["TODOS"] + sorted(df["NOMBRE DEL MEDICO"].dropna().unique().tolist()) if "NOMBRE DEL MEDICO" in df.columns else ["TODOS"]
        medico_sel = c1.selectbox("Filtrar por Médico", lista_medicos)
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

        # --- RESUMEN PAGO DEL MEDICO (como lo tenías) ---
        if len(df_f) > 0:
            valor_codigo = pd.to_numeric(df_f["VALOR DE CODIGO"], errors="coerce").fillna(0).sum() if "VALOR DE CODIGO" in df_f.columns else 0
            valor_pagar = pd.to_numeric(df_f["VALOR TOTAL A PAGAR"], errors="coerce").fillna(0).sum() if "VALOR TOTAL A PAGAR" in df_f.columns else 0
            valor_objetado = pd.to_numeric(df_f["VALOR OBJETADO"], errors="coerce").fillna(0).sum() if "VALOR OBJETADO" in df_f.columns else 0
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Registros filtrados", len(df_f))
            m2.metric("Valor de Código", f"${valor_codigo:,.2f}")
            m3.metric("Valor Total a Pagar Médico", f"${valor_pagar:,.2f}")
            m4.metric("Valor Objetado", f"${valor_objetado:,.2f}")

            if "ESTADO DE PAGO TRAMITE PRIMERA VEZ" in df_f.columns:
                st.subheader("Resumen por Estado de Trámite")
                resumen = df_f.groupby("ESTADO DE PAGO TRAMITE PRIMERA VEZ").size().reset_index(name="Cantidad")
                if "VALOR TOTAL A PAGAR" in df_f.columns:
                    resumen["Valor Total"] = df_f.groupby("ESTADO DE PAGO TRAMITE PRIMERA VEZ")["VALOR TOTAL A PAGAR"].apply(lambda x: pd.to_numeric(x, errors="coerce").sum()).values
                st.dataframe(resumen, use_container_width=True)

            st.dataframe(df_f, use_container_width=True)

            # --- DESCARGAR EXCEL FILTRADO POR MEDICO (lo que me pides) ---
            nombre_archivo = f"honorarios_{medico_sel.replace(' ','_') if medico_sel!='TODOS' else 'todos'}.xlsx"
            st.download_button(
                f"⬇️ DESCARGAR INFORME EN EXCEL - {medico_sel}",
                descargar_excel(df_f, nombre_archivo),
                nombre_archivo,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary"
            )
        else:
            st.warning("No hay registros con ese filtro.")

# ============ 3. SIN MEDICO ============
with tab3:
    st.header("Sin Médico Asignado")
    if len(df) > 0:
        sin = df[df["NOMBRE DEL MEDICO"].isna() | (df["NOMBRE DEL MEDICO"].astype(str).str.strip() == "") | (df["NOMBRE DEL MEDICO"].astype(str) == "nan")]
        st.write(f"Registros sin médico: {len(sin)}")
        st.dataframe(sin, use_container_width=True)
        if len(sin) > 0:
            st.download_button("⬇️ Descargar Sin Médico en Excel", descargar_excel(sin, "sin_medico.xlsx"), "sin_medico.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    else:
        st.info("Sin datos.")

# ============ 4. IMPORTAR - FORMATO FINAL ARREGLADO ============
with tab4:
    st.header("Importar Archivos - FORMATO FINAL")
    st.info("Lee SIEMPRE la hoja FORMATO FINAL. Si el registro ya existe, solo ACTUALIZA, NO duplica.")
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
            st.session_state.df = df_final
            guardar_datos(df_final)
            st.success(f"Listo ✅ Nuevos: {nuevos} | Actualizados: {actualizados} | Total: {len(df_final)}")
            st.rerun()

# ============ 5. ACTUALIZAR ESTADOS ============
with tab5:
    st.header("Actualizar Estados por Excel")
    st.info("Sube Excel con N TRAMITE o PACIENTE + ESTADO. Solo actualiza, no duplica.")
    up2 = st.file_uploader("Excel de estados", type=["xlsx","csv"], key="est")
    if up2 is not None:
        try:
            df_est = pd.read_excel(up2) if up2.name.endswith("xlsx") else pd.read_csv(up2)
            df_est.columns = [str(c).strip().upper() for c in df_est.columns]
            st.dataframe(df_est.head())
            if st.button("Actualizar estados"):
                if len(df) > 0:
                    # Intenta por LLAVE o por N TRAMITE + PACIENTE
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

# ============ 6. GESTION ============
with tab6:
    st.header("Gestión")
    med_n = df["NOMBRE DEL MEDICO"].nunique() if len(df) > 0 and "NOMBRE DEL MEDICO" in df.columns else 0
    st.write(f"Total registros: **{len(df)}** | Médicos: **{med_n}**")
    st.divider()
    if len(df) > 0:
        st.subheader("Resumen por Médico - Pagos")
        resumen_med = df.groupby("NOMBRE DEL MEDICO").agg(
            Registros=("NOMBRES DEL PACIENTE","count"),
            Valor_Total=("VALOR TOTAL A PAGAR", lambda x: pd.to_numeric(x, errors="coerce").sum())
        ).reset_index().sort_values("Valor_Total", ascending=False) if "VALOR TOTAL A PAGAR" in df.columns else df.groupby("NOMBRE DEL MEDICO").size().reset_index(name="Registros")
        st.dataframe(resumen_med, use_container_width=True)
        st.download_button("⬇️ Descargar Resumen por Médico", descargar_excel(resumen_med, "resumen.xlsx"), "resumen_por_medico.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.divider()
    if st.button("🗑️ Borrar TODOS los honorarios y empezar de cero"):
        st.session_state.df = pd.DataFrame()
        if os.path.exists(ARCHIVO):
            os.remove(ARCHIVO)
        st.success("Borrado todo. Total: 0")
        st.rerun()

# ============ 7. VERIFICACION ============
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