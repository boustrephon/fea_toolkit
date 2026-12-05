---
title: "Lista de verificación — Revisión de modelos FEA (español, América Latina)"
description: "Lista de verificación en español para la revisión de modelos de análisis estructural (ETABS / SAP2000) en América Latina, con referencias a NCh433, NSR-10, NTE E.030, NTC, NEC-SE-DS, ACI 318, AISC 360 y ASCE 7. Primer borrador de localización — ayuda de aseguramiento de calidad, no una autoridad de diseño."
status: "draft"
tags: [checklist, review, qa, model-review, español, spanish, latinoamérica, localization, seismic-regions]
category: [checklists]
related: [checklist/ETABS_checklist.md, model_review.md]
---

# Lista de verificación para la revisión de modelos de análisis estructural

> 🚧 **Borrador** — primer artefacto de localización al español. Todavía **no**
> forma parte del pipeline de generación (`docs/checklist/build.py`); cuando se
> integre, se emitirá desde `ETABS_checklist_src.md` con una etiqueta de
> idioma `es` además de la de jurisdicción (por programa, como las ediciones
> existentes). Aplica a
> ETABS® y SAP2000®; confirme la ruta de menú en su programa.

> Esta lista sigue la secuencia natural del flujo de trabajo del análisis
> estructural: planificación, pre-procesamiento, análisis, post-procesamiento y
> diseño. La columna **Respuesta** se completa caso por caso; la columna
> **Notas de orientación** ofrece consejos prácticos, referencias normativas y
> recursos en línea.

## Descargo de responsabilidad y avisos legales

> **Esta lista es una ayuda de aseguramiento de calidad, no una autoridad de
> diseño.** No sustituye la norma de diseño aplicable, la base de diseño del
> proyecto ni el criterio de un ingeniero debidamente calificado. **El ingeniero
> que la utiliza conserva la plena responsabilidad profesional por el análisis y
> por toda decisión tomada con base en sus resultados.**

> **Verifique cada referencia antes de confiar en ella.** Las cláusulas, tablas,
> coeficientes y límites numéricos citados son meramente indicativos: las normas
> se revisan, enmiendan y derogan, y pueden existir disposiciones locales o
> municipales adicionales. Confirme cada referencia contra la **edición oficial
> vigente** de la norma correspondiente y contra la base de diseño del proyecto.
> Para proyectos en América Latina, verifique las referencias nacionales — Chile:
> NCh433 / NCh430 / NCh1537; Colombia: NSR-10; Perú: NTE E.030 / E.020 / E.060;
> México: NTC; Ecuador: NEC-SE-DS; Venezuela: COVENIN 1756 — contra las ediciones
> vigentes de cada organismo nacional.

> **Orientación específica del software.** Las rutas de menú, los nombres de
> tablas y las funciones son los del programa nombrado al momento de escribir
> este documento y pueden cambiar entre versiones; confírmelos en la
> documentación del programa. **ETABS®, SAP2000®, SAFE® y CSi® son marcas
> registradas de Computers and Structures, Inc. (CSI).** Esta lista es
> independiente y no está afiliada, autorizada, patrocinada ni avalada por CSI ni
> por ningún otro proveedor de software. El software y la documentación de CSI
> están protegidos por derechos de autor, por lo que este documento cita o enlaza
> material de CSI en lugar de reproducir texto, tablas o figuras del manual.

### Marco normativo de referencia (América Latina)

| País / región | Norma sísmica | Concreto / acero / cargas |
|---|---|---|
| Chile | NCh433 (diseño sísmico) | NCh430 (hormigón armado), NCh427 (acero), NCh1537 (cargas) |
| Colombia | NSR-10, Título A (sismo) | Título C (concreto, basado en ACI 318), Título F (acero), Título B (cargas) |
| Perú | NTE E.030 (diseño sismorresistente) | E.060 (concreto armado), E.090 (acero), E.020 (cargas) |
| México | NTC — Diseño por Sismo (CDMX) | NTC — Concreto, NTC — Acero, NTC — Criterios y acciones |
| Ecuador | NEC-SE-DS (peligro sísmico) | NEC-SE-HM (hormigón), NEC-SE-AC (acero), NEC-SE-CG (cargas) |
| Referencia | ASCE 7 (cargas / sismo) | ACI 318 (concreto), AISC 360 (acero) |

