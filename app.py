import streamlit as st
from PIL import Image
from google import genai
from google.genai import types
import json
import pandas as pd

# Configuración de la página
st.set_page_config(page_title="Verificador de Stop", page_icon="📝", layout="wide")
st.title("📝 Verificador Automático de Stop")
st.markdown("Escanea o sube la foto de la hoja, detecta cualquier tipo de letra y calcula el puntaje automáticamente.")

# --- BARRA LATERAL: CONFIGURACIÓN ---
with st.sidebar:
    st.header("⚙️ Configuración")
    api_key = st.text_input("API Key de Gemini", type="password", help="Obtén tu clave en Google AI Studio")
    
    st.subheader("Reglas de la ronda")
    letra_ronda = st.text_input("Letra de la ronda", max_chars=1, value="A").upper()
    puntos_correcta = st.number_input("Puntos por palabra correcta", value=100, step=10)
    
    categorias_input = st.text_area(
        "Categorías (separadas por coma)",
        value="Nombre, Apellido, Ciudad o País, Animal, Fruta o Verdura, Color, Cosa u Objeto"
    )
    categorias = [c.strip() for c in categorias_input.split(",") if c.strip()]

# --- CAPTURA O SUBIDA DE IMAGEN ---
st.subheader("1. Escanea o sube la hoja")
metodo = st.radio("Elige cómo ingresar la hoja:", ["Usar cámara", "Subir imagen"], horizontal=True)

imagen_bytes = None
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
    st.image(imagen_pil, caption="Hoja cargada", width=450)

# --- ANÁLISIS Y PUNTUACIÓN ---
def analizar_hoja(img: Image.Image, letra: str, lista_categorias: list, puntos: int, key: str):
    client = genai.Client(api_key=key)
    
    prompt = f"""
    Eres un juez experto del juego de mesa 'Stop' (Tutti Frutti / Basta).
    Analiza la imagen de esta hoja escrita a mano (puede tener letra cursiva, imprenta o desordenada).
    
    La letra obligatoria de esta ronda es: '{letra}'.
    Las categorías a evaluar son: {', '.join(lista_categorias)}.
    
    Para cada categoría, haz lo siguiente:
    1. Transcribe exactamente la palabra que el jugador escribió en esa casilla (si está vacía o ilegible, pon "").
    2. Verifica si la palabra es válida en español, si pertenece a la categoría y si empieza con la letra '{letra}'.
    3. Asigna {puntos} puntos si es correcta, o 0 puntos si es incorrecta, está vacía o no empieza con '{letra}'.
    4. Da una breve razón (ej. "Correcta", "No empieza con {letra}", "No es un animal", "Vacía").

    Responde ÚNICAMENTE con un JSON válido que sea una lista de objetos con esta estructura exacta:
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
        model="gemini-2.5-flash",
        contents=[img, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        )
    )
    return json.loads(response.text)

if st.button("🔍 Analizar y Puntuar Hoja", type="primary", disabled=(imagen_pil is None)):
    if not api_key:
        st.error("Por favor ingresa tu API Key de Gemini en la barra lateral.")
    elif not letra_ronda:
        st.error("Por favor indica la letra de la ronda.")
    else:
        with st.spinner("Leyendo la letra a mano y verificando palabras..."):
            try:
                resultados = analizar_hoja(imagen_pil, letra_ronda, categorias, puntos_correcta, api_key)
                st.session_state["resultados_stop"] = resultados
            except Exception as e:
                st.error(f"Ocurrió un error al analizar la imagen: {e}")

# --- MOSTRAR RESULTADOS EDITABLES ---
if "resultados_stop" in st.session_state:
    st.subheader("2. Resultados y Puntuación")
    st.info("Puedes editar manualmente cualquier palabra o puntaje en la tabla si deseas hacer un ajuste.")
    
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
    
    col1, col2 = st.columns(2)
    col1.metric("Puntaje Total de la Ronda", f"{total_puntos} pts")
    col2.metric("Palabras Correctas", f"{palabras_validas} / {len(df_editado)}")
