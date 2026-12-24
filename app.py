import streamlit as st
from PIL import Image
from google import genai
from google.genai import types
import json
import pandas as pd

# Configuración de la página
st.set_page_config(page_title="Verificador de Stop", page_icon="📝", layout="wide")
st.title("📝 Verificador Automático de Stop")
st.markdown("Escanea la hoja, detecta cualquier tipo de letra con lectura literal estricta y suma el puntaje directamente a cada jugador sin repetir letras ya calculadas.")

# --- INICIALIZAR ESTADO DE LA PARTIDA ---
if "marcador" not in st.session_state:
    st.session_state["marcador"] = {}  # {nombre_jugador: total_puntos}
if "historial" not in st.session_state:
    st.session_state["historial"] = []  # lista de dicts por ronda/jugador
if "letras_calculadas" not in st.session_state:
    st.session_state["letras_calculadas"] = {}  # {nombre_jugador: set_de_letras}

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
    
    # Asegurar que todos los jugadores actuales existan en el marcador y en el registro de letras
    for j in lista_jugadores:
        if j not in st.session_state["marcador"]:
            st.session_state["marcador"][j] = 0
        if j not in st.session_state["letras_calculadas"]:
            st.session_state["letras_calculadas"][j] = set()

    st.subheader("Reglas de la ronda")
    letra_ronda = st.text_input("Letra de la ronda", max_chars=1, value="A").upper().strip()
    puntos_correcta = st.number_input("Puntos por palabra correcta", value=100, step=10)
    
    categorias_input = st.text_area(
        "Categorías (separadas por coma)",
        value="Nombre, Apellido, Ciudad o País, Animal, Fruta o Verdura, Color, Cosa u Objeto"
    )
    categorias = [c.strip() for c in categorias_input.split(",") if c.strip()]

    st.divider()
    if st.button("🗑️ Reiniciar Partida", use_container_width=True):
        st.session_state["marcador"] = {j: 0 for j in lista_jugadores}
        st.session_state["historial"] = []
        st.session_state["letras_calculadas"] = {j: set() for j in lista_jugadores}
        if "resultados_stop" in st.session_state:
            del st.session_state["resultados_stop"]
        st.rerun()

# --- FUNCIÓN DE ANÁLISIS ESTRICTO ---
def analizar_hoja(img: Image.Image, letra: str, lista_categorias: list, puntos: int, key: str):
    client = genai.Client(api_key=key)
    
    prompt = f"""
    Eres un juez ESTRICTO del juego 'Stop' (Tutti Frutti / Basta).
    Tu trabajo es leer la escritura a mano con TOTAL LITERALIDAD.

    REGLAS CRÍTICAS DE LECTURA (NO LAS ROMPAS):
    - PROHIBIDO autocorregir, completar letras faltantes o adivinar lo que el jugador "quiso escribir".
    - Si en la casilla dice "ACO", transcribe exactamente "ACO", aunque la letra de la ronda sea '{letra}'.
    - NO transformes "ACO" en "PALO", "PATO" ni "PACO". Lee exactamente los trazos que ves.
    - Si una letra está borrosa o incompleta, no la inventes.

    La letra obligatoria de esta ronda es: '{letra}'.
    Las categorías a evaluar son: {', '.join(lista_categorias)}.

    Para cada categoría:
    1. Transcribe LITERALMENTE lo que está escrito en la casilla (si está vacía, pon "").
    2. Verifica estrictamente que la palabra transcrita empiece por la letra '{letra}', exista en español y pertenezca a la categoría.
    3. Si no empieza exactamente por '{letra}' o no tiene sentido como palabra en esa categoría, ES INVÁLIDA (0 puntos).

    Responde ÚNICAMENTE con un JSON válido con esta estructura exacta:
    [
      {{
        "categoria": "Nombre",
        "palabra_leida": "Alejandro",
        "valida": true,
        "puntaje": {puntos},
        "razon": "Correcta"
      }}
    ]
    """
    
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=[img, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.0,  # 0.0 para máxima literalidad y cero invención
        )
    )
    
    resultados = json.loads(response.text)
    
    # Validación extra en Python: si la palabra leída no empieza con la letra, se fuerza a 0 pts
    letra_obj = letra.strip().upper()
    for item in resultados:
        palabra = str(item.get("palabra_leida", "")).strip()
        if not palabra:
            item["valida"] = False
            item["puntaje"] = 0
            item["razon"] = "Vacía"
        elif not palabra.upper().startswith(letra_obj):
            item["valida"] = False
            item["puntaje"] = 0
            item["razon"] = f"No empieza con {letra_obj} (se leyó '{palabra}')"
            
    return resultados

