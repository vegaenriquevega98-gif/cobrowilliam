import streamlit as st
from PIL import Image
from google import genai
from google.genai import types
import json
import pandas as pd
import unicodedata

# Configuración de la página
st.set_page_config(page_title="Verificador de Stop", page_icon="📝", layout="wide")
st.title("📝 Verificador Automático de Stop")
st.markdown("Escanea la hoja con **OCR ciego en dos pasos**, detecta **palabras repetidas (50 pts)** entre jugadores y lleva el marcador automático sin repetir letras.")

# --- FUNCIÓN PARA NORMALIZAR PALABRAS (ignora tildes, mayúsculas y espacios) ---
def normalizar_palabra(texto: str) -> str:
    if not texto:
        return ""
    texto = str(texto).strip().lower()
    texto = unicodedata.normalize("NFD", texto)
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return texto

# --- INICIALIZAR ESTADO DE LA PARTIDA ---
if "respuestas_guardadas" not in st.session_state:
    # Estructura: {(letra, jugador): [{"categoria": ..., "palabra_leida": ..., "valida": ..., "razon": ...}, ...]}
    st.session_state["respuestas_guardadas"] = {}
if "letras_calculadas" not in st.session_state:
    st.session_state["letras_calculadas"] = {}  # {jugador: set(letras)}

# --- BARRA LATERAL: CONFIGURACIÓN ---
with st.sidebar:
    st.header("⚙️ Configuración")
    api_key = st.text_input("API Key de Gemini", type="password", help="Obtén tu clave en Google AI Studio")
    
    st.subheader("👥 Jugadores")
    jugadores_input = st.text_input(
        "Nombres (separados por coma)",
        value="Jugador 1, Jugador 2"
    )
    lista_jugadores = [j.strip() for j in jugadores_input.split(",") if j.strip()]
    
    for j in lista_jugadores:
        if j not in st.session_state["letras_calculadas"]:
            st.session_state["letras_calculadas"][j] = set()

    st.subheader("Reglas de la ronda")
    letra_ronda = st.text_input("Letra de la ronda", max_chars=1, value="A").upper().strip()
    puntos_correcta = st.number_input("Puntos por palabra única", value=100, step=10)
    puntos_repetida = st.number_input("Puntos por palabra repetida", value=50, step=10)
    
    categorias_input = st.text_area(
        "Categorías (separadas por coma)",
        value="Nombre, Apellido, Ciudad o País, Animal, Fruta o Verdura, Color, Cosa u Objeto"
    )
    categorias = [c.strip() for c in categorias_input.split(",") if c.strip()]

    st.divider()
    if st.button("🗑️ Reiniciar Partida", use_container_width=True):
        st.session_state["respuestas_guardadas"] = {}
        st.session_state["letras_calculadas"] = {j: set() for j in lista_jugadores}
        if "resultados_stop" in st.session_state:
            del st.session_state["resultados_stop"]
        st.rerun()

