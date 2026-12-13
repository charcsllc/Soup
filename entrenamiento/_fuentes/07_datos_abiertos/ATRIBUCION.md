# Atribución de los datos abiertos del bloque `07_datos_abiertos`

Los dos archivos de `07_datos_abiertos/` son muestras filtradas y transformadas de datasets publicados
por NVIDIA en Hugging Face bajo la licencia **Creative Commons Attribution 4.0 International
(CC-BY-4.0)**. Esta nota cumple la obligación de atribución de esa licencia y describe los cambios.
Las revisiones exactas, los fragmentos usados, los filtros y los recuentos están en `manifiesto.json`,
y el código que los produce en `_preparar.py`.

## nvidia/OpenMathReasoning

- Fuente: <https://huggingface.co/datasets/nvidia/OpenMathReasoning>, split `cot`.
- Autores: NVIDIA (Ivan Moshkov, Darragh Hanley, Ivan Sorokin, Shubham Toshniwal, Christof Henkel,
  Benedikt Schifferer, Wei Du, Igor Gitman). Soluciones generadas con DeepSeek-R1 (MIT) y QwQ-32B
  (Apache-2.0) sobre problemas de los foros de Art of Problem Solving.
- Licencia: CC-BY-4.0 <https://creativecommons.org/licenses/by/4.0/>.
- Cambios: se conservan solo los problemas con respuesta extraída numérica o fraccionaria, sin figuras;
  de cada solución se elimina el bloque de pensamiento y se conserva la solución final visible; se exige
  que su `\boxed{}` coincida con la respuesta esperada; se añade la línea `#### <respuesta>` del formato
  verificable de este repositorio. Archivo: `07_datos_abiertos/01_grpo_matematicas_openmathreasoning.jsonl`.

## nvidia/OpenCodeInstruct

- Fuente: <https://huggingface.co/datasets/nvidia/OpenCodeInstruct>.
- Autores: NVIDIA (Wasi Uddin Ahmad, Aleksander Ficek, Mehrzad Samadi, Jocelyn Huang, Vahid Noroozi,
  Somshubra Majumdar, Boris Ginsburg). Problemas y soluciones en Python generados con modelos de la
  familia Qwen2.5 y evaluados con tests unitarios ejecutados y un juez automático.
- Licencia: CC-BY-4.0 <https://creativecommons.org/licenses/by/4.0/>.
- Cambios: se conservan solo las filas cuya solución superó el 100 % de sus tests unitarios (al menos 3)
  y recibió la nota máxima de corrección lógica; cada fila pasa a ser una conversación de dos turnos
  (`input` → usuario, `output` → asistente), sin los tests ni el veredicto del juez.
  Archivo: `07_datos_abiertos/02_programacion_opencodeinstruct.jsonl`.

## Qué no incluye

Ninguna de las dos fuentes contiene salidas de modelos de Anthropic, OpenAI o Google, cuyas condiciones de
uso restringen el entrenamiento de otros modelos, ni datos bajo licencias Llama, que obligan a renombrar
el modelo derivado. Si redistribuyes este dataset o un modelo entrenado con él, conserva esta nota.
