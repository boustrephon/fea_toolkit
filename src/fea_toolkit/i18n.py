"""Minimal internationalization shim — the mechanism, not the translations.

The **interface-language axis** lives here (``docs/milestones.md`` §5.2): a
process-wide current language, a ``msgid → msgstr`` catalog per language, and
:func:`translate` with an English fallback.  The **design-code axis** keeps its
clause *keys* language-independent and renders their *display* through
:func:`clause_display` (``docs/milestones.md`` §5.3, rule 1).

Pure stdlib — this module never imports ``openseespy`` / ``pyvista``, so it is
safe to import anywhere (including Rhino 8's embedded interpreter).

The current language is process-global, mirroring gettext / Qt ``tr()``.  The
GUI reads/writes it as the ``display.language`` setting and calls
:func:`set_language`; :func:`set_language_from_config` is the library-side
convenience for the same key.  English is the implicit msgid and the fallback
for every untranslated string, so a missing translation is never an error.
Right-to-left scripts are flagged in :data:`RTL_LANGUAGES` and tested with
:func:`is_rtl`; the GUI flips its layout direction accordingly.

Localisation *coverage* is progressive: the GUI routes toolbar/menu action
labels, their hover tooltips, the menu-bar titles (top-level menus and the
``View ▸ Panels`` submenu), the dock titles and the Config dialog through
``tr()``.  The ``Linear`` / ``Nonlinear`` analysis-section headers translate at
start-up only.  Any string without a catalog entry falls back to English,
never an error.
"""

from typing import Optional

# ── Current language ──
DEFAULT_LANGUAGE = "en"
_state: dict[str, str] = {"language": DEFAULT_LANGUAGE}

# ── Available languages ──
#: The languages the interface can render, as ``(code, endonym)`` pairs — each
#: name is written in its own language so the selector reads correctly no matter
#: which language is active.  ``en`` needs no catalog (English is the msgid).
LANGUAGES = (
    ("en", "English"),
    ("es", "Español"),
    ("ar", "العربية"),
    ("zh-Hant-HK", "繁體中文（香港）"),
    ("zh-Hans-CN", "简体中文（大陆）"),
)

# ── Text direction ──
#: Language codes whose interface runs right-to-left (Arabic script, Hebrew,
#: …).  Qt mirrors layouts/menus/toolbars for these; the GUI calls
#: ``QApplication.setLayoutDirection`` from :func:`is_rtl`.
RTL_LANGUAGES = frozenset({"ar", "he", "fa", "ur"})

