import json
import math
from datetime import date, datetime
import gspread
import pandas as pd
import streamlit as st

# ==============================================================================
# CONFIGURACIÓN DE PÁGINA (OPTIMIZADO PARA MÓVIL)
# ==============================================================================
st.set_page_config(
    page_title="Control de Cartera | Cobro Diario",
    page_icon="💵",
    layout="centered",
    initial_sidebar_state="collapsed",
)

HEADERS_PRESTAMOS = [
    "ID_Prestamo",
    "Fecha_Desembolso",
    "Cliente",
    "Zona_Ruta",
    "Padrino_Ref",
    "Nivel_Filtro",
    "Capital_Prestado",
    "Tasa_Interes",
    "Plazo_Dias",
    "Convenio_Capital",
]

HEADERS_MOVIMIENTOS = [
    "ID_Mov",
    "Fecha",
    "Hora",
    "ID_Prestamo",
    "Tipo_Movimiento",
    "Metodo",
    "Entrada",
    "Salida",
    "Nota_Calle",
]


# ==============================================================================
# CONEXIÓN Y OPERACIONES CON GOOGLE SHEETS
# ==============================================================================
@st.cache_resource
def obtener_cliente_gsheets():
    creds_dict = dict(st.secrets["gcp_service_account"])
    if "private_key" in creds_dict:
        creds_dict["private_key"] = creds_dict["private_key"].replace("\\n", "\n")
    return gspread.service_account_from_dict(creds_dict)


def abrir_spreadsheet():
    gc = obtener_cliente_gsheets()
    cfg = st.secrets["gsheets"]
    if "spreadsheet_url" in cfg and cfg["spreadsheet_url"]:
        return gc.open_by_url(cfg["spreadsheet_url"])
    return gc.open(cfg["spreadsheet_name"])


def asegurar_estructura_hojas():
    sh = abrir_spreadsheet()
    titulos_existentes = [ws.title for ws in sh.worksheets()]

    if "prestamos" not in titulos_existentes:
        ws_p = sh.add_worksheet(title="prestamos", rows=1000, cols=len(HEADERS_PRESTAMOS))
        ws_p.append_row(HEADERS_PRESTAMOS, value_input_option="RAW")
    else:
        ws_p = sh.worksheet("prestamos")
        if not ws_p.row_values(1):
            ws_p.append_row(HEADERS_PRESTAMOS, value_input_option="RAW")

    if "movimientos" not in titulos_existentes:
        ws_m = sh.add_worksheet(title="movimientos", rows=3000, cols=len(HEADERS_MOVIMIENTOS))
        ws_m.append_row(HEADERS_MOVIMIENTOS, value_input_option="RAW")
    else:
        ws_m = sh.worksheet("movimientos")
        if not ws_m.row_values(1):
            ws_m.append_row(HEADERS_MOVIMIENTOS, value_input_option="RAW")


def _a_float(valor, default=0.0) -> float:
    try:
        if valor is None or str(valor).strip() == "":
            return default
        return float(str(valor).replace(",", "."))
    except ValueError:
        return default


def _a_int(valor, default=0) -> int:
    try:
        if valor is None or str(valor).strip() == "":
            return default
        return int(float(str(valor).replace(",", ".")))
    except ValueError:
        return default


def _a_bool(valor) -> bool:
    if isinstance(valor, bool):
        return valor
    return str(valor).strip().upper() in ("TRUE", "1", "SI", "SÍ", "VERDADERO")


