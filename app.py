import json
import math
import re
from datetime import date, datetime, timedelta
from urllib.parse import quote
import gspread
import pandas as pd
import streamlit as st

# ==============================================================================
# CONFIGURACIÓN DE PÁGINA (OPTIMIZADO PARA TELÉFONO EN RUTA)
# ==============================================================================
st.set_page_config(
    page_title="Control de Cartera y Tesorería",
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
    "Estado_Manual",
    "Telefono",
    "Moneda",
    "Tasa_Cambio",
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

HEADERS_EVALUACIONES = [
    "ID_Eval",
    "Fecha",
    "Cliente",
    "Zona_Ruta",
    "Giro_Negocio",
    "Puntaje_Total",
    "Veredicto",
    "Flujo_Libre_Neto",
    "Otras_Deudas_Dia",
    "Cuota_Max_Sugerida",
    "Monto_Tope_Calculado",
    "Observacion_Inspeccion",
]

HEADERS_FONDEOS = [
    "ID_Fondeo",
    "Fecha_Recepcion",
    "Fecha_Vencimiento",
    "Acreedor",
    "Monto_Recibido",
    "Tasa_Mensual",
    "Plazo_Dias",
    "Metodo_Entrada",
    "Estado",
    "Nota",
]

METODOS_CUENTA = ["Efectivo", "Pago Móvil", "Transferencia", "Zelle"]
DIAS_SEMANA_ES = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
PREFIJOS_MOVIL_VE = {"412", "414", "416", "422", "424", "426"}
TIPOS_ABONO_CLIENTE = {
    "Cuota_Completa",
    "Abono_Parcial",
    "Abono_Adelantado",
    "Acuerdo_Capital",
    "Cruce_Renovacion_Cobro",
}


# ==============================================================================
# UTILIDADES DE WHATSAPP, TELÉFONOS Y RECIBOS (USD Y BOLÍVARES)
# ==============================================================================
def _a_telefono(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, float):
        if math.isnan(valor):
            return ""
        s = str(int(valor))
    else:
        s = str(valor).strip()
        if s.endswith(".0") and s[:-2].isdigit():
            s = s[:-2]
    if not s:
        return ""
    if s.isdigit() and len(s) == 10 and s[:3] in PREFIJOS_MOVIL_VE:
        return "0" + s
    return s


def normalizar_telefono_wa(telefono_raw: str) -> str:
    digitos = re.sub(r"\D", "", _a_telefono(telefono_raw))
    if not digitos:
        return ""
    if digitos.startswith("0058") and len(digitos) >= 14:
        return digitos[2:]
    if digitos.startswith("0") and len(digitos) == 11:
        return "58" + digitos[1:]
    if len(digitos) == 10 and digitos[:3] in PREFIJOS_MOVIL_VE:
        return "58" + digitos
    return digitos


def construir_texto_recibo(recibo: dict) -> str:
    etiquetas_tipo = {
        "Cuota_Completa": "Cuota completa",
        "Abono_Parcial": "Abono parcial",
        "Abono_Adelantado": "Abono adelantado",
        "Acuerdo_Capital": "Abono a convenio de capital",
    }
    tipo_legible = etiquetas_tipo.get(recibo["tipo_movimiento"], recibo["tipo_movimiento"])
    es_bolivares = str(recibo.get("moneda", "USD")).upper() == "VES"

    if es_bolivares:
        tasa = float(recibo.get("tasa_cambio", 1.0) or 1.0)
        monto_bs = float(recibo.get("monto_abonado_bs", round(recibo["monto_abonado"] * tasa, 2)))
        total_cobrado_bs = float(recibo.get("total_cobrado_bs", round(recibo["total_cobrado"] * tasa, 2)))
        total_a_cobrar_bs = float(recibo.get("total_a_cobrar_bs", round(recibo["total_a_cobrar"] * tasa, 2)))
        saldo_restante_bs = float(recibo.get("saldo_restante_bs", round(recibo["saldo_restante"] * tasa, 2)))

        estado_linea = (
            "✅ *PRÉSTAMO LIQUIDADO EN SU TOTALIDAD*"
            if recibo["saldo_restante"] <= 0.01
            else f"📌 *Saldo restante:* Bs. {saldo_restante_bs:,.2f}"
        )

        lineas = [
            "🧾 *COMPROBANTE DE PAGO*",
            f"📅 *Fecha:* {recibo['fecha']} ({recibo['hora']})",
            f"🆔 *Crédito:* {recibo['id_prestamo']}",
            f"👤 *Cliente:* {recibo['cliente']}",
            "────────────────────",
            f"💵 *Monto abonado:* Bs. {monto_bs:,.2f}",
            f"📂 *Concepto:* {tipo_legible}",
            f"💳 *Método:* {recibo['metodo']}",
            f"💱 *Tasa ref.:* Bs. {tasa:,.2f} / $",
            "────────────────────",
            f"📊 *Total abonado:* Bs. {total_cobrado_bs:,.2f} / Bs. {total_a_cobrar_bs:,.2f}",
            f"🔢 *Avance:* {recibo['cuotas_pagadas']:.2f} de {recibo['plazo_dias']} cuotas",
            estado_linea,
        ]
    else:
        estado_linea = (
            "✅ *PRÉSTAMO LIQUIDADO EN SU TOTALIDAD*"
            if recibo["saldo_restante"] <= 0.01
            else f"📌 *Saldo restante:* ${recibo['saldo_restante']:,.2f}"
        )

        lineas = [
            "🧾 *COMPROBANTE DE PAGO*",
            f"📅 *Fecha:* {recibo['fecha']} ({recibo['hora']})",
            f"🆔 *Crédito:* {recibo['id_prestamo']}",
            f"👤 *Cliente:* {recibo['cliente']}",
            "────────────────────",
            f"💵 *Monto abonado:* ${recibo['monto_abonado']:,.2f}",
            f"📂 *Concepto:* {tipo_legible}",
            f"💳 *Método:* {recibo['metodo']}",
            "────────────────────",
            f"📊 *Total abonado:* ${recibo['total_cobrado']:,.2f} / ${recibo['total_a_cobrar']:,.2f}",
            f"🔢 *Avance:* {recibo['cuotas_pagadas']:.2f} de {recibo['plazo_dias']} cuotas",
            estado_linea,
        ]

    if recibo.get("nota"):
        lineas.append(f"📝 *Nota:* {recibo['nota']}")
    return "\n".join(lineas)


def generar_url_whatsapp(telefono_raw: str, texto_mensaje: str) -> str:
    tel_limpio = normalizar_telefono_wa(telefono_raw)
    texto_codificado = quote(texto_mensaje)
    if tel_limpio:
        return f"https://wa.me/{tel_limpio}?text={texto_codificado}"
    return f"https://wa.me/?text={texto_codificado}"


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

    esquemas = {
        "prestamos": (1000, HEADERS_PRESTAMOS),
        "movimientos": (3000, HEADERS_MOVIMIENTOS),
        "evaluaciones": (1500, HEADERS_EVALUACIONES),
        "fondeos": (500, HEADERS_FONDEOS),
    }

    for nombre_hoja, (filas_init, headers) in esquemas.items():
        if nombre_hoja not in titulos_existentes:
            ws = sh.add_worksheet(title=nombre_hoja, rows=filas_init, cols=len(headers))
            ws.append_row(headers, value_input_option="RAW")
        else:
            ws = sh.worksheet(nombre_hoja)
            if ws.col_count < len(headers):
                ws.add_cols(len(headers) - ws.col_count)

            fila_1 = ws.row_values(1)
            if not fila_1:
                ws.append_row(headers, value_input_option="RAW")
            else:
                for col_req in headers:
                    if col_req not in fila_1:
                        fila_1.append(col_req)
                        if ws.col_count < len(fila_1):
                            ws.add_cols(len(fila_1) - ws.col_count)
                        ws.update_cell(1, len(fila_1), col_req)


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
    raw_e = sh.worksheet("evaluaciones").get_all_records()
    raw_f = sh.worksheet("fondeos").get_all_records()

    prestamos = []
    for r in raw_p:
        if not str(r.get("ID_Prestamo", "")).strip():
            continue
        moneda_raw = str(r.get("Moneda", "USD")).strip().upper()
        moneda_norm = "VES" if moneda_raw in ("VES", "BS", "BOLIVARES", "BOLÍVARES") else "USD"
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
                "Estado_Manual": str(r.get("Estado_Manual", "")).strip().upper(),
                "Telefono": _a_telefono(r.get("Telefono", "")),
                "Moneda": moneda_norm,
                "Tasa_Cambio": _a_float(r.get("Tasa_Cambio", 0.0)),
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

    evaluaciones = []
    for r in raw_e:
        if not str(r.get("ID_Eval", "")).strip():
            continue
        evaluaciones.append(
            {
                "ID_Eval": str(r["ID_Eval"]).strip(),
                "Fecha": str(r["Fecha"]).strip(),
                "Cliente": str(r["Cliente"]).strip(),
                "Zona_Ruta": str(r["Zona_Ruta"]).strip(),
                "Giro_Negocio": str(r["Giro_Negocio"]).strip(),
                "Puntaje_Total": _a_int(r["Puntaje_Total"]),
                "Veredicto": str(r["Veredicto"]).strip(),
                "Flujo_Libre_Neto": _a_float(r["Flujo_Libre_Neto"]),
                "Otras_Deudas_Dia": _a_float(r["Otras_Deudas_Dia"]),
                "Cuota_Max_Sugerida": _a_float(r["Cuota_Max_Sugerida"]),
                "Monto_Tope_Calculado": _a_float(r["Monto_Tope_Calculado"]),
                "Observacion_Inspeccion": str(r.get("Observacion_Inspeccion", "")).strip(),
            }
        )

    fondeos = []
    for r in raw_f:
        if not str(r.get("ID_Fondeo", "")).strip():
            continue
        fondeos.append(
            {
                "ID_Fondeo": str(r["ID_Fondeo"]).strip(),
                "Fecha_Recepcion": str(r["Fecha_Recepcion"]).strip(),
                "Fecha_Vencimiento": str(r["Fecha_Vencimiento"]).strip(),
                "Acreedor": str(r["Acreedor"]).strip(),
                "Monto_Recibido": _a_float(r["Monto_Recibido"]),
                "Tasa_Mensual": _a_float(r["Tasa_Mensual"]),
                "Plazo_Dias": _a_int(r.get("Plazo_Dias", 30), 30),
                "Metodo_Entrada": str(r.get("Metodo_Entrada", "Efectivo")).strip(),
                "Estado": str(r.get("Estado", "ACTIVO")).strip().upper(),
                "Nota": str(r.get("Nota", "")).strip(),
            }
        )

    return prestamos, movimientos, evaluaciones, fondeos


def insertar_prestamo_db(nuevo_prestamo: dict):
    sh = abrir_spreadsheet()
    ws_p = sh.worksheet("prestamos")
    fila_1 = ws_p.row_values(1) or HEADERS_PRESTAMOS
    fila = [nuevo_prestamo.get(col, "") for col in fila_1]
    ws_p.append_row(fila, value_input_option="RAW")
    st.cache_data.clear()


def insertar_movimientos_db(lista_movs: list):
    sh = abrir_spreadsheet()
    ws_m = sh.worksheet("movimientos")
    fila_1 = ws_m.row_values(1) or HEADERS_MOVIMIENTOS
    filas = [[mov.get(col, "") for col in fila_1] for mov in lista_movs]
    ws_m.append_rows(filas, value_input_option="RAW")
    st.cache_data.clear()


def insertar_evaluacion_db(eval_dict: dict):
    sh = abrir_spreadsheet()
    ws_e = sh.worksheet("evaluaciones")
    fila_1 = ws_e.row_values(1) or HEADERS_EVALUACIONES
    fila = [eval_dict.get(col, "") for col in fila_1]
    ws_e.append_row(fila, value_input_option="RAW")
    st.cache_data.clear()


def insertar_fondeo_db(fondeo_dict: dict):
    sh = abrir_spreadsheet()
    ws_f = sh.worksheet("fondeos")
    fila_1 = ws_f.row_values(1) or HEADERS_FONDEOS
    fila = [fondeo_dict.get(col, "") for col in fila_1]
    ws_f.append_row(fila, value_input_option="RAW")
    st.cache_data.clear()


def actualizar_campo_prestamo_db(id_prestamo: str, nombre_columna: str, valor):
    sh = abrir_spreadsheet()
    ws_p = sh.worksheet("prestamos")
    celda = ws_p.find(id_prestamo, in_column=1)
    if celda:
        fila_1 = ws_p.row_values(1)
        if nombre_columna in fila_1:
            col_idx = fila_1.index(nombre_columna) + 1
        else:
            col_idx = HEADERS_PRESTAMOS.index(nombre_columna) + 1
        if ws_p.col_count < col_idx:
            ws_p.add_cols(col_idx - ws_p.col_count)
        ws_p.update_cell(celda.row, col_idx, valor)
        st.cache_data.clear()


def actualizar_campo_fondeo_db(id_fondeo: str, nombre_columna: str, valor):
    sh = abrir_spreadsheet()
    ws_f = sh.worksheet("fondeos")
    celda = ws_f.find(id_fondeo, in_column=1)
    if celda:
        fila_1 = ws_f.row_values(1)
        if nombre_columna in fila_1:
            col_idx = fila_1.index(nombre_columna) + 1
        else:
            col_idx = HEADERS_FONDEOS.index(nombre_columna) + 1
        if ws_f.col_count < col_idx:
            ws_f.add_cols(col_idx - ws_f.col_count)
        ws_f.update_cell(celda.row, col_idx, valor)
        st.cache_data.clear()


def sobrescribir_db_desde_respaldo(prestamos: list, movimientos: list, evaluaciones: list, fondeos: list):
    sh = abrir_spreadsheet()
    ws_p = sh.worksheet("prestamos")
    ws_m = sh.worksheet("movimientos")
    ws_e = sh.worksheet("evaluaciones")
    ws_f = sh.worksheet("fondeos")

    if ws_p.col_count < len(HEADERS_PRESTAMOS):
        ws_p.add_cols(len(HEADERS_PRESTAMOS) - ws_p.col_count)
    if ws_m.col_count < len(HEADERS_MOVIMIENTOS):
        ws_m.add_cols(len(HEADERS_MOVIMIENTOS) - ws_m.col_count)
    if ws_e.col_count < len(HEADERS_EVALUACIONES):
        ws_e.add_cols(len(HEADERS_EVALUACIONES) - ws_e.col_count)
    if ws_f.col_count < len(HEADERS_FONDEOS):
        ws_f.add_cols(len(HEADERS_FONDEOS) - ws_f.col_count)

    filas_p = [HEADERS_PRESTAMOS] + [
        [p.get(col, "") for col in HEADERS_PRESTAMOS] for p in prestamos
    ]
    filas_m = [HEADERS_MOVIMIENTOS] + [
        [m.get(col, "") for col in HEADERS_MOVIMIENTOS] for m in movimientos
    ]
    filas_e = [HEADERS_EVALUACIONES] + [
        [e.get(col, "") for col in HEADERS_EVALUACIONES] for e in evaluaciones
    ]
    filas_f = [HEADERS_FONDEOS] + [
        [f.get(col, "") for col in HEADERS_FONDEOS] for f in fondeos
    ]

    ws_p.clear()
    ws_p.update(range_name="A1", values=filas_p, value_input_option="RAW")

    ws_m.clear()
    ws_m.update(range_name="A1", values=filas_m, value_input_option="RAW")

    ws_e.clear()
    ws_e.update(range_name="A1", values=filas_e, value_input_option="RAW")

    ws_f.clear()
    ws_f.update(range_name="A1", values=filas_f, value_input_option="RAW")
    st.cache_data.clear()


# ==============================================================================
# COMPONENTE REUTILIZABLE: FORMULARIO DE MONTO DE APERTURA DE CARTERA (PROPIO)
# ==============================================================================
def render_formulario_apertura(movimientos_db: list, fecha_default: date, key_prefix: str):
    st.caption(
        "Registra el capital PROPIO inicial con el que arrancas en cada cuenta (valorado en $). "
        "Si recibiste dinero prestado que debes devolver con interés mensual, regístralo en 'Fondeo Externo (Plata Prestada)'."
    )
    with st.form(f"form_apertura_{key_prefix}"):
        col_ap_f, col_ap_n = st.columns([1, 2])
        fecha_ap = col_ap_f.date_input("Fecha de apertura", value=fecha_default, key=f"f_ap_{key_prefix}")
        nota_ap = col_ap_n.text_input(
            "Etiqueta / Nota de apertura",
            value="Apertura inicial de capital propio",
            key=f"n_ap_{key_prefix}",
        )

        st.markdown("**💵 Saldo Inicial Propio en Caja por Cuenta ($)**")
        c_ap1, c_ap2 = st.columns(2)
        ap_efectivo = c_ap1.number_input("Efectivo ($)", min_value=0.0, value=0.0, step=10.0, key=f"ef_{key_prefix}")
        ap_pagomovil = c_ap2.number_input("Pago Móvil ($)", min_value=0.0, value=0.0, step=10.0, key=f"pm_{key_prefix}")

        c_ap3, c_ap4 = st.columns(2)
        ap_transferencia = c_ap3.number_input("Transferencia ($)", min_value=0.0, value=0.0, step=10.0, key=f"tr_{key_prefix}")
        ap_zelle = c_ap4.number_input("Zelle ($)", min_value=0.0, value=0.0, step=10.0, key=f"ze_{key_prefix}")

        ap_calle = st.number_input(
            "Capital propio ya colocado en la calle antes de hoy ($) — Opcional",
            min_value=0.0,
            value=0.0,
            step=10.0,
            help="Úsalo solo si estás migrando préstamos propios que ya habías desembolsado anteriormente sin descontar de caja.",
            key=f"ca_{key_prefix}",
        )

        total_apertura = round(ap_efectivo + ap_pagomovil + ap_transferencia + ap_zelle + ap_calle, 2)
        st.info(f"**Monto Total de Apertura Propia a registrar:** ${total_apertura:,.2f}")

        if st.form_submit_button("🚀 Guardar Monto de Apertura Propio", type="primary", use_container_width=True):
            if total_apertura <= 0:
                st.warning("Ingresa un monto mayor a $0 en al menos una cuenta o en capital en calle.")
            else:
                id_base = siguiente_id_mov(movimientos_db)
                hora_now = datetime.now().strftime("%H:%M")
                movs_apertura = []
                desglose = [
                    ("Efectivo", ap_efectivo),
                    ("Pago Móvil", ap_pagomovil),
                    ("Transferencia", ap_transferencia),
                    ("Zelle", ap_zelle),
                ]
                idx = 0
                for metodo_nom, monto_val in desglose:
                    if monto_val > 0:
                        movs_apertura.append(
                            {
                                "ID_Mov": id_base + idx,
                                "Fecha": fecha_ap.isoformat(),
                                "Hora": hora_now,
                                "ID_Prestamo": "APERTURA",
                                "Tipo_Movimiento": "Inyeccion_Base",
                                "Metodo": metodo_nom,
                                "Entrada": round(float(monto_val), 2),
                                "Salida": 0.0,
                                "Nota_Calle": f"{nota_ap.strip() or 'Apertura de cartera'} ({metodo_nom})",
                            }
                        )
                        idx += 1

                if ap_calle > 0:
                    movs_apertura.append(
                        {
                            "ID_Mov": id_base + idx,
                            "Fecha": fecha_ap.isoformat(),
                            "Hora": hora_now,
                            "ID_Prestamo": "APERTURA_CALLE",
                            "Tipo_Movimiento": "Inyeccion_Base",
                            "Metodo": "Cruce_Interno",
                            "Entrada": round(float(ap_calle), 2),
                            "Salida": 0.0,
                            "Nota_Calle": f"{nota_ap.strip() or 'Apertura de cartera'} (Capital previo en calle)",
                        }
                    )

                with st.spinner("Guardando monto de apertura en Google Sheets..."):
                    insertar_movimientos_db(movs_apertura)
                st.success(f"✅ Monto de apertura por **${total_apertura:,.2f}** registrado correctamente.")
                st.rerun()


# ==============================================================================
# VENTANA EMERGENTE (DIALOG): DÍAS DE ABONO POR CLIENTE
# ==============================================================================
@st.dialog("📅 Días de Abono del Cliente", width="large")
def mostrar_dialogo_dias_abono(fila_p: pd.Series, movimientos: list, fecha_corte: date, tasa_dia: float):
    pid = fila_p["ID_Prestamo"]
    f_desemb = date.fromisoformat(fila_p["Fecha_Desembolso"])
    cuota = float(fila_p["Cuota_Diaria"])
    total_cobrar = float(fila_p["Total_A_Cobrar"])
    total_cobrado = float(fila_p["Total_Cobrado"])
    saldo = float(fila_p["Saldo_Pendiente"])
    plazo = int(fila_p["Plazo_Dias"])
    es_ves = str(fila_p.get("Moneda", "USD")).upper() == "VES"

    badge_moneda = f" | 🇻🇪 **Crédito en Bolívares (Tasa día: Bs. {tasa_dia:,.2f}/$)**" if es_ves else ""
    st.markdown(f"### {pid} — {fila_p['Cliente']}")
    st.caption(
        f"Zona: **{fila_p['Zona_Ruta']}** | Desembolso: **{f_desemb.isoformat()}** | "
        f"Estado actual: **{fila_p['Estado']}**{badge_moneda}"
    )

    m1, m2, m3, m4 = st.columns(4)
    if es_ves:
        m1.metric("Total a Cobrar", f"Bs. {total_cobrar * tasa_dia:,.2f}", delta=f"${total_cobrar:,.2f}", delta_color="off")
        m2.metric("Total Abonado", f"Bs. {total_cobrado * tasa_dia:,.2f}", delta=f"${total_cobrado:,.2f}", delta_color="off")
        m3.metric("Saldo Pendiente", f"Bs. {saldo * tasa_dia:,.2f}", delta=f"${saldo:,.2f}", delta_color="off")
        m4.metric("Cuota Diaria", f"Bs. {cuota * tasa_dia:,.2f}", delta=f"${cuota:,.2f}", delta_color="off")
    else:
        m1.metric("Total a Cobrar", f"${total_cobrar:,.2f}")
        m2.metric("Total Abonado", f"${total_cobrado:,.2f}")
        m3.metric("Saldo Pendiente", f"${saldo:,.2f}")
        m4.metric("Cuota Diaria", f"${cuota:,.2f}")

    movs_abonos = [
        m
        for m in movimientos
        if m["ID_Prestamo"] == pid
        and float(m["Entrada"]) > 0
        and m["Fecha"] <= fecha_corte.isoformat()
    ]
    movs_abonos.sort(key=lambda x: (x["Fecha"], x["Hora"], x["ID_Mov"]))

    pagos_por_fecha = {}
    for m in movs_abonos:
        f_str = m["Fecha"]
        pagos_por_fecha.setdefault(f_str, []).append(m)

    if saldo <= 0.01 and movs_abonos:
        fecha_fin_calendario = max(f_desemb, date.fromisoformat(movs_abonos[-1]["Fecha"]))
    else:
        fecha_fin_calendario = max(f_desemb, fecha_corte)

    total_dias_rango = (fecha_fin_calendario - f_desemb).days
    filas_dias = []
    dias_con_abono = 0
    dias_sin_abono = 0

    for offset in range(total_dias_rango + 1):
        dia_actual = f_desemb + timedelta(days=offset)
        dia_iso = dia_actual.isoformat()
        dia_sem = DIAS_SEMANA_ES[dia_actual.weekday()]
        movs_dia = pagos_por_fecha.get(dia_iso, [])
        monto_dia = round(sum(float(x["Entrada"]) for x in movs_dia), 2)

        if offset == 0 and monto_dia == 0:
            estado_dia = "🚀 Día Desembolso"
        elif monto_dia >= cuota - 0.01 and monto_dia > 0:
            estado_dia = "✅ Cuota Completa"
            dias_con_abono += 1
        elif monto_dia > 0:
            estado_dia = "🟡 Abono Parcial"
            dias_con_abono += 1
        else:
            estado_dia = "❌ Sin Abono"
            dias_sin_abono += 1

        metodos_txt = ", ".join(sorted(set(x["Metodo"] for x in movs_dia))) if movs_dia else "—"
        notas_txt = " | ".join(x["Nota_Calle"] for x in movs_dia if x.get("Nota_Calle")) if movs_dia else "—"

        filas_dias.append(
            {
                "Día #": f"Día {offset}",
                "Fecha": f"{dia_sem} {dia_iso}",
                "Estado": estado_dia,
                "Abonado ($)": monto_dia,
                "Método": metodos_txt,
                "Observación": notas_txt,
            }
        )

    st.divider()
    c_res1, c_res2, c_res3 = st.columns(3)
    c_res1.info(f"✅ Días con abono: **{dias_con_abono}**")
    c_res2.warning(f"❌ Días sin abono: **{dias_sin_abono}**")
    c_res3.success(f"🔢 Cuotas cubiertas: **{fila_p['Cuotas_Pagadas']:.2f} / {plazo}**")

    st.markdown("**📆 Calendario Día por Día**")
    df_dias = pd.DataFrame(filas_dias).iloc[::-1]
    st.dataframe(df_dias, use_container_width=True, hide_index=True, height=280)

    if movs_abonos:
        st.markdown("**🧾 Transacciones Individuales Registradas**")
        acum = 0.0
        filas_tx = []
        for m in movs_abonos:
            ent = float(m["Entrada"])
            acum = round(acum + ent, 2)
            rest = round(max(0.0, total_cobrar - acum), 2)
            filas_tx.append(
                {
                    "Fecha": m["Fecha"],
                    "Hora": m["Hora"],
                    "Tipo": m["Tipo_Movimiento"],
                    "Método": m["Metodo"],
                    "Abono ($)": ent,
                    "Acumulado ($)": acum,
                    "Saldo ($)": rest,
                    "Nota": m["Nota_Calle"],
                }
            )
        st.dataframe(pd.DataFrame(filas_tx).iloc[::-1], use_container_width=True, hide_index=True)


# ==============================================================================
# MOTOR DE CÁLCULO DE CARTERA, FONDEOS, ESTADOS Y PATRIMONIO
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
        if f_desemb > fecha_corte:
            continue

        capital = float(p["Capital_Prestado"])
        tasa = float(p["Tasa_Interes"])
        plazo = int(p["Plazo_Dias"])
        convenio = bool(p.get("Convenio_Capital", False))
        estado_manual = str(p.get("Estado_Manual", "")).strip().upper()
        telefono = _a_telefono(p.get("Telefono", ""))
        moneda = str(p.get("Moneda", "USD")).strip().upper() or "USD"
        tasa_cambio = float(p.get("Tasa_Cambio", 0.0))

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
        capital_recuperado = round(min(capital, total_cobrado), 2)
        interes_cobrado = round(max(0.0, total_cobrado - capital), 2)

        if estado_manual == "CASTIGADO":
            capital_por_recuperar = 0.0
            capital_castigado = round(max(0.0, capital - total_cobrado), 2)
            saldo_pendiente = 0.0
        else:
            capital_por_recuperar = round(max(0.0, capital - total_cobrado), 2)
            capital_castigado = 0.0
            saldo_pendiente = round(max(0.0, total_a_cobrar - total_cobrado), 2)

        cuotas_pagadas = round(total_cobrado / cuota_diaria, 2) if cuota_diaria > 0 else 0.0
        dias_transcurridos = max(0, (fecha_corte - f_desemb).days)
        esperado_a_hoy = round(min(total_a_cobrar, dias_transcurridos * cuota_diaria), 2)
        monto_atrasado = round(max(0.0, esperado_a_hoy - total_cobrado), 2) if estado_manual != "CASTIGADO" else 0.0

        if saldo_pendiente <= 0.01 or estado_manual == "CASTIGADO":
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

        if estado_manual == "CASTIGADO":
            estado = "CASTIGADO (INCOBRABLE)"
        elif saldo_pendiente <= 0.01:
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

        if estado_manual == "CASTIGADO":
            alerta = f"⚫ Castigado (Pérdida asumida: ${capital_castigado:.2f})"
            prioridad = 8
        elif saldo_pendiente <= 0.01:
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
            alerta = "🟢 VERDE: Listo para renovar (+80%) -> Ofrecer cruce de saldo"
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
                "Telefono": telefono,
                "Moneda": moneda,
                "Tasa_Cambio": tasa_cambio,
                "Zona_Ruta": p["Zona_Ruta"],
                "Padrino_Ref": p["Padrino_Ref"],
                "Nivel_Filtro": p["Nivel_Filtro"],
                "Fecha_Desembolso": p["Fecha_Desembolso"],
                "Capital_Prestado": capital,
                "Tasa_Interes": tasa,
                "Total_A_Cobrar": total_a_cobrar,
                "Plazo_Dias": plazo,
                "Cuota_Diaria": cuota_diaria,
                "Total_Cobrado": total_cobrado,
                "Capital_Recuperado": capital_recuperado,
                "Interes_Cobrado": interes_cobrado,
                "Capital_Por_Recuperar": capital_por_recuperar,
                "Capital_Castigado": capital_castigado,
                "Saldo_Pendiente": saldo_pendiente,
                "Cuotas_Pagadas": cuotas_pagadas,
                "Monto_Atrasado": monto_atrasado,
                "Dias_Mora": dias_mora,
                "Ultimo_Pago": ultimo_pago_str,
                "Estado": estado,
                "Alerta_Hoy": alerta,
                "Prioridad": prioridad,
                "Convenio_Capital": convenio,
                "Estado_Manual": estado_manual,
            }
        )

    df_res = pd.DataFrame(filas)
    if df_res.empty:
        return df_res
    return df_res.sort_values(by=["Prioridad", "Dias_Mora"], ascending=[True, False])