# ── Message catalogs ──
# ``msgid`` is the English source string; ``msgstr`` is the translated form.
# Seed strings only — the catalog grows per language as the interface does.
CATALOGS: dict[str, dict[str, str]] = {
    "es": {
        "base shear": "cortante basal",
        "story drift": "deriva de entrepiso",
        "overturning moment": "momento de volteo",
        "mass participation": "participación de masa",
        "soft storey": "piso blando",
        "weak storey": "piso débil",
        "reinforced concrete": "concreto armado",
        # ── Object-report / results-presenter labels ──
        "Recorded step": "Paso registrado",
        "Control displacement": "Desplazamiento de control",
        "I-end": "extremo I",
        "J-end": "extremo J",
        "(model units)": "(unidades del modelo)",
        "Control node": "Nodo de control",
        "DOF": "GDL",
        "Steps": "Pasos",
        "Base shear": "Cortante basal",
        "hysteresis": "histéresis",
        "Direction": "Dirección",
        "Ductility": "Ductilidad",
        "Converged": "Convergió",
        # Toolbar labels (the icon-only hover text and the text-mode labels).
        "Open": "Abrir",
        "Open project…": "Abrir proyecto…",
        "Open example…": "Abrir ejemplo…",
        "Save project…": "Guardar proyecto…",
        "Save results…": "Guardar resultados…",
        "Mesh…": "Mallar…",
        "Static": "Estático",
        "Stop": "Detener",
        "Single view": "Vista única",
        "Zoom to fit": "Ajustar vista",
        "Cycle orientation": "Cambiar orientación",
        "Visibility": "Visibilidad",
        "Centreline": "Línea central",
        "Extrusions": "Extrusiones",
        "Loads": "Cargas",
        "1D force": "Fuerza 1D",
        "2D force": "Fuerza 2D",
        "Deformed": "Deformada",
        "Animated": "Animado",
        "Settings": "Ajustes",
        "Reset view": "Restablecer vista",
        "Maximise view": "Maximizar vista",
        "Toolbar text": "Texto de la barra",
        "Panels": "Paneles",
        "Language": "Idioma",
        "Model": "Modelo",
        "Inspector": "Inspector",
        "Messages": "Mensajes",
        "Recipe": "Receta",
        # Menu-bar titles carry a Qt ``&`` mnemonic marker (Alt+letter).
        "&Model": "&Modelo",
        "&Recipe": "&Receta",
        # ── Config dialog ──
        "Deform %": "Deformación %",
        "Flags %": "Banderas %",
        "Loads %": "Cargas %",
        "Force": "Fuerza",
        "Shell": "Lámina",
        "Load source": "Origen de carga",
        "Area": "Área",
        "Shells": "Láminas",
        "Shrink": "Encoger",
        "Support": "Apoyo",
        "Spring": "Resorte",
        "Reset to defaults": "Restablecer valores predeterminados",
        "Display settings": "Ajustes de visualización",
        # ── Tooltips (hover text) ──
        "Open a SAP2000 / ETABS model": "Abrir un modelo SAP2000 / ETABS",
        "Open the example models and validated benchmarks (build_model + mesh)": "Abrir los modelos de ejemplo y benchmarks validados (build_model + mesh)",
        "Open an NPZ/HDF5 results archive and add a view per load case": "Abrir un archivo de resultados NPZ/HDF5 y añadir una vista por caso de carga",
        "Reset the camera, show all hidden elements, and forget this model's saved view state": "Restablecer la cámara, mostrar los elementos ocultos y olvidar el estado de vista guardado",
        "Hide the dock panels to maximise the 3-D viewport; toggle to restore them": "Ocultar los paneles para maximizar la vista 3-D; alternar para restaurarlos",
        "Show toolbar buttons as language-specific text labels instead of icons": "Mostrar los botones como etiquetas de texto en vez de iconos",
        "Show the active viewport full-size (single) or a 2×2 grid of four (quad)": "Mostrar la vista activa a tamaño completo (única) o en una cuadrícula 2×2 (cuádruple)",
        "Isometric view": "Vista isométrica",
        "Look down the Z axis": "Mirar hacia abajo por el eje Z",
        "Look along the Y axis": "Mirar a lo largo del eje Y",
        "Look along the X axis": "Mirar a lo largo del eje X",
        "Advance the active viewport to the next orientation (iso → front → top → side)": "Avanzar a la siguiente orientación (iso → alzado → planta → lateral)",
        "Open the modeling guidance for choosing elements and hinges": "Abrir la guía de modelado para elegir elementos y rótulas",
        "Open the register of validated benchmark studies": "Abrir el registro de benchmarks validados",
        "Open the LLM / AI assistant guide": "Abrir la guía del asistente LLM / IA",
        "Open the project repository on GitHub": "Abrir el repositorio del proyecto en GitHub",
        "Copy a plain-text snapshot (model, selection, recipe, views) to the clipboard": "Copiar una instantánea en texto plano (modelo, selección, receta, vistas) al portapapeles",
        "Write the meshed model to a JSON, NPZ or HDF5 file": "Escribir el modelo mallado a un archivo JSON, NPZ o HDF5",
        "Write the displayed result to an NPZ archive": "Escribir el resultado mostrado a un archivo NPZ",
        "Write the model, recipe, results and figures to a project directory": "Escribir el modelo, la receta, los resultados y las figuras a un directorio de proyecto",
        "Reload a saved project (.zip archive) without re-running analyses": "Recargar un proyecto guardado (.zip) sin volver a ejecutar los análisis",
        "Write the loaded SAP2000 model to a .s2k text export": "Escribir el modelo SAP2000 cargado a una exportación de texto .s2k",
        "Save the current viewport to a PNG image": "Guardar la vista actual como imagen PNG",
        "Copy the current selection to the clipboard as a selection expression": "Copiar la selección actual al portapapeles como expresión de selección",
        "Copy the current view and narrow it with a selection expression": "Copiar la vista actual y acotarla con una expresión de selección",
        "Change the selection expression of a derived view": "Cambiar la expresión de selección de una vista derivada",
        "Show or hide node markers": "Mostrar u ocultar los marcadores de nodos",
        "Show or hide area elements": "Mostrar u ocultar los elementos de área",
        "Show or hide frame elements": "Mostrar u ocultar los elementos de pórtico",
        "Show or hide link (connection / isolator / damper) elements": "Mostrar u ocultar los vínculos (conexión / aislador / amortiguador)",
        "Show or hide soil/foundation support springs": "Mostrar u ocultar los resortes de apoyo de suelo/cimentación",
        "Draw each frame as an extruded solid (its cross-section swept along the member) instead of a thin line": "Dibujar cada barra como un sólido extruido (su sección barrida a lo largo) en vez de una línea fina",
        "Show or hide support symbols at restrained nodes": "Mostrar u ocultar los símbolos de apoyo en nodos restringidos",
        "Show or hide applied-load glyphs (flags for line loads, arrows for point loads, arrows/flags for area loads)": "Mostrar u ocultar los glifos de carga (banderas para lineales, flechas para puntuales, flechas/banderas para de área)",
        "Colour each area element by its shell-face pressure (with a scale bar)": "Colorear cada elemento de área por su presión de cara (con barra de escala)",
        "Annotate each applied-load glyph with its magnitude and unit": "Anotar cada glifo de carga con su magnitud y unidad",
        "Toggle the active load case's member end forces": "Alternar las fuerzas de extremo del caso de carga activo",
        "Drop the selection highlight": "Quitar el resaltado de selección",
        "Hide the selected elements": "Ocultar los elementos seleccionados",
        "Hide everything but the selected elements": "Ocultar todo excepto los elementos seleccionados",
        "Restore every hidden element": "Restaurar todos los elementos ocultos",
        "Draw the line skeleton only — no overlays": "Dibujar solo el esqueleto de líneas — sin superposiciones",
        "Draw each frame as an extruded solid": "Dibujar cada barra como un sólido extruido",
        "Draw the applied-load glyphs": "Dibujar los glifos de carga aplicada",
        "Draw the member end-force flag diagram": "Dibujar el diagrama de banderas de fuerzas de extremo",
        "Colour areas by their stress/force resultants": "Colorear las áreas por sus resultantes de tensión/fuerza",
        "Draw the deformed shape": "Dibujar la forma deformada",
        "Animate the deformed shape": "Animar la forma deformada",
        "Preprocess: split frames at joints and mesh areas (runs on a worker)": "Preprocesar: dividir barras en nudos y mallar áreas (en un hilo de trabajo)",
        "Save the current selection under a name (shown in the tree's Selections group)": "Guardar la selección actual con un nombre (en el grupo Selecciones del árbol)",
        "Add, edit or delete the external load-combination set (listed in the load-source dropdown)": "Añadir, editar o eliminar el conjunto externo de combinaciones de carga",
        "Load an external load-combination set from JSON": "Cargar un conjunto externo de combinaciones de carga desde JSON",
        "Save the external load-combination set to JSON": "Guardar el conjunto externo de combinaciones de carga en JSON",
        "Run the recipe's steps in order, on a worker": "Ejecutar los pasos de la receta en orden, en un hilo de trabajo",
        "Empty the Recipe panel": "Vaciar el panel de receta",
        "Read a recipe from a JSON file and show it in the panel": "Leer una receta de un archivo JSON y mostrarla en el panel",
        "Write the Recipe panel's steps to a JSON file": "Escribir los pasos del panel de receta a un archivo JSON",
        "Write the recipe as a runnable Python script": "Escribir la receta como un script Python ejecutable",
        "Compile a command string into a recipe step (verb + KEY=VALUE clauses)": "Compilar una cadena de comando en un paso de receta (verbo + cláusulas CLAVE=VALOR)",
        "Import a recipe's RECIPE = {...} literal from a Python script": "Importar un literal RECIPE = {...} de una receta desde un script Python",
        "Solve the model's linear static cases or combinations (needs a preprocessed model)": "Resolver los casos estáticos lineales o combinaciones del modelo (requiere un modelo preprocesado)",
        "Solve the eigenvalue (modal) problem against the preprocessed model": "Resolver el problema de valores propios (modal) sobre el modelo preprocesado",
        "CQC response-spectrum combination for one direction": "Combinación de espectro de respuesta CQC para una dirección",
        "Nonlinear static (pushover) analysis with CSM evaluation": "Análisis estático no lineal (pushover) con evaluación CSM",
        "Nonlinear dynamic analysis of a ground-motion record (time history)": "Análisis dinámico no lineal de un registro de movimiento del suelo (historia en el tiempo)",
        "Incremental dynamic analysis — collapse intensity over a record ladder": "Análisis dinámico incremental — intensidad de colapso sobre una escalera de registros",
        "Pick the modal → spectrum → pushover → time-history chain in one guided dialog": "Elegir la cadena modal → espectro → pushover → historia en el tiempo en un diálogo guiado",
        "Generate or import response spectra and ground-motion records (for a response-spectrum analysis)": "Generar o importar espectros de respuesta y registros de movimiento del suelo",
        "Stop the running analysis at its next case boundary": "Detener el análisis en ejecución en el siguiente límite de caso",
        "Draw the active load case's deformed shape, amplified by the scale": "Dibujar la forma deformada del caso activo, amplificada por la escala",
        "Draw the active load case's member end forces, in the chosen component": "Dibujar las fuerzas de extremo del caso activo, en la componente elegida",
        "Draw the active load case's area stress/force resultants, in the chosen component": "Dibujar las resultantes de tensión/fuerza de área del caso activo",
        "Oscillate the active view's deformed shape (a mode shape, a static or RS field)": "Oscilar la forma deformada de la vista activa (forma modal, campo estático o RS)",
        "Remove the deformed shape and force diagrams from the viewport": "Eliminar la forma deformada y los diagramas de fuerzas de la vista",
        "Show or hide node markers, frames, shells and restraints": "Mostrar u ocultar marcadores de nodos, barras, láminas y apoyos",
        "Display settings: scales, quantities, load source, styles": "Ajustes de visualización: escalas, cantidades, origen de carga, estilos",
    },
    "ar": {
        # A small RTL stub — only the most visible labels are translated so the
        # whole window demonstrably flips right-to-left; the rest falls back to
        # English.  Grows as the interface does.
        "Language": "اللغة",
        "Display settings": "إعدادات العرض",
        "Open": "فتح",
        "Static": "ساكن",
        "Stop": "إيقاف",
        "Settings": "الإعدادات",
        "Reset view": "إعادة تعيين العرض",
        "Maximise view": "تكبير العرض",
        "Single view": "عرض واحد",
        "Zoom to fit": "تكبير للملاءمة",
        "Cycle orientation": "تبديل الاتجاه",
        "Toolbar text": "نص شريط الأدوات",
        "Deform %": "التشوه %",
    },
    "zh-Hant-HK": {
        # Analysis terms
        "base shear": "底部剪力",
        "story drift": "層間位移",
        "overturning moment": "傾覆力矩",
        "mass participation": "質量參與",
        "soft storey": "軟層",
        "weak storey": "弱層",
        "reinforced concrete": "鋼筋混凝土",
        # ── Object-report / results-presenter labels ──
        "Recorded step": "記錄步",
        "Control displacement": "控制位移",
        "I-end": "I端",
        "J-end": "J端",
        "(model units)": "（模型單位）",
        "Control node": "控制節點",
        "DOF": "自由度",
        "Steps": "步數",
        "Base shear": "基底剪力",
        "hysteresis": "遲滯",
        "Direction": "方向",
        "Ductility": "延性",
        "Converged": "收斂",
        # Toolbar labels (the icon-only hover text and the text-mode labels).
        "Open": "開啟",
        "Open project…": "開啟項目…",
        "Open example…": "開啟示例…",
        "Save project…": "儲存項目…",
        "Save results…": "儲存結果…",
        "Mesh…": "網格劃分…",
        "Static": "靜力",
        "Stop": "停止",
        "Single view": "單一視圖",
        "Zoom to fit": "縮放至適合",
        "Cycle orientation": "循環方向",
        "Visibility": "可見性",
        "Centreline": "中心線",
        "Extrusions": "擠出",
        "Loads": "荷載",
        "1D force": "一維力",
        "2D force": "二維力",
        "Deformed": "變形",
        "Animated": "動畫",
        "Settings": "設定",
        "Reset view": "重置視圖",
        "Maximise view": "最大化視圖",
        "Toolbar text": "工具列文字",
        "Panels": "面板",
        "Language": "語言",
        "Model": "模型",
        "Inspector": "檢視器",
        "Messages": "訊息",
        "Recipe": "配方",
        # Menu-bar titles carry a Qt ``&`` mnemonic marker (Alt+letter).
        "&Model": "&模型",
        "&Recipe": "&配方",
        # ── Config dialog ──
        "Deform %": "變形 %",
        "Flags %": "旗標 %",
        "Loads %": "荷載 %",
        "Force": "力",
        "Shell": "殼",
        "Load source": "荷載來源",
        "Area": "面積",
        "Shells": "殼",
        "Shrink": "收縮",
        "Support": "支承",
        "Spring": "彈簧",
        "Reset to defaults": "重設為預設值",
        "Display settings": "顯示設定",
        # ── Tooltips (hover text) ──
        "Open a SAP2000 / ETABS model": "開啟 SAP2000 / ETABS 模型",
        "Open the example models and validated benchmarks (build_model + mesh)": "開啟示例模型及已驗證基準 (build_model + mesh)",
        "Open an NPZ/HDF5 results archive and add a view per load case": "開啟 NPZ/HDF5 結果檔並為每個荷載案例新增視圖",
        "Reset the camera, show all hidden elements, and forget this model's saved view state": "重設相機、顯示所有隱藏元素，並清除此模型已儲存的視圖狀態",
        "Hide the dock panels to maximise the 3-D viewport; toggle to restore them": "隱藏停靠面板以最大化 3-D 視埠；再按一次以還原",
        "Show toolbar buttons as language-specific text labels instead of icons": "以語言文字標籤顯示工具列按鈕，而非圖示",
        "Show the active viewport full-size (single) or a 2×2 grid of four (quad)": "以全尺寸顯示作用中視埠（單一）或 2×2 四格（四分割）",
        "Isometric view": "等角視圖",
        "Look down the Z axis": "沿 Z 軸向下看",
        "Look along the Y axis": "沿 Y 軸看",
        "Look along the X axis": "沿 X 軸看",
        "Advance the active viewport to the next orientation (iso → front → top → side)": "將作用中視埠切換至下一方向 (等角 → 前 → 上 → 側)",
        "Open the modeling guidance for choosing elements and hinges": "開啟選擇元素與鉸之建模指引",
        "Open the register of validated benchmark studies": "開啟已驗證基準研究登錄",
        "Open the LLM / AI assistant guide": "開啟 LLM / AI 助手指南",
        "Open the project repository on GitHub": "開啟 GitHub 上的專案儲存庫",
        "Copy a plain-text snapshot (model, selection, recipe, views) to the clipboard": "將純文字快照（模型、選取、配方、視圖）複製至剪貼簿",
        "Write the meshed model to a JSON, NPZ or HDF5 file": "將已網格模型寫入 JSON、NPZ 或 HDF5 檔",
        "Write the displayed result to an NPZ archive": "將顯示的結果寫入 NPZ 檔",
        "Write the model, recipe, results and figures to a project directory": "將模型、配方、結果與圖寫入專案目錄",
        "Reload a saved project (.zip archive) without re-running analyses": "重新載入已儲存專案 (.zip)，無需重跑分析",
        "Write the loaded SAP2000 model to a .s2k text export": "將載入的 SAP2000 模型寫出為 .s2k 文字檔",
        "Save the current viewport to a PNG image": "將目前視埠儲存為 PNG 影像",
        "Copy the current selection to the clipboard as a selection expression": "將目前選取以選取運算式複製至剪貼簿",
        "Copy the current view and narrow it with a selection expression": "複製目前視圖並以選取運算式縮限",
        "Change the selection expression of a derived view": "變更衍生視圖的選取運算式",
        "Show or hide node markers": "顯示或隱藏節點標記",
        "Show or hide area elements": "顯示或隱藏面積元素",
        "Show or hide frame elements": "顯示或隱藏構架元素",
        "Show or hide link (connection / isolator / damper) elements": "顯示或隱藏連桿（連接 / 隔震 / 阻尼）元素",
        "Show or hide soil/foundation support springs": "顯示或隱藏土壤/基礎支承彈簧",
        "Draw each frame as an extruded solid (its cross-section swept along the member) instead of a thin line": "以擠出實體（沿構件掃掠其截面）繪製各構架，而非細線",
        "Show or hide support symbols at restrained nodes": "顯示或隱藏受約束節點之支承符號",
        "Show or hide applied-load glyphs (flags for line loads, arrows for point loads, arrows/flags for area loads)": "顯示或隱藏施加荷載圖示（線荷載為旗標、點荷載為箭頭、面積荷載為箭頭/旗標）",
        "Colour each area element by its shell-face pressure (with a scale bar)": "依殼面壓力為各面積元素著色（含比例尺）",
        "Annotate each applied-load glyph with its magnitude and unit": "為各施加荷載圖示標註大小與單位",
        "Toggle the active load case's member end forces": "切換作用中荷載案例之構件端力",
        "Drop the selection highlight": "移除選取高亮",
        "Hide the selected elements": "隱藏所選元素",
        "Hide everything but the selected elements": "隱藏除所選元素外的全部",
        "Restore every hidden element": "還原所有隱藏元素",
        "Draw the line skeleton only — no overlays": "僅繪製線骨架 — 無疊加",
        "Draw each frame as an extruded solid": "以擠出實體繪製各構架",
        "Draw the applied-load glyphs": "繪製施加荷載圖示",
        "Draw the member end-force flag diagram": "繪製構件端力旗標圖",
        "Colour areas by their stress/force resultants": "依應力/力合力為面積著色",
        "Draw the deformed shape": "繪製變形形狀",
        "Animate the deformed shape": "動畫顯示變形形狀",
        "Preprocess: split frames at joints and mesh areas (runs on a worker)": "前處理：於節點分割構架並網格化面積（於工作執行緒執行）",
        "Save the current selection under a name (shown in the tree's Selections group)": "以名稱儲存目前選取（顯示於樹的「選取」群組）",
        "Add, edit or delete the external load-combination set (listed in the load-source dropdown)": "新增、編輯或刪除外加荷載組合集（列於荷載來源下拉清單）",
        "Load an external load-combination set from JSON": "自 JSON 載入外加荷載組合集",
        "Save the external load-combination set to JSON": "將外加荷載組合集儲存為 JSON",
        "Run the recipe's steps in order, on a worker": "於工作執行緒依序執行配方步驟",
        "Empty the Recipe panel": "清空配方面板",
        "Read a recipe from a JSON file and show it in the panel": "自 JSON 檔讀取配方並顯示於面板",
        "Write the Recipe panel's steps to a JSON file": "將配方面板的步驟寫入 JSON 檔",
        "Write the recipe as a runnable Python script": "將配方寫為可執行的 Python 腳本",
        "Compile a command string into a recipe step (verb + KEY=VALUE clauses)": "將指令字串編譯為配方步驟（動詞 + 鍵=值子句）",
        "Import a recipe's RECIPE = {...} literal from a Python script": "自 Python 腳本匯入配方的 RECIPE = {...} 字面量",
        "Solve the model's linear static cases or combinations (needs a preprocessed model)": "求解模型之線性靜力案例或組合（需前處理模型）",
        "Solve the eigenvalue (modal) problem against the preprocessed model": "對前處理模型求解特徵值（模態）問題",
        "CQC response-spectrum combination for one direction": "單一方向之 CQC 反應譜組合",
        "Nonlinear static (pushover) analysis with CSM evaluation": "含 CSM 評估之非線性靜力（推覆）分析",
        "Nonlinear dynamic analysis of a ground-motion record (time history)": "地震動紀錄之非線性動力分析（時程）",
        "Incremental dynamic analysis — collapse intensity over a record ladder": "增量動力分析 — 紀錄階梯上之倒塌強度",
        "Pick the modal → spectrum → pushover → time-history chain in one guided dialog": "於單一引導對話中選擇 模態 → 反應譜 → 推覆 → 時程 鏈",
        "Generate or import response spectra and ground-motion records (for a response-spectrum analysis)": "產生或匯入反應譜與地震動紀錄（供反應譜分析）",
        "Stop the running analysis at its next case boundary": "於下一個案例邊界停止執行中的分析",
        "Draw the active load case's deformed shape, amplified by the scale": "依比例放大繪製作用中荷載案例之變形形狀",
        "Draw the active load case's member end forces, in the chosen component": "以所選分量繪製作用中荷載案例之構件端力",
        "Draw the active load case's area stress/force resultants, in the chosen component": "以所選分量繪製作用中荷載案例之面積應力/力合力",
        "Oscillate the active view's deformed shape (a mode shape, a static or RS field)": "振盪作用中視圖之變形形狀（模態形狀、靜力或 RS 場）",
        "Remove the deformed shape and force diagrams from the viewport": "自視埠移除變形形狀與力圖",
        "Show or hide node markers, frames, shells and restraints": "顯示或隱藏節點標記、構架、殼與支承",
        "Display settings: scales, quantities, load source, styles": "顯示設定：比例、量、荷載來源、樣式",
    },
    "zh-Hans-CN": {
        # Analysis terms
        "base shear": "基底剪力",
        "story drift": "层间位移",
        "overturning moment": "倾覆力矩",
        "mass participation": "质量参与",
        "soft storey": "软弱层",
        "weak storey": "薄弱层",
        "reinforced concrete": "钢筋混凝土",
        # ── Object-report / results-presenter labels ──
        "Recorded step": "记录步",
        "Control displacement": "控制位移",
        "I-end": "I端",
        "J-end": "J端",
        "(model units)": "（模型单位）",
        "Control node": "控制节点",
        "DOF": "自由度",
        "Steps": "步数",
        "Base shear": "基底剪力",
        "hysteresis": "滞回",
        "Direction": "方向",
        "Ductility": "延性",
        "Converged": "收敛",
        # Toolbar labels (the icon-only hover text and the text-mode labels).
        "Open": "打开",
        "Open project…": "打开项目…",
        "Open example…": "打开示例…",
        "Save project…": "保存项目…",
        "Save results…": "保存结果…",
        "Mesh…": "网格划分…",
        "Static": "静力",
        "Stop": "停止",
        "Single view": "单一视图",
        "Zoom to fit": "缩放至适合",
        "Cycle orientation": "循环方向",
        "Visibility": "可见性",
        "Centreline": "中心线",
        "Extrusions": "挤出",
        "Loads": "荷载",
        "1D force": "一维力",
        "2D force": "二维力",
        "Deformed": "变形",
        "Animated": "动画",
        "Settings": "设置",
        "Reset view": "重置视图",
        "Maximise view": "最大化视图",
        "Toolbar text": "工具栏文字",
        "Panels": "面板",
        "Language": "语言",
        "Model": "模型",
        "Inspector": "检查器",
        "Messages": "消息",
        "Recipe": "配方",
        # Menu-bar titles carry a Qt ``&`` mnemonic marker (Alt+letter).
        "&Model": "&模型",
        "&Recipe": "&配方",
        # ── Config dialog ──
        "Deform %": "变形 %",
        "Flags %": "旗标 %",
        "Loads %": "荷载 %",
        "Force": "力",
        "Shell": "壳",
        "Load source": "荷载来源",
        "Area": "面积",
        "Shells": "壳",
        "Shrink": "收缩",
        "Support": "支承",
        "Spring": "弹簧",
        "Reset to defaults": "重置为默认值",
        "Display settings": "显示设置",
        # ── Tooltips (hover text) ──
        "Open a SAP2000 / ETABS model": "打开 SAP2000 / ETABS 模型",
        "Open the example models and validated benchmarks (build_model + mesh)": "打开示例模型及已验证基准 (build_model + mesh)",
        "Open an NPZ/HDF5 results archive and add a view per load case": "打开 NPZ/HDF5 结果文件并为每个荷载工况新增视图",
        "Reset the camera, show all hidden elements, and forget this model's saved view state": "重置相机、显示所有隐藏单元，并清除此模型已保存的视图状态",
        "Hide the dock panels to maximise the 3-D viewport; toggle to restore them": "隐藏停靠面板以最大化 3-D 视口；再次切换以还原",
        "Show toolbar buttons as language-specific text labels instead of icons": "以语言文本标签显示工具栏按钮，而非图标",
        "Show the active viewport full-size (single) or a 2×2 grid of four (quad)": "以全尺寸显示活动视口（单一）或 2×2 四格（四分）",
        "Isometric view": "等轴测视图",
        "Look down the Z axis": "沿 Z 轴向下看",
        "Look along the Y axis": "沿 Y 轴看",
        "Look along the X axis": "沿 X 轴看",
        "Advance the active viewport to the next orientation (iso → front → top → side)": "将活动视口切换到下一方向 (等轴测 → 前 → 上 → 侧)",
        "Open the modeling guidance for choosing elements and hinges": "打开选择单元与铰的建模指南",
        "Open the register of validated benchmark studies": "打开已验证基准研究登记表",
        "Open the LLM / AI assistant guide": "打开 LLM / AI 助手指南",
        "Open the project repository on GitHub": "打开 GitHub 上的项目仓库",
        "Copy a plain-text snapshot (model, selection, recipe, views) to the clipboard": "将纯文本快照（模型、选择、配方、视图）复制到剪贴板",
        "Write the meshed model to a JSON, NPZ or HDF5 file": "将已划分网格的模型写入 JSON、NPZ 或 HDF5 文件",
        "Write the displayed result to an NPZ archive": "将显示的结果写入 NPZ 文件",
        "Write the model, recipe, results and figures to a project directory": "将模型、配方、结果与图写入项目目录",
        "Reload a saved project (.zip archive) without re-running analyses": "重新加载已保存的项目 (.zip)，无需重跑分析",
        "Write the loaded SAP2000 model to a .s2k text export": "将加载的 SAP2000 模型导出为 .s2k 文本文件",
        "Save the current viewport to a PNG image": "将当前视口保存为 PNG 图像",
        "Copy the current selection to the clipboard as a selection expression": "将当前选择以选择表达式复制到剪贴板",
        "Copy the current view and narrow it with a selection expression": "复制当前视图并以选择表达式缩小范围",
        "Change the selection expression of a derived view": "更改派生视图的选择表达式",
        "Show or hide node markers": "显示或隐藏节点标记",
        "Show or hide area elements": "显示或隐藏面积单元",
        "Show or hide frame elements": "显示或隐藏框架单元",
        "Show or hide link (connection / isolator / damper) elements": "显示或隐藏连接单元（连接 / 隔震 / 阻尼）",
        "Show or hide soil/foundation support springs": "显示或隐藏土壤/基础支承弹簧",
        "Draw each frame as an extruded solid (its cross-section swept along the member) instead of a thin line": "以挤出实体（沿构件扫掠其截面）绘制各框架，而非细线",
        "Show or hide support symbols at restrained nodes": "显示或隐藏受约束节点处的支承符号",
        "Show or hide applied-load glyphs (flags for line loads, arrows for point loads, arrows/flags for area loads)": "显示或隐藏施加荷载图示（线荷载为旗标、点荷载为箭头、面积荷载为箭头/旗标）",
        "Colour each area element by its shell-face pressure (with a scale bar)": "按壳面压力为各面积单元着色（含比例尺）",
        "Annotate each applied-load glyph with its magnitude and unit": "为各施加荷载图示标注大小与单位",
        "Toggle the active load case's member end forces": "切换活动荷载工况的构件端力",
        "Drop the selection highlight": "移除选择高亮",
        "Hide the selected elements": "隐藏所选单元",
        "Hide everything but the selected elements": "隐藏除所选单元外的全部",
        "Restore every hidden element": "还原所有隐藏单元",
        "Draw the line skeleton only — no overlays": "仅绘制线骨架 — 无叠加",
        "Draw each frame as an extruded solid": "以挤出实体绘制各框架",
        "Draw the applied-load glyphs": "绘制施加荷载图示",
        "Draw the member end-force flag diagram": "绘制构件端力旗标图",
        "Colour areas by their stress/force resultants": "按应力/力合力为面积着色",
        "Draw the deformed shape": "绘制变形形状",
        "Animate the deformed shape": "动画显示变形形状",
        "Preprocess: split frames at joints and mesh areas (runs on a worker)": "预处理：在节点处分割框架并划分面积网格（在工作线程执行）",
        "Save the current selection under a name (shown in the tree's Selections group)": "以名称保存当前选择（显示在树的「选择」组）",
        "Add, edit or delete the external load-combination set (listed in the load-source dropdown)": "新增、编辑或删除外加荷载组合集（列于荷载来源下拉列表）",
        "Load an external load-combination set from JSON": "从 JSON 加载外加荷载组合集",
        "Save the external load-combination set to JSON": "将外加荷载组合集保存为 JSON",
        "Run the recipe's steps in order, on a worker": "在工作线程按顺序执行配方步骤",
        "Empty the Recipe panel": "清空配方面板",
        "Read a recipe from a JSON file and show it in the panel": "从 JSON 文件读取配方并显示在面板",
        "Write the Recipe panel's steps to a JSON file": "将配方面板的步骤写入 JSON 文件",
        "Write the recipe as a runnable Python script": "将配方写为可执行的 Python 脚本",
        "Compile a command string into a recipe step (verb + KEY=VALUE clauses)": "将命令字符串编译为配方步骤（动词 + 键=值子句）",
        "Import a recipe's RECIPE = {...} literal from a Python script": "从 Python 脚本导入配方的 RECIPE = {...} 字面量",
        "Solve the model's linear static cases or combinations (needs a preprocessed model)": "求解模型的线性静力工况或组合（需预处理模型）",
        "Solve the eigenvalue (modal) problem against the preprocessed model": "对预处理模型求解特征值（模态）问题",
        "CQC response-spectrum combination for one direction": "单方向的 CQC 反应谱组合",
        "Nonlinear static (pushover) analysis with CSM evaluation": "含 CSM 评估的非线性静力（推覆）分析",
        "Nonlinear dynamic analysis of a ground-motion record (time history)": "地震动记录的非线性动力分析（时程）",
        "Incremental dynamic analysis — collapse intensity over a record ladder": "增量动力分析 — 记录阶梯上的倒塌强度",
        "Pick the modal → spectrum → pushover → time-history chain in one guided dialog": "在单个引导对话框中选择 模态 → 反应谱 → 推覆 → 时程 链",
        "Generate or import response spectra and ground-motion records (for a response-spectrum analysis)": "生成或导入反应谱与地震动记录（供反应谱分析）",
        "Stop the running analysis at its next case boundary": "在下一个工况边界停止运行中的分析",
        "Draw the active load case's deformed shape, amplified by the scale": "按比例放大绘制活动荷载工况的变形形状",
        "Draw the active load case's member end forces, in the chosen component": "以所选分量绘制活动荷载工况的构件端力",
        "Draw the active load case's area stress/force resultants, in the chosen component": "以所选分量绘制活动荷载工况的面积应力/力合力",
        "Oscillate the active view's deformed shape (a mode shape, a static or RS field)": "振荡活动视图的变形形状（模态形状、静力或 RS 场）",
        "Remove the deformed shape and force diagrams from the viewport": "从视口移除变形形状与力图",
        "Show or hide node markers, frames, shells and restraints": "显示或隐藏节点标记、框架、壳与支承",
        "Display settings: scales, quantities, load source, styles": "显示设置：比例、量、荷载来源、样式",
    },
}

