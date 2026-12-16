import streamlit as st
import pandas as pd
import numpy as np
import re
import unicodedata
from io import BytesIO

st.set_page_config(page_title="Honorarios Médicos - SEMEDIC", layout="wide")

# ---------- FUNCIONES DE LIMPIEZA ----------
def quitar_tildes(texto):
    if not isinstance(texto, str):
        return texto
    return ''.join(c for c in unicodedata.normalize('NFD', texto) if unicodedata.category(c) != 'Mn')

def normalizar_columna(col):
    col = str(col).strip().lower()
    col = quitar_tildes(col)
    col = re.sub(r'[^a-z0-9 ]', ' ', col)
    col = re.sub(r'\s+', ' ', col).strip()
    return col

def limpiar_valor(x):
    """Convierte $1.200,50 / 1,200.50 / ' 1.200 ' / texto a float. Si no puede, devuelve 0.0"""
    if pd.isna(x):
        return 0.0
    if isinstance(x, (int, float, np.integer, np.floating)):
        return float(x)
    s = str(x).strip()
    if s == '' or s.lower() in ['nan', 'none', 'null', '-']:
        return 0.0
    # Quita $, espacios, etc.
    s = s.replace('$', '').replace('USD', '').replace(' ', '').strip()
    # Si tiene . y , -> 1.200,50 = 1200.50
    if '.' in s and ',' in s:
        # El último separador es el decimal
        if s.rfind(',') > s.rfind('.'):
            s = s.replace('.', '').replace(',', '.')
        else:
            s = s.replace(',', '')
    elif ',' in s:
        # Solo coma: puede ser decimal o miles
        # Si tiene 1 coma y 2 decimales al final -> decimal
        partes = s.split(',')
        if len(partes) == 2 and len(partes[1]) == 2:
            s = s.replace(',', '.')
        else:
            s = s.replace(',', '')
    try:
        return float(s)
    except:
        return 0.0

def buscar_columna(df_norm, posibles):
    """Busca una columna por varios nombres posibles normalizados"""
    for p in posibles:
        pn = normalizar_columna(p)
        if pn in df_norm:
            return df_norm[pn]
    # Búsqueda parcial
    for p in posibles:
        pn = normalizar_columna(p)
        for col_norm, col_real in df_norm.items():
            if pn in col_norm or col_norm in pn:
                return col_real
    return None

def formato_dolar(x):
    return f"${x:,.2f}"

# ---------- TITULO ----------
st.title("Honorarios Médicos")
st.markdown("**SEMEDIC** - Gestión de Honorarios Médicos")
st.divider()

# ---------- CARGA DE ARCHIVO ----------
archivo = st.file_uploader("Sube tu archivo Excel de Honorarios", type=["xlsx", "xls"])

if archivo is None:
    st.info("👆 Sube tu archivo Excel para ver los valores. Debe tener las columnas de Valor de Código, Valor a Pagar y Valor Objetado.")
    st.stop()

try:
    df = pd.read_excel(archivo, dtype=str)  # Leemos todo como texto para limpiar nosotros
except Exception as e:
    st.error(f"Error al leer el Excel: {e}")
    st.stop()

if df.empty:
    st.warning("El Excel está vacío.")
    st.stop()

# Guardamos nombres originales y creamos mapa normalizado
mapa_norm = {normalizar_columna(c): c for c in df.columns}

# ---------- MAPEO DE COLUMNAS IMPORTANTES ----------
col_valor_codigo = buscar_columna(mapa_norm, ["Valor de Codigo", "Valor Codigo", "Valor", "Valor del Codigo", "VALOR CODIGO"])
col_valor_pagar = buscar_columna(mapa_norm, ["Valor Total a Pagar Medico", "Valor a Pagar Medico", "Valor Total a Pagar", "Valor a Pagar", "Total a Pagar"])
col_valor_objetado = buscar_columna(mapa_norm, ["Valor Objetado", "Objetado", "Valor Objetado Medico"])
col_paciente = buscar_columna(mapa_norm, ["Paciente", "Nombre Paciente", "Nombres Paciente"])
col_medico = buscar_columna(mapa_norm, ["Nombres Medico", "Nombre Medico", "Medico", "Nombres del Medico"])
col_cedula_medico = buscar_columna(mapa_norm, ["Cedula Medico", "Cédula Médico", "Cedula del Medico"])
col_estado_tramite = buscar_columna(mapa_norm, ["Estado Tramite", "Estado de Tramite", "Estado del Tramite"])
col_estado_pago = buscar_columna(mapa_norm, ["Estado Pago Medico", "Estado de Pago Medico", "Estado Pago"])
col_fecha_ingreso = buscar_columna(mapa_norm, ["Fecha Ingreso", "Fecha de Ingreso"])
col_anio = buscar_columna(mapa_norm, ["Año", "Anio", "Año Ingreso"])
col_lote = buscar_columna(mapa_norm, ["Nro de Lote", "Numero de Lote", "Lote", "Nro Lote"])
col_codigo = buscar_columna(mapa_norm, ["Codigo", "Código"])
col_descripcion = buscar_columna(mapa_norm, ["Descripcion Codigo", "Descripcion del Codigo", "Descripcion"])