def calcular_fondeos(fondeos: list, movimientos: list, fecha_corte: date) -> pd.DataFrame:
    if not fondeos:
        return pd.DataFrame()

    df_m = pd.DataFrame(movimientos)
    if not df_m.empty:
        df_m = df_m[df_m["Fecha"] <= fecha_corte.isoformat()]

    filas = []
    for f in fondeos:
        f_rec = date.fromisoformat(f["Fecha_Recepcion"])
        if f_rec > fecha_corte:
            continue

        fid = f["ID_Fondeo"]
        monto_rec = float(f["Monto_Recibido"])
        tasa_m = float(f["Tasa_Mensual"])
        f_venc = date.fromisoformat(f["Fecha_Vencimiento"])
        dias_restantes = (f_venc - fecha_corte).days

        if not df_m.empty:
            movs_f = df_m[df_m["ID_Prestamo"] == fid]
            cap_devuelto = round(
                float(movs_f[movs_f["Tipo_Movimiento"] == "Devolucion_Capital_Fondeo"]["Salida"].sum()), 2
            )
            int_pagado = round(
                float(movs_f[movs_f["Tipo_Movimiento"] == "Pago_Interes_Fondeo"]["Salida"].sum()), 2
            )
        else:
            cap_devuelto = 0.0
            int_pagado = 0.0

        cap_pendiente = round(max(0.0, monto_rec - cap_devuelto), 2)
        interes_mensual_usd = round(cap_pendiente * tasa_m, 2)

        if cap_pendiente <= 0.01 or f.get("Estado") == "LIQUIDADO":
            estado_f = "LIQUIDADO"
            alerta_f = "✅ Capital devuelto"
        elif dias_restantes < 0:
            estado_f = "VENCIDO"
            alerta_f = f"🚨 Vencido hace {abs(dias_restantes)}d"
        elif dias_restantes <= 5:
            estado_f = "POR VENCER"
            alerta_f = f"⚠️ Sale de caja en {dias_restantes}d"
        else:
            estado_f = "ACTIVO"
            alerta_f = f"⏳ Quedan {dias_restantes}d"

        filas.append(
            {
                "ID_Fondeo": fid,
                "Acreedor": f["Acreedor"],
                "Fecha_Recepcion": f["Fecha_Recepcion"],
                "Fecha_Vencimiento": f["Fecha_Vencimiento"],
                "Plazo_Dias": int(f.get("Plazo_Dias", 30)),
                "Dias_Restantes": dias_restantes,
                "Monto_Recibido": monto_rec,
                "Capital_Devuelto": cap_devuelto,
                "Capital_Pendiente": cap_pendiente,
                "Tasa_Mensual": tasa_m,
                "Interes_Mensual_USD": interes_mensual_usd,
                "Interes_Pagado": int_pagado,
                "Metodo_Entrada": f.get("Metodo_Entrada", ""),
                "Estado": estado_f,
                "Alerta_Vencimiento": alerta_f,
                "Nota": f.get("Nota", ""),
            }
        )

    return pd.DataFrame(filas)