# ── Clause display catalog ──
# A clause *key* is a language-independent identifier (``"GB50010:6.2.10"``)
# that must never be machine-translated; only its *display* — a code id +
# section number, usually identical across languages — is rendered here.
CLAUSE_DISPLAYS: dict[str, dict[str, str]] = {
    "GB50010:6.2": {"en": "GB 50010 §6.2"},
    "GB50010:6.2.10": {"en": "GB 50010 §6.2.10"},
    "GB50010:6.2.15": {"en": "GB 50010 §6.2.15"},
    "GB50010:6.3.4": {"en": "GB 50010 §6.3.4"},
    "ASCE41:10.8": {"en": "ASCE 41-17 §10.8"},
    "AISC360:E3": {"en": "AISC 360-16 §E3"},
    "AISC360:F2": {"en": "AISC 360-16 §F2"},
    "AISC360:H1.1": {"en": "AISC 360-16 §H1.1"},
}


def get_language() -> str:
    """Return the current interface language (default ``"en"``)."""
    return _state["language"]


def set_language(language: str) -> None:
    """Set the current interface language.

    No validation: an unknown language simply renders English via
    :func:`translate`'s fallback.
    """
    _state["language"] = language or DEFAULT_LANGUAGE


def is_rtl(language: Optional[str] = None) -> bool:
    """Whether *language* (or the current language) runs right-to-left.

    Args:
        language: Language code to test; defaults to the current language.

    Returns:
        ``True`` for an RTL script (Arabic, Hebrew, …), else ``False``.
    """
    lang = language or _state["language"]
    return lang in RTL_LANGUAGES