> Muchas normas latinoamericanas derivan de ASCE 7 (cargas y sismo) y de ACI 318
> (concreto). Por eso la localización es el **camino corto**: la física ya está
> cubierta por los módulos `capacity/` existentes; lo que falta es el idioma, la
> numeración local de cláusulas y los coeficientes locales (véase
> `docs/milestones.md` §5).

---

## Fase 1 — Planificación y configuración del modelo

*Esta fase establece la base del modelo; los errores aquí se propagan a todo lo que sigue.*

| Ref | Pregunta | Respuesta | Notas de orientación |
|---|---|---|---|
| 1.1 | ¿Se ha documentado el uso previsto del modelo (verificación de derivas, diseño de elementos, evaluación sísmica, construcción por etapas)? |  | Documente el objetivo del análisis antes de modelar. El tipo de modelo y las hipótesis de rigidez deben derivar de ese objetivo. |
| 1.2 | ¿Es adecuado el tipo de modelo elegido (2D vs. 3D, pórtico vs. muro, lineal vs. no lineal, estático vs. dinámico)? |  | El tipo de modelo debe coincidir con el objetivo. El análisis sísmico requiere, en general, un modelo 3D; el análisis no lineal se exige para pushover o construcción por etapas. |
| 1.3 | ¿Se han fijado correctamente las unidades del modelo? |  | Verifique la coherencia del sistema de unidades (kN·m, tonf·m) antes de ingresar datos; mezclar unidades es una fuente común de error. |
| 1.4 | ¿Los ejes globales coinciden con los ejes principales del edificio? |  | Verifique que los ejes X e Y globales se alinean con la planta; ejes desalineados producen cargas y lecturas incorrectas. |
| 1.5 | ¿Se ha seleccionado el código de diseño correcto (ACI 318 / AISC 360, o la norma nacional: NSR-10, NCh, NTE E.060, NTC)? |  | Seleccione el código que exige el proyecto y confirme que la categoría sísmica y el factor de importancia coinciden con la norma sismorresistente nacional. |
| 1.6 | ¿Se han asumido las reducciones de rigidez correctas (sección agrietada) para cada tipo de elemento? |  | Los modificadores modelan el agrietamiento del concreto. Para concreto armado, los factores típicos de ACI 318 (vigas ≈ 0.35, columnas ≈ 0.70, muros ≈ 0.70, losas ≈ 0.25) son una referencia habitual; confirme los valores exigidos por su norma y manténgalos coherentes entre el modelo de derivas y el de diseño. |
| 1.7 | ¿Se ha definido correctamente la fuente de masa (peso sísmico)? |  | El peso sísmico es la carga gravitatoria representativa: carga muerta más una fracción de la carga viva. Por ejemplo, ASCE 7-16 §12.7.2 (peso sísmico efectivo) incluye el 25 % de la carga viva de piso en áreas de almacenamiento — no toda la carga viva de piso — y excluye, por ejemplo, la carga viva de piso en estacionamientos públicos y estructuras de estacionamiento abiertas; verifique su norma y considere las demás contribuciones aplicables. Compruebe que la masa del modelo coincide con un cálculo manual y que la carga muerta no se cuenta dos veces. |

---

## Fase 2 — Pre-procesamiento: geometría y materiales

*Esta fase cubre la definición física de la estructura.*