def calcular_tesoreria_y_patrimonio(
    df_cartera: pd.DataFrame, df_fondeos: pd.DataFrame, movimientos: list, fecha_corte: date
) -> dict:
    df_m = pd.DataFrame(movimientos)
    if not df_m.empty:
        df_m = df_m[df_m["Fecha"] <= fecha_corte.isoformat()]

    saldos_cuenta = {m: 0.0 for m in METODOS_CUENTA}
    aportes_capital_propio = 0.0
    apertura_inicial = 0.0
    gastos_operativos = 0.0
    retiros_socio = 0.0
    intereses_fondeo_pagados = 0.0

    if not df_m.empty:
        for _, r in df_m.iterrows():
            met = r["Metodo"]
            ent = float(r["Entrada"])
            sal = float(r["Salida"])
            tipo = r["Tipo_Movimiento"]
            pid_ref = str(r.get("ID_Prestamo", "")).strip()

            if met in saldos_cuenta:
                saldos_cuenta[met] = round(saldos_cuenta[met] + ent - sal, 2)

            if tipo == "Inyeccion_Base":
                aportes_capital_propio = round(aportes_capital_propio + ent, 2)
                if pid_ref in ("APERTURA", "APERTURA_CALLE"):
                    apertura_inicial = round(apertura_inicial + ent, 2)
            elif tipo == "Gasto_Ruta":
                gastos_operativos = round(gastos_operativos + sal, 2)
            elif tipo == "Pago_Interes_Fondeo":
                intereses_fondeo_pagados = round(intereses_fondeo_pagados + sal, 2)
            elif tipo == "Retiro_Socio":
                retiros_socio = round(retiros_socio + sal, 2)

    caja_total = round(sum(saldos_cuenta.values()), 2)

    if not df_cartera.empty:
        capital_en_calle = round(float(df_cartera["Capital_Por_Recuperar"].sum()), 2)
        intereses_cobrados = round(float(df_cartera["Interes_Cobrado"].sum()), 2)
        capital_castigado = round(float(df_cartera["Capital_Castigado"].sum()), 2)
        utilidad_por_cobrar = round(
            float((df_cartera["Saldo_Pendiente"] - df_cartera["Capital_Por_Recuperar"]).clip(lower=0.0).sum()),
            2,
        )
    else:
        capital_en_calle = 0.0
        intereses_cobrados = 0.0
        capital_castigado = 0.0
        utilidad_por_cobrar = 0.0

    if not df_fondeos.empty:
        deuda_fondeo_activa = round(float(df_fondeos["Capital_Pendiente"].sum()), 2)
        interes_mensual_comprometido = round(float(df_fondeos["Interes_Mensual_USD"].sum()), 2)
        fondeo_total_historico = round(float(df_fondeos["Monto_Recibido"].sum()), 2)
    else:
        deuda_fondeo_activa = 0.0
        interes_mensual_comprometido = 0.0
        fondeo_total_historico = 0.0

    activos_totales = round(caja_total + capital_en_calle, 2)
    patrimonio_neto_propio = round(activos_totales - deuda_fondeo_activa, 2)

    ganancia_neta_real = round(
        intereses_cobrados - gastos_operativos - intereses_fondeo_pagados - capital_castigado, 2
    )
    ganancia_disponible_retiro = round(ganancia_neta_real - retiros_socio, 2)

    patrimonio_teorico_propio = round(aportes_capital_propio + ganancia_disponible_retiro, 2)
    diferencia_cuadre = round(patrimonio_neto_propio - patrimonio_teorico_propio, 2)

    return {
        "saldos_cuenta": saldos_cuenta,
        "caja_total": caja_total,
        "capital_en_calle": capital_en_calle,
        "activos_totales": activos_totales,
        "deuda_fondeo_activa": deuda_fondeo_activa,
        "fondeo_total_historico": fondeo_total_historico,
        "interes_mensual_comprometido": interes_mensual_comprometido,
        "intereses_fondeo_pagados": intereses_fondeo_pagados,
        "patrimonio_neto_propio": patrimonio_neto_propio,
        "apertura_inicial": apertura_inicial,
        "aportes_capital_propio": aportes_capital_propio,
        "intereses_cobrados": intereses_cobrados,
        "gastos_operativos": gastos_operativos,
        "capital_castigado": capital_castigado,
        "ganancia_neta_real": ganancia_neta_real,
        "retiros_socio": retiros_socio,
        "ganancia_disponible_retiro": ganancia_disponible_retiro,
        "utilidad_por_cobrar": utilidad_por_cobrar,
        "diferencia_cuadre": diferencia_cuadre,
    }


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


def siguiente_id_fondeo(fondeos: list) -> str:
    if not fondeos:
        return "F-001"
    nums = []
    for f in fondeos:
        try:
            nums.append(int(f["ID_Fondeo"].split("-")[1]))
        except (IndexError, ValueError):
            pass
    sig = max(nums) + 1 if nums else len(fondeos) + 1
    return f"F-{sig:03d}"


def siguiente_id_mov(movimientos: list) -> int:
    if not movimientos:
        return 1
    return max(int(m["ID_Mov"]) for m in movimientos) + 1


# ==============================================================================
# INTERFAZ PRINCIPAL
# ==============================================================================
st.title("💵 Control de Cartera y Tesorería")

try:
    prestamos_db, movimientos_db, evaluaciones_db, fondeos_db = cargar_datos_db()
except Exception as e:
    st.error(
        "No se pudo conectar con Google Sheets. Verifica la configuración en "
        "`st.secrets` (`[gcp_service_account]` y `[gsheets]`) y que la hoja esté "
        "compartida con el correo de la cuenta de servicio."
    )
    st.code(str(e))
    st.stop()