@st.cache_data(ttl=30, show_spinner=False)
def cargar_datos_db():
    asegurar_estructura_hojas()
    sh = abrir_spreadsheet()

    raw_p = sh.worksheet("prestamos").get_all_records()
    raw_m = sh.worksheet("movimientos").get_all_records()

    prestamos = []
    for r in raw_p:
        if not str(r.get("ID_Prestamo", "")).strip():
            continue
        prestamos.append(
            {
                "ID_Prestamo": str(r["ID_Prestamo"]).strip(),
                "Fecha_Desembolso": str(r["Fecha_Desembolso"]).strip(),
                "Cliente": str(r["Cliente"]).strip(),
                "Zona_Ruta": str(r["Zona_Ruta"]).strip(),
                "Padrino_Ref": str(r["Padrino_Ref"]).strip(),
                "Nivel_Filtro": str(r["Nivel_Filtro"]).strip(),
                "Capital_Prestado": _a_float(r["Capital_Prestado"]),
                "Tasa_Interes": _a_float(r["Tasa_Interes"]),
                "Plazo_Dias": _a_int(r["Plazo_Dias"], 20),
                "Convenio_Capital": _a_bool(r.get("Convenio_Capital", False)),
            }
        )

    movimientos = []
    for r in raw_m:
        if str(r.get("ID_Mov", "")).strip() == "":
            continue
        movimientos.append(
            {
                "ID_Mov": _a_int(r["ID_Mov"]),
                "Fecha": str(r["Fecha"]).strip(),
                "Hora": str(r["Hora"]).strip(),
                "ID_Prestamo": str(r["ID_Prestamo"]).strip(),
                "Tipo_Movimiento": str(r["Tipo_Movimiento"]).strip(),
                "Metodo": str(r["Metodo"]).strip(),
                "Entrada": _a_float(r["Entrada"]),
                "Salida": _a_float(r["Salida"]),
                "Nota_Calle": str(r.get("Nota_Calle", "")).strip(),
            }
        )

    return prestamos, movimientos


def insertar_prestamo_db(nuevo_prestamo: dict):
    sh = abrir_spreadsheet()
    ws_p = sh.worksheet("prestamos")
    fila = [nuevo_prestamo[col] for col in HEADERS_PRESTAMOS]
    ws_p.append_row(fila, value_input_option="RAW")
    st.cache_data.clear()


def insertar_movimiento_db(nuevo_mov: dict):
    sh = abrir_spreadsheet()
    ws_m = sh.worksheet("movimientos")
    fila = [nuevo_mov[col] for col in HEADERS_MOVIMIENTOS]
    ws_m.append_row(fila, value_input_option="RAW")
    st.cache_data.clear()


def activar_convenio_db(id_prestamo: str):
    sh = abrir_spreadsheet()
    ws_p = sh.worksheet("prestamos")
    celda = ws_p.find(id_prestamo, in_column=1)
    if celda:
        col_convenio = HEADERS_PRESTAMOS.index("Convenio_Capital") + 1
        ws_p.update_cell(celda.row, col_convenio, True)
        st.cache_data.clear()


def sobrescribir_db_desde_respaldo(prestamos: list, movimientos: list):
    sh = abrir_spreadsheet()
    ws_p = sh.worksheet("prestamos")
    ws_m = sh.worksheet("movimientos")

    filas_p = [HEADERS_PRESTAMOS] + [
        [p.get(col, "") for col in HEADERS_PRESTAMOS] for p in prestamos
    ]
    filas_m = [HEADERS_MOVIMIENTOS] + [
        [m.get(col, "") for col in HEADERS_MOVIMIENTOS] for m in movimientos
    ]

    ws_p.clear()
    ws_p.update(filas_p, value_input_option="RAW")

    ws_m.clear()
    ws_m.update(filas_m, value_input_option="RAW")
    st.cache_data.clear()