# Si no encuentra las columnas de valor, avisamos
if not col_valor_codigo:
    st.error(f"No encontré la columna de Valor de Código. Columnas que tiene tu Excel: {list(df.columns)}")
    st.stop()

# ---------- LIMPIEZA DE VALORES - AQUÍ ESTABA EL ERROR DEL $0.00 ----------
# Creamos columnas limpias numéricas SIEMPRE
df['_VALOR_CODIGO_NUM'] = df[col_valor_codigo].apply(limpiar_valor) if col_valor_codigo else 0.0
df['_VALOR_PAGAR_NUM'] = df[col_valor_pagar].apply(limpiar_valor) if col_valor_pagar else 0.0
df['_VALOR_OBJETADO_NUM'] = df[col_valor_objetado].apply(limpiar_valor) if col_valor_objetado else 0.0

# Limpiar fechas y año
if col_fecha_ingreso:
    df['_FECHA_INGRESO_DT'] = pd.to_datetime(df[col_fecha_ingreso], errors='coerce', dayfirst=True)
    df['_ANIO'] = df['_FECHA_INGRESO_DT'].dt.year
else:
    df['_ANIO'] = pd.to_numeric(df[col_anio], errors='coerce') if col_anio else 2026

# Para mostrar, usamos las columnas numéricas limpias
df['Valor de Código'] = df['_VALOR_CODIGO_NUM']
df['Valor Total a Pagar Médico'] = df['_VALOR_PAGAR_NUM']
df['Valor Objetado'] = df['_VALOR_OBJETADO_NUM']

# ---------- FILTROS ----------
st.subheader("Filtros")
c1, c2, c3, c4 = st.columns(4)

with c1:
    buscar_paciente = st.text_input("🔍 Buscar Paciente")
with c2:
    anios_disponibles = sorted([int(x) for x in df['_ANIO'].dropna().unique()]) if df['_ANIO'].notna().any() else []
    anio_sel = st.selectbox("Selecciona el año", ["Todos"] + anios_disponibles)
with c3:
    medicos = ["Todos"] + sorted(df[col_medico].dropna().astype(str).unique().tolist()) if col_medico else ["Todos"]
    medico_sel = st.selectbox("Médico", medicos)
with c4:
    estados_tramite = ["Todos"] + sorted(df[col_estado_tramite].dropna().astype(str).unique().tolist()) if col_estado_tramite else ["Todos"]
    estado_tramite_sel = st.selectbox("Estado Trámite", estados_tramite)

c5, c6, c7, c8 = st.columns(4)
with c5:
    estados_pago = ["Todos"] + sorted(df[col_estado_pago].dropna().astype(str).unique().tolist()) if col_estado_pago else ["Todos"]
    estado_pago_sel = st.selectbox("Estado Pago Médico", estados_pago)
with c6:
    lotes = ["Todos"] + sorted(df[col_lote].dropna().astype(str).unique().tolist()) if col_lote else ["Todos"]
    lote_sel = st.selectbox("Nro de Lote", lotes)
with c7:
    cedulas = ["Todos"] + sorted(df[col_cedula_medico].dropna().astype(str).unique().tolist()) if col_cedula_medico else ["Todos"]
    cedula_sel = st.selectbox("Cédula Médico", cedulas)

# ---------- APLICAR FILTROS ----------
df_f = df.copy()

if buscar_paciente and col_paciente:
    df_f = df_f[df_f[col_paciente].astype(str).str.lower().str.contains(buscar_paciente.lower(), na=False)]