# --- DISTRIBUCIÓN EN COLUMNAS ---
col_izq, col_der = st.columns([1.2, 1])

with col_izq:
    st.subheader("1. Escanea o sube la hoja")
    
    if not lista_jugadores:
        st.warning("Agrega al menos un jugador en la barra lateral.")
        jugador_actual = None
    else:
        jugador_actual = st.selectbox("¿De quién es esta hoja?", lista_jugadores)

    # Verificar si esta letra ya fue calculada para este jugador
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
            with st.spinner(f"Leyendo la hoja de {jugador_actual} (Letra {letra_ronda})..."):
                try:
                    resultados = analizar_hoja(imagen_pil, letra_ronda, categorias, puntos_correcta, api_key)
                    st.session_state["resultados_stop"] = resultados
                    st.session_state["jugador_en_revision"] = jugador_actual
                    st.session_state["letra_en_revision"] = letra_ronda
                except Exception as e:
                    st.error(f"Ocurrió un error al analizar la imagen: {e}")

with col_der:
    st.subheader("🏆 Tabla de Posiciones")
    if st.session_state["marcador"]:
        filas_marcador = []
        for k in lista_jugadores:
            letras_hechas = sorted(list(st.session_state["letras_calculadas"].get(k, set())))
            filas_marcador.append({
                "Jugador": k,
                "Puntos Totales": st.session_state["marcador"].get(k, 0),
                "Letras Jugadas": ", ".join(letras_hechas) if letras_hechas else "Ninguna"
            })
        df_marcador = pd.DataFrame(filas_marcador).sort_values(
            by="Puntos Totales", ascending=False
        ).reset_index(drop=True)
        df_marcador.index = df_marcador.index + 1
        st.dataframe(df_marcador, use_container_width=True)
    else:
        st.info("Aún no hay puntos registrados.")

    if st.session_state["historial"]:
        with st.expander("📋 Ver historial de rondas"):
            st.dataframe(pd.DataFrame(st.session_state["historial"]), use_container_width=True, hide_index=True)

# --- RESULTADOS EDITABLES Y GUARDADO AL MARCADOR ---
if "resultados_stop" in st.session_state:
    st.divider()
    j_rev = st.session_state.get("jugador_en_revision", jugador_actual)
    l_rev = st.session_state.get("letra_en_revision", letra_ronda)
    
    st.subheader(f"2. Resultados de {j_rev} (Letra: {l_rev})")
    
    # Doble seguridad: verificar que tampoco se pueda sumar dos veces si ya está registrada
    ya_guardada = l_rev in st.session_state["letras_calculadas"].get(j_rev, set())
    if ya_guardada:
        st.info(f"Los puntos de la letra **{l_rev}** para **{j_rev}** ya fueron registrados.")
    else:
        st.info("Puedes editar manualmente cualquier palabra o puntaje antes de sumar los puntos al marcador.")
    
    df = pd.DataFrame(st.session_state["resultados_stop"])
    
    df_editado = st.data_editor(
        df,
        column_config={
            "categoria": st.column_config.TextColumn("Categoría", disabled=True),
            "palabra_leida": st.column_config.TextColumn("Palabra detectada"),
            "valida": st.column_config.CheckboxColumn("¿Válida?"),
            "puntaje": st.column_config.NumberColumn("Puntaje", step=10),
            "razon": st.column_config.TextColumn("Motivo / Observación"),
        },
        use_container_width=True,
        hide_index=True
    )
    
    total_puntos = int(df_editado["puntaje"].sum())
    palabras_validas = int(df_editado["valida"].sum())
    
    c1, c2, c3 = st.columns([1, 1, 1.5])
    c1.metric("Puntos de esta hoja", f"{total_puntos} pts")
    c2.metric("Palabras Correctas", f"{palabras_validas} / {len(df_editado)}")
    
    with c3:
        st.write("")
        if st.button(
            f"✅ Sumar {total_puntos} pts a {j_rev}",
            type="primary",
            disabled=ya_guardada,
            use_container_width=True
        ):
            st.session_state["marcador"][j_rev] = st.session_state["marcador"].get(j_rev, 0) + total_puntos
            st.session_state["letras_calculadas"].setdefault(j_rev, set()).add(l_rev)
            st.session_state["historial"].append({
                "Jugador": j_rev,
                "Letra": l_rev,
                "Correctas": f"{palabras_validas}/{len(df_editado)}",
                "Puntos": total_puntos
            })
            del st.session_state["resultados_stop"]
            st.rerun()