# ==============================================================================
# MOTOR DE CÁLCULO DE CARTERA, ESTADOS Y ALERTAS
# ==============================================================================
def calcular_cartera(prestamos: list, movimientos: list, fecha_corte: date) -> pd.DataFrame:
    df_p = pd.DataFrame(prestamos)
    df_m = pd.DataFrame(movimientos)

    if df_p.empty:
        return pd.DataFrame()

    filas = []
    for _, p in df_p.iterrows():
        pid = p["ID_Prestamo"]
        f_desemb = date.fromisoformat(p["Fecha_Desembolso"])
        capital = float(p["Capital_Prestado"])
        tasa = float(p["Tasa_Interes"])
        plazo = int(p["Plazo_Dias"])
        convenio = bool(p.get("Convenio_Capital", False))

        total_a_cobrar = round(capital * (1.0 + tasa), 2)
        cuota_diaria = round(total_a_cobrar / plazo, 2) if plazo > 0 else total_a_cobrar

        if not df_m.empty:
            movs_p = df_m[
                (df_m["ID_Prestamo"] == pid)
                & (df_m["Entrada"] > 0)
                & (df_m["Fecha"] <= fecha_corte.isoformat())
            ]
        else:
            movs_p = pd.DataFrame()

        total_cobrado = round(float(movs_p["Entrada"].sum()), 2) if not movs_p.empty else 0.0
        capital_por_recuperar = round(max(0.0, capital - total_cobrado), 2)
        saldo_pendiente = round(max(0.0, total_a_cobrar - total_cobrado), 2)
        cuotas_pagadas = round(total_cobrado / cuota_diaria, 2) if cuota_diaria > 0 else 0.0

        dias_transcurridos = max(0, (fecha_corte - f_desemb).days)
        esperado_a_hoy = round(min(total_a_cobrar, dias_transcurridos * cuota_diaria), 2)
        monto_atrasado = round(max(0.0, esperado_a_hoy - total_cobrado), 2)

        if saldo_pendiente <= 0.01:
            dias_mora = 0
        elif cuota_diaria > 0 and monto_atrasado > 0.01:
            dias_mora = int(math.ceil(monto_atrasado / cuota_diaria))
        else:
            dias_mora = 0

        if not movs_p.empty:
            movs_ord = movs_p.sort_values(by=["Fecha", "ID_Mov"], ascending=False)
            ultimo_pago_str = movs_ord.iloc[0]["Fecha"]
            dias_sin_abono = (fecha_corte - date.fromisoformat(ultimo_pago_str)).days
            ultimos_3 = movs_ord.head(3)["Tipo_Movimiento"].tolist()
            parciales_seguidos = len(ultimos_3) == 3 and all(t == "Abono_Parcial" for t in ultimos_3)
        else:
            ultimo_pago_str = "Sin abonos"
            dias_sin_abono = dias_transcurridos
            parciales_seguidos = False

        pct_avance = (total_cobrado / total_a_cobrar) if total_a_cobrar > 0 else 0.0

        if saldo_pendiente <= 0.01:
            estado = "LIQUIDADO"
        elif convenio:
            estado = "CONVENIO DE CAPITAL"
        elif dias_mora >= 7:
            estado = "MORA CRÍTICA (+7 DÍAS)"
        elif 3 <= dias_mora <= 6:
            estado = "EN RESCATE (3-6 DÍAS)"
        elif 1 <= dias_mora <= 2:
            estado = "ATRASO LEVE (1-2 DÍAS)"
        elif pct_avance >= 0.80 and dias_mora == 0:
            estado = "VENTANA DE RENOVACIÓN"
        else:
            estado = "ACTIVO AL DÍA"

        if saldo_pendiente <= 0.01:
            alerta = "✅ Cerrado (Evaluar nuevo ciclo)"
            prioridad = 7
        elif dias_sin_abono >= 3 and dias_transcurridos >= 3:
            alerta = "🚨 ROJA: Desconexión Total (+3d en cero) -> Visita sorpresa"
            prioridad = 1
        elif dias_mora >= 7 and capital_por_recuperar > 0:
            alerta = "🚨 ROJA: Capital en Riesgo (+7d) -> Cobro capital / Padrino"
            prioridad = 1
        elif parciales_seguidos or dias_mora == 2:
            alerta = "🟠 NARANJA: Abonos a cuentagotas -> Exigir cuota completa hoy"
            prioridad = 2
        elif dias_mora == 1:
            alerta = "🟡 AMARILLA: Toque preventivo (1d) -> Pedir abono antes del cierre"
            prioridad = 3
        elif pct_avance >= 0.80 and dias_mora == 0:
            alerta = "🟢 VERDE: Listo para renovar (+80%) -> Llevar efectivo"
            prioridad = 4
        elif capital_por_recuperar == 0 and saldo_pendiente > 0:
            alerta = "🔵 AZUL: Base blindada (Solo utilidad pendiente)"
            prioridad = 5
        else:
            alerta = "⚪ Normal: Cobro en ruta habitual"
            prioridad = 6

        filas.append(
            {
                "ID_Prestamo": pid,
                "Cliente": p["Cliente"],
                "Zona_Ruta": p["Zona_Ruta"],
                "Padrino_Ref": p["Padrino_Ref"],
                "Nivel_Filtro": p["Nivel_Filtro"],
                "Fecha_Desembolso": p["Fecha_Desembolso"],
                "Capital_Prestado": capital,
                "Total_A_Cobrar": total_a_cobrar,
                "Plazo_Dias": plazo,
                "Cuota_Diaria": cuota_diaria,
                "Total_Cobrado": total_cobrado,
                "Capital_Por_Recuperar": capital_por_recuperar,
                "Saldo_Pendiente": saldo_pendiente,
                "Cuotas_Pagadas": cuotas_pagadas,
                "Monto_Atrasado": monto_atrasado,
                "Dias_Mora": dias_mora,
                "Ultimo_Pago": ultimo_pago_str,
                "Estado": estado,
                "Alerta_Hoy": alerta,
                "Prioridad": prioridad,
                "Convenio_Capital": convenio,
            }
        )

    df_res = pd.DataFrame(filas)
    return df_res.sort_values(by=["Prioridad", "Dias_Mora"], ascending=[True, False])