| Ref | Pregunta | Respuesta | Notas de orientación |
|---|---|---|---|
| 2.1 | ¿Las dimensiones de la retícula y las alturas de entrepiso se fijaron antes de dibujar los elementos? |  | Verifique las alturas contra la arquitectura; los errores aquí se propagan a masa, rigidez y derivas. |
| 2.2 | ¿Las alturas de piso coinciden con la arquitectura? |  | Compare la tabla de datos de pisos con las alturas de la arquitectura; las discrepancias afectan la distribución de masa y las derivas. |
| 2.3 | ¿Se definieron correctamente las propiedades del concreto (f'c, E, relación de Poisson, fy)? |  | Verifique f'c, el módulo E y el fy del refuerzo longitudinal y transversal contra la base de diseño y los datos del proveedor. |
| 2.4 | ¿Se asignaron correctamente los materiales a los elementos (misma sección con distinto concreto)? |  | Revise la lista de materiales; preste atención a elementos con el mismo nombre de sección pero distinta resistencia. |
| 2.5 | ¿La posición de los elementos coincide con la arquitectura? |  | Superponga la planta del modelo sobre el fondo arquitectónico; revise muros en voladizo, cargas excéntricas y discontinuidades de losa. |
| 2.6 | ¿Las dimensiones, el tipo de material y los modificadores de las secciones de columnas y vigas son correctos? |  | Verifique b × h, el material y los modificadores de inercia (sección agrietada) en la definición de la sección de pórtico. |
| 2.7 | ¿Las dimensiones, el material y los modificadores de las secciones de losas y muros son correctos? |  | Para secciones tipo shell, revise el espesor y los modificadores (f11, f22, f12 en el plano; m11, m22, m12 fuera del plano). |
| 2.8 | ¿La orientación de los ejes locales de columnas y vigas es la prevista? |  | Muestre los ejes locales; en columnas el eje 1 es el longitudinal y los ejes 2 y 3 definen la dirección de flexión. Una orientación incorrecta afecta capacidades y diseño. |
| 2.9 | ¿Los pesos unitarios (densidades) de todos los materiales son correctos? |  | Confronte los pesos unitarios con la norma de cargas (NCh1537, NSR-10 Título B, NTE E.020, NTC) y los datos del proveedor. |
| 2.10 | ¿Las propiedades del acero estructural y del refuerzo (grado, fy, fu, Es) son correctas? |  | Para el refuerzo, el grado habitual es 420 MPa (grado 60); verifique contra su norma (AISC 360 / NCh427 / NSR-10 Título F / E.090). |

---

## Fase 3 — Pre-procesamiento: elementos y conectividad

*Esta fase garantiza que la topología estructural sea correcta antes de aplicar cargas.*

| Ref | Pregunta | Respuesta | Notas de orientación |
|---|---|---|---|
| 3.1 | ¿Las columnas y vigas tienen asignada la sección pre-dimensionada correcta? |  | Revise la lista de secciones de pórtico contra los planos o la tabla de pre-dimensionamiento. |
| 3.2 | ¿Las losas y muros tienen asignada la sección correcta? |  | Compare la lista de secciones de área con los planos (espesores de losa y de muro). |
| 3.3 | ¿Los elementos de pórtico están correctamente conectados a los nudos? |  | Use la herramienta de verificación del modelo ("Check Model") y la deformada bajo peso propio; los nudos desconectados causan inestabilidad. |
| 3.4 | ¿Los elementos tipo shell están correctamente conectados? |  | Los shells deben compartir nudos con los pórticos o shells adyacentes para transferir cargas. |
| 3.5 | ¿Se identificaron y resolvieron los nudos huérfanos ("nudos voladores")? |  | Revise el registro de análisis en busca de advertencias de nudos desconectados y la deformada para detectar anomalías. |
| 3.6 | ¿Las liberaciones de extremo (articulaciones) se fijaron correctamente? |  | Use las liberaciones solo donde la conexión es realmente articulada; liberaciones múltiples en un nudo pueden dejar un grado de libertad sin restricción. |
| 3.7 | ¿Las zonas rígidas y los offsets de extremo se definieron correctamente? |  | El factor de zona rígida (habitualmente 0.5 en nudos viga-columna) modela el endurecimiento del nudo; 0 lo ignora y 1 lo sobre-endurece. |
| 3.8 | ¿Se usan diafragmas rígidos en las losas? ¿Están bien definidos? |  | Un diafragma rígido une los nudos de un nivel simulando la rigidez en el plano de la losa. Para plantas irregulares considere diafragma semi-rígido. |
| 3.9 | ¿Se identificaron y eliminaron elementos duplicados, superpuestos o de longitud cero? |  | Los elementos coincidentes duplican rigidez y masa; los muy cortos causan mal condicionamiento. Use "Check Model" y revise el registro. |
| 3.10 | ¿Los muros tienen etiquetas de pilar (pier) y los dinteles de acoplamiento etiquetas de viga (spandrel) correctas? |  | Las etiquetas de pilar/dintel se usan para el diseño y reporte de muros; asegúrese de que sean únicas y coherentes con el reporte. |

---

## Fase 4 — Pre-procesamiento: cargas y condiciones de borde

*Esta fase define las acciones externas y los apoyos de la estructura.*

| Ref | Pregunta | Respuesta | Notas de orientación |
|---|---|---|---|
| 4.1 | ¿Se definieron correctamente los casos de carga estática y el multiplicador de peso propio? |  | El multiplicador de peso propio suele ser 1.0 para la carga muerta; los acabados se definen como cargas separadas. Verifique los patrones de carga (CM, CV, etc.). |
| 4.2 | ¿Se asignaron correctamente las cargas estáticas sobre nudos, pórticos y shells? |  | Revise las tablas de asignación de cargas; detecte cargas faltantes o duplicadas y verifique por muestreo contra los planos de cargas. |
| 4.3 | ¿Las combinaciones de carga y sus factores son correctos? |  | Confirme los factores contra la norma de cargas nacional (NSR-10 Título B, NTE E.020, NCh1537, NTC) y la combinación sísmica contra la norma sismorresistente. |
| 4.4 | ¿El espectro de respuesta de diseño se calculó correctamente (perfil de suelo, aceleración pico, período característico, factor de importancia y factor de reducción R)? |  | Verifique el espectro contra la norma nacional (NSR-10 Título A, NTE E.030, NCh433, NTC). El factor de reducción de respuesta recibe distintos nombres según el país (R0, R, R*) — confirme el valor y la clasificación del sistema estructural. |
| 4.5 | ¿Se usó CQC para la combinación modal y SRSS para la combinación direccional? |  | Para modos cercanos prefiera CQC sobre SRSS; para combinar las dos direcciones horizontales se usa habitualmente SRSS o la regla 1.0:0.3. |
| 4.6 | ¿Se consideró la torsión accidental en el espectro (excentricidad de ±5 %)? |  | La mayoría de las normas (ASCE 7, NSR-10, NTE E.030, NCh433) exige una excentricidad accidental de ±5 % de la dimensión del piso perpendicular a la dirección del sismo. |
| 4.7 | ¿Se consideró la acción sísmica en ambas direcciones principales (y la componente vertical donde se exige)? |  | Combine las dos componentes horizontales y, donde la norma lo exija, incluya la componente vertical (habitualmente una fracción de la horizontal). |
| 4.8 | ¿Los nudos de la base están correctamente restringidos? |  | Verifique los apoyos contra las hipótesis de la cimentación (empotrado, articulado o resortes); revise liberaciones o resortes no intencionales. |
| 4.9 | ¿Se definieron correctamente las cargas de viento (patrón, exposición, coeficientes de presión)? |  | Defina el viento según la norma de cargas nacional (NSR-10 Título B, NTE E.020, NCh432, NTC) con la velocidad básica y los coeficientes de exposición y forma correctos. |
| 4.10 | ¿Se aplicaron las cargas notionales o el cortante basal mínimo para verificación de estabilidad? |  | Donde se use el método de carga lateral equivalente, verifique el cortante basal contra el mínimo normativo: ASCE 7-16 exige escalar el cortante modal al 100 % del cortante basal estático equivalente (no al 80 %); las normas nacionales pueden fijar umbrales distintos. Confirme el valor de su norma. |

---

## Fase 5 — Configuración del análisis

*Esta fase cubre las opciones del solver y del análisis.*

| Ref | Pregunta | Respuesta | Notas de orientación |
|---|---|---|---|
| 5.1 | ¿Se seleccionaron los casos de análisis correctos (estático, modal, espectro de respuesta, P-Delta, no lineal)? |  | Confirme que todos los casos requeridos están seleccionados y que los casos modales, de espectro y no lineales están incluidos. |
| 5.2 | ¿Se configuró correctamente el análisis modal (tipo de eigensolver y vectores de carga de Ritz)? |  | Ajuste la amortiguación según el sistema (habitualmente ζ = 0.05 para concreto armado) y asegúrese de que los vectores de carga incluyan las direcciones de aceleración relevantes. |
| 5.3 | ¿Se consideró el efecto P-Delta donde se requiere? |  | Active P-Delta cuando el coeficiente de estabilidad lo indique (véase 5.4). La combinación P-Delta debe incluir las cargas gravitatorias apropiadas. |
| 5.4 | ¿Se calculó y verificó el coeficiente de estabilidad θ? |  | θ = P·Δ·Ie/(V·h·Cd) cuando Δ es la deriva de diseño (ASCE 7-16 §12.8.7); la forma simplificada θ = (P·Δ)/(V·h) aplica solo cuando Δ es la deriva elástica. Con θ ≤ 0.10 el efecto es despreciable; 0.10 < θ ≤ θmáx exige amplificación o análisis de segundo orden; θ > θmáx exige rediseño. θmáx = 0.5/(β·Cd) ≤ 0.25 según ASCE 7-16 (adoptado por NSR-10); identifique la edición aplicable y confirme sus definiciones de deriva y de θmáx antes de aplicar el límite. |
| 5.5 | Si se realiza análisis no lineal, ¿se definieron las rótulas plásticas y los criterios de convergencia? |  | Defina las rótulas en línea con la norma (ACI 318 / ASCE 41, o la norma nacional) y revise el registro de convergencia. |
| 5.6 | ¿Las opciones del solver y la convergencia son adecuadas? |  | Revise el tipo de solver, las tolerancias y los límites de iteración; para modelos mal condicionados o no lineales, ajuste las tolerancias. |

---

## Fase 6 — Ejecución y diagnóstico del análisis

*Esta fase cubre la ejecución del análisis y la revisión de advertencias y errores.*

| Ref | Pregunta | Respuesta | Notas de orientación |
|---|---|---|---|
| 6.1 | ¿Se revisó el archivo .log en busca de advertencias y errores? |  | Abra el registro de análisis y revise advertencias y errores (inestabilidad, nudos desconectados, elementos sin rigidez); resuélvalos antes de continuar. |
| 6.2 | ¿Se revisó el balance global de fuerzas en cada caso de análisis? |  | Verifique el equilibrio de fuerzas y momentos; los errores relativos deben ser muy pequeños (del orden de 1e-10 o menores). |
| 6.3 | ¿Se identificaron rigideces negativas o valores propios negativos? |  | Un número distinto de cero de valores propios negativos indica un problema grave (inestabilidad, mal condicionamiento o pandeo bajo P-Delta). |
| 6.4 | ¿Se realizó una verificación de modos de cuerpo rígido (free-free) para confirmar la conectividad? |  | Un ensamblaje 3D estable y conectado tiene exactamente seis modos de cuerpo rígido casi nulos; más modos indican componentes desconectados o mecanismos. |
| 6.5 | ¿La suma de reacciones iguala la suma de cargas aplicadas? ¿Pasa el equilibrio de momentos? |  | ΣF = 0 y ΣM = 0; un criterio razonable de error relativo es inferior a 0.1 %. |

---

## Fase 7 — Post-procesamiento y validación de resultados

*Esta fase verifica que los resultados tengan sentido físico antes de usarlos para diseñar.*

| Ref | Pregunta | Respuesta | Notas de orientación |
|---|---|---|---|
| 7.1 | ¿La deformada bajo cargas gravitatorias tiene un aspecto correcto? ¿Existen deformaciones excesivas? |  | Muestre la deformada bajo carga muerta + viva; compare la deflexión máxima con límites normativos o cálculos manuales. |
| 7.2 | ¿El peso total calculado a mano coincide con la suma de reacciones verticales? |  | Sume las reacciones verticales y compárelas con una estimación manual del peso; deben coincidir en un pequeño porcentaje. |
| 7.3 | ¿La masa total del modelo coincide con un cálculo manual? |  | Compare la tabla de resumen de masa con un cálculo manual basado en tamaños, densidades y sobrecargas. |
| 7.4 | ¿Los períodos fundamentales coinciden con fórmulas empíricas o estimaciones manuales? |  | Estime el período con fórmulas empíricas (por ejemplo, T ≈ 0.1·n para pórticos de concreto) y compárelo con el resultado modal. |
| 7.5 | ¿La participación de masa modal alcanza el valor mínimo (habitualmente 90 %) en cada dirección? |  | El número de modos debe ser suficiente para alcanzar ≥ 90 % de masa participativa en cada dirección principal (valor habitual; verifique su norma). |
| 7.6 | ¿La estructura es sensible a la torsión? |  | Hay irregularidad torsional cuando la deriva máxima supera notablemente la deriva promedio del piso (por ejemplo, cociente > 1.2). Verifique el criterio de su norma. |
| 7.7 | ¿El cortante basal coincide con el método estático equivalente y respeta el mínimo normativo? |  | Compare el cortante modal con el del método estático; escale al 100 % (ASCE 7) o al mínimo de su norma si queda por debajo (véase 4.10). |
| 7.8 | ¿Las derivas máximas de entrepiso cumplen los límites normativos? |  | Compare la tabla de derivas contra el límite de su norma (por ejemplo, ≈ 0.01·h en NSR-10; 0.007 para concreto y 0.010 para acero en NTE E.030). Verifique la cláusula vigente. |
| 7.9 | ¿Los tres primeros modos muestran el comportamiento esperado (traslación X, traslación Y, torsión)? |  | Si el modo torsional aparece primero o con alta participación, el sistema resistente puede requerir revisión. |
| 7.10 | ¿Los tamaños de miembros sugeridos por el programa son coherentes con la intuición (luz y carga)? |  | Desviaciones significativas pueden indicar que el modelo no trabaja como se espera. |

---

## Fase 8 — Diseño y reporte

*Esta fase cubre la transición de los resultados del análisis al diseño y a la documentación.*

| Ref | Pregunta | Respuesta | Notas de orientación |
|---|---|---|---|
| 8.1 | ¿El momento de volteo coincide con un cálculo manual? |  | Calcule Mvol = Σ(Fi·hi) (suma de la fuerza de piso por su altura) y compárelo con un cálculo manual del método estático equivalente. |
| 8.2 | ¿Las cuantías de refuerzo en vigas, columnas, muros y losas cumplen los límites? |  | Verifique las cuantías contra ACI 318 / NSR-10 Título C / NTE E.060 (por ejemplo, acero de tracción en vigas, cuantía total en columnas). |
| 8.3 | ¿Se verificaron las columnas en las combinaciones sísmicas (relación demanda/capacidad, DCR)? |  | Revise el DCR (Axial / capacidad axial, o la interacción P-M-M); todos los valores deben ser < 1.0. |
| 8.4 | ¿Se respetó la jerarquía de fluencia (columna fuerte - viga débil)? |  | El diseño por capacidad exige que las columnas resistan las demandas amplificadas de las vigas (ACI 318 / NSR-10 Título C). |
| 8.5 | ¿Se identificaron irregularidades de piso blando o piso débil? |  | Piso blando: rigidez de un piso < 70 % de la del piso superior (o < 80 % del promedio de los tres superiores); piso débil: resistencia < 80 % del piso adyacente. Verifique el criterio de su norma. |
| 8.6 | ¿Las secciones de diseño coinciden con las secciones del análisis? |  | Use la verificación "análisis vs. diseño" del programa para confirmar que las secciones usadas en diseño coinciden con las del análisis. |
| 8.7 | ¿Se documentaron los supuestos del modelo? |  | Registre materiales, modificadores de rigidez, comportamiento del diafragma, combinaciones y simplificaciones; es esencial para la revisión. |
| 8.8 | ¿Se realizó una verificación independiente de los resultados críticos? |  | Otro ingeniero debe verificar de forma independiente el cortante basal, el período, la deriva máxima y las reacciones, con cálculos manuales o con otro programa. |

---

## Resumen de fases

| Fase | Enfoque | Verificaciones clave |
|---|---|---|
| 1. Planificación y configuración | Definir el problema y las hipótesis | Objetivo, tipo de modelo, unidades, código, rigidez, fuente de masa |
| 2. Geometría y materiales | Definir la estructura física | Retícula/pisos, materiales, posición, secciones, ejes locales |
| 3. Elementos y conectividad | Definir la topología | Conectividad, liberaciones/zonas rígidas, diafragmas, elementos duplicados |
| 4. Cargas y condiciones de borde | Definir acciones y apoyos | Patrones/combinaciones, viento y espectro, excentricidad accidental, apoyos |
| 5. Configuración del análisis | Configurar el solver | Casos, opciones modales, P-Delta, coeficiente θ, ajustes no lineales |
| 6. Ejecución y diagnóstico | Ejecutar y revisar | Registro, balance de fuerzas, rigidez negativa, modos de cuerpo rígido |
| 7. Post-procesamiento y validación | Verificar el sentido físico | Deformadas, modos, cortante basal, derivas, torsión |
| 8. Diseño y reporte | Diseñar y documentar | Volteo, cuantías, DCR, jerarquía de fluencia, piso blando/débil, verificación independiente |

---

## Recursos de referencia

| Recurso | Descripción |
|---|---|
| **CSI America Knowledge Base** (wiki.csiamerica.com) | Base oficial de ETABS, SAP2000 y SAFE: pórticos, shells, P-Delta, balance global de fuerzas. |
| **ACI 318 / ASCE 7 / AISC 360** (EE. UU., en inglés) | Base de muchas normas latinoamericanas de concreto, cargas/sismo y acero. |
| **NCh433 / NCh430 / NCh1537** (Chile, INN) | Normas chilenas de diseño sísmico, hormigón armado y cargas. |
| **NSR-10** (Colombia, Asociación Colombiana de Ingeniería Sísmica — AIS, asosismica.org.co) | Reglamento Colombiano de Construcción Sismo Resistente. |
| **NTE E.030 / E.060 / E.020** (Perú, RNE — MVCS) | Normas peruanas de diseño sismorresistente, concreto armado y cargas. |
| **NTC** (México, CDMX) | Normas Técnicas Complementarias para diseño por sismo, concreto y acero. |
| **NEC-SE-DS / NEC-SE-HM / NEC-SE-CG** (Ecuador, MIDUVI) | Norma Ecuatoriana de la Construcción: peligro sísmico, hormigón y cargas. |
| **NAFEMS QA Guidance** (nafems.org) | Orientación de aseguramiento de calidad para modelado por elementos finitos. |
| **RISA – Guide to Validating FEA Models** (blog.risa.com, en inglés) | Siete verificaciones prácticas para validar modelos FEA. |

---

> **Recordatorio.** Esta lista es solo una ayuda de aseguramiento de calidad.
> Verifique cada referencia normativa contra la edición oficial vigente y
> conserve la responsabilidad profesional por el análisis y por las decisiones
> tomadas con base en sus resultados.

*Primer borrador de localización — vía de integración: el sistema de checklists
es hoy *programa × jurisdicción* (eje de códigos, en inglés) y se generaliza a
*programa × jurisdicción × idioma* (eje de códigos × eje de interfaz, véase
`docs/milestones.md` §5). Añadir una etiqueta de idioma `es` a
`docs/checklist/build.py` y a `ETABS_checklist_src.md` (además de la de
jurisdicción) para emitir las ediciones por programa.*

