# Atribución de los datos abiertos (bloques `07_datos_abiertos` y `08_autogenerado`, bancos de evaluación)

Los archivos de `07_datos_abiertos/` son muestras filtradas y transformadas de datasets publicados por
NVIDIA en Hugging Face bajo la licencia **Creative Commons Attribution 4.0 International (CC-BY-4.0)**.
Esta nota cumple la obligación de atribución de esa licencia y describe los cambios. Las revisiones
exactas, los fragmentos usados, los filtros y los recuentos están en `manifiesto.json`, y el código que
los produce en `_preparar.py` y `_reparaciones.py`.

## nvidia/OpenMathReasoning

- Fuente: <https://huggingface.co/datasets/nvidia/OpenMathReasoning>, split `cot`.
- Autores: NVIDIA (Ivan Moshkov, Darragh Hanley, Ivan Sorokin, Shubham Toshniwal, Christof Henkel,
  Benedikt Schifferer, Wei Du, Igor Gitman). Soluciones generadas con DeepSeek-R1 (MIT) y QwQ-32B
  (Apache-2.0) sobre problemas de los foros de Art of Problem Solving.
- Licencia: CC-BY-4.0 <https://creativecommons.org/licenses/by/4.0/>.
- Cambios, archivo `07_datos_abiertos/01_grpo_matematicas_openmathreasoning.jsonl`: se conservan solo los
  problemas con respuesta extraída numérica o fraccionaria, sin figuras; de cada solución se elimina el
  bloque de pensamiento y se conserva la solución final visible; se exige que su `\boxed{}` coincida con la
  respuesta esperada; se añade la línea `#### <respuesta>` del formato verificable de este repositorio.
- Cambios, archivo `07_datos_abiertos/04_grpo_matematicas_razonadas_openmathreasoning.jsonl`: mismos
  filtros sobre problemas distintos de los del archivo 01; el bloque de pensamiento de la solución se
  conserva, sin sus etiquetas, en el campo `reasoning`, y la fila completa se limita a 2000 tokens.
- Uso adicional: 3000 de sus problemas (enunciado y respuesta esperada, sin solución) forman parte del banco
  `_fuentes/08_autogenerado/problemas/matematicas_openmathreasoning.jsonl` del bucle de rechazo.

## nvidia/OpenCodeInstruct

- Fuente: <https://huggingface.co/datasets/nvidia/OpenCodeInstruct>.
- Autores: NVIDIA (Wasi Uddin Ahmad, Aleksander Ficek, Mehrzad Samadi, Jocelyn Huang, Vahid Noroozi,
  Somshubra Majumdar, Boris Ginsburg). Problemas y soluciones en Python generados con modelos de la
  familia Qwen2.5 y evaluados con tests unitarios ejecutados y un juez automático.
- Licencia: CC-BY-4.0 <https://creativecommons.org/licenses/by/4.0/>.
- Cambios, archivo `07_datos_abiertos/02_programacion_opencodeinstruct.jsonl`: se conservan solo las filas
  cuya solución superó el 100 % de sus tests unitarios (al menos 3) y recibió la nota máxima de corrección
  lógica; cada fila pasa a ser una conversación de dos turnos (`input` → usuario, `output` → asistente), sin
  los tests ni el veredicto del juez.
- Cambios, archivo `07_datos_abiertos/03_reparacion_opencodeinstruct.jsonl`: a partir de filas con los mismos
  filtros, se extrae el código de la solución, se comprueba ejecutándolo que pasa sus tests, se le aplica
  una mutación mecánica de un token que hace fallar los tests y se construye un ejercicio de depuración con
  plantillas propias (enunciado original, código mutado, tests y fallo real → línea, cambio y código
  original). El texto de las plantillas es de este repositorio; el enunciado, el código y los tests son del
  dataset.
- Uso adicional: 3000 de sus problemas (enunciado y tests, sin solución) forman el banco
  `_fuentes/08_autogenerado/problemas/codigo_opencodeinstruct.jsonl` del bucle de rechazo.

## nvidia/AceReason-Math

- Fuente: <https://huggingface.co/datasets/nvidia/AceReason-Math>.
- Autores: NVIDIA (Yang Chen, Zhuolin Yang, Zihan Liu, Chankyu Lee, Peng Xu, Mohammad Shoeybi,
  Bryan Catanzaro, Wei Ping). Problemas de matemáticas con respuesta final verificada.
- Licencia: CC-BY-4.0 <https://creativecommons.org/licenses/by/4.0/>.
- Uso: 3000 problemas con respuesta numérica o fraccionaria (enunciado y respuesta, sin solución) forman el
  banco `_fuentes/08_autogenerado/problemas/matematicas_acereason.jsonl`. No hay ninguna fila de este dataset
  en el entrenamiento directo: solo entran, en `08_autogenerado/`, las soluciones que el propio modelo genere
  y que la verificación acepte.

## Bloque `08_autogenerado`

Las filas de `08_autogenerado/` las genera el modelo que se está entrenando sobre los enunciados de los bancos
anteriores y de los GRPO propios del repositorio; cada una se verifica ejecutando sus tests o comparando la
respuesta final. Los enunciados y respuestas esperadas de OpenMathReasoning, AceReason-Math y OpenCodeInstruct
siguen bajo CC-BY-4.0 y esta nota los acredita; las soluciones son salidas de un derivado de
`nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B` (licencia OpenMDW-1.1).

## Bancos externos de evaluación (nunca se entrenan)

`python -m motor banco` descarga estos conjuntos a `.herramientas/bancos/` con revisión fijada y los usa
únicamente para medir; `python -m motor descontaminar` excluye del entrenamiento cualquier fila que comparta
8-gramas con sus enunciados.

- `openai/openai_humaneval` (HumanEval), MIT. Chen et al., 2021.
- `google-research-datasets/mbpp`, configuración `sanitized`, CC-BY-4.0. Austin et al., 2021.
- `openai/gsm8k`, MIT. Cobbe et al., 2021.
- `HuggingFaceH4/MATH-500`, MIT; subconjunto de MATH (Hendrycks et al., 2021, MIT) seleccionado por Lightman
  et al., 2023. Solo se usan los problemas de respuesta numérica o fraccionaria.

## Qué no incluye

Ninguna de las fuentes contiene salidas de modelos de Anthropic, OpenAI o Google, cuyas condiciones de uso
restringen el entrenamiento de otros modelos, ni datos bajo licencias Llama, que obligan a renombrar el
modelo derivado. Las trazas de razonamiento del archivo 04 proceden de DeepSeek-R1 (MIT) y QwQ-32B
(Apache-2.0) tal como las redistribuye NVIDIA. `nvidia/Nemotron-Post-Training-Dataset-v2` (con un split en
español) quedó fuera porque su acceso está restringido en Hugging Face y requiere una cuenta autenticada. Si
redistribuyes este dataset o un modelo entrenado con él, conserva esta nota.
