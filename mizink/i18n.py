"""Tiny translation catalogue for the GUI (Spanish default, English ready).

Only the GUI is localized: the CLI keeps its ASCII English messages because they
are also consumed by scripts and tests. tr() never raises on an unknown key (it
falls back to the default language and then to the key itself), so a missing
translation can never crash a print.

Add a string to BOTH catalogues; tests/test_i18n.py fails when the languages
drift apart or when a placeholder is not identical in both.
"""

from __future__ import annotations

DEFAULT = "es"

# code -> label shown in the language selector
LANGUAGES = {"es": "Español", "en": "English"}

_CATALOG: dict[str, dict[str, str]] = {
    "es": {
        # -- shell -------------------------------------------------------
        "app_title": "mizink — imprimir fotos",
        "sidebar_subtitle": "Xiaomi photo printer",
        "nav_print": "Imprimir",
        "nav_about": "Acerca de",
        "sidebar_model": (
            "Modelo XMKDDYJ01HT\nhannto.printer.basil\nSPP por COM"
        ),
        "dark_mode": "Modo oscuro",
        "language": "Idioma",
        "no_photos": "(ninguna foto)",
        "log_box": "Registro",
        # -- page: imprimir ---------------------------------------------
        "print_title": "Imprimir fotos",
        "print_intro": (
            "Elige las fotos, revisa la vista previa y confirma que hay papel. "
            "La impresora imprime una por una; si se queda sin papel, el trabajo se corta."
        ),
        "banner_no_paper": (
            "No quedan hojas en bandeja. "
            "Carga un sobre nuevo para seguir imprimiendo."
        ),
        "banner_need": (
            "Faltan {necesarias} hojas por imprimir{detalle} y quedan {restantes}. "
            "¿Quieres ajustar las fotos cargadas?"
        ),
        "banner_detail": " ({fotos} fotos × {copias} copias)",
        "btn_adjust": "Ajustar",
        "btn_new_pack": "Nuevo sobre…",
        "photos_box": "Fotos",
        "btn_add_photos": "Agregar fotos…",
        "btn_remove": "Quitar",
        "btn_clear": "Vaciar",
        "options_box": "Opciones",
        "fit_label": "Ajuste:",
        "copies_label": "Copias:",
        "paper_confirm": "Confirmo que hay papel cargado",
        "btn_adjust_paper": "Ajustar…",
        "paper_off": "Contador de papel apagado. «Nuevo sobre…» para activarlo.",
        "paper_left": "Quedan {restantes} usos en bandeja (sobre de {total}).",
        "btn_print": "Imprimir",
        "btn_refresh": "Actualizar estado",
        "btn_cancel": "Cancelar cola",
        "estado_inicial": (
            "Sin consultar. La bandeja vacía solo se detecta cuando la impresora "
            "intenta alimentar papel."
        ),
        "preview_box": "Vista previa",
        "preview_none": "(sin foto)",
        "preview_hint": (
            "La vista previa muestra el encuadre final 1040×1560. "
            "«cover» recorta los bordes; «contain» agrega franjas."
        ),
        "preview_open_error": "(no se pudo abrir)",
        "preview_prepare_error": "(no se pudo preparar)",
        "preview_info": "{nombre}  ·  {ancho}×{alto} px  →  1040×1560 ({ajuste})",
        "preview_info_short": "{nombre}  ·  {ajuste}",
        # -- keepalive ---------------------------------------------------
        "ka_box": "Mantener despierta (keepalive)",
        "ka_check": "Activar keepalive",
        "ka_warning": (
            "Advertencia: consume batería. Envía «retime» cada {intervalo} s para "
            "impedir el apagado automático (~10 min); con la impresora a batería "
            "se descargará mucho más rápido."
        ),
        "ka_connecting": "Keepalive: conectando…",
        "ka_active": "Keepalive activo · batería {bateria} · error {error}",
        "ka_stopped": "Keepalive apagado.",
        "ka_error": "Keepalive: {error}",
        "ka_started_log": "Keepalive activado (cada {intervalo} s). Consume batería.",
        "ka_stopped_log": "Keepalive desactivado.",
        "ka_pausing": "Pausando keepalive para usar el puerto…",
        "ka_pause_title": "Keepalive",
        "ka_pause_timeout": (
            "El keepalive no soltó el puerto COM a tiempo. Desactívalo e inténtalo de nuevo."
        ),
        # -- page: acerca ------------------------------------------------
        "about_title": "Acerca de mizink",
        "about_intro": (
            "GUI local para imprimir fotos en la Xiaomi Mi Portable Photo Printer "
            "(XMKDDYJ01HT, hannto.printer.basil) sin la app Mi Home. Usa el mismo "
            "transporte Bluetooth SPP por COM que el CLI."
        ),
        "about_printer_box": "Impresora",
        "about_model": "Modelo",
        "about_model_value": "XMKDDYJ01HT (ZINK 2×3 pulgadas)",
        "about_miot": "MIoT",
        "about_transport": "Transporte",
        "about_transport_value": "Bluetooth Classic, SPP sobre el COM saliente",
        "about_not_configured": "(sin configurar)",
        "about_config_box": "Configuración",
        "about_config_text": (
            "Archivo: {ruta}\n"
            "El token no se muestra ni se registra. Si falta o es inválido, usa "
            "«Actualizar estado» para ver el error."
        ),
        "btn_open_config": "Abrir carpeta de configuración",
        "about_project_box": "Proyecto",
        "about_project_text": (
            "Este fork agrega el transporte Windows/Linux y esta GUI sobre "
            "fliptheweb/mi-portable-photo-printer (MIT).\n"
            "Fork: {fork}\nUpstream: {upstream}"
        ),
        "btn_fork_github": "GitHub del fork",
        "btn_upstream": "Upstream",
        "about_licenses_box": "Licencias",
        "about_licenses_text": (
            "mizink y este fork: MIT (Copyright (c) 2026 mizink contributors; "
            "cambios del fork, Copyright (c) 2026 STAirye).\n"
            "Dependencias: pyserial BSD-3, Pillow MIT-CMU, customtkinter MIT, "
            "darkdetect BSD-3, Python PSF, Tcl/Tk BSD-style; PyInstaller "
            "GPL-2.0+exception (solo build)."
        ),
        "btn_third_party": "Terceros",
        "about_paper_box": "Papel y errores",
        "about_paper_text": (
            "No hay contador de hojas: la impresora solo avisa cuando un trabajo "
            "intenta alimentar y no encuentra papel (error -7101 en esta unidad; "
            "-7103/-7105 en la familia Pro). El CLI y esta GUI cortan el trabajo y "
            "muestran el código en vez de esperar a que venza el tiempo de espera.\n"
            "Si el paquete es nuevo, la primera pasada puede ser la ZINK Smart Sheet "
            "de calibración; la maneja el firmware, no la app."
        ),
        "license_read_error": "No pude leer {nombre}: {error}",
        # -- dialogs / messages -----------------------------------------
        "config_dialog": "Configuración",
        "config_unreadable": "No pude leer la configuración:\n{error}",
        "config_env_path": "ruta configurada por MIZINK_CONFIG",
        "choose_photos": "Elegir fotos",
        "photos_added": "Agregadas {n} foto(s).",
        "filter_images": "Imágenes",
        "filter_all": "Todos",
        "new_pack_title": "Nuevo sobre",
        "new_pack_question": "¿Cuántas hojas trae el sobre?",
        "pending_job_title": "Trabajo pendiente",
        "pending_job_question": (
            "El trabajo que quedó cortado puede salir solo al recargar papel.\n"
            "¿Descontar {n} hoja(s)?"
        ),
        "adjust_paper_title": "Ajustar papel",
        "adjust_paper_question": "¿Cuántas hojas quedan en la bandeja?",
        "adjust_photos_title": "Ajustar fotos",
        "adjust_photos_none_fit": (
            "Con {copias} copia(s) no entra ninguna foto en {restantes} hojas. "
            "Baja las copias o carga un sobre nuevo."
        ),
        "adjust_photos_confirm": (
            "¿Quitar las últimas {sobrantes} foto(s) para que entren en "
            "{restantes} hojas con {copias} copia(s)?"
        ),
        "adjust_photos_done": "Se quitaron {n} foto(s) para ajustar al papel.",
        # -- status ------------------------------------------------------
        "status_checking": "Consultando estado…",
        "status_prefix": "Impresora: {estado}",
        "status_text": "{categoria}/{subcategoria} · batería {bateria} · error {error}",
        "battery_unknown": "desconocida",
        "status_error": "Error: {error}",
        "status_error_title": "No pude consultar la impresora",
        "startup_title": "Sin respuesta",
        "startup_hint": (
            "La impresora no respondió en {segundos} segundos.\n\n"
            "Acuérdate de encenderla: si está apagada no puede contestar. "
            "Cuando esté encendida, pulsa «Actualizar estado».\n\n"
            "Si ya está encendida, cierra la app del teléfono o lo que sea "
            "que pueda tener ocupado el Bluetooth."
        ),
        "startup_hint_status": "Sin respuesta de la impresora. ¿Está encendida?",
        "startup_hint_log": (
            "Sin respuesta en {segundos} s: revisa que la impresora esté encendida."
        ),
        # -- print lifecycle --------------------------------------------
        "no_photos_title": "Sin fotos",
        "no_photos_message": "Agrega al menos una foto.",
        "paper_title": "Papel",
        "paper_gate_message": (
            "Marca «Confirmo que hay papel cargado» antes de imprimir."
        ),
        "connecting": "Conectando…",
        "print_start": "Imprimiendo {n} foto(s) · ajuste={ajuste} · copias={copias}",
        "sending": "Enviando {actual}/{total}",
        "printed_row": "  [{indice}/{total}] impresa; quedan {restantes} usos.",
        "event_log": "evento: {metodo}",
        "cancel_after_current": "Cancelando después de la foto actual…",
        "cancel_requested": (
            "Cancelación solicitada: se detiene al terminar la foto actual "
            "(la impresora ya tiene ese trabajo)."
        ),
        "cancelled_status": "Cola cancelada. Se imprimieron {x} de {y} foto(s).",
        "cancelled_log": "Cola cancelada; job_id(s)={jobs}",
        "done_title": "Listo",
        "printed_summary": "Impreso {x} de {y} foto(s).",
        "done_log": "OK job_id(s)={jobs}",
        "done_message": "Impreso {x} de {y} foto(s).\njob_id(s): {jobs}",
        "done_clear_question": "Se imprimieron todas. ¿Quieres borrar la cola?",
        "done_cleared": "Cola borrada.",
        "trimmed_printed": "Se quitaron {n} foto(s) ya impresas de la cola.",
        "no_paper_log": (
            "  (sin papel: el trabajo puede reanudarse al recargar; después ajusta "
            "el contador con «Ajustar…»)"
        ),
        "print_error_title": "Error al imprimir",
        "closing_title": "Impresión en curso",
        "closing_question": "¿Cerrar igual? El trabajo puede quedar a medias.",
        "single_instance_message": (
            "Ya hay una ventana de mizink abierta.\n\n"
            "El puerto serie de la impresora solo admite una conexión a la vez. "
            "Cierra la otra ventana (o termina mizink-gui.exe desde el "
            "Administrador de tareas) y vuelve a abrir esta."
        ),
    },
    "en": {
        # -- shell -------------------------------------------------------
        "app_title": "mizink — print photos",
        "sidebar_subtitle": "Xiaomi photo printer",
        "nav_print": "Print",
        "nav_about": "About",
        "sidebar_model": (
            "Model XMKDDYJ01HT\nhannto.printer.basil\nSPP over COM"
        ),
        "dark_mode": "Dark mode",
        "language": "Language",
        "no_photos": "(no photos)",
        "log_box": "Log",
        # -- page: imprimir ---------------------------------------------
        "print_title": "Print photos",
        "print_intro": (
            "Pick the photos, check the preview and confirm paper is loaded. "
            "The printer prints one at a time; if it runs out of paper, the job stops."
        ),
        "banner_no_paper": (
            "No sheets left in the tray. Load a new pack to keep printing."
        ),
        "banner_need": (
            "{necesarias} sheets still to print{detalle} and {restantes} left. "
            "Do you want to trim the loaded photos?"
        ),
        "banner_detail": " ({fotos} photos × {copias} copies)",
        "btn_adjust": "Adjust",
        "btn_new_pack": "New pack…",
        "photos_box": "Photos",
        "btn_add_photos": "Add photos…",
        "btn_remove": "Remove",
        "btn_clear": "Clear",
        "options_box": "Options",
        "fit_label": "Fit:",
        "copies_label": "Copies:",
        "paper_confirm": "I confirm paper is loaded",
        "btn_adjust_paper": "Adjust…",
        "paper_off": "Paper counter off. Use “New pack…” to turn it on.",
        "paper_left": "{restantes} uses left in the tray (pack of {total}).",
        "btn_print": "Print",
        "btn_refresh": "Refresh status",
        "btn_cancel": "Cancel queue",
        "estado_inicial": (
            "Not checked yet. An empty tray is only detected when the printer "
            "tries to feed paper."
        ),
        "preview_box": "Preview",
        "preview_none": "(no photo)",
        "preview_hint": (
            "The preview shows the final 1040×1560 framing. "
            "“cover” crops the edges; “contain” adds bars."
        ),
        "preview_open_error": "(could not open)",
        "preview_prepare_error": "(could not prepare)",
        "preview_info": "{nombre}  ·  {ancho}×{alto} px  →  1040×1560 ({ajuste})",
        "preview_info_short": "{nombre}  ·  {ajuste}",
        # -- keepalive ---------------------------------------------------
        "ka_box": "Keep awake (keepalive)",
        "ka_check": "Enable keepalive",
        "ka_warning": (
            "Warning: it drains the battery. It sends “retime” every {intervalo} s "
            "to defeat the ~10 min auto-off; on battery the printer will run down "
            "much faster."
        ),
        "ka_connecting": "Keepalive: connecting…",
        "ka_active": "Keepalive active · battery {bateria} · error {error}",
        "ka_stopped": "Keepalive off.",
        "ka_error": "Keepalive: {error}",
        "ka_started_log": "Keepalive on (every {intervalo} s). This drains the battery.",
        "ka_stopped_log": "Keepalive off.",
        "ka_pausing": "Pausing keepalive to use the port…",
        "ka_pause_title": "Keepalive",
        "ka_pause_timeout": (
            "Keepalive did not release the COM port in time. Turn it off and try again."
        ),
        # -- page: acerca ------------------------------------------------
        "about_title": "About mizink",
        "about_intro": (
            "Local GUI for printing photos on the Xiaomi Mi Portable Photo Printer "
            "(XMKDDYJ01HT, hannto.printer.basil) without the Mi Home app. It uses "
            "the same Bluetooth SPP-over-COM transport as the CLI."
        ),
        "about_printer_box": "Printer",
        "about_model": "Model",
        "about_model_value": "XMKDDYJ01HT (ZINK 2×3 inches)",
        "about_miot": "MIoT",
        "about_transport": "Transport",
        "about_transport_value": "Bluetooth Classic, SPP over the outgoing COM port",
        "about_not_configured": "(not configured)",
        "about_config_box": "Configuration",
        "about_config_text": (
            "File: {ruta}\n"
            "The token is never shown or logged. If it is missing or invalid, use "
            "“Refresh status” to see the error."
        ),
        "btn_open_config": "Open config folder",
        "about_project_box": "Project",
        "about_project_text": (
            "This fork adds the Windows/Linux transport and this GUI on top of "
            "fliptheweb/mi-portable-photo-printer (MIT).\n"
            "Fork: {fork}\nUpstream: {upstream}"
        ),
        "btn_fork_github": "Fork on GitHub",
        "btn_upstream": "Upstream",
        "about_licenses_box": "Licenses",
        "about_licenses_text": (
            "mizink and this fork: MIT (Copyright (c) 2026 mizink contributors; "
            "fork changes, Copyright (c) 2026 STAirye).\n"
            "Dependencies: pyserial BSD-3, Pillow MIT-CMU, customtkinter MIT, "
            "darkdetect BSD-3, Python PSF, Tcl/Tk BSD-style; PyInstaller "
            "GPL-2.0+exception (build only)."
        ),
        "btn_third_party": "Third party",
        "about_paper_box": "Paper and errors",
        "about_paper_text": (
            "There is no sheet counter: the printer only warns when a job tries to "
            "feed paper and finds none (error -7101 on this unit; -7103/-7105 on "
            "the Pro family). The CLI and this GUI abort the job and show the code "
            "instead of waiting for the timeout.\n"
            "On a new pack the first pass may be the ZINK Smart Sheet; the "
            "firmware handles it, not the app."
        ),
        "license_read_error": "Could not read {nombre}: {error}",
        # -- dialogs / messages -----------------------------------------
        "config_dialog": "Configuration",
        "config_unreadable": "Could not read the configuration:\n{error}",
        "config_env_path": "path set by MIZINK_CONFIG",
        "choose_photos": "Choose photos",
        "photos_added": "Added {n} photo(s).",
        "filter_images": "Images",
        "filter_all": "All files",
        "new_pack_title": "New pack",
        "new_pack_question": "How many sheets does the pack have?",
        "pending_job_title": "Pending job",
        "pending_job_question": (
            "The cut-off job may resume by itself when paper is reloaded.\n"
            "Deduct {n} sheet(s)?"
        ),
        "adjust_paper_title": "Adjust paper",
        "adjust_paper_question": "How many sheets are left in the tray?",
        "adjust_photos_title": "Adjust photos",
        "adjust_photos_none_fit": (
            "With {copias} copy/copies no photo fits in {restantes} sheets. "
            "Lower the copies or load a new pack."
        ),
        "adjust_photos_confirm": (
            "Remove the last {sobrantes} photo(s) so they fit in {restantes} "
            "sheets with {copias} copy/copies?"
        ),
        "adjust_photos_done": "Removed {n} photo(s) to fit the paper.",
        # -- status ------------------------------------------------------
        "status_checking": "Checking status…",
        "status_prefix": "Printer: {estado}",
        "status_text": "{categoria}/{subcategoria} · battery {bateria} · error {error}",
        "battery_unknown": "unknown",
        "status_error": "Error: {error}",
        "status_error_title": "Could not query the printer",
        "startup_title": "No response",
        "startup_hint": (
            "The printer did not answer within {segundos} seconds.\n\n"
            "Remember to turn it on: it cannot answer while it is off. Once "
            "it is on, press “Refresh status”.\n\n"
            "If it is already on, close the phone app or anything else that "
            "may be holding the Bluetooth link."
        ),
        "startup_hint_status": "No answer from the printer. Is it turned on?",
        "startup_hint_log": (
            "No answer within {segundos} s: check that the printer is turned on."
        ),
        # -- print lifecycle --------------------------------------------
        "no_photos_title": "No photos",
        "no_photos_message": "Add at least one photo.",
        "paper_title": "Paper",
        "paper_gate_message": (
            "Tick “I confirm paper is loaded” before printing."
        ),
        "connecting": "Connecting…",
        "print_start": "Printing {n} photo(s) · fit={ajuste} · copies={copias}",
        "sending": "Sending {actual}/{total}",
        "printed_row": "  [{indice}/{total}] printed; {restantes} uses left.",
        "event_log": "event: {metodo}",
        "cancel_after_current": "Cancelling after the current photo…",
        "cancel_requested": (
            "Cancellation requested: it stops when the current photo finishes "
            "(the printer already has that job)."
        ),
        "cancelled_status": "Queue cancelled. Printed {x} of {y} photo(s).",
        "cancelled_log": "Queue cancelled; job_id(s)={jobs}",
        "done_title": "Done",
        "printed_summary": "Printed {x} of {y} photo(s).",
        "done_log": "OK job_id(s)={jobs}",
        "done_message": "Printed {x} of {y} photo(s).\njob_id(s): {jobs}",
        "done_clear_question": "All photos were printed. Do you want to clear the queue?",
        "done_cleared": "Queue cleared.",
        "trimmed_printed": "Removed {n} already-printed photo(s) from the queue.",
        "no_paper_log": (
            "  (no paper: the job may resume when paper is reloaded; then adjust "
            "the counter with “Adjust…”.)"
        ),
        "print_error_title": "Print error",
        "closing_title": "Print running",
        "closing_question": "Close anyway? The job may be left half done.",
        "single_instance_message": (
            "A mizink window is already open.\n\n"
            "The printer's serial port only accepts one connection at a time. "
            "Close the other window (or end mizink-gui.exe from Task Manager) "
            "and open this one again."
        ),
    },
}

_language = DEFAULT


def set_language(code: str | None) -> str:
    """Switch the UI language; unknown codes keep the default."""
    global _language
    _language = code if code in _CATALOG else DEFAULT
    return _language


def get_language() -> str:
    return _language


def language_label(code: str | None = None) -> str:
    code = code or _language
    return LANGUAGES.get(code, LANGUAGES[DEFAULT])


def language_from_label(label: str) -> str:
    for code, name in LANGUAGES.items():
        if name == label:
            return code
    return _language


def tr(key: str, **kwargs) -> str:
    """Translate key into the current language and fill its placeholders."""
    texto = _CATALOG.get(_language, {}).get(key)
    if texto is None:
        texto = _CATALOG[DEFAULT].get(key, key)
    if kwargs:
        try:
            return texto.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return texto
    return texto
