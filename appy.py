import streamlit as st
import pandas as pd
import sqlite3
import hashlib
import os
from datetime import datetime

st.set_page_config(page_title="SEMEDIC - Honorarios", layout="wide")

DB = "semedic.db"

# ================= LOGIN =================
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

# ================= BASE DE DATOS =================
def get_conn():
    return sqlite3.connect(DB, check_same_thread=False)

def init_db():
    conn = get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS honorarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            historia TEXT,
            paciente TEXT,
            medico TEXT,
            especialidad TEXT,
            fecha TEXT,
            procedimiento TEXT,
            valor REAL,
            estado TEXT DEFAULT 'PENDIENTE',
            mes INTEGER,
            anio INTEGER,
            hash_unico TEXT UNIQUE
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS archivos_cargados (
            hash_archivo TEXT PRIMARY KEY,
            nombre TEXT,
            fecha_carga TEXT,
            registros INTEGER
        )
    """)
    conn.commit()
    conn.close()

init_db()

def hacer_hash_unico(fila):
    # Esta es la llave para no duplicar: mismo paciente + medico + fecha + procedimiento + valor
    texto = f"{str(fila.get('PACIENTE','')).strip().upper()}|{str(fila.get('MEDICO','')).strip().upper()}|{str(fila.get('FECHA','')).strip()}|{str(fila.get('PROCEDIMIENTO','')).strip().upper()}|{str(fila.get('VALOR','')).strip()}"
    return hashlib.md5(texto.encode()).hexdigest()

def hash_archivo(bytes_archivo):
    return hashlib.md5(bytes_archivo).hexdigest()

def contar_total():
    conn = get_conn()
    try:
        n = conn.execute("SELECT COUNT(*) FROM honorarios").fetchone()[0]
    except:
        n = 0
    conn.close()
    return n

def cargar_datos(limit=5000):
    conn = get_conn()
    try:
        df = pd.read_sql(f"SELECT * FROM honorarios ORDER BY id DESC LIMIT {limit}", conn)
    except:
        df = pd.DataFrame()
    conn.close()
    return df

# ================= MENU =================
st.sidebar.title("SEMEDIC")
st.sidebar.write(f"Total registros: **{contar_total()}**")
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

# ================= 1. DIRECTORIO =================
with tab1:
    st.header("Directorio Médico")
    df = cargar_datos(5000)
    if len(df) > 0 and "medico" in df.columns:
        dir_df = df[["medico", "especialidad"]].drop_duplicates().sort_values("medico")
        dir_df.columns = ["Médico", "Especialidad"]
        st.dataframe(dir_df, use_container_width=True)
        st.write(f"Médicos: {len(dir_df)}")
    else:
        st.info("Sin datos todavía. Importa un archivo.")

# ================= 2. HONORARIOS =================
with tab2:
    st.header("Honorarios Médicos")
    df = cargar_datos(2000)
    if len(df) == 0:
        st.info("Sin registros.")
    else:
        col1, col2, col3 = st.columns(3)
        medico_f = col1.selectbox("Filtrar por médico", ["TODOS"] + sorted(df["medico"].dropna().unique().tolist()))
        estado_f = col2.selectbox("Filtrar por estado", ["TODOS"] + sorted(df["estado"].dropna().unique().tolist()))
        busqueda = col3.text_input("Buscar paciente / historia")

        df_f = df.copy()
        if medico_f != "TODOS":
            df_f = df_f[df_f["medico"] == medico_f]
        if estado_f != "TODOS":
            df_f = df_f[df_f["estado"] == estado_f]
        if busqueda:
            df_f = df_f[df_f["paciente"].astype(str).str.contains(busqueda, case=False, na=False) |
                         df_f["historia"].astype(str).str.contains(busqueda, case=False, na=False)]

        st.write(f"Mostrando {len(df_f)} de {len(df)} (últimos 2000 para que no se trabe)")
        st.dataframe(df_f, use_container_width=True)
        if "valor" in df_f.columns:
            st.metric("Total mostrado", f"${df_f['valor'].sum():,.2f}")

# ================= 3. SIN MEDICO =================
with tab3:
    st.header("Sin Médico Asignado")
    df = cargar_datos(5000)
    if len(df) > 0:
        sin = df[(df["medico"].isna()) | (df["medico"] == "") | (df["medico"].str.strip() == "")]
        st.write(f"Registros sin médico: {len(sin)}")
        st.dataframe(sin, use_container_width=True)
    else:
        st.info("Sin datos.")

# ================= 4. IMPORTAR - CON CANDADO ANTI-DUPLICADO =================
with tab4:
    st.header("Importar Archivos")
    st.warning("⚠️ IMPORTANTE: Importa cada Excel UNA SOLA VEZ. La app ahora bloquea si intentas subir el mismo archivo 2 veces.")
    
    uploaded = st.file_uploader("Sube tu Excel (.xlsx)", type=["xlsx", "xls", "csv"])
    
    if uploaded is not None:
        bytes_file = uploaded.getvalue()
        h_archivo = hash_archivo(bytes_file)
        
        # CANDADO 1: ¿Este archivo ya se cargó?
        conn = get_conn()
        existe = conn.execute("SELECT * FROM archivos_cargados WHERE hash_archivo=?", (h_archivo,)).fetchone()
        conn.close()
        
        if existe:
            st.error(f"⛔ ESTE ARCHIVO YA FUE CARGADO EL {existe[2]} con {existe[3]} registros. NO se importó nada para no triplicar.")
            st.stop()
        
        # Leer archivo
        try:
            if uploaded.name.endswith(".csv"):
                df_new = pd.read_csv(uploaded)
            else:
                df_new = pd.read_excel(uploaded)
        except Exception as e:
            st.error(f"Error leyendo archivo: {e}")
            st.stop()
        
        # Normalizar nombres de columnas
        df_new.columns = [str(c).strip().upper() for c in df_new.columns]
        st.write(f"Archivo leído: {len(df_new)} filas")
        st.dataframe(df_new.head(5))
        
        # Mapeo flexible: acepta varios nombres
        mapa = {}
        for col in df_new.columns:
            if col in ["HISTORIA", "HC", "HCL", "HISTORIA CLINICA"]:
                mapa[col] = "HISTORIA"
            elif col in ["PACIENTE", "NOMBRE", "NOMBRE PACIENTE", "PACIENTE NOMBRE"]:
                mapa[col] = "PACIENTE"
            elif col in ["MEDICO", "MÉDICO", "DOCTOR", "MEDICO TRATANTE"]:
                mapa[col] = "MEDICO"
            elif col in ["ESPECIALIDAD", "ESPECIALIDAD MEDICA"]:
                mapa[col] = "ESPECIALIDAD"
            elif col in ["FECHA", "FECHA ATENCION", "FECHA_ATENCION"]:
                mapa[col] = "FECHA"
            elif col in ["PROCEDIMIENTO", "PROCEDIMIENTO REALIZADO", "DIAGNOSTICO", "DETALLE"]:
                mapa[col] = "PROCEDIMIENTO"
            elif col in ["VALOR", "MONTO", "HONORARIO", "TOTAL", "VALOR HONORARIO"]:
                mapa[col] = "VALOR"
            elif col in ["ESTADO", "ESTADO FACTURACION"]:
                mapa[col] = "ESTADO"
            elif col in ["MES", "MES FACTURACION"]:
                mapa[col] = "MES"
            elif col in ["AÑO", "ANIO", "ANO"]:
                mapa[col] = "ANIO"
        
        df_new = df_new.rename(columns=mapa)
        
        # Asegurar columnas
        for c in ["HISTORIA","PACIENTE","MEDICO","ESPECIALIDAD","FECHA","PROCEDIMIENTO","VALOR","ESTADO","MES","ANIO"]:
            if c not in df_new.columns:
                df_new[c] = ""
        
        # CANDADO 2: Quitar duplicados DENTRO del mismo Excel
        antes = len(df_new)
        df_new = df_new.drop_duplicates()
        df_new["hash_unico"] = df_new.apply(hacer_hash_unico, axis=1)
        df_new = df_new.drop_duplicates(subset=["hash_unico"], keep="first")
        quitados_interno = antes - len(df_new)
        if quitados_interno > 0:
            st.info(f"🧹 Se eliminaron {quitados_interno} filas duplicadas DENTRO del mismo archivo.")
        
        # CANDADO 3: Quitar los que YA están en la base
        conn = get_conn()
        try:
            hashes_existentes = set(pd.read_sql("SELECT hash_unico FROM honorarios", conn)["hash_unico"].tolist())
        except:
            hashes_existentes = set()
        conn.close()
        
        df_new = df_new[~df_new["hash_unico"].isin(hashes_existentes)]
        st.success(f"✅ Listo para importar: {len(df_new)} registros NUEVOS (sin duplicados). Si subes este archivo otra vez, se bloqueará.)")
        
        # Botón de confirmación con protección anti-doble-clic
        if "confirmar_import" not in st.session_state:
            st.session_state.confirmar_import = False
        
        if st.button("✅ CONFIRMAR E IMPORTAR - SOLO UNA VEZ", type="primary"):
            if len(df_new) == 0:
                st.warning("No hay registros nuevos para importar. Todo ya estaba cargado.")
            else:
                conn = get_conn()
                # INSERT OR IGNORE: si el hash ya existe, SQLite lo ignora, no duplica
                for _, row in df_new.iterrows():
                    conn.execute("""
                        INSERT OR IGNORE INTO honorarios 
                        (historia,paciente,medico,especialidad,fecha,procedimiento,valor,estado,mes,anio,hash_unico)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    """, (str(row["HISTORIA"]), str(row["PACIENTE"]), str(row["MEDICO"]), str(row["ESPECIALIDAD"]),
                          str(row["FECHA"]), str(row["PROCEDIMIENTO"]), float(str(row["VALOR"]).replace(",","").replace("$","") or 0) if str(row["VALOR"]).strip() not in ["", "nan", "None"] else 0,
                          str(row["ESTADO"] or "PENDIENTE"), row["MES"], row["ANIO"], row["hash_unico"]))
                # Guardar hash del archivo para bloquear futuros intentos
                conn.execute("INSERT INTO archivos_cargados VALUES (?,?,?,?)",
                             (h_archivo, uploaded.name, datetime.now().strftime("%Y-%m-%d %H:%M"), len(df_new)))
                conn.commit()
                conn.close()
                st.success(f"🎉 Importado correctamente: {len(df_new)} registros. Recarga la página.")
                st.balloons()
                st.rerun()

# ================= 5. ACTUALIZAR ESTADOS =================
with tab5:
    st.header("Actualizar Estados por Excel")
    st.info("Sube un Excel con HISTORIA + ESTADO para actualizar. No duplica, solo actualiza.")
    up2 = st.file_uploader("Excel de estados", type=["xlsx","csv"], key="estados")
    if up2 is not None:
        try:
            df_est = pd.read_excel(up2) if up2.name.endswith("xlsx") else pd.read_csv(up2)
            df_est.columns = [str(c).strip().upper() for c in df_est.columns]
            st.dataframe(df_est.head())
            if st.button("Actualizar estados"):
                conn = get_conn()
                cont = 0
                for _, r in df_est.iterrows():
                    hist = str(r.get("HISTORIA",""))
                    est = str(r.get("ESTADO",""))
                    if hist and est:
                        cur = conn.execute("UPDATE honorarios SET estado=? WHERE historia=?", (est, hist))
                        cont += cur.rowcount
                conn.commit()
                conn.close()
                st.success(f"Actualizados: {cont} registros")
        except Exception as e:
            st.error(str(e))

# ================= 6. GESTION =================
with tab6:
    st.header("Gestión")
    total = contar_total()
    conn = get_conn()
    try:
        medicos = conn.execute("SELECT COUNT(DISTINCT medico) FROM honorarios").fetchone()[0]
    except:
        medicos = 0
    conn.close()
    st.write(f"Total registros: **{total}** | Médicos: **{medicos}**")
    
    st.divider()
    st.subheader("Archivos ya cargados (para que no los repitas)")
    conn = get_conn()
    try:
        df_arch = pd.read_sql("SELECT nombre as Archivo, fecha_carga as Fecha, registros as Registros FROM archivos_cargados ORDER BY fecha_carga DESC", conn)
        st.dataframe(df_arch, use_container_width=True)
    except:
        st.info("Ningún archivo cargado todavía.")
    conn.close()
    
    st.divider()
    st.error("Zona peligrosa")
    if st.button("🗑️ Borrar TODOS los honorarios y empezar de cero"):
        conn = get_conn()
        conn.execute("DELETE FROM honorarios")
        conn.execute("DELETE FROM archivos_cargados")
        conn.commit()
        conn.close()
        st.success("Borrado todo. Total ahora: 0. Ya puedes importar limpio.")
        st.rerun()

# ================= 7. VERIFICACION MES/AÑO =================
with tab7:
    st.header("Verificación - Mes / Año")
    df = cargar_datos(10000)
    if len(df) == 0:
        st.info("Sin datos.")
    else:
        # Intentar sacar mes/año de fecha si no hay columnas
        if df["mes"].astype(str).str.strip().eq("").all():
            try:
                df["fecha_dt"] = pd.to_datetime(df["fecha"], errors="coerce")
                df["mes"] = df["fecha_dt"].dt.month
                df["anio"] = df["fecha_dt"].dt.year
            except:
                pass
        
        meses = sorted(df["mes"].dropna().unique().tolist())
        anios = sorted(df["anio"].dropna().unique().tolist())
        c1, c2 = st.columns(2)
        mes_sel = c1.selectbox("Mes", ["TODOS"] + [str(m) for m in meses])
        anio_sel = c2.selectbox("Año", ["TODOS"] + [str(a) for a in anios])
        
        df_v = df.copy()
        if mes_sel != "TODOS":
            df_v = df_v[df_v["mes"].astype(str) == mes_sel]
        if anio_sel != "TODOS":
            df_v = df_v[df_v["anio"].astype(str) == anio_sel]
        
        st.write(f"Registros: {len(df_v)}")
        if "valor" in df_v.columns:
            st.metric("Total", f"${df_v['valor'].sum():,.2f}")
        st.dataframe(df_v, use_container_width=True)