# --- FUNCIÓN PARA RECALCULAR MARCADOR Y REPETIDAS ---
def calcular_marcador_e_historial(pts_unica: int, pts_rep: int):
    guardadas = st.session_state["respuestas_guardadas"]
    
    # 1. Contar cuántas veces aparece cada palabra válida por (letra, categoria)
    conteo = {}  # {(letra, categoria, palabra_norm): cantidad}
    for (letra, jugador), items in guardadas.items():
        for item in items:
            if item.get("valida"):
                p_norm = normalizar_palabra(item.get("palabra_leida", ""))
                if p_norm:
                    clave = (letra, item.get("categoria", ""), p_norm)
                    conteo[clave] = conteo.get(clave, 0) + 1

    # 2. Calcular puntaje final por jugador y armar historial
    totales = {j: 0 for j in lista_jugadores}
    historial = []
    detalle_completo = []

    for (letra, jugador), items in guardadas.items():
        pts_ronda = 0
        correctas = 0
        repetidas = 0
        for item in items:
            cat = item.get("categoria", "")
            pal = str(item.get("palabra_leida", "")).strip()
            valida = bool(item.get("valida"))
            if valida and pal:
                p_norm = normalizar_palabra(pal)
                veces = conteo.get((letra, cat, p_norm), 1)
                if veces > 1:
                    pts_item = pts_rep
                    estado = f"Repetida ({pts_rep} pts)"
                    repetidas += 1
                else:
                    pts_item = pts_unica
                    estado = f"Única ({pts_unica} pts)"
                correctas += 1
            else:
                pts_item = 0
                estado = item.get("razon", "Inválida")

            pts_ronda += pts_item
            detalle_completo.append({
                "Letra": letra,
                "Jugador": jugador,
                "Categoría": cat,
                "Palabra": pal,
                "Puntos": pts_item,
                "Estado": estado
            })

        totales[jugador] = totales.get(jugador, 0) + pts_ronda
        historial.append({
            "Jugador": jugador,
            "Letra": letra,
            "Correctas": f"{correctas}/{len(items)}",
            "Repetidas": repetidas,
            "Puntos Ronda": pts_ronda
        })

    return totales, historial, detalle_completo

# --- FUNCIÓN DE ANÁLISIS EN 2 PASOS (OCR CIEGO + JUEZ) ---
def analizar_hoja(img: Image.Image, letra: str, lista_categorias: list, puntos: int, key: str):
    client = genai.Client(api_key=key)

    # PASO 1: OCR CIEGO
    prompt_ocr = f"""
    Actúa ÚNICAMENTE como un escáner OCR literal de escritura a mano.
    NO sabes qué significa el texto, NO corrijas ortografía, NO adivines palabras reales ni reemplaces palabras por otras parecidas.
    Lee letra por letra los trazos exactos escritos en la hoja junto a cada una de estas etiquetas/filas:
    {', '.join(lista_categorias)}

    Si una casilla está vacía, devuelve "".
    Si una palabra está mal escrita o no existe (ej. "papelon", "aco", "kaza"), escríbela EXACTAMENTE como se ve.

    Responde ÚNICAMENTE con un JSON válido (una lista de objetos):
    [
      {{
        "categoria": "Nombre",
        "palabra_leida": "texto exacto transcrito"
      }}
    ]
    """
    resp_ocr = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=[img, prompt_ocr],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.0,
        )
    )
    lectura = json.loads(resp_ocr.text)

    # PASO 2: JUEZ ESTRICTO
    prompt_juez = f"""
    Eres un juez ESTRICTO del juego 'Stop' (Tutti Frutti / Basta).
    A continuación tienes las palabras YA TRANSCRITAS de la hoja de un jugador.
    PROHIBIDO cambiar, corregir o reemplazar ninguna palabra de 'palabra_leida'.

    Letra obligatoria de la ronda: '{letra}'.
    Puntos por palabra correcta: {puntos}.

    Evalúa cada elemento exactamente como está escrito:
    {json.dumps(lectura, ensure_ascii=False)}

    Reglas:
    - Si está vacía -> valida: false, puntaje: 0, razon: "Vacía".
    - Si NO empieza con '{letra}' -> valida: false, puntaje: 0, razon: "No empieza con {letra}".
    - Si NO pertenece estrictamente a la categoría en español (ej. "papelon" no es una fruta, es azúcar/panela) -> valida: false, puntaje: 0, razon: "No corresponde a la categoría".
    - Si cumple todo -> valida: true, puntaje: {puntos}, razon: "Correcta".

    Responde ÚNICAMENTE con un JSON válido:
    [
      {{
        "categoria": "Nombre",
        "palabra_leida": "exactamente la misma palabra recibida",
        "valida": true,
        "puntaje": {puntos},
        "razon": "Correcta"
      }}
    ]
    """
    resp_juez = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=[prompt_juez],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.0,
        )
    )
    resultados = json.loads(resp_juez.text)

    # Filtro final en Python
    letra_obj = normalizar_palabra(letra)
    mapa_ocr = {item.get("categoria", ""): str(item.get("palabra_leida", "")).strip() for item in lectura}
    for item in resultados:
        cat = item.get("categoria", "")
        if cat in mapa_ocr:
            item["palabra_leida"] = mapa_ocr[cat]
        palabra = str(item.get("palabra_leida", "")).strip()
        p_norm = normalizar_palabra(palabra)
        if not palabra:
            item["valida"] = False
            item["puntaje"] = 0
            item["razon"] = "Vacía"
        elif not p_norm.startswith(letra_obj):
            item["valida"] = False
            item["puntaje"] = 0
            item["razon"] = f"No empieza con {letra.upper()} (se leyó '{palabra}')"

    return resultados