def siguiente_id_prestamo(prestamos: list) -> str:
    if not prestamos:
        return "P-001"
    nums = []
    for p in prestamos:
        try:
            nums.append(int(p["ID_Prestamo"].split("-")[1]))
        except (IndexError, ValueError):
            pass
    sig = max(nums) + 1 if nums else len(prestamos) + 1
    return f"P-{sig:03d}"


def siguiente_id_mov(movimientos: list) -> int:
    if not movimientos:
        return 1
    return max(int(m["ID_Mov"]) for m in movimientos) + 1


# ==============================================================================
# INTERFAZ PRINCIPAL
# ==============================================================================
st.title("💵 Control Diario de Cartera")

try:
    prestamos_db, movimientos_db = cargar_datos_db()
except Exception as e:
    st.error(
        "No se pudo conectar con Google Sheets. Verifica la configuración en "
        "`st.secrets` (`[gcp_service_account]` y `[gsheets]`) y que la hoja esté "
        "compartida con el correo de la cuenta de servicio."
    )
    st.code(str(e))
    st.stop()

col_fecha, col_sync = st.columns([3, 1])
fecha_operacion = col_fecha.date_input("Fecha de operación / corte", value=date.today())
with col_sync:
    st.write("")
    st.write("")
    if st.button("🔄 Sincronizar", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

df_cartera = calcular_cartera(prestamos_db, movimientos_db, fecha_operacion)

tab_ruta, tab_filtro, tab_cartera, tab_caja = st.tabs(
    ["📍 Ruta y Cobro", "🔍 Filtro Nuevo", "📊 Cartera y Mora", "💼 Caja y Respaldo"]
)

# ------------------------------------------------------------------------------
# TAB 1: RUTA Y COBRO DIARIO
# ------------------------------------------------------------------------------
with tab_ruta:
    activos = df_cartera[df_cartera["Estado"] != "LIQUIDADO"] if not df_cartera.empty else pd.DataFrame()
    df_movs = pd.DataFrame(movimientos_db)

    cobrado_hoy = (
        df_movs[df_movs["Fecha"] == fecha_operacion.isoformat()]["Entrada"].sum()
        if not df_movs.empty
        else 0.0
    )
    cap_riesgo = activos["Capital_Por_Recuperar"].sum() if not activos.empty else 0.0
    mora_total = activos["Monto_Atrasado"].sum() if not activos.empty else 0.0
    alertas_criticas = len(activos[activos["Prioridad"] <= 3]) if not activos.empty else 0

    c1, c2 = st.columns(2)
    c1.metric("Capital por recuperar", f"${cap_riesgo:,.2f}")
    c2.metric("Cobrado en fecha", f"${cobrado_hoy:,.2f}")

    c3, c4 = st.columns(2)
    c3.metric("Monto atrasado hoy", f"${mora_total:,.2f}")
    c4.metric("Clientes en alerta", f"{alertas_criticas}")

    st.divider()
    st.subheader("⚡ Registrar Cobro o Abono")

    if activos.empty:
        st.info("No hay préstamos activos para cobrar. Registra uno nuevo en 'Filtro Nuevo'.")
    else:
        opciones_prestamo = {
            f"{r['ID_Prestamo']} | {r['Cliente']} (Cuota: ${r['Cuota_Diaria']:.2f} | Saldo: ${r['Saldo_Pendiente']:.2f})": r
            for _, r in activos.iterrows()
        }
        seleccion_label = st.selectbox("Selecciona el cliente en ruta", list(opciones_prestamo.keys()))
        fila_sel = opciones_prestamo[seleccion_label]

        col_t, col_m = st.columns(2)
        tipo_pago = col_t.selectbox(
            "Tipo de entrada",
            ["Cuota_Completa", "Abono_Parcial", "Abono_Adelantado", "Acuerdo_Capital"],
        )
        metodo_pago = col_m.selectbox(
            "Método",
            ["Efectivo", "Pago Móvil", "Transferencia", "Zelle"],
        )

        monto_sugerido = (
            fila_sel["Cuota_Diaria"]
            if tipo_pago == "Cuota_Completa"
            else round(fila_sel["Cuota_Diaria"] / 2, 2)
        )
        monto_recibido = st.number_input(
            "Monto recibido ($)",
            min_value=0.5,
            max_value=float(max(fila_sel["Saldo_Pendiente"], fila_sel["Cuota_Diaria"] * 5)),
            value=float(min(monto_sugerido, fila_sel["Saldo_Pendiente"])),
            step=1.0,
        )
        nota_calle = st.text_input(
            "Nota rápida de calle",
            placeholder="Ej: Pagó puntual / Llovió, abona mitad y completa mañana",
        )

        if st.button("✅ Guardar Cobro en Sheets", type="primary", use_container_width=True):
            nuevo_mov = {
                "ID_Mov": siguiente_id_mov(movimientos_db),
                "Fecha": fecha_operacion.isoformat(),
                "Hora": datetime.now().strftime("%H:%M"),
                "ID_Prestamo": fila_sel["ID_Prestamo"],
                "Tipo_Movimiento": tipo_pago,
                "Metodo": metodo_pago,
                "Entrada": round(float(monto_recibido), 2),
                "Salida": 0.0,
                "Nota_Calle": nota_calle.strip() or tipo_pago,
            }
            with st.spinner("Guardando en Google Sheets..."):
                insertar_movimiento_db(nuevo_mov)
            st.success(f"Registrado ${monto_recibido:.2f} en {fila_sel['ID_Prestamo']}.")
            st.rerun()

    st.divider()
    st.subheader("🔔 Prioridad de Visita Hoy")
    if not activos.empty:
        for _, r in activos.iterrows():
            with st.container(border=True):
                st.markdown(f"**{r['ID_Prestamo']} — {r['Cliente']}** (`{r['Zona_Ruta']}`)")
                st.caption(f"{r['Alerta_Hoy']}")
                st.write(
                    f"Cuota: **${r['Cuota_Diaria']:.2f}** | Atraso: **${r['Monto_Atrasado']:.2f} ({r['Dias_Mora']}d)** | "
                    f"Capital en riesgo: **${r['Capital_Por_Recuperar']:.2f}** | Saldo: **${r['Saldo_Pendiente']:.2f}**"
                )

# ------------------------------------------------------------------------------
# TAB 2: FILTRO Y CALCULADORA DE CUPO
# ------------------------------------------------------------------------------
with tab_filtro:
    st.subheader("1️⃣ Candados de Descarte Inmediato")
    b1 = st.checkbox("Pide dinero para pagar otra deuda o emergencia médica ('tapahuecos')")
    b2 = st.checkbox("No tiene ingreso diario ni semanal comprobable")
    b3 = st.checkbox("Vive/trabaja hace menos de 6 meses en el sitio o sin punto fijo")
    b4 = st.checkbox("Cero referencias verificables o tiene fama de mala paga")

    if any([b1, b2, b3, b4]):
        st.error("🚫 RECHAZADO AUTOMÁTICAMENTE: Cayó en bandera roja. No arriesgues el capital.")
    else:
        st.subheader("2️⃣ Matriz de Riesgo (100 Puntos)")
        pts_arraigo = st.selectbox(
            "Arraigo y Ubicación (Máx 25)",
            [
                (25, "25 pts — Local propio o puesto fijo > 1 año"),
                (15, "15 pts — Local alquilado estable > 6 meses / casa familiar"),
                (0, "0 pts — Ambulante sin punto fijo o recién mudado"),
            ],
            format_func=lambda x: x[1],
        )[0]

        pts_caja = st.selectbox(
            "Frecuencia de Caja (Máx 25)",
            [
                (25, "25 pts — Vende diario al contado (comida, bodega, transporte)"),
                (15, "15 pts — Cobra cada 3-4 días o semanal (taller, barbería)"),
                (5, "5 pts — Cobra quincenal o trabajos esporádicos"),
            ],
            format_func=lambda x: x[1],
        )[0]

        pts_respaldo = st.selectbox(
            "Respaldo Visible en Sitio (Máx 20)",
            [
                (20, "20 pts — Activos propios visibles (neveras, mercancía, equipo)"),
                (10, "10 pts — Poca mercancía pero flujo constante de clientes"),
                (0, "0 pts — Local vacío o mercancía a consignación"),
            ],
            format_func=lambda x: x[1],
        )[0]

        pts_moral = st.selectbox(
            "Garantía Moral / Padrino (Máx 20)",
            [
                (20, "20 pts — Recomendado por cliente VIP mío que responde"),
                (10, "10 pts — Conocido en la zona con buena reputación"),
                (0, "0 pts — Llegó solo sin padrino"),
            ],
            format_func=lambda x: x[1],
        )[0]

        pts_historial = st.selectbox(
            "Historial Conmigo (Máx 10)",
            [
                (10, "10 pts — Ya pagó préstamo anterior sin atrasos"),
                (0, "0 pts — Cliente nuevo"),
            ],
            format_func=lambda x: x[1],
        )[0]

        puntaje_total = pts_arraigo + pts_caja + pts_respaldo + pts_moral + pts_historial

        if puntaje_total < 50:
            nivel_txt = "RECHAZADO (< 50 pts)"
        elif puntaje_total <= 69:
            nivel_txt = "Prueba"
        elif puntaje_total <= 84:
            nivel_txt = "Estándar"
        else:
            nivel_txt = "VIP"

        st.info(f"**Puntaje Total:** {puntaje_total} / 100 pts → Clasificación: **{nivel_txt}**")

        st.subheader("3️⃣ Capacidad de Pago (Regla del 25%)")
        col_f1, col_f2 = st.columns(2)
        venta_dia_malo = col_f1.number_input("Venta en un día malo ($)", min_value=0.0, value=80.0, step=5.0)
        gasto_diario = col_f2.number_input("Reposición y gastos diarios ($)", min_value=0.0, value=48.0, step=5.0)

        flujo_libre = max(0.0, venta_dia_malo - gasto_diario)
        cuota_max_soportada = round(flujo_libre * 0.25, 2)

        col_p1, col_p2, col_p3 = st.columns(3)
        plazo_eval = col_p1.number_input("Plazo (días)", min_value=5, max_value=60, value=20, step=5)
        tasa_eval = col_p2.number_input("Interés ciclo (%)", min_value=5, max_value=50, value=20, step=5) / 100.0
        ciclo_cliente = col_p3.selectbox(
            "Escalera de confianza",
            ["Ciclo 1 (Prueba máx $100)", "Ciclo 2 (+40% sobre prueba)", "Ciclo 3 (100% capacidad)"],
        )

        monto_formula = (cuota_max_soportada * plazo_eval) / (1.0 + tasa_eval)
        if ciclo_cliente.startswith("Ciclo 1"):
            monto_recomendado = min(monto_formula, 100.0)
        elif ciclo_cliente.startswith("Ciclo 2"):
            monto_recomendado = min(monto_formula, 140.0)
        else:
            monto_recomendado = monto_formula

        monto_recomendado = math.floor(monto_recomendado / 5.0) * 5.0

        m1, m2, m3 = st.columns(3)
        m1.metric("Flujo libre/día", f"${flujo_libre:.2f}")
        m2.metric("Cuota máx (25%)", f"${cuota_max_soportada:.2f}")
        m3.metric("Tope a prestar", f"${monto_recomendado:.2f}")

        if puntaje_total >= 50 and monto_recomendado >= 20:
            st.subheader("4️⃣ Inspección de 3 Minutos y Desembolso")
            v1 = st.checkbox("Estantes con mercancía real (no cajas vacías)")
            v2 = st.checkbox("Movimiento real de clientes en el punto")
            v3 = st.checkbox("Vecino confirma tiempo de operación del negocio")

            if v1 and v2 and v3:
                with st.form("form_nuevo_prestamo"):
                    nombre_cli = st.text_input("Nombre y negocio", placeholder="Ej: Pedro Gómez (Pollos El Rey)")
                    zona_cli = st.text_input("Zona / Ruta", value="Centro")
                    padrino_cli = st.text_input("Padrino / Referencia", placeholder="Nombre y teléfono")
                    monto_final = st.number_input(
                        "Monto a desembolsar ($)",
                        min_value=10.0,
                        max_value=float(max(monto_recomendado, 10.0)),
                        value=float(monto_recomendado),
                        step=5.0,
                    )
                    metodo_desemb = st.selectbox("Método de entrega", ["Efectivo", "Pago Móvil", "Transferencia", "Zelle"])
                    enviar = st.form_submit_button("💸 Aprobar y Guardar en Sheets", type="primary", use_container_width=True)

                    if enviar:
                        if not nombre_cli.strip():
                            st.warning("Escribe el nombre del cliente y su negocio.")
                        else:
                            nuevo_id = siguiente_id_prestamo(prestamos_db)
                            nuevo_p = {
                                "ID_Prestamo": nuevo_id,
                                "Fecha_Desembolso": fecha_operacion.isoformat(),
                                "Cliente": nombre_cli.strip(),
                                "Zona_Ruta": zona_cli.strip() or "General",
                                "Padrino_Ref": padrino_cli.strip() or "Sin padrino",
                                "Nivel_Filtro": nivel_txt,
                                "Capital_Prestado": round(float(monto_final), 2),
                                "Tasa_Interes": tasa_eval,
                                "Plazo_Dias": int(plazo_eval),
                                "Convenio_Capital": False,
                            }
                            nuevo_m = {
                                "ID_Mov": siguiente_id_mov(movimientos_db),
                                "Fecha": fecha_operacion.isoformat(),
                                "Hora": datetime.now().strftime("%H:%M"),
                                "ID_Prestamo": nuevo_id,
                                "Tipo_Movimiento": "Desembolso",
                                "Metodo": metodo_desemb,
                                "Entrada": 0.0,
                                "Salida": round(float(monto_final), 2),
                                "Nota_Calle": f"Desembolso aprobado ({puntaje_total} pts)",
                            }
                            with st.spinner("Registrando préstamo y desembolso..."):
                                insertar_prestamo_db(nuevo_p)
                                insertar_movimiento_db(nuevo_m)
                            st.success(f"Préstamo {nuevo_id} guardado permanentemente por ${monto_final:.2f}.")
                            st.rerun()
            else:
                st.caption("Marca los 3 puntos de inspección en sitio para habilitar el desembolso.")

# ------------------------------------------------------------------------------
# TAB 3: CARTERA ACTIVA Y PROTOCOLO DE MORA
# ------------------------------------------------------------------------------
with tab_cartera:
    st.subheader("📊 Estado General de Cartera")
    if df_cartera.empty:
        st.info("No hay préstamos registrados.")
    else:
        col_f_est, col_f_zon = st.columns(2)
        estados_disp = ["TODOS"] + sorted(df_cartera["Estado"].unique().tolist())
        zonas_disp = ["TODAS"] + sorted(df_cartera["Zona_Ruta"].unique().tolist())

        filtro_estado = col_f_est.selectbox("Filtrar por Estado", estados_disp)
        filtro_zona = col_f_zon.selectbox("Filtrar por Zona", zonas_disp)

        df_vista = df_cartera.copy()
        if filtro_estado != "TODOS":
            df_vista = df_vista[df_vista["Estado"] == filtro_estado]
        if filtro_zona != "TODAS":
            df_vista = df_vista[df_vista["Zona_Ruta"] == filtro_zona]

        cols_mostrar = [
            "ID_Prestamo",
            "Cliente",
            "Estado",
            "Cuota_Diaria",
            "Total_Cobrado",
            "Capital_Por_Recuperar",
            "Saldo_Pendiente",
            "Dias_Mora",
            "Ultimo_Pago",
        ]
        st.dataframe(df_vista[cols_mostrar], use_container_width=True, hide_index=True)

        st.divider()
        st.subheader("🛠️ Gestión de Mora y Protocolo (Días 1, 3 y 7)")
        en_mora = df_cartera[(df_cartera["Dias_Mora"] >= 1) & (df_cartera["Estado"] != "LIQUIDADO")]

        if en_mora.empty:
            st.success("Sin clientes en mora para esta fecha.")
        else:
            sel_mora = st.selectbox(
                "Selecciona cliente atrasado para ver protocolo",
                en_mora["ID_Prestamo"].tolist(),
                format_func=lambda pid: f"{pid} — {en_mora[en_mora['ID_Prestamo']==pid].iloc[0]['Cliente']} ({en_mora[en_mora['ID_Prestamo']==pid].iloc[0]['Dias_Mora']} días mora)",
            )
            cli_m = en_mora[en_mora["ID_Prestamo"] == sel_mora].iloc[0]
            dm = int(cli_m["Dias_Mora"])

            if dm <= 2:
                st.warning(f"**Protocolo Día {dm} (Toque Preventivo):** No cobres mora todavía. Asegura un abono parcial hoy mismo para que no se desconecte.")
                guion = (
                    f"Qué hubo, {cli_m['Cliente'].split('(')[0].strip()}. Vi que no cuadró completa la cuota de ${cli_m['Cuota_Diaria']:.2f}. "
                    f"¿Todo bien en el negocio? Avísame con cuánto puedes abonar hoy antes del cierre para mantener tu cupo al día."
                )
            elif dm <= 6:
                st.warning(f"**Protocolo Día {dm} (Visita Presencial y Rescate):** Se suspende WhatsApp. Ve al punto en hora de movimiento y ofrece bajar cuota a la mitad con abono inmediato.")
                guion = (
                    f"Paso hoy por el local para que cuadremos un respiro con tu saldo de ${cli_m['Saldo_Pendiente']:.2f}. "
                    f"Si me entregas un abono hoy mismo en sitio, te bajo la cuota diaria a la mitad y estiramos los días sin recargo."
                )
            else:
                st.error(
                    f"**Protocolo Día {dm} (Recuperación de Capital Puro):** Cupo congelado. Prioridad: recuperar los "
                    f"${cli_m['Capital_Por_Recuperar']:.2f} de capital pendiente. Padrino: **{cli_m['Padrino_Ref']}**."
                )
                guion = (
                    f"{cli_m['Cliente'].split('(')[0].strip()}, llevamos {dm} días de atraso. Para cerrar esto bien sin involucrar a {cli_m['Padrino_Ref']}, "
                    f"te congelo intereses hoy mismo si empezamos a devolver exactamente los ${cli_m['Capital_Por_Recuperar']:.2f} de capital en cuotas semanales."
                )

            st.text_area("Mensaje / Guión listo para copiar:", value=guion, height=90)

            if not cli_m["Convenio_Capital"]:
                if st.button("🤝 Activar Convenio de Capital (Guardar en Sheets)", use_container_width=True):
                    with st.spinner("Actualizando estado en Google Sheets..."):
                        activar_convenio_db(sel_mora)
                    st.success(f"Convenio de capital activado para {sel_mora}.")
                    st.rerun()

# ------------------------------------------------------------------------------
# TAB 4: CIERRE DE CAJA Y RESPALDO
# ------------------------------------------------------------------------------
with tab_caja:
    st.subheader(f"💼 Libro Diario y Cierre ({fecha_operacion.isoformat()})")
    df_m = pd.DataFrame(movimientos_db)

    if not df_m.empty:
        movs_dia = df_m[df_m["Fecha"] == fecha_operacion.isoformat()]
        if movs_dia.empty:
            st.info("No hay movimientos registrados en esta fecha.")
        else:
            resumen_met = (
                movs_dia.groupby("Metodo")[["Entrada", "Salida"]]
                .sum()
                .assign(Neto=lambda x: x["Entrada"] - x["Salida"])
                .reset_index()
            )
            st.dataframe(resumen_met, use_container_width=True, hide_index=True)
            st.dataframe(
                movs_dia[["ID_Mov", "Hora", "ID_Prestamo", "Tipo_Movimiento", "Metodo", "Entrada", "Salida", "Nota_Calle"]],
                use_container_width=True,
                hide_index=True,
            )

    st.divider()
    st.subheader("💾 Copia de Seguridad Externa (JSON)")
    st.caption(
        "Tus datos ya viven permanentemente en Google Sheets. Usa estas opciones "
        "si deseas guardar una copia local o migrar un respaldo previo a la nube."
    )

    respaldo_json = json.dumps(
        {
            "prestamos": prestamos_db,
            "movimientos": movimientos_db,
        },
        indent=2,
        ensure_ascii=False,
    )
    st.download_button(
        label="⬇️ Exportar Copia Local (.json)",
        data=respaldo_json,
        file_name=f"copia_cartera_{fecha_operacion.isoformat()}.json",
        mime="application/json",
        use_container_width=True,
    )

    archivo_subido = st.file_uploader("⬆️ Importar respaldo (.json) hacia Google Sheets", type=["json"])
    if archivo_subido is not None:
        if st.button("Subir y reemplazar datos en Google Sheets", use_container_width=True):
            contenido = json.load(archivo_subido)
            if "prestamos" in contenido and "movimientos" in contenido:
                with st.spinner("Sincronizando archivo con Google Sheets..."):
                    sobrescribir_db_desde_respaldo(contenido["prestamos"], contenido["movimientos"])
                st.success("Base de datos en Google Sheets actualizada correctamente.")
                st.rerun()
            else:
                st.error("El archivo no tiene el formato válido del sistema.")