col_fecha, col_tasa_global, col_sync = st.columns([2, 2, 1])
fecha_operacion = col_fecha.date_input("Fecha de operación / corte", value=date.today())
tasa_cambio_dia = col_tasa_global.number_input(
    "Tasa del día (Bs/$)",
    min_value=0.01,
    value=50.0,
    step=0.5,
    format="%.2f",
    help="Tasa de cambio usada para convertir cobros y desembolsos de clientes en Bolívares (Bs.) a Dólares ($) en el sistema.",
)
with col_sync:
    st.write("")
    st.write("")
    if st.button("🔄 Sincronizar", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

df_cartera = calcular_cartera(prestamos_db, movimientos_db, fecha_operacion)
df_fondeos = calcular_fondeos(fondeos_db, movimientos_db, fecha_operacion)
finanzas = calcular_tesoreria_y_patrimonio(df_cartera, df_fondeos, movimientos_db, fecha_operacion)

tab_ruta, tab_nuevo, tab_abonos, tab_cartera, tab_tesoreria = st.tabs(
    [
        "📍 Ruta y Cobro",
        "➕ Nuevo Crédito",
        "📋 Abonos Detallados",
        "📊 Cartera y Mora",
        "💰 Tesorería y Caja",
    ]
)

# ------------------------------------------------------------------------------
# TAB 1: RUTA Y COBRO DIARIO + RECIBO WHATSAPP (USD / BS) + RENOVACIÓN
# ------------------------------------------------------------------------------
with tab_ruta:
    if finanzas["aportes_capital_propio"] == 0 and finanzas["deuda_fondeo_activa"] == 0:
        with st.expander("🚀 Configurar Capital Inicial de Cartera (Aún en $0.00)", expanded=True):
            render_formulario_apertura(movimientos_db, fecha_operacion, key_prefix="ruta_init")

    if not df_fondeos.empty:
        fondeos_alert = df_fondeos[
            (df_fondeos["Capital_Pendiente"] > 0.01) & (df_fondeos["Dias_Restantes"] <= 5)
        ]
        for _, fa in fondeos_alert.iterrows():
            if fa["Dias_Restantes"] < 0:
                st.error(
                    f"🚨 **Fondeo Vencido ({fa['ID_Fondeo']} — {fa['Acreedor']}):** Debes devolver "
                    f"**${fa['Capital_Pendiente']:,.2f}** de caja (venció el {fa['Fecha_Vencimiento']}) | "
                    f"Interés mensual: **${fa['Interes_Mensual_USD']:,.2f}**."
                )
            else:
                st.warning(
                    f"⏳ **Salida de Caja Próxima ({fa['ID_Fondeo']} — {fa['Acreedor']}):** En **{fa['Dias_Restantes']} días** "
                    f"({fa['Fecha_Vencimiento']}) vence el plazo para devolver **${fa['Capital_Pendiente']:,.2f}**."
                )

    activos = (
        df_cartera[~df_cartera["Estado"].isin(["LIQUIDADO", "CASTIGADO (INCOBRABLE)"])]
        if not df_cartera.empty
        else pd.DataFrame()
    )
    df_movs = pd.DataFrame(movimientos_db)

    cobrado_hoy = (
        df_movs[
            (df_movs["Fecha"] == fecha_operacion.isoformat())
            & (
                ~df_movs["Tipo_Movimiento"].isin(
                    ["Inyeccion_Base", "Recepcion_Fondeo", "Cambio_Cuenta", "Cruce_Renovacion_Cobro"]
                )
            )
        ]["Entrada"].sum()
        if not df_movs.empty
        else 0.0
    )
    mora_total = activos["Monto_Atrasado"].sum() if not activos.empty else 0.0
    alertas_criticas = len(activos[activos["Prioridad"] <= 3]) if not activos.empty else 0

    c1, c2 = st.columns(2)
    c1.metric("Caja disponible hoy", f"${finanzas['caja_total']:,.2f}")
    c2.metric("Capital en la calle", f"${finanzas['capital_en_calle']:,.2f}")

    c3, c4 = st.columns(2)
    c3.metric("Cobrado en fecha", f"${cobrado_hoy:,.2f}")
    c4.metric(
        "Deuda Fondeo Activa",
        f"${finanzas['deuda_fondeo_activa']:,.2f}",
        delta=f"Int. mes: ${finanzas['interes_mensual_comprometido']:,.2f}" if finanzas["deuda_fondeo_activa"] > 0 else None,
        delta_color="off",
    )

    if "ultimo_recibo_wa" in st.session_state and st.session_state["ultimo_recibo_wa"]:
        rec = st.session_state["ultimo_recibo_wa"]
        st.divider()
        with st.container(border=True):
            if str(rec.get("moneda", "USD")).upper() == "VES":
                st.success(
                    f"✅ Cobro de **Bs. {rec['monto_abonado_bs']:,.2f}** (`${rec['monto_abonado']:,.2f}`) guardado para **{rec['cliente']}**. "
                    f"Saldo restante: **Bs. {rec['saldo_restante_bs']:,.2f}**."
                )
            else:
                st.success(
                    f"✅ Cobro de **${rec['monto_abonado']:,.2f}** guardado para **{rec['cliente']}**. "
                    f"Saldo restante: **${rec['saldo_restante']:,.2f}**."
                )

            tel_guardado_rec = _a_telefono(rec.get("telefono", ""))
            tel_wa_norm = normalizar_telefono_wa(tel_guardado_rec)
            texto_recibo = construir_texto_recibo(rec)

            if tel_wa_norm:
                st.caption(f"📱 WhatsApp registrado del cliente: **{tel_guardado_rec}** (`+{tel_wa_norm}`)")
                url_wa = generar_url_whatsapp(tel_guardado_rec, texto_recibo)

                col_wa1, col_wa2 = st.columns([3, 1])
                with col_wa1:
                    st.link_button(
                        f"📲 Enviar Comprobante por WhatsApp ({tel_guardado_rec})",
                        url=url_wa,
                        type="primary",
                        use_container_width=True,
                    )
                with col_wa2:
                    if st.button("✖️ Cerrar", use_container_width=True, key="cerrar_recibo_wa"):
                        del st.session_state["ultimo_recibo_wa"]
                        st.rerun()

                with st.expander("✏️ Cambiar o corregir teléfono de este cliente"):
                    nuevo_tel_edit = st.text_input(
                        "Nuevo número WhatsApp",
                        value=tel_guardado_rec,
                        placeholder="Ej: 04141234567",
                        key="edit_tel_wa_recibo",
                    )
                    if st.button("💾 Actualizar teléfono en ficha", use_container_width=True, key="btn_upd_tel_rec"):
                        tel_limpio_save = _a_telefono(nuevo_tel_edit)
                        with st.spinner("Actualizando teléfono en Sheets..."):
                            actualizar_campo_prestamo_db(rec["id_prestamo"], "Telefono", tel_limpio_save)
                        st.session_state["ultimo_recibo_wa"]["telefono"] = tel_limpio_save
                        st.success("Teléfono actualizado.")
                        st.rerun()
            else:
                st.warning("⚠️ Este cliente no tenía teléfono guardado. Ingrésalo abajo para enviar y dejarlo fijo:")
                tel_wa_input = st.text_input(
                    "Teléfono WhatsApp del cliente",
                    value="",
                    placeholder="Ej: 04141234567",
                    key="input_tel_wa_recibo",
                )
                url_wa = generar_url_whatsapp(tel_wa_input, texto_recibo)

                col_wa1, col_wa2 = st.columns([3, 1])
                with col_wa1:
                    st.link_button(
                        "📲 Enviar Comprobante por WhatsApp",
                        url=url_wa,
                        type="primary",
                        use_container_width=True,
                    )
                with col_wa2:
                    if st.button("✖️ Cerrar", use_container_width=True, key="cerrar_recibo_wa_sin_tel"):
                        del st.session_state["ultimo_recibo_wa"]
                        st.rerun()

                if tel_wa_input.strip():
                    if st.button("💾 Guardar este teléfono en la ficha del préstamo", use_container_width=True):
                        tel_limpio_save = _a_telefono(tel_wa_input)
                        with st.spinner("Guardando teléfono en Sheets..."):
                            actualizar_campo_prestamo_db(rec["id_prestamo"], "Telefono", tel_limpio_save)
                        st.session_state["ultimo_recibo_wa"]["telefono"] = tel_limpio_save
                        st.success("Teléfono guardado para próximos cobros.")
                        st.rerun()

            with st.expander("👁️ Ver texto del comprobante (tal como sale en WhatsApp)"):
                st.code(texto_recibo, language="text")

    st.divider()
    st.subheader("⚡ Registrar Cobro o Abono")

    if activos.empty:
        st.info("No hay préstamos activos para cobrar. Agrega uno en '➕ Nuevo Crédito'.")
    else:
        def _etiqueta_cobro_cli(r):
            if str(r.get("Moneda", "USD")).upper() == "VES":
                cuota_bs_lbl = r["Cuota_Diaria"] * tasa_cambio_dia
                saldo_bs_lbl = r["Saldo_Pendiente"] * tasa_cambio_dia
                return (
                    f"{r['ID_Prestamo']} | 🇻🇪 [Bs.] {r['Cliente']} "
                    f"(Cuota: Bs. {cuota_bs_lbl:,.2f} [${r['Cuota_Diaria']:.2f}] | Saldo: Bs. {saldo_bs_lbl:,.2f})"
                )
            return f"{r['ID_Prestamo']} | {r['Cliente']} (Cuota: ${r['Cuota_Diaria']:.2f} | Saldo: ${r['Saldo_Pendiente']:.2f})"

        opciones_prestamo = {_etiqueta_cobro_cli(r): r for _, r in activos.iterrows()}
        seleccion_label = st.selectbox("Selecciona el cliente en ruta", list(opciones_prestamo.keys()), key="cobro_cli")
        fila_sel = opciones_prestamo[seleccion_label]
        tel_cliente_sel = _a_telefono(fila_sel.get("Telefono", ""))
        es_credito_bs = str(fila_sel.get("Moneda", "USD")).upper() == "VES"

        if tel_cliente_sel:
            st.caption(f"📱 WhatsApp vinculado para comprobante: **{tel_cliente_sel}**")
        else:
            with st.expander("📱 Agregar número de WhatsApp a este cliente antes de cobrar"):
                col_t_add1, col_t_add2 = st.columns([3, 1])
                tel_nuevo_ruta = col_t_add1.text_input(
                    "Teléfono WhatsApp",
                    placeholder="Ej: 04141234567",
                    key=f"tel_ruta_pre_{fila_sel['ID_Prestamo']}",
                )
                with col_t_add2:
                    st.write("")
                    st.write("")
                    if st.button("💾 Guardar", use_container_width=True, key=f"save_tel_pre_{fila_sel['ID_Prestamo']}"):
                        if tel_nuevo_ruta.strip():
                            with st.spinner("Guardando teléfono..."):
                                actualizar_campo_prestamo_db(
                                    fila_sel["ID_Prestamo"], "Telefono", _a_telefono(tel_nuevo_ruta)
                                )
                            st.success("Teléfono guardado.")
                            st.rerun()

        if st.button("📅 Ver Días de Abono de este Cliente", use_container_width=True, key="btn_dialog_ruta_sel"):
            mostrar_dialogo_dias_abono(fila_sel, movimientos_db, fecha_operacion, tasa_cambio_dia)

        col_t, col_m = st.columns(2)
        tipo_pago = col_t.selectbox(
            "Tipo de entrada",
            ["Cuota_Completa", "Abono_Parcial", "Abono_Adelantado", "Acuerdo_Capital"],
            key="cobro_tipo",
        )
        metodo_pago = col_m.selectbox(
            "Método",
            METODOS_CUENTA,
            index=1 if es_credito_bs else 0,
            key="cobro_met",
        )

        if es_credito_bs:
            tasa_orig_p = float(fila_sel.get("Tasa_Cambio", 0.0))
            st.info(
                f"🇻🇪 **Crédito en Bolívares (Bs.):** El comprobante saldrá en **Bs.** y el sistema registrará el equivalente en **$**."
                + (f" (Tasa inicial del préstamo: Bs. {tasa_orig_p:,.2f}/$)" if tasa_orig_p > 0 else "")
            )
            col_bs1, col_bs2 = st.columns(2)
            tasa_cobro_bs = col_bs1.number_input(
                "Tasa de cambio del cobro (Bs/$)",
                min_value=0.01,
                value=float(tasa_cambio_dia),
                step=0.5,
                format="%.2f",
                key="cobro_tasa_bs",
            )
            cuota_bs = round(float(fila_sel["Cuota_Diaria"]) * tasa_cobro_bs, 2)
            saldo_bs = round(float(fila_sel["Saldo_Pendiente"]) * tasa_cobro_bs, 2)
            monto_sug_bs = cuota_bs if tipo_pago == "Cuota_Completa" else round(cuota_bs / 2.0, 2)
            max_bs = float(max(1.0, saldo_bs))
            val_ini_bs = float(max(1.0, min(monto_sug_bs, max_bs)))

            monto_recibido_bs = col_bs2.number_input(
                "Monto recibido en Bolívares (Bs.)",
                min_value=1.0,
                max_value=max_bs,
                value=val_ini_bs,
                step=10.0,
                key="cobro_monto_bs",
            )

            if abs(monto_recibido_bs - saldo_bs) <= 1.0:
                monto_recibido = round(float(fila_sel["Saldo_Pendiente"]), 2)
            else:
                monto_recibido = min(
                    round(float(monto_recibido_bs) / tasa_cobro_bs, 2),
                    round(float(fila_sel["Saldo_Pendiente"]), 2),
                )
            st.caption(
                f"💱 Equivalente contable en sistema: **${monto_recibido:,.2f}** | "
                f"Cuota del día: **Bs. {cuota_bs:,.2f}** | Saldo total: **Bs. {saldo_bs:,.2f}**"
            )
        else:
            tasa_cobro_bs = float(tasa_cambio_dia)
            monto_recibido_bs = 0.0
            monto_sugerido = (
                fila_sel["Cuota_Diaria"]
                if tipo_pago == "Cuota_Completa"
                else round(fila_sel["Cuota_Diaria"] / 2, 2)
            )
            max_permitido = float(max(0.5, fila_sel["Saldo_Pendiente"]))
            val_inicial = float(max(0.5, min(monto_sugerido, max_permitido)))

            monto_recibido = st.number_input(
                "Monto recibido ($)",
                min_value=0.5,
                max_value=max_permitido,
                value=val_inicial,
                step=1.0,
                key="cobro_monto",
            )

        nota_calle = st.text_input(
            "Nota rápida de calle",
            placeholder="Ej: Pagó puntual / Llovió, abona mitad y completa mañana",
            key="cobro_nota",
        )

        if st.button("✅ Guardar Cobro en Sheets", type="primary", use_container_width=True):
            hora_actual = datetime.now().strftime("%H:%M")
            monto_limpio = round(float(monto_recibido), 2)

            if es_credito_bs:
                prefijo_nota = f"[Bs. {monto_recibido_bs:,.2f} @ {tasa_cobro_bs:,.2f}]"
                nota_guardada = f"{prefijo_nota} {nota_calle.strip()}".strip()
            else:
                nota_guardada = nota_calle.strip() or tipo_pago

            nuevo_mov = {
                "ID_Mov": siguiente_id_mov(movimientos_db),
                "Fecha": fecha_operacion.isoformat(),
                "Hora": hora_actual,
                "ID_Prestamo": fila_sel["ID_Prestamo"],
                "Tipo_Movimiento": tipo_pago,
                "Metodo": metodo_pago,
                "Entrada": monto_limpio,
                "Salida": 0.0,
                "Nota_Calle": nota_guardada,
            }

            total_cobrado_post = round(float(fila_sel["Total_Cobrado"]) + monto_limpio, 2)
            saldo_restante_post = round(max(0.0, float(fila_sel["Total_A_Cobrar"]) - total_cobrado_post), 2)
            cuotas_pagadas_post = (
                round(total_cobrado_post / float(fila_sel["Cuota_Diaria"]), 2)
                if float(fila_sel["Cuota_Diaria"]) > 0
                else 0.0
            )

            with st.spinner("Guardando cobro en Google Sheets..."):
                insertar_movimientos_db([nuevo_mov])

            st.session_state["ultimo_recibo_wa"] = {
                "id_prestamo": fila_sel["ID_Prestamo"],
                "cliente": fila_sel["Cliente"],
                "telefono": tel_cliente_sel,
                "moneda": "VES" if es_credito_bs else "USD",
                "tasa_cambio": tasa_cobro_bs,
                "fecha": fecha_operacion.isoformat(),
                "hora": hora_actual,
                "monto_abonado": monto_limpio,
                "monto_abonado_bs": round(float(monto_recibido_bs), 2) if es_credito_bs else 0.0,
                "tipo_movimiento": tipo_pago,
                "metodo": metodo_pago,
                "total_cobrado": total_cobrado_post,
                "total_cobrado_bs": round(total_cobrado_post * tasa_cobro_bs, 2) if es_credito_bs else 0.0,
                "total_a_cobrar": float(fila_sel["Total_A_Cobrar"]),
                "total_a_cobrar_bs": round(float(fila_sel["Total_A_Cobrar"]) * tasa_cobro_bs, 2) if es_credito_bs else 0.0,
                "cuotas_pagadas": cuotas_pagadas_post,
                "plazo_dias": int(fila_sel["Plazo_Dias"]),
                "saldo_restante": saldo_restante_post,
                "saldo_restante_bs": round(saldo_restante_post * tasa_cobro_bs, 2) if es_credito_bs else 0.0,
                "nota": nota_calle.strip(),
            }
            st.rerun()

        st.divider()
        with st.expander("🔁 Renovar Préstamo con Cruce de Saldo (Novación)"):
            st.caption(
                "Liquida el saldo pendiente del préstamo actual cruzándolo contra un préstamo nuevo "
                "y entrega en mano únicamente la diferencia neta."
            )
            renovables = activos[activos["Dias_Mora"] == 0]
            if renovables.empty:
                st.warning("Solo se recomienda renovar clientes sin mora activa (`Dias_Mora = 0`).")
            else:
                op_ren = {
                    f"{r['ID_Prestamo']} | {r['Cliente']} (Saldo a cruzar: ${r['Saldo_Pendiente']:.2f})": r
                    for _, r in renovables.iterrows()
                }
                sel_ren_lbl = st.selectbox("Cliente a renovar", list(op_ren.keys()), key="ren_cli")
                r_viejo = op_ren[sel_ren_lbl]
                saldo_cruzar = float(r_viejo["Saldo_Pendiente"])

                min_cap_ren = float(max(1.0, math.ceil(saldo_cruzar + 1.0)))
                val_cap_ren = float(
                    max(min_cap_ren, float(r_viejo["Capital_Prestado"]) + 20.0, math.ceil(saldo_cruzar + 20.0))
                )
                val_plazo_ren = max(1, min(365, int(r_viejo["Plazo_Dias"])))
                val_tasa_ren = max(0, min(200, int(round(float(r_viejo["Tasa_Interes"]) * 100))))

                col_rn1, col_rn2, col_rn3 = st.columns(3)
                capital_nuevo_ren = col_rn1.number_input(
                    "Capital nuevo ($)",
                    min_value=min_cap_ren,
                    value=val_cap_ren,
                    step=10.0,
                    key="ren_cap",
                )
                plazo_nuevo_ren = col_rn2.number_input(
                    "Plazo (días)",
                    min_value=1,
                    max_value=365,
                    value=val_plazo_ren,
                    step=5,
                    key="ren_plazo",
                )
                tasa_nueva_ren = (
                    col_rn3.number_input(
                        "Interés (%)",
                        min_value=0,
                        max_value=200,
                        value=val_tasa_ren,
                        step=5,
                        key="ren_tasa",
                    )
                    / 100.0
                )

                efectivo_neto_entregar = round(capital_nuevo_ren - saldo_cruzar, 2)
                nueva_cuota_ren = round((capital_nuevo_ren * (1.0 + tasa_nueva_ren)) / plazo_nuevo_ren, 2)
                metodo_ren = st.selectbox("Cuenta de donde sale el efectivo neto", METODOS_CUENTA, key="ren_met")

                st.info(
                    f"Saldo cruzado: **${saldo_cruzar:.2f}** | Efectivo neto a entregar en mano: **${efectivo_neto_entregar:.2f}** | "
                    f"Nueva cuota diaria: **${nueva_cuota_ren:.2f}**"
                )

                if st.button("🔁 Ejecutar Renovación con Cruce", use_container_width=True):
                    if efectivo_neto_entregar > finanzas["saldos_cuenta"][metodo_ren]:
                        st.error(
                            f"Saldo insuficiente en {metodo_ren} (${finanzas['saldos_cuenta'][metodo_ren]:.2f}) "
                            f"para cubrir la diferencia neta de ${efectivo_neto_entregar:.2f}."
                        )
                    else:
                        nuevo_id_ren = siguiente_id_prestamo(prestamos_db)
                        id_mov_base = siguiente_id_mov(movimientos_db)
                        hora_now = datetime.now().strftime("%H:%M")

                        nuevo_p_ren = {
                            "ID_Prestamo": nuevo_id_ren,
                            "Fecha_Desembolso": fecha_operacion.isoformat(),
                            "Cliente": r_viejo["Cliente"],
                            "Zona_Ruta": r_viejo["Zona_Ruta"],
                            "Padrino_Ref": r_viejo["Padrino_Ref"],
                            "Nivel_Filtro": r_viejo["Nivel_Filtro"],
                            "Capital_Prestado": round(capital_nuevo_ren, 2),
                            "Tasa_Interes": tasa_nueva_ren,
                            "Plazo_Dias": int(plazo_nuevo_ren),
                            "Convenio_Capital": False,
                            "Estado_Manual": "",
                            "Telefono": _a_telefono(r_viejo.get("Telefono", "")),
                            "Moneda": r_viejo.get("Moneda", "USD"),
                            "Tasa_Cambio": tasa_cambio_dia,
                        }

                        movs_ren = [
                            {
                                "ID_Mov": id_mov_base,
                                "Fecha": fecha_operacion.isoformat(),
                                "Hora": hora_now,
                                "ID_Prestamo": r_viejo["ID_Prestamo"],
                                "Tipo_Movimiento": "Cruce_Renovacion_Cobro",
                                "Metodo": "Cruce_Interno",
                                "Entrada": saldo_cruzar,
                                "Salida": 0.0,
                                "Nota_Calle": f"Liquidado por cruce hacia {nuevo_id_ren}",
                            },
                            {
                                "ID_Mov": id_mov_base + 1,
                                "Fecha": fecha_operacion.isoformat(),
                                "Hora": hora_now,
                                "ID_Prestamo": nuevo_id_ren,
                                "Tipo_Movimiento": "Desembolso_Renovacion",
                                "Metodo": "Cruce_Interno",
                                "Entrada": 0.0,
                                "Salida": saldo_cruzar,
                                "Nota_Calle": f"Cruce absorbido de {r_viejo['ID_Prestamo']}",
                            },
                            {
                                "ID_Mov": id_mov_base + 2,
                                "Fecha": fecha_operacion.isoformat(),
                                "Hora": hora_now,
                                "ID_Prestamo": nuevo_id_ren,
                                "Tipo_Movimiento": "Desembolso",
                                "Metodo": metodo_ren,
                                "Entrada": 0.0,
                                "Salida": efectivo_neto_entregar,
                                "Nota_Calle": f"Diferencia neta entregada por renovación ({r_viejo['ID_Prestamo']} -> {nuevo_id_ren})",
                            },
                        ]

                        with st.spinner("Procesando renovación y cruce de saldos..."):
                            actualizar_campo_prestamo_db(r_viejo["ID_Prestamo"], "Estado_Manual", "RENOVADO")
                            insertar_prestamo_db(nuevo_p_ren)
                            insertar_movimientos_db(movs_ren)
                        st.success(
                            f"Renovación completada: {r_viejo['ID_Prestamo']} cerrado y {nuevo_id_ren} activo "
                            f"(Efectivo neto entregado: ${efectivo_neto_entregar:.2f})."
                        )
                        st.rerun()

    st.divider()
    st.subheader(f"🔔 Prioridad de Visita Hoy (Atraso: ${mora_total:,.2f} | Alertas: {alertas_criticas})")
    if not activos.empty:
        for _, r in activos.iterrows():
            with st.container(border=True):
                es_v = str(r.get("Moneda", "USD")).upper() == "VES"
                moneda_badge = " | 🇻🇪 `Bs.`" if es_v else ""
                tel_badge = f" | 📱 `{r['Telefono']}`" if r.get("Telefono") else ""
                st.markdown(f"**{r['ID_Prestamo']} — {r['Cliente']}** (`{r['Zona_Ruta']}`){moneda_badge}{tel_badge}")
                st.caption(f"{r['Alerta_Hoy']}")
                if es_v:
                    st.write(
                        f"Cuota: **Bs. {r['Cuota_Diaria'] * tasa_cambio_dia:,.2f}** (`${r['Cuota_Diaria']:.2f}`) | "
                        f"Atraso: **Bs. {r['Monto_Atrasado'] * tasa_cambio_dia:,.2f} ({r['Dias_Mora']}d)** | "
                        f"Saldo: **Bs. {r['Saldo_Pendiente'] * tasa_cambio_dia:,.2f}** (`${r['Saldo_Pendiente']:.2f}`)"
                    )
                else:
                    st.write(
                        f"Cuota: **${r['Cuota_Diaria']:.2f}** | Atraso: **${r['Monto_Atrasado']:.2f} ({r['Dias_Mora']}d)** | "
                        f"Capital en riesgo: **${r['Capital_Por_Recuperar']:.2f}** | Saldo: **${r['Saldo_Pendiente']:.2f}**"
                    )
                if st.button(
                    f"📅 Días de abono ({r['ID_Prestamo']})",
                    key=f"btn_ruta_card_{r['ID_Prestamo']}",
                    use_container_width=True,
                ):
                    mostrar_dialogo_dias_abono(r, movimientos_db, fecha_operacion, tasa_cambio_dia)

# ------------------------------------------------------------------------------
# TAB 2: NUEVO CRÉDITO (DIRECTO SIN FILTRO O CON FILTRO AVANZADO)
# ------------------------------------------------------------------------------
with tab_nuevo:
    modo_creacion = st.radio(
        "Modo de registro de préstamo",
        [
            "⚡ Registro Directo (Sin Filtro)",
            "🔍 Filtro Avanzado e Inspección",
        ],
        horizontal=True,
    )

    st.divider()

    if modo_creacion == "⚡ Registro Directo (Sin Filtro)":
        st.subheader("⚡ Agregar Crédito Directo")
        st.caption(
            "Para clientes conocidos, recomendados directos o préstamos que ya tienes rodando en la calle."
        )

        dir_moneda_ui = st.radio(
            "Moneda del cliente (para recibos y cobros)",
            ["Dólares ($)", "Bolívares (Bs.)"],
            horizontal=True,
            key="dir_moneda_radio",
        )
        dir_es_bs = dir_moneda_ui == "Bolívares (Bs.)"

        with st.form("form_credito_directo"):
            dir_cliente = st.text_input("Nombre y negocio *", placeholder="Ej: Luis Ramírez (Bodega La Esquina)")
            col_d1, col_d2 = st.columns(2)
            dir_telefono = col_d1.text_input(
                "Teléfono WhatsApp (para enviar recibos)",
                placeholder="Ej: 04141234567",
            )
            dir_zona = col_d2.text_input("Zona / Ruta", value="Centro")

            col_d3, col_d4 = st.columns(2)
            dir_padrino = col_d3.text_input("Padrino / Referencia", placeholder="Opcional")
            dir_fecha = col_d4.date_input("Fecha de desembolso", value=fecha_operacion)

            if dir_es_bs:
                col_bs_d1, col_bs_d2 = st.columns(2)
                dir_capital_bs = col_bs_d1.number_input(
                    "Monto prestado en Bolívares (Bs.) *",
                    min_value=1.0,
                    value=round(100.0 * tasa_cambio_dia, 2),
                    step=50.0,
                )
                dir_tasa_cambio = col_bs_d2.number_input(
                    "Tasa de cambio (Bs/$) *",
                    min_value=0.01,
                    value=float(tasa_cambio_dia),
                    step=0.5,
                    format="%.2f",
                )
                dir_capital = round(float(dir_capital_bs) / float(dir_tasa_cambio), 2)

                col_d6, col_d7 = st.columns(2)
                dir_tasa_pct = col_d6.number_input("Interés (%)", min_value=0, max_value=200, value=20, step=5)
                dir_plazo = col_d7.number_input("Plazo (días)", min_value=1, max_value=365, value=20, step=1)

                total_dir_calc = round(dir_capital * (1.0 + dir_tasa_pct / 100.0), 2)
                cuota_dir_calc = round(total_dir_calc / dir_plazo, 2) if dir_plazo > 0 else total_dir_calc
                total_bs_calc = round(float(dir_capital_bs) * (1.0 + dir_tasa_pct / 100.0), 2)
                cuota_bs_calc = round(total_bs_calc / dir_plazo, 2) if dir_plazo > 0 else total_bs_calc

                st.info(
                    f"🇻🇪 **Cliente en Bolívares:** Prestado **Bs. {dir_capital_bs:,.2f}** (equivale a **${dir_capital:,.2f}** en sistema) | "
                    f"Total a cobrar: **Bs. {total_bs_calc:,.2f}** (**${total_dir_calc:,.2f}**) | "
                    f"Cuota diaria: **Bs. {cuota_bs_calc:,.2f}** (**${cuota_dir_calc:,.2f}**)"
                )
            else:
                dir_tasa_cambio = float(tasa_cambio_dia)
                dir_capital_bs = 0.0
                col_d5, col_d6, col_d7 = st.columns(3)
                dir_capital = col_d5.number_input("Capital ($) *", min_value=5.0, value=100.0, step=5.0)
                dir_tasa_pct = col_d6.number_input("Interés (%)", min_value=0, max_value=200, value=20, step=5)
                dir_plazo = col_d7.number_input("Plazo (días)", min_value=1, max_value=365, value=20, step=1)

                total_dir_calc = round(dir_capital * (1.0 + dir_tasa_pct / 100.0), 2)
                cuota_dir_calc = round(total_dir_calc / dir_plazo, 2) if dir_plazo > 0 else total_dir_calc
                st.info(
                    f"Total a cobrar: **${total_dir_calc:,.2f}** | Cuota diaria: **${cuota_dir_calc:,.2f}**"
                )

            col_d8, col_d9 = st.columns(2)
            dir_metodo = col_d8.selectbox("Cuenta de entrega", METODOS_CUENTA, index=1 if dir_es_bs else 0)
            dir_nivel = col_d9.selectbox("Clasificación", ["Directo", "VIP", "Estándar", "Prueba"])

            descontar_caja = st.checkbox(
                "Descontar salida de efectivo de mi Caja Disponible",
                value=True,
                help="Desmarca esta casilla solo si estás cargando un préstamo viejo que ya entregaste antes y no quieres restarlo de tu caja actual.",
            )
            dir_nota = st.text_input("Nota opcional", placeholder="Ej: Cliente fijo de confianza / Carga inicial")

            btn_dir = st.form_submit_button("💸 Guardar Crédito Directo", type="primary", use_container_width=True)

            if btn_dir:
                if not dir_cliente.strip():
                    st.warning("Escribe el nombre del cliente.")
                elif dir_capital <= 0:
                    st.warning("El monto equivalente en dólares debe ser mayor a $0.")
                elif descontar_caja and dir_capital > finanzas["saldos_cuenta"][dir_metodo]:
                    st.error(
                        f"Saldo insuficiente en {dir_metodo} (${finanzas['saldos_cuenta'][dir_metodo]:.2f}). "
                        "Registra tu capital o fondeo en 'Tesorería y Caja' o desmarca el descuento de caja si es un crédito histórico."
                    )
                else:
                    nuevo_id = siguiente_id_prestamo(prestamos_db)
                    tel_limpio_dir = _a_telefono(dir_telefono)
                    moneda_guardar = "VES" if dir_es_bs else "USD"
                    nuevo_p = {
                        "ID_Prestamo": nuevo_id,
                        "Fecha_Desembolso": dir_fecha.isoformat(),
                        "Cliente": dir_cliente.strip(),
                        "Zona_Ruta": dir_zona.strip() or "General",
                        "Padrino_Ref": dir_padrino.strip() or "Directo sin filtro",
                        "Nivel_Filtro": dir_nivel,
                        "Capital_Prestado": round(float(dir_capital), 2),
                        "Tasa_Interes": round(float(dir_tasa_pct) / 100.0, 4),
                        "Plazo_Dias": int(dir_plazo),
                        "Convenio_Capital": False,
                        "Estado_Manual": "",
                        "Telefono": tel_limpio_dir,
                        "Moneda": moneda_guardar,
                        "Tasa_Cambio": round(float(dir_tasa_cambio), 2),
                    }

                    nota_bs_prefix = (
                        f"[Bs. {dir_capital_bs:,.2f} @ {dir_tasa_cambio:,.2f}] " if dir_es_bs else ""
                    )

                    movs_a_insertar = []
                    if descontar_caja:
                        movs_a_insertar.append(
                            {
                                "ID_Mov": siguiente_id_mov(movimientos_db),
                                "Fecha": dir_fecha.isoformat(),
                                "Hora": datetime.now().strftime("%H:%M"),
                                "ID_Prestamo": nuevo_id,
                                "Tipo_Movimiento": "Desembolso",
                                "Metodo": dir_metodo,
                                "Entrada": 0.0,
                                "Salida": round(float(dir_capital), 2),
                                "Nota_Calle": f"{nota_bs_prefix}{dir_nota.strip() or 'Desembolso directo sin filtro'}".strip(),
                            }
                        )
                    else:
                        movs_a_insertar.append(
                            {
                                "ID_Mov": siguiente_id_mov(movimientos_db),
                                "Fecha": dir_fecha.isoformat(),
                                "Hora": datetime.now().strftime("%H:%M"),
                                "ID_Prestamo": nuevo_id,
                                "Tipo_Movimiento": "Carga_Historica",
                                "Metodo": "Cruce_Interno",
                                "Entrada": 0.0,
                                "Salida": 0.0,
                                "Nota_Calle": f"{nota_bs_prefix}{dir_nota.strip() or 'Registro de crédito previo sin afectar caja'}".strip(),
                            }
                        )

                    with st.spinner("Guardando crédito directo en Google Sheets..."):
                        insertar_prestamo_db(nuevo_p)
                        insertar_movimientos_db(movs_a_insertar)
                    msg_tel = f" | WhatsApp: {tel_limpio_dir}" if tel_limpio_dir else ""
                    if dir_es_bs:
                        st.success(
                            f"✅ Crédito {nuevo_id} en **Bolívares (Bs. {dir_capital_bs:,.2f} / ${dir_capital:.2f})** "
                            f"registrado para {dir_cliente.strip()}{msg_tel}."
                        )
                    else:
                        st.success(f"✅ Crédito {nuevo_id} registrado para {dir_cliente.strip()} por ${dir_capital:.2f}{msg_tel}.")
                    st.rerun()

    else:
        st.subheader("1️⃣ Candados de Descarte (6 Banderas Rojas)")
        b1 = st.checkbox("Pide dinero para pagar otra deuda o emergencia médica ('tapahuecos')")
        b2 = st.checkbox("No tiene ingreso diario ni semanal comprobable")
        b3 = st.checkbox("Menos de 6 meses en el punto o vendedor sin ubicación fija")
        b4 = st.checkbox("Cero referencias verificables o fama de mala paga en la zona")
        b5 = st.checkbox("Ya tiene 2 o más prestamistas diarios cobrándole actualmente")
        b6 = st.checkbox("Ningún proveedor le despacha a crédito (solo contado estricto)")

        if any([b1, b2, b3, b4, b5, b6]):
            st.error("🚫 RECHAZADO AUTOMÁTICAMENTE: Cayó en bandera roja. Guarda el registro para historial.")
            with st.form("form_rechazo_rapido"):
                cli_rech = st.text_input("Nombre / Negocio del rechazado")
                zona_rech = st.text_input("Zona", value="Centro")
                motivo_rech = st.text_input(
                    "Detalle de la bandera roja",
                    placeholder="Ej: Ya le debe a dos cobradores en el mercado",
                )
                if st.form_submit_button("Guardar Rechazo en Historial", use_container_width=True):
                    if not cli_rech.strip():
                        st.warning("Escribe el nombre o negocio del cliente rechazado.")
                    else:
                        with st.spinner("Guardando rechazo en Google Sheets..."):
                            insertar_evaluacion_db(
                                {
                                    "ID_Eval": f"EV-{datetime.now().strftime('%Y%m%d%H%M%S')}",
                                    "Fecha": fecha_operacion.isoformat(),
                                    "Cliente": cli_rech.strip(),
                                    "Zona_Ruta": zona_rech.strip() or "General",
                                    "Giro_Negocio": "N/A",
                                    "Puntaje_Total": 0,
                                    "Veredicto": "RECHAZADO (Bandera Roja)",
                                    "Flujo_Libre_Neto": 0.0,
                                    "Otras_Deudas_Dia": 0.0,
                                    "Cuota_Max_Sugerida": 0.0,
                                    "Monto_Tope_Calculado": 0.0,
                                    "Observacion_Inspeccion": motivo_rech.strip() or "Bandera roja activa",
                                }
                            )
                        st.warning("Rechazo guardado en la pestaña 'evaluaciones'.")
                        st.rerun()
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
                "Frecuencia y Margen del Giro (Máx 25)",
                [
                    (25, "25 pts — Venta diaria alto margen (comida, repuestos, barbería)"),
                    (18, "18 pts — Venta diaria alto volumen / bajo margen (bodega, víveres)"),
                    (12, "12 pts — Cobro cada 3-4 días o semanal (taller, servicios)"),
                    (0, "0 pts — Cobro quincenal o trabajos esporádicos"),
                ],
                format_func=lambda x: x[1],
            )[0]

            pts_respaldo = st.selectbox(
                "Respaldo Real en Sitio (Máx 20)",
                [
                    (20, "20 pts — Equipos propios verificados + estantes llenos al fondo"),
                    (10, "10 pts — Equipos en comodato/alquilados pero buen flujo de clientes"),
                    (0, "0 pts — Local semivacío o mercancía a consignación"),
                ],
                format_func=lambda x: x[1],
            )[0]

            pts_moral = st.selectbox(
                "Garantía Moral / Padrino (Máx 20)",
                [
                    (20, "20 pts — Recomendado por cliente VIP mío que responde por él"),
                    (10, "10 pts — Comerciante conocido en la zona con buena reputación"),
                    (0, "0 pts — Llegó solo sin padrino"),
                ],
                format_func=lambda x: x[1],
            )[0]

            pts_historial = st.selectbox(
                "Historial Conmigo (Máx 10)",
                [
                    (10, "10 pts — Ya liquidó préstamo anterior sin atrasos"),
                    (0, "0 pts — Cliente nuevo"),
                ],
                format_func=lambda x: x[1],
            )[0]

            puntaje_total = pts_arraigo + pts_caja + pts_respaldo + pts_moral + pts_historial

            if puntaje_total < 55:
                nivel_txt = "RECHAZADO (< 55 pts)"
            elif puntaje_total <= 70:
                nivel_txt = "Prueba"
            elif puntaje_total <= 85:
                nivel_txt = "Estándar"
            else:
                nivel_txt = "VIP"

            st.info(f"**Puntaje Total:** {puntaje_total} / 100 pts → Clasificación: **{nivel_txt}**")

            st.subheader("3️⃣ Flujo Libre Depurado (Capacidad Real)")
            giro_negocio = st.selectbox(
                "Giro principal del negocio",
                [
                    "Comida / Bebidas",
                    "Bodega / Víveres",
                    "Taller / Repuestos",
                    "Barbería / Estética",
                    "Comercio / Ropa",
                    "Transporte / Otro",
                ],
            )

            col_f1, col_f2 = st.columns(2)
            venta_dia_malo = col_f1.number_input("Venta en un día malo ($)", min_value=0.0, value=90.0, step=5.0)
            costo_reposicion = col_f2.number_input("Reposición mercancía/día ($)", min_value=0.0, value=45.0, step=5.0)

            col_f3, col_f4 = st.columns(2)
            gastos_fijos_dia = col_f3.number_input("Alquiler/servicios/ayudante día ($)", min_value=0.0, value=10.0, step=2.0)
            gasto_hogar_dia = col_f4.number_input("Sustento familiar diario ($)", min_value=0.0, value=10.0, step=2.0)

            otras_deudas_dia = st.number_input(
                "Cuotas diarias que ya paga a otros prestamistas/proveedores ($)",
                min_value=0.0,
                value=0.0,
                step=2.0,
            )

            flujo_libre_neto = max(
                0.0,
                venta_dia_malo - costo_reposicion - gastos_fijos_dia - gasto_hogar_dia - otras_deudas_dia,
            )

            porcentaje_techo = 0.15 if otras_deudas_dia > 0 else 0.25
            cuota_max_soportada = round(flujo_libre_neto * porcentaje_techo, 2)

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
            m1.metric("Flujo neto real", f"${flujo_libre_neto:.2f}/d")
            m2.metric(f"Cuota máx ({int(porcentaje_techo * 100)}%)", f"${cuota_max_soportada:.2f}")
            m3.metric("Tope a prestar", f"${monto_recomendado:.2f}")

            if puntaje_total >= 55 and monto_recomendado >= 20:
                st.subheader("4️⃣ Inspección Forense de 5 Minutos")
                v1 = st.checkbox("1. Revisé cuaderno de ventas o cierres de Pago Móvil de los últimos 3 días")
                v2 = st.checkbox("2. Verifiqué que los equipos/neveras son propios (no en comodato)")
                v3 = st.checkbox("3. Revisé el fondo de los estantes (mercancía real, no cajas vacías)")
                v4 = st.checkbox("4. Validé con un vecino comercial su antigüedad (>6m) y seriedad")
                v5 = st.checkbox("5. Anoté teléfono alterno (pareja/socio) y dirección de vivienda")

                pruebas_superadas = sum([v1, v2, v3, v4, v5])

                if pruebas_superadas < 4:
                    st.warning(
                        f"Faltan verificaciones en sitio ({pruebas_superadas}/5). "
                        "Completa al menos 4 pruebas para habilitar el desembolso."
                    )
                else:
                    if pruebas_superadas == 4:
                        st.info("⚠️ Aprobación parcial (4/5 pruebas): tope ajustado automáticamente al 70%.")

                    techo_efectivo = (
                        monto_recomendado
                        if pruebas_superadas == 5
                        else math.floor((monto_recomendado * 0.7) / 5.0) * 5.0
                    )

                    eval_moneda_ui = st.radio(
                        "Moneda del cliente (para recibos y cobros)",
                        ["Dólares ($)", "Bolívares (Bs.)"],
                        horizontal=True,
                        key="eval_moneda_radio",
                    )
                    eval_es_bs = eval_moneda_ui == "Bolívares (Bs.)"

                    with st.form("form_nuevo_prestamo"):
                        nombre_cli = st.text_input("Nombre y negocio", placeholder="Ej: Pedro Gómez (Pollos El Rey)")
                        col_zt1, col_zt2 = st.columns(2)
                        telefono_cli = col_zt1.text_input(
                            "Teléfono WhatsApp (para enviar recibos)",
                            placeholder="Ej: 04141234567",
                        )
                        zona_cli = col_zt2.text_input("Zona / Ruta", value="Centro")
                        padrino_cli = st.text_input(
                            "Padrino y Teléfono alterno",
                            placeholder="Ej: Don Luis / Esposa: 0414-0000000",
                        )
                        obs_inspeccion = st.text_input(
                            "Nota de inspección en sitio",
                            placeholder="Ej: Nevera propia, mostró cuaderno con ventas de $95/día",
                        )

                        if eval_es_bs:
                            col_eb1, col_eb2 = st.columns(2)
                            techo_bs = round(float(max(techo_efectivo, 10.0)) * tasa_cambio_dia, 2)
                            monto_final_bs = col_eb1.number_input(
                                f"Monto a desembolsar en Bolívares (Tope: Bs. {techo_bs:,.2f})",
                                min_value=1.0,
                                max_value=max(techo_bs, 10.0),
                                value=techo_bs,
                                step=50.0,
                            )
                            tasa_cambio_eval = col_eb2.number_input(
                                "Tasa de cambio (Bs/$)",
                                min_value=0.01,
                                value=float(tasa_cambio_dia),
                                step=0.5,
                                format="%.2f",
                            )
                            monto_final = round(float(monto_final_bs) / float(tasa_cambio_eval), 2)
                            st.caption(f"💱 Equivalente en sistema: **${monto_final:,.2f}**")
                        else:
                            monto_final_bs = 0.0
                            tasa_cambio_eval = float(tasa_cambio_dia)
                            monto_final = st.number_input(
                                "Monto a desembolsar ($)",
                                min_value=10.0,
                                max_value=float(max(techo_efectivo, 10.0)),
                                value=float(max(techo_efectivo, 10.0)),
                                step=5.0,
                            )

                        metodo_desemb = st.selectbox("Método de entrega", METODOS_CUENTA, index=1 if eval_es_bs else 0)
                        enviar = st.form_submit_button(
                            "💸 Aprobar, Guardar Ficha y Desembolsar",
                            type="primary",
                            use_container_width=True,
                        )

                        if enviar:
                            if not nombre_cli.strip():
                                st.warning("Escribe el nombre del cliente y su negocio.")
                            elif monto_final > finanzas["saldos_cuenta"][metodo_desemb]:
                                st.error(
                                    f"Saldo insuficiente en {metodo_desemb} (${finanzas['saldos_cuenta'][metodo_desemb]:.2f}). "
                                    "Registra tu capital o fondeo en 'Tesorería y Caja' o cambia de cuenta."
                                )
                            else:
                                nuevo_id = siguiente_id_prestamo(prestamos_db)
                                tel_limpio_f = _a_telefono(telefono_cli)
                                moneda_eval_save = "VES" if eval_es_bs else "USD"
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
                                    "Estado_Manual": "",
                                    "Telefono": tel_limpio_f,
                                    "Moneda": moneda_eval_save,
                                    "Tasa_Cambio": round(float(tasa_cambio_eval), 2),
                                }
                                nota_eval_bs = (
                                    f"[Bs. {monto_final_bs:,.2f} @ {tasa_cambio_eval:,.2f}] " if eval_es_bs else ""
                                )
                                nuevo_m = {
                                    "ID_Mov": siguiente_id_mov(movimientos_db),
                                    "Fecha": fecha_operacion.isoformat(),
                                    "Hora": datetime.now().strftime("%H:%M"),
                                    "ID_Prestamo": nuevo_id,
                                    "Tipo_Movimiento": "Desembolso",
                                    "Metodo": metodo_desemb,
                                    "Entrada": 0.0,
                                    "Salida": round(float(monto_final), 2),
                                    "Nota_Calle": f"{nota_eval_bs}Aprobado ({puntaje_total} pts | {pruebas_superadas}/5 pruebas)",
                                }
                                eval_reg = {
                                    "ID_Eval": f"EV-{nuevo_id}",
                                    "Fecha": fecha_operacion.isoformat(),
                                    "Cliente": nombre_cli.strip(),
                                    "Zona_Ruta": zona_cli.strip() or "General",
                                    "Giro_Negocio": giro_negocio,
                                    "Puntaje_Total": puntaje_total,
                                    "Veredicto": f"APROBADO ({nivel_txt})",
                                    "Flujo_Libre_Neto": flujo_libre_neto,
                                    "Otras_Deudas_Dia": otras_deudas_dia,
                                    "Cuota_Max_Sugerida": cuota_max_soportada,
                                    "Monto_Tope_Calculado": techo_efectivo,
                                    "Observacion_Inspeccion": obs_inspeccion.strip() or f"{pruebas_superadas}/5 pruebas OK",
                                }
                                with st.spinner("Guardando ficha de evaluación y desembolso..."):
                                    insertar_evaluacion_db(eval_reg)
                                    insertar_prestamo_db(nuevo_p)
                                    insertar_movimientos_db([nuevo_m])
                                msg_tel = f" | WhatsApp: {tel_limpio_f}" if tel_limpio_f else ""
                                st.success(f"Préstamo {nuevo_id} y ficha guardados por ${monto_final:.2f}{msg_tel}.")
                                st.rerun()

        st.divider()
        with st.expander("📋 Historial de Evaluaciones y Rechazos en Sheets", expanded=False):
            if not evaluaciones_db:
                st.caption("Aún no hay evaluaciones registradas en la pestaña 'evaluaciones'.")
            else:
                df_evals = pd.DataFrame(evaluaciones_db).iloc[::-1]
                st.dataframe(
                    df_evals[
                        [
                            "Fecha",
                            "Cliente",
                            "Veredicto",
                            "Puntaje_Total",
                            "Flujo_Libre_Neto",
                            "Monto_Tope_Calculado",
                            "Observacion_Inspeccion",
                        ]
                    ],
                    use_container_width=True,
                    hide_index=True,
                )