# Calcular tabla actual
marcador_actual, historial_actual, detalle_actual = calcular_marcador_e_historial(puntos_correcta, puntos_repetida)

# --- DISTRIBUCIÓN EN COLUMNAS ---
col_izq, col_der = st.columns([1.2, 1])

with col_izq:
    st.subheader("1. Escanea o sube la hoja")
    
    if not lista_jugadores:
        st.warning("Agrega al menos un jugador en la barra lateral.")
        jugador_actual = None
    else:
        jugador_actual = st.selectbox("¿De quién es esta hoja?", lista_jugadores)

    ya_calculada = False
    if jugador_actual and letra_ronda:
        letras_jugador = st.session_state["letras_calculadas"].get(jugador_actual, set())
        if letra_ronda in letras_jugador:
            ya_calculada = True
            st.warning(
                f"⚠️ La letra **{letra_ronda}** ya fue calculada y sumada para **{jugador_actual}**. "
                f"Cambia la letra en la barra lateral para continuar."
            )

    metodo = st.radio("Método de entrada:", ["Usar cámara", "Subir imagen"], horizontal=True)
    imagen_pil = None

    if metodo == "Usar cámara":
        foto = st.camera_input("Toma una foto clara de la hoja")
        if foto is not None:
            imagen_pil = Image.open(foto)
    else:
        archivo = st.file_uploader("Sube una foto de la hoja", type=["jpg", "jpeg", "png"])
        if archivo is not None:
            imagen_pil = Image.open(archivo)

    if imagen_pil:
        st.image(imagen_pil, caption=f"Hoja de {jugador_actual}", width=400)

    btn_disabled = (imagen_pil is None or jugador_actual is None or ya_calculada or not letra_ronda)
    if st.button("🔍 Analizar y Puntuar Hoja", type="primary", disabled=btn_disabled, use_container_width=True):
        if not api_key:
            st.error("Por favor ingresa tu API Key de Gemini en la barra lateral.")
        else:
            with st.spinner(f"Paso 1: leyendo trazos... Paso 2: evaluando hoja de {jugador_actual}..."):
                try:
                    resultados = analizar_hoja(imagen_pil, letra_ronda, categorias, puntos_correcta, api_key)
                    st.session_state["resultados_stop"] = resultados
                    st.session_state["jugador_en_revision"] = jugador_actual
                    st.session_state["letra_en_revision"] = letra_ronda
                except Exception as e:
                    st.error(f"Ocurrió un error al analizar la imagen: {e}")