def translate(msgid: str, language: Optional[str] = None) -> str:
    """Return *msgid* in *language* (or the current language), else *msgid*.

    English is the msgid, so an untranslated string falls back to English
    verbatim — a missing translation is never an error.

    Args:
        msgid: English source string (the lookup key).
        language: Target language code (defaults to the current language).

    Returns:
        The translated string, or *msgid* unchanged when untranslated.
    """
    lang = language or _state["language"]
    if lang == DEFAULT_LANGUAGE:
        return msgid
    return CATALOGS.get(lang, {}).get(msgid, msgid)


def clause_display(clause_key: str, language: Optional[str] = None) -> str:
    """Return the localized display of a clause *key*, else the key itself.

    The *key* is a stable, language-independent identifier
    (``"GB50010:6.2.10"``); the display is a code id + section number that is
    usually identical across languages but can carry regional wording.  Unknown
    keys render as-is, so a machine translation is never silently substituted
    for a citation.

    Args:
        clause_key: Language-independent clause identifier.
        language: Target language code (defaults to the current language).

    Returns:
        The localized display, or *clause_key* unchanged when unknown.
    """
    lang = language or _state["language"]
    displays = CLAUSE_DISPLAYS.get(clause_key)
    if displays is None:
        return clause_key
    return displays.get(lang, displays.get("en", clause_key))


def set_language_from_config(config: Optional[dict] = None) -> str:
    """Apply a language from a config dict; return the language in effect.

    Accepts the flat ``{"language": "es"}`` or the report-scoped nesting
    ``{"display": {"language": "es"}}``.  A missing/empty value leaves the
    current language unchanged.

    Args:
        config: Optional config dict.

    Returns:
        The language now in effect.
    """
    if not config:
        return _state["language"]
    lang = config.get("language")
    if lang is None and isinstance(config.get("display"), dict):
        lang = config["display"].get("language")
    if lang:
        set_language(str(lang))
    return _state["language"]


# gettext / Qt-style short alias.
tr = translate

__all__ = [
    "CATALOGS",
    "CLAUSE_DISPLAYS",
    "DEFAULT_LANGUAGE",
    "LANGUAGES",
    "RTL_LANGUAGES",
    "clause_display",
    "get_language",
    "is_rtl",
    "set_language",
    "set_language_from_config",
    "tr",
    "translate",
]