# ------------------------------------------------------------------------------
# TAB 3: ABONOS DETALLADOS + VENTANA EMERGENTE DE DÍAS DE ABONO
# ------------------------------------------------------------------------------
with tab_abonos:
    st.subheader("📋 Abonos Detallados por Cliente")

    if df_cartera.empty:
        st.info("Aún no hay créditos registrados en el sistema.")
    else:
        opciones_cli_abono = {"TODOS — Ver historial general de abonos": None}
        for _, r in df_cartera.iterrows():
            badge_m = " 🇻🇪[Bs.]" if str(r.get("Moneda", "USD")).upper() == "VES" else ""
            etiqueta = f"{r['ID_Prestamo']} | {r['Cliente']}{badge_m} ({r['Estado']})"
            opciones_cli_abono[etiqueta] = r

        sel_abono_lbl = st.selectbox(
            "Selecciona un cliente para auditar sus días de abono",
            list(opciones_cli_abono.keys()),
            key="sel_abonos_detallados",
        )
        fila_abono_sel = opciones_cli_abono[sel_abono_lbl]

        if fila_abono_sel is not None:
            if st.button(
                f"🪟 Abrir Ventana Emergente: Días de Abono de {fila_abono_sel['ID_Prestamo']}",
                type="primary",
                use_container_width=True,
                key="btn_popup_abonos_detallados",
            ):
                mostrar_dialogo_dias_abono(fila_abono_sel, movimientos_db, fecha_operacion, tasa_cambio_dia)

            es_ab_ves = str(fila_abono_sel.get("Moneda", "USD")).upper() == "VES"
            a1, a2, a3, a4 = st.columns(4)
            if es_ab_ves:
                a1.metric("Prestado", f"Bs. {fila_abono_sel['Capital_Prestado'] * tasa_cambio_dia:,.2f}", delta=f"${fila_abono_sel['Capital_Prestado']:,.2f}", delta_color="off")
                a2.metric("Total Abonado", f"Bs. {fila_abono_sel['Total_Cobrado'] * tasa_cambio_dia:,.2f}", delta=f"${fila_abono_sel['Total_Cobrado']:,.2f}", delta_color="off")
                a3.metric("Saldo Restante", f"Bs. {fila_abono_sel['Saldo_Pendiente'] * tasa_cambio_dia:,.2f}", delta=f"${fila_abono_sel['Saldo_Pendiente']:,.2f}", delta_color="off")
                a4.metric("Cuotas Pagadas", f"{fila_abono_sel['Cuotas_Pagadas']:.2f}/{int(fila_abono_sel['Plazo_Dias'])}")
            else:
                a1.metric("Prestado", f"${fila_abono_sel['Capital_Prestado']:,.2f}")
                a2.metric("Total Abonado", f"${fila_abono_sel['Total_Cobrado']:,.2f}")
                a3.metric("Saldo Restante", f"${fila_abono_sel['Saldo_Pendiente']:,.2f}")
                a4.metric("Cuotas Pagadas", f"{fila_abono_sel['Cuotas_Pagadas']:.2f}/{int(fila_abono_sel['Plazo_Dias'])}")

        st.divider()
        df_m_all = pd.DataFrame(movimientos_db)

        if df_m_all.empty:
            st.info("No hay movimientos registrados todavía.")
        else:
            mapa_clientes = {
                r["ID_Prestamo"]: r["Cliente"] for _, r in df_cartera.iterrows()
            }
            df_abonos = df_m_all[
                (df_m_all["Entrada"] > 0)
                & (df_m_all["Tipo_Movimiento"].isin(TIPOS_ABONO_CLIENTE))
                & (df_m_all["Fecha"] <= fecha_operacion.isoformat())
            ].copy()

            if fila_abono_sel is not None:
                df_abonos = df_abonos[df_abonos["ID_Prestamo"] == fila_abono_sel["ID_Prestamo"]]

            if df_abonos.empty:
                st.warning("No se encontraron abonos registrados para esta selección.")
            else:
                df_abonos["Cliente"] = df_abonos["ID_Prestamo"].map(mapa_clientes).fillna("Cliente")
                df_abonos["Día"] = df_abonos["Fecha"].apply(
                    lambda f: DIAS_SEMANA_ES[date.fromisoformat(f).weekday()]
                )
                df_abonos = df_abonos.sort_values(by=["Fecha", "Hora", "ID_Mov"], ascending=True)

                if fila_abono_sel is not None:
                    df_abonos["Acumulado ($)"] = df_abonos["Entrada"].cumsum().round(2)
                    total_obj = float(fila_abono_sel["Total_A_Cobrar"])
                    df_abonos["Saldo Tras Abono ($)"] = (total_obj - df_abonos["Acumulado ($)"]).clip(lower=0.0).round(2)

                    cols_tabla_abono = [
                        "Día",
                        "Fecha",
                        "Hora",
                        "Tipo_Movimiento",
                        "Metodo",
                        "Entrada",
                        "Acumulado ($)",
                        "Saldo Tras Abono ($)",
                        "Nota_Calle",
                    ]
                else:
                    cols_tabla_abono = [
                        "Día",
                        "Fecha",
                        "Hora",
                        "ID_Prestamo",
                        "Cliente",
                        "Tipo_Movimiento",
                        "Metodo",
                        "Entrada",
                        "Nota_Calle",
                    ]

                df_abonos_vista = df_abonos.iloc[::-1][cols_tabla_abono].rename(
                    columns={
                        "Tipo_Movimiento": "Concepto",
                        "Metodo": "Método",
                        "Entrada": "Monto ($)",
                        "Nota_Calle": "Nota",
                    }
                )

                st.dataframe(df_abonos_vista, use_container_width=True, hide_index=True)

                csv_abonos = df_abonos_vista.to_csv(index=False).encode("utf-8")
                nombre_csv = (
                    f"abonos_{fila_abono_sel['ID_Prestamo']}_{fecha_operacion.isoformat()}.csv"
                    if fila_abono_sel is not None
                    else f"abonos_generales_{fecha_operacion.isoformat()}.csv"
                )
                st.download_button(
                    "⬇️ Descargar Tabla de Abonos (.csv)",
                    data=csv_abonos,
                    file_name=nombre_csv,
                    mime="text/csv",
                    use_container_width=True,
                )