if anio_sel != "Todos":
    df_f = df_f[df_f['_ANIO'] == int(anio_sel)]

if medico_sel != "Todos" and col_medico:
    df_f = df_f[df_f[col_medico].astype(str) == medico_sel]

if estado_tramite_sel != "Todos" and col_estado_tramite:
    df_f = df_f[df_f[col_estado_tramite].astype(str) == estado_tramite_sel]

if estado_pago_sel != "Todos" and col_estado_pago:
    df_f = df_f[df_f[col_estado_pago].astype(str) == estado_pago_sel]

if lote_sel != "Todos" and col_lote:
    df_f = df_f[df_f[col_lote].astype(str) == lote_sel]

if cedula_sel != "Todos" and col_cedula_medico:
    df_f = df_f[df_f[col_cedula_medico].astype(str) == cedula_sel]

# ---------- INDICADORES - AHORA SÍ SUMAN BIEN ----------
total_registros = len(df_f)
total_codigo = df_f['Valor de Código'].sum()
total_pagar = df_f['Valor Total a Pagar Médico'].sum()
total_objetado = df_f['Valor Objetado'].sum()

m1, m2, m3, m4 = st.columns(4)
m1.metric("Registros", f"{total_registros:,}")
m2.metric("Valor de Código", formato_dolar(total_codigo))
m3.metric("Valor Total a Pagar Médico", formato_dolar(total_pagar))
m4.metric("Valor Objetado", formato_dolar(total_objetado))

st.divider()

# ---------- RESÚMENES ----------
r1, r2 = st.columns(2)

with r1:
    st.subheader("Resumen por Estado Pago Médico")
    if col_estado_pago:
        resumen_pago = df_f.groupby(df_f[col_estado_pago].astype(str)).agg(
            Registros=('Valor de Código', 'size'),
            Valor=('Valor de Código', 'sum')
        ).reset_index().rename(columns={col_estado_pago: 'Estado Pago Médico'})
        resumen_pago['Valor'] = resumen_pago['Valor'].apply(formato_dolar)
        st.dataframe(resumen_pago, use_container_width=True, hide_index=True)
    else:
        st.info("No hay columna Estado Pago Médico")

with r2:
    st.subheader("Resumen por Estado de Trámite")
    if col_estado_tramite:
        resumen_tramite = df_f.groupby(df_f[col_estado_tramite].astype(str)).agg(
            Registros=('Valor de Código', 'size'),
            Valor=('Valor de Código', 'sum')
        ).reset_index().rename(columns={col_estado_tramite: 'Estado de Trámite'})
        resumen_tramite['Valor'] = resumen_tramite['Valor'].apply(formato_dolar)
        st.dataframe(resumen_tramite, use_container_width=True, hide_index=True)
    else:
        st.info("No hay columna Estado Trámite")

st.divider()

# ---------- TABLA DETALLADA ----------
st.subheader(f"Detalle - {total_registros} registros")

# Columnas a mostrar en orden bonito, solo las que existan
columnas_mostrar = []
for c in [col_lote, col_fecha_ingreso, col_cedula_medico, col_medico, col_codigo, col_descripcion,
          col_paciente, "Valor de Código", "Valor Total a Pagar Médico", "Valor Objetado",
          col_estado_tramite, col_estado_pago]:
    if c and c in df_f.columns and c not in columnas_mostrar:
        columnas_mostrar.append(c)

# Agregamos el resto de columnas originales al final si no están
for c in df.columns:
    if c.startswith('_') or c in columnas_mostrar:
        continue
    if c not in ["Valor de Código", "Valor Total a Pagar Médico", "Valor Objetado"]:
        columnas_mostrar.append(c)

df_mostrar = df_f[columnas_mostrar].copy()

# Formatear valores en la tabla
for col in ["Valor de Código", "Valor Total a Pagar Médico", "Valor Objetado"]:
    if col in df_mostrar.columns:
        df_mostrar[col] = df_mostrar[col].apply(formato_dolar)

st.dataframe(df_mostrar, use_container_width=True, hide_index=True)

# ---------- DESCARGAR ----------
def convertir_a_excel(df_out):
    output = BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df_out.to_excel(writer, index=False, sheet_name='Honorarios')
    return output.getvalue()

st.download_button(
    "📥 Descargar Excel Filtrado",
    data=convertir_a_excel(df_f[columnas_mostrar]),
    file_name="honorarios_filtrado.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)