with col_der:
    st.subheader("🏆 Tabla de Posiciones")
    if lista_jugadores:
        filas_marcador = []
        for k in lista_jugadores:
            letras_hechas = sorted(list(st.session_state["letras_calculadas"].get(k, set())))
            filas_marcador.append({
                "Jugador": k,
                "Puntos Totales": marcador_actual.get(k, 0),
                "Letras Jugadas": ", ".join(letras_hechas) if letras_hechas else "Ninguna"
            })
        df_marcador = pd.DataFrame(filas_marcador).sort_values(
            by="Puntos Totales", ascending=False
        ).reset_index(drop=True)
        df_marcador.index = df_marcador.index + 1
        st.dataframe(df_marcador, use_container_width=True)
    else:
        st.info("Aún no hay jugadores registrados.")

    if historial_actual:
        with st.expander("📋 Ver resumen de rondas"):
            st.dataframe(pd.DataFrame(historial_actual), use_container_width=True, hide_index=True)

    if detalle_actual:
        with st.expander("🔎 Ver detalle de palabras y repetidas"):
            st.dataframe(pd.DataFrame(detalle_actual), use_container_width=True, hide_index=True)

# --- RESULTADOS EDITABLES Y GUARDADO AL MARCADOR ---
if "resultados_stop" in st.session_state:
    st.divider()
    j_rev = st.session_state.get("jugador_en_revision", jugador_actual)
    l_rev = st.session_state.get("letra_en_revision", letra_ronda)
    
    st.subheader(f"2. Resultados de {j_rev} (Letra: {l_rev})")
    
    ya_guardada = l_rev in st.session_state["letras_calculadas"].get(j_rev, set())
    if ya_guardada:
        st.info(f"Los puntos de la letra **{l_rev}** para **{j_rev}** ya fueron registrados.")
    else:
        st.info(f"Puedes editar cualquier palabra o validez. Al guardar, si otro jugador ya escribió la misma palabra en la letra **{l_rev}**, ambas pasarán automáticamente a **{puntos_repetida} pts**.")
    
    df = pd.DataFrame(st.session_state["resultados_stop"])

    # Pre-visualizar si alguna palabra ya coincide con otro jugador guardado en esa misma letra
    for idx, row in df.iterrows():
        if row["valida"]:
            p_norm = normalizar_palabra(row["palabra_leida"])
            cat = row["categoria"]
            repetida_con = []
            for (l_g, j_g), items_g in st.session_state["respuestas_guardadas"].items():
                if l_g == l_rev and j_g != j_rev:
                    for it_g in items_g:
                        if it_g.get("categoria") == cat and it_g.get("valida"):
                            if normalizar_palabra(it_g.get("palabra_leida", "")) == p_norm:
                                repetida_con.append(j_g)
            if repetida_con:
                df.at[idx, "puntaje"] = puntos_repetida
                df.at[idx, "razon"] = f"Repetida con {', '.join(repetida_con)} ({puntos_repetida} pts)"
    
    df_editado = st.data_editor(
        df,
        column_config={
            "categoria": st.column_config.TextColumn("Categoría", disabled=True),
            "palabra_leida": st.column_config.TextColumn("Palabra detectada"),
            "valida": st.column_config.CheckboxColumn("¿Válida?"),
            "puntaje": st.column_config.NumberColumn("Puntaje", step=10, disabled=True),
            "razon": st.column_config.TextColumn("Motivo / Observación"),
        },
        use_container_width=True,
        hide_index=True
    )
    
    total_preview = int(df_editado["puntaje"].sum())
    palabras_validas = int(df_editado["valida"].sum())
    
    c1, c2, c3 = st.columns([1, 1, 1.5])
    c1.metric("Puntos estimados", f"{total_preview} pts")
    c2.metric("Palabras Correctas", f"{palabras_validas} / {len(df_editado)}")
    
    with c3:
        st.write("")
        if st.button(
            f"✅ Guardar hoja de {j_rev} y recalcular marcador",
            type="primary",
            disabled=ya_guardada,
            use_container_width=True
        ):
            st.session_state["respuestas_guardadas"][(l_rev, j_rev)] = df_editado.to_dict(orient="records")
            st.session_state["letras_calculadas"].setdefault(j_rev, set()).add(l_rev)
            del st.session_state["resultados_stop"]
            st.rerun()