# ------------------------------------------------------------------------------
# TAB 4: CARTERA ACTIVA, PROTOCOLO DE MORA Y EDICIÓN DE MONEDA / TELÉFONO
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
            "Moneda",
            "Telefono",
            "Estado",
            "Cuota_Diaria",
            "Total_Cobrado",
            "Capital_Por_Recuperar",
            "Saldo_Pendiente",
            "Dias_Mora",
        ]
        st.dataframe(df_vista[cols_mostrar], use_container_width=True, hide_index=True)

        if not df_vista.empty:
            sel_cartera_popup = st.selectbox(
                "Seleccionar crédito para ver días de abono o editar ficha (Moneda / Teléfono)",
                df_vista["ID_Prestamo"].tolist(),
                format_func=lambda pid: (
                    f"{pid} — {df_vista[df_vista['ID_Prestamo'] == pid].iloc[0]['Cliente']} "
                    f"[{df_vista[df_vista['ID_Prestamo'] == pid].iloc[0]['Moneda']}]"
                ),
                key="sel_cartera_popup",
            )
            fila_c_pop = df_vista[df_vista["ID_Prestamo"] == sel_cartera_popup].iloc[0]

            if st.button("📅 Ver Días de Abono en Ventana Emergente", use_container_width=True, key="btn_cartera_popup"):
                mostrar_dialogo_dias_abono(fila_c_pop, movimientos_db, fecha_operacion, tasa_cambio_dia)

            with st.expander(f"✏️ Editar Moneda (USD / Bs.) o WhatsApp de {fila_c_pop['Cliente']}"):
                mon_actual = str(fila_c_pop.get("Moneda", "USD")).upper()
                idx_mon = 1 if mon_actual == "VES" else 0
                col_ed_m1, col_ed_m2 = st.columns(2)
                nueva_moneda_lbl = col_ed_m1.selectbox(
                    "Moneda del comprobante",
                    ["Dólares ($)", "Bolívares (Bs.)"],
                    index=idx_mon,
                    key=f"ed_mon_cart_{sel_cartera_popup}",
                )
                tel_edit_cart = col_ed_m2.text_input(
                    "Teléfono WhatsApp",
                    value=_a_telefono(fila_c_pop.get("Telefono", "")),
                    placeholder="Ej: 04141234567",
                    key=f"ed_tel_cart_{sel_cartera_popup}",
                )
                if st.button("💾 Guardar Cambios en Ficha", use_container_width=True, key=f"btn_ed_ficha_{sel_cartera_popup}"):
                    cod_mon_save = "VES" if nueva_moneda_lbl == "Bolívares (Bs.)" else "USD"
                    with st.spinner("Actualizando ficha en Sheets..."):
                        actualizar_campo_prestamo_db(sel_cartera_popup, "Moneda", cod_mon_save)
                        actualizar_campo_prestamo_db(sel_cartera_popup, "Telefono", _a_telefono(tel_edit_cart))
                        if cod_mon_save == "VES" and float(fila_c_pop.get("Tasa_Cambio", 0.0)) <= 0:
                            actualizar_campo_prestamo_db(sel_cartera_popup, "Tasa_Cambio", round(float(tasa_cambio_dia), 2))
                    st.success(f"Ficha actualizada ({cod_mon_save}).")
                    st.rerun()

        st.divider()
        st.subheader("🛠️ Gestión de Mora y Protocolo (Días 1, 3 y 7)")
        en_mora = df_cartera[
            (df_cartera["Dias_Mora"] >= 1)
            & (~df_cartera["Estado"].isin(["LIQUIDADO", "CASTIGADO (INCOBRABLE)"]))
        ]

        if en_mora.empty:
            st.success("Sin clientes en mora para esta fecha.")
        else:
            sel_mora = st.selectbox(
                "Selecciona cliente atrasado para ver protocolo",
                en_mora["ID_Prestamo"].tolist(),
                format_func=lambda pid: (
                    f"{pid} — {en_mora[en_mora['ID_Prestamo'] == pid].iloc[0]['Cliente']} "
                    f"({en_mora[en_mora['ID_Prestamo'] == pid].iloc[0]['Dias_Mora']} días mora)"
                ),
            )
            cli_m = en_mora[en_mora["ID_Prestamo"] == sel_mora].iloc[0]
            dm = int(cli_m["Dias_Mora"])
            nombre_corto = cli_m["Cliente"].split("(")[0].strip()
            es_mora_bs = str(cli_m.get("Moneda", "USD")).upper() == "VES"

            cuota_txt = (
                f"Bs. {cli_m['Cuota_Diaria'] * tasa_cambio_dia:,.2f}"
                if es_mora_bs
                else f"${cli_m['Cuota_Diaria']:.2f}"
            )
            saldo_txt = (
                f"Bs. {cli_m['Saldo_Pendiente'] * tasa_cambio_dia:,.2f}"
                if es_mora_bs
                else f"${cli_m['Saldo_Pendiente']:.2f}"
            )
            cap_txt = (
                f"Bs. {cli_m['Capital_Por_Recuperar'] * tasa_cambio_dia:,.2f}"
                if es_mora_bs
                else f"${cli_m['Capital_Por_Recuperar']:.2f}"
            )

            if dm <= 2:
                st.warning(
                    f"**Protocolo Día {dm} (Toque Preventivo):** No cobres mora todavía. "
                    "Asegura un abono parcial hoy mismo para que no se desconecte."
                )
                guion = (
                    f"Qué hubo, {nombre_corto}. Vi que no cuadró completa la cuota de {cuota_txt}. "
                    f"¿Todo bien en el negocio? Avísame con cuánto puedes abonar hoy antes del cierre para mantener tu cupo al día."
                )
            elif dm <= 6:
                st.warning(
                    f"**Protocolo Día {dm} (Visita Presencial y Rescate):** Se suspende WhatsApp. "
                    "Ve al punto en hora de movimiento y ofrece bajar cuota a la mitad con abono inmediato."
                )
                guion = (
                    f"Paso hoy por el local para que cuadremos un respiro con tu saldo de {saldo_txt}. "
                    f"Si me entregas un abono hoy mismo en sitio, te bajo la cuota diaria a la mitad y estiramos los días sin recargo."
                )
            else:
                st.error(
                    f"**Protocolo Día {dm} (Recuperación de Capital Puro):** Cupo congelado. Prioridad: recuperar los "
                    f"{cap_txt} de capital pendiente. Padrino: **{cli_m['Padrino_Ref']}**."
                )
                guion = (
                    f"{nombre_corto}, llevamos {dm} días de atraso. Para cerrar esto bien sin involucrar a {cli_m['Padrino_Ref']}, "
                    f"te congelo intereses hoy mismo si empezamos a devolver exactamente los {cap_txt} de capital en cuotas semanales."
                )

            st.text_area("Mensaje / Guión listo para copiar:", value=guion, height=90)
            url_wa_mora = generar_url_whatsapp(cli_m.get("Telefono", ""), guion)
            st.link_button("📲 Abrir este mensaje en WhatsApp", url=url_wa_mora, use_container_width=True)

            col_acc1, col_acc2 = st.columns(2)
            with col_acc1:
                if not cli_m["Convenio_Capital"]:
                    if st.button("🤝 Activar Convenio Capital", use_container_width=True):
                        with st.spinner("Actualizando estado..."):
                            actualizar_campo_prestamo_db(sel_mora, "Convenio_Capital", True)
                        st.success(f"Convenio activado para {sel_mora}.")
                        st.rerun()

            with col_acc2:
                if st.button("⚫ Castigar Incobrable", use_container_width=True):
                    cap_perdido = float(cli_m["Capital_Por_Recuperar"])
                    mov_castigo = {
                        "ID_Mov": siguiente_id_mov(movimientos_db),
                        "Fecha": fecha_operacion.isoformat(),
                        "Hora": datetime.now().strftime("%H:%M"),
                        "ID_Prestamo": sel_mora,
                        "Tipo_Movimiento": "Perdida_Incobrable",
                        "Metodo": "Cruce_Interno",
                        "Entrada": 0.0,
                        "Salida": 0.0,
                        "Nota_Calle": f"Castigo de cartera | Capital perdido: ${cap_perdido:.2f}",
                    }
                    with st.spinner("Registrando castigo de cartera..."):
                        actualizar_campo_prestamo_db(sel_mora, "Estado_Manual", "CASTIGADO")
                        insertar_movimientos_db([mov_castigo])
                    st.warning(f"Préstamo {sel_mora} castigado. Pérdida de ${cap_perdido:.2f} descontada de utilidad.")
                    st.rerun()

# ------------------------------------------------------------------------------
# TAB 5: TESORERÍA, FONDEO EXTERNO (PLATA PRESTADA), PATRIMONIO Y GANANCIA REAL
# ------------------------------------------------------------------------------
with tab_tesoreria:
    st.subheader("🏦 Balance Real: Activos, Deuda de Fondeo y Patrimonio Propio")

    p1, p2, p3 = st.columns(3)
    p1.metric("Activos Totales", f"${finanzas['activos_totales']:,.2f}")
    p2.metric(
        "Deuda Fondeo (Pasivo)",
        f"${finanzas['deuda_fondeo_activa']:,.2f}",
        delta=f"Int. mes: ${finanzas['interes_mensual_comprometido']:,.2f}" if finanzas["deuda_fondeo_activa"] > 0 else "Sin deuda",
        delta_color="off",
    )
    p3.metric("Patrimonio Neto Propio", f"${finanzas['patrimonio_neto_propio']:,.2f}")

    b1_m, b2_m, b3_m = st.columns(3)
    b1_m.metric("Caja Disponible", f"${finanzas['caja_total']:,.2f}")
    b2_m.metric("Capital en Calle", f"${finanzas['capital_en_calle']:,.2f}")
    b3_m.metric("Capital Propio Base", f"${finanzas['aportes_capital_propio']:,.2f}")

    g1, g2, g3 = st.columns(3)
    g1.metric(
        "Int. Fondeo Pagados",
        f"${finanzas['intereses_fondeo_pagados']:,.2f}",
        delta=f"Compromiso: ${finanzas['interes_mensual_comprometido']:,.2f}/mes",
        delta_color="off",
    )
    g2.metric("Ganancia Neta Real", f"${finanzas['ganancia_neta_real']:,.2f}")
    g3.metric(
        "Disponible Retirar",
        f"${finanzas['ganancia_disponible_retiro']:,.2f}",
        delta=f"Retirado: ${finanzas['retiros_socio']:,.2f}",
        delta_color="off",
    )

    st.divider()
    with st.expander("🤝 Fondeo Externo (Plata Prestada que Devuelves en Plazo con % Mensual)", expanded=True):
        st.caption(
            "Registra aquí el dinero que recibes prestado para trabajarlo. Entra a tu caja para prestarlo, "
            "lleva el control de la fecha límite en que sale de caja y descuenta el porcentaje mensual de tu ganancia neta."
        )

        with st.form("form_nuevo_fondeo"):
            col_fn1, col_fn2 = st.columns(2)
            fn_acreedor = col_fn1.text_input("Acreedor / Inversionista *", placeholder="Ej: Don Carlos / Socio")
            fn_metodo = col_fn2.selectbox("Cuenta donde entra el dinero", METODOS_CUENTA)

            col_fn3, col_fn4, col_fn5 = st.columns(3)
            fn_monto = col_fn3.number_input("Monto recibido ($) *", min_value=10.0, value=500.0, step=50.0)
            fn_tasa_pct = col_fn4.number_input("Interés mensual (%)", min_value=0.0, max_value=100.0, value=10.0, step=1.0)
            fn_plazo = col_fn5.number_input("Plazo devolución (días)", min_value=1, max_value=730, value=30, step=5)

            col_fn6, col_fn7 = st.columns(2)
            fn_fecha_rec = col_fn6.date_input("Fecha de recepción", value=fecha_operacion)
            fn_fecha_venc = fn_fecha_rec + timedelta(days=int(fn_plazo))
            col_fn7.text_input("Fecha salida de caja (vencimiento)", value=fn_fecha_venc.isoformat(), disabled=True)

            interes_mes_calc = round(fn_monto * (fn_tasa_pct / 100.0), 2)
            st.info(
                f"Interés mensual a pagar: **${interes_mes_calc:,.2f}/mes** | "
                f"Fecha límite devolución de capital: **{fn_fecha_venc.isoformat()}**"
            )

            fn_sumar_caja = st.checkbox(
                "Sumar este dinero a mi Caja Disponible actual",
                value=True,
                help="Déjalo marcado si el dinero está entrando hoy a tu caja. Desmárcalo solo si es un fondeo viejo que ya prestaste antes y cargaste como crédito histórico.",
            )
            fn_nota = st.text_input("Nota del acuerdo", placeholder="Ej: Pagar 10% los días 30 y devolver capital en 60 días")

            if st.form_submit_button("📥 Registrar Plata Prestada Recibida", type="primary", use_container_width=True):
                if not fn_acreedor.strip():
                    st.warning("Escribe el nombre de la persona o entidad que te presta el dinero.")
                else:
                    nuevo_fid = siguiente_id_fondeo(fondeos_db)
                    fondeo_reg = {
                        "ID_Fondeo": nuevo_fid,
                        "Fecha_Recepcion": fn_fecha_rec.isoformat(),
                        "Fecha_Vencimiento": fn_fecha_venc.isoformat(),
                        "Acreedor": fn_acreedor.strip(),
                        "Monto_Recibido": round(float(fn_monto), 2),
                        "Tasa_Mensual": round(float(fn_tasa_pct) / 100.0, 4),
                        "Plazo_Dias": int(fn_plazo),
                        "Metodo_Entrada": fn_metodo if fn_sumar_caja else "Cruce_Interno",
                        "Estado": "ACTIVO",
                        "Nota": fn_nota.strip(),
                    }
                    mov_fondeo = {
                        "ID_Mov": siguiente_id_mov(movimientos_db),
                        "Fecha": fn_fecha_rec.isoformat(),
                        "Hora": datetime.now().strftime("%H:%M"),
                        "ID_Prestamo": nuevo_fid,
                        "Tipo_Movimiento": "Recepcion_Fondeo",
                        "Metodo": fn_metodo if fn_sumar_caja else "Cruce_Interno",
                        "Entrada": round(float(fn_monto), 2) if fn_sumar_caja else 0.0,
                        "Salida": 0.0,
                        "Nota_Calle": f"Fondeo recibido de {fn_acreedor.strip()} ({fn_tasa_pct}%/mes | vence {fn_fecha_venc.isoformat()})",
                    }
                    with st.spinner("Guardando fondeo en Google Sheets..."):
                        insertar_fondeo_db(fondeo_reg)
                        insertar_movimientos_db([mov_fondeo])
                    st.success(
                        f"✅ Fondeo {nuevo_fid} por **${fn_monto:,.2f}** de **{fn_acreedor.strip()}** registrado. "
                        f"Interés mensual: **${interes_mes_calc:,.2f}**."
                    )
                    st.rerun()

        if not df_fondeos.empty:
            st.markdown("**📋 Fondeos Registrados y Control de Salida de Caja**")
            cols_f_vista = [
                "ID_Fondeo",
                "Acreedor",
                "Monto_Recibido",
                "Capital_Pendiente",
                "Interes_Mensual_USD",
                "Interes_Pagado",
                "Fecha_Vencimiento",
                "Alerta_Vencimiento",
            ]
            st.dataframe(df_fondeos[cols_f_vista], use_container_width=True, hide_index=True)

            fondeos_pend = df_fondeos[df_fondeos["Capital_Pendiente"] > 0.01]
            if not fondeos_pend.empty:
                st.markdown("**💸 Pagar Porcentaje Mensual o Devolver Capital de Caja**")
                op_fondeo = {
                    f"{r['ID_Fondeo']} | {r['Acreedor']} (Cap. Pendiente: ${r['Capital_Pendiente']:,.2f} | Int. Mes: ${r['Interes_Mensual_USD']:,.2f})": r
                    for _, r in fondeos_pend.iterrows()
                }
                sel_f_lbl = st.selectbox("Selecciona el fondeo a pagar", list(op_fondeo.keys()), key="sel_pago_fondeo")
                fila_f_sel = op_fondeo[sel_f_lbl]

                col_pf1, col_pf2, col_pf3 = st.columns(3)
                tipo_pago_f = col_pf1.selectbox(
                    "Concepto de salida",
                    [
                        "Pago_Interes_Fondeo — Pagar % mensual (Gasto financiero)",
                        "Devolucion_Capital_Fondeo — Devolver capital (Reduce deuda)",
                    ],
                    key="tipo_pago_fondeo",
                )
                cod_pago_f = tipo_pago_f.split(" — ")[0]
                metodo_pago_f = col_pf2.selectbox("Cuenta de salida", METODOS_CUENTA, key="met_pago_fondeo")

                sugerido_f = (
                    float(fila_f_sel["Interes_Mensual_USD"])
                    if cod_pago_f == "Pago_Interes_Fondeo"
                    else float(fila_f_sel["Capital_Pendiente"])
                )
                max_f = (
                    float(fila_f_sel["Capital_Pendiente"])
                    if cod_pago_f == "Devolucion_Capital_Fondeo"
                    else 100000.0
                )
                val_ini_f = float(max(0.5, min(sugerido_f if sugerido_f > 0 else 10.0, max_f)))

                monto_pago_f = col_pf3.number_input(
                    "Monto a pagar ($)",
                    min_value=0.5,
                    max_value=max(0.5, max_f),
                    value=val_ini_f,
                    step=5.0,
                    key="monto_pago_fondeo",
                )
                nota_pago_f = st.text_input(
                    "Nota del pago",
                    placeholder="Ej: Pago interés mensual mes 1 / Devolución total del capital",
                    key="nota_pago_fondeo",
                )

                if st.button("📤 Registrar Salida de Caja por Fondeo", use_container_width=True, key="btn_pagar_fondeo"):
                    if monto_pago_f > finanzas["saldos_cuenta"][metodo_pago_f]:
                        st.error(
                            f"Saldo insuficiente en {metodo_pago_f} (${finanzas['saldos_cuenta'][metodo_pago_f]:,.2f})."
                        )
                    else:
                        monto_f_limpio = round(float(monto_pago_f), 2)
                        mov_pf = {
                            "ID_Mov": siguiente_id_mov(movimientos_db),
                            "Fecha": fecha_operacion.isoformat(),
                            "Hora": datetime.now().strftime("%H:%M"),
                            "ID_Prestamo": fila_f_sel["ID_Fondeo"],
                            "Tipo_Movimiento": cod_pago_f,
                            "Metodo": metodo_pago_f,
                            "Entrada": 0.0,
                            "Salida": monto_f_limpio,
                            "Nota_Calle": nota_pago_f.strip()
                            or f"{cod_pago_f} ({fila_f_sel['Acreedor']})",
                        }
                        with st.spinner("Registrando pago de fondeo en Google Sheets..."):
                            insertar_movimientos_db([mov_pf])
                            if (
                                cod_pago_f == "Devolucion_Capital_Fondeo"
                                and round(float(fila_f_sel["Capital_Pendiente"]) - monto_f_limpio, 2) <= 0.01
                            ):
                                actualizar_campo_fondeo_db(fila_f_sel["ID_Fondeo"], "Estado", "LIQUIDADO")
                        st.success(
                            f"✅ Salida por **${monto_f_limpio:,.2f}** registrada para **{fila_f_sel['ID_Fondeo']} ({fila_f_sel['Acreedor']})**."
                        )
                        st.rerun()

    with st.expander(
        "🚀 Monto de Apertura de Capital Propio (Opcional)",
        expanded=(finanzas["aportes_capital_propio"] == 0 and finanzas["deuda_fondeo_activa"] == 0),
    ):
        render_formulario_apertura(movimientos_db, fecha_operacion, key_prefix="tesoreria_tab")

    with st.expander("📐 Desglose Contable y Saldo por Cuenta", expanded=True):
        col_des1, col_des2 = st.columns(2)
        with col_des1:
            st.markdown("**Liquidez por Cuenta**")
            df_cuentas = pd.DataFrame(
                [{"Cuenta": k, "Saldo ($)": v} for k, v in finanzas["saldos_cuenta"].items()]
            )
            st.dataframe(df_cuentas, use_container_width=True, hide_index=True)

        with col_des2:
            st.markdown("**Estado de Resultados Real**")
            df_er = pd.DataFrame(
                [
                    {"Concepto": "(+) Intereses Cobrados Clientes", "Monto ($)": finanzas["intereses_cobrados"]},
                    {"Concepto": "(-) Intereses Fondeo Pagados", "Monto ($)": -finanzas["intereses_fondeo_pagados"]},
                    {"Concepto": "(-) Gastos Operativos Ruta", "Monto ($)": -finanzas["gastos_operativos"]},
                    {"Concepto": "(-) Capital Castigado", "Monto ($)": -finanzas["capital_castigado"]},
                    {"Concepto": "(=) Ganancia Neta Real", "Monto ($)": finanzas["ganancia_neta_real"]},
                    {"Concepto": "(-) Retiros Personales", "Monto ($)": -finanzas["retiros_socio"]},
                    {"Concepto": "(=) Libre para Retirar", "Monto ($)": finanzas["ganancia_disponible_retiro"]},
                ]
            )
            st.dataframe(df_er, use_container_width=True, hide_index=True)

        if abs(finanzas["diferencia_cuadre"]) <= 0.05:
            st.caption(
                f"✅ Cuadre verificado: Activos (${finanzas['activos_totales']:,.2f}) − Deuda Fondeo (${finanzas['deuda_fondeo_activa']:,.2f}) = "
                f"Patrimonio Propio (${finanzas['patrimonio_neto_propio']:,.2f}) | "
                f"Utilidad futura por cobrar en calle: **${finanzas['utilidad_por_cobrar']:,.2f}**"
            )
        else:
            st.warning(
                f"⚠️ Diferencia de cuadre detectada: **${finanzas['diferencia_cuadre']:,.2f}**. "
                "Verifica si cargaste préstamos históricos sin marcar su origen en Apertura o Fondeo."
            )

    st.divider()
    st.subheader("💸 Registrar Otros Movimientos de Tesorería")

    tipo_tes = st.selectbox(
        "Operación a registrar",
        [
            "Inyeccion_Base — Inyectar capital propio adicional",
            "Gasto_Ruta — Gasto operativo (gasolina, datos, comisión)",
            "Retiro_Socio — Sacar ganancias personales",
            "Cambio_Cuenta — Mover dinero entre cuentas (ej. Pago Móvil a Efectivo)",
        ],
    )
    codigo_tes = tipo_tes.split(" — ")[0]

    if codigo_tes == "Cambio_Cuenta":
        col_c1, col_c2, col_c3 = st.columns(3)
        cuenta_origen = col_c1.selectbox("Sale de", METODOS_CUENTA, key="camb_orig")
        cuenta_destino = col_c2.selectbox("Entra a", [m for m in METODOS_CUENTA if m != cuenta_origen], key="camb_dest")
        monto_cambio = col_c3.number_input("Monto ($)", min_value=1.0, value=50.0, step=5.0, key="camb_monto")
        comision_cambio = st.number_input("Comisión de cambio / pérdida ($)", min_value=0.0, value=0.0, step=0.5, key="camb_com")
        nota_cambio = st.text_input("Detalle del cambio", placeholder="Ej: Cambio de Pago Móvil a efectivo USD", key="camb_nota")

        if st.button("🔄 Registrar Cambio entre Cuentas", use_container_width=True):
            total_sal = round(monto_cambio + comision_cambio, 2)
            if total_sal > finanzas["saldos_cuenta"][cuenta_origen]:
                st.error(f"Saldo insuficiente en {cuenta_origen} (${finanzas['saldos_cuenta'][cuenta_origen]:.2f}).")
            else:
                id_base = siguiente_id_mov(movimientos_db)
                hora_now = datetime.now().strftime("%H:%M")
                movs_cambio = [
                    {
                        "ID_Mov": id_base,
                        "Fecha": fecha_operacion.isoformat(),
                        "Hora": hora_now,
                        "ID_Prestamo": "TESORERIA",
                        "Tipo_Movimiento": "Cambio_Cuenta",
                        "Metodo": cuenta_origen,
                        "Entrada": 0.0,
                        "Salida": round(monto_cambio, 2),
                        "Nota_Calle": f"Salida hacia {cuenta_destino} | {nota_cambio}".strip(),
                    },
                    {
                        "ID_Mov": id_base + 1,
                        "Fecha": fecha_operacion.isoformat(),
                        "Hora": hora_now,
                        "ID_Prestamo": "TESORERIA",
                        "Tipo_Movimiento": "Cambio_Cuenta",
                        "Metodo": cuenta_destino,
                        "Entrada": round(monto_cambio, 2),
                        "Salida": 0.0,
                        "Nota_Calle": f"Entrada desde {cuenta_origen} | {nota_cambio}".strip(),
                    },
                ]
                if comision_cambio > 0:
                    movs_cambio.append(
                        {
                            "ID_Mov": id_base + 2,
                            "Fecha": fecha_operacion.isoformat(),
                            "Hora": hora_now,
                            "ID_Prestamo": "GASTO",
                            "Tipo_Movimiento": "Gasto_Ruta",
                            "Metodo": cuenta_origen,
                            "Entrada": 0.0,
                            "Salida": round(comision_cambio, 2),
                            "Nota_Calle": f"Comisión cambio {cuenta_origen} -> {cuenta_destino}",
                        }
                    )
                with st.spinner("Registrando movimiento entre cuentas..."):
                    insertar_movimientos_db(movs_cambio)
                st.success("Movimiento entre cuentas registrado.")
                st.rerun()
    else:
        col_tm1, col_tm2 = st.columns(2)
        metodo_tes = col_tm1.selectbox("Cuenta / Método", METODOS_CUENTA, key="tes_met")
        monto_tes = col_tm2.number_input("Monto ($)", min_value=0.5, value=20.0, step=1.0, key="tes_monto")
        nota_tes = st.text_input(
            "Concepto / Descripción",
            placeholder="Ej: Aporte capital propio / Gasolina moto / Retiro semana",
            key="tes_nota",
        )

        if codigo_tes == "Retiro_Socio" and monto_tes > finanzas["ganancia_disponible_retiro"]:
            st.warning(
                f"⚠️ Estás intentando retirar **${monto_tes:.2f}**, pero tu ganancia real disponible es "
                f"**${finanzas['ganancia_disponible_retiro']:.2f}**. Si retiras más, estarás tocando capital de trabajo o fondeo."
            )

        if st.button("💾 Guardar Movimiento en Sheets", type="primary", use_container_width=True):
            es_entrada = codigo_tes == "Inyeccion_Base"
            if not es_entrada and monto_tes > finanzas["saldos_cuenta"][metodo_tes]:
                st.error(f"Saldo insuficiente en {metodo_tes} (${finanzas['saldos_cuenta'][metodo_tes]:.2f}).")
            else:
                ref_id = "BASE" if codigo_tes == "Inyeccion_Base" else ("GASTO" if codigo_tes == "Gasto_Ruta" else "RETIRO")
                mov_tes = {
                    "ID_Mov": siguiente_id_mov(movimientos_db),
                    "Fecha": fecha_operacion.isoformat(),
                    "Hora": datetime.now().strftime("%H:%M"),
                    "ID_Prestamo": ref_id,
                    "Tipo_Movimiento": codigo_tes,
                    "Metodo": metodo_tes,
                    "Entrada": round(monto_tes, 2) if es_entrada else 0.0,
                    "Salida": 0.0 if es_entrada else round(monto_tes, 2),
                    "Nota_Calle": nota_tes.strip() or codigo_tes,
                }
                with st.spinner("Guardando movimiento en Google Sheets..."):
                    insertar_movimientos_db([mov_tes])
                st.success(f"Movimiento '{codigo_tes}' por ${monto_tes:.2f} registrado.")
                st.rerun()

    st.divider()
    st.subheader(f"📒 Libro Diario ({fecha_operacion.isoformat()})")
    df_m = pd.DataFrame(movimientos_db)
    if not df_m.empty:
        movs_dia = df_m[df_m["Fecha"] == fecha_operacion.isoformat()]
        if movs_dia.empty:
            st.info("No hay movimientos registrados en esta fecha.")
        else:
            st.dataframe(
                movs_dia[["ID_Mov", "Hora", "ID_Prestamo", "Tipo_Movimiento", "Metodo", "Entrada", "Salida", "Nota_Calle"]],
                use_container_width=True,
                hide_index=True,
            )

    st.divider()
    st.subheader("💾 Copia de Seguridad Externa (JSON)")
    respaldo_json = json.dumps(
        {
            "prestamos": prestamos_db,
            "movimientos": movimientos_db,
            "evaluaciones": evaluaciones_db,
            "fondeos": fondeos_db,
        },
        indent=2,
        ensure_ascii=False,
    )
    st.download_button(
        label="⬇️ Exportar Copia Completa (.json)",
        data=respaldo_json,
        file_name=f"copia_cartera_tesoreria_{fecha_operacion.isoformat()}.json",
        mime="application/json",
        use_container_width=True,
    )

    archivo_subido = st.file_uploader("⬆️ Importar respaldo (.json) hacia Google Sheets", type=["json"])
    if archivo_subido is not None:
        if st.button("Subir y reemplazar datos en Google Sheets", use_container_width=True):
            contenido = json.load(archivo_subido)
            if "prestamos" in contenido and "movimientos" in contenido:
                with st.spinner("Sincronizando archivo con Google Sheets..."):
                    sobrescribir_db_desde_respaldo(
                        contenido["prestamos"],
                        contenido["movimientos"],
                        contenido.get("evaluaciones", []),
                        contenido.get("fondeos", []),
                    )
                st.success("Las 4 pestañas en Google Sheets fueron actualizadas correctamente.")
                st.rerun()
            else:
                st.error("El archivo no tiene el formato válido del sistema.")
