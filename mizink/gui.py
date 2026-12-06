"""mizink GUI — pick photos, preview them and print over the existing transport.

The visual/structural pattern is adapted from autoREM 2.0 (`gui/app.py`,
`gui/widgets.py`, `gui/runner.py`): customtkinter shell with a sidebar, titulada
cards, `etiqueta_envolvente`, a log box and a queue + `after` poll so the worker
never touches Tk.

Run it with `mizink-gui` (after `pip install -e ".[gui]"`) or
`python -m mizink.gui`.
"""

from __future__ import annotations

import io
import json
import os
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

import customtkinter as ctk
from PIL import Image, ImageOps

from . import i18n
from .config import resolve_address, resolve_cipher, resolve_port
from .i18n import tr
from .image import prepare
from .printer import Printer, PrinterError
from .queue_math import (
    fotos_pendientes,
    hojas_consumidas,
    hojas_necesarias,
    recortar_impresas,
)

APP = "mizink"

# Same palette as autoREM 2.0 (gui/widgets.py): muted text, a slightly darker
# box than the page, and amber for warnings.
# Light-mode contrast on gray81/gray20: #4d4d4d and #7a4300 clear WCAG AA
# (the old #888888 on gray81 was too faint in the About page).
COLOR_AVISO = ("#7a4300", "#F0C070")
COLOR_ATENUADO = ("#4d4d4d", "#b0b0b0")
COLOR_CAJA = ("gray81", "gray20")
COLOR_TEXTO_TRANSPARENTE = ("gray10", "#DCE4EE")
COLOR_ERROR = ("#8C1D18", "#F2B8B4")
COLOR_OK = ("#0F4F45", "#8FD8C9")

_WRAP_INICIAL = 300
# The printer drops an idle link after ~15 s and auto-powers-off after ~10 min;
# only `retime` resets that off timer. 10 s stays away from both without spam.
KA_INTERVALO = 10.0
# How long the startup status query waits before reminding the user to turn the
# printer on (the usual reason a first contact goes unanswered).
STARTUP_TIMEOUT = 10.0
_CONFIG_PATH = Path(
    os.environ.get("MIZINK_CONFIG", Path.home() / ".config" / "mizink" / "config.json")
)
_PREFS_PATH = Path(
    os.environ.get("MIZINK_GUI_CONFIG", Path.home() / ".config" / "mizink" / "gui.json")
)
GITHUB_FORK = "https://github.com/STAirye/mi-portable-photo-printer"
GITHUB_UPSTREAM = "https://github.com/fliptheweb/mi-portable-photo-printer"
_PATRON_FOTOS = "*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff"


def _tipos_foto():
    """File-dialog filters in the current language (built lazily on purpose)."""
    return [
        (tr("filter_images"), _PATRON_FOTOS),
        (tr("filter_all"), "*.*"),
    ]


# -- widgets (adapted from autoREM gui/widgets.py) --------------------------
def etiqueta_envolvente(parent, text, **kwargs):
    """CTkLabel whose wraplength follows the parent width.

    Starts with a small wraplength so the label does not ask for its full text
    width first (the "trinquete" that makes a page rebuild itself ~100 times).
    """
    kwargs.setdefault("wraplength", _WRAP_INICIAL)
    lbl = ctk.CTkLabel(parent, text=text, justify="left", anchor="w", **kwargs)
    parent.bind(
        "<Configure>",
        lambda e: lbl.configure(
            wraplength=lbl._reverse_widget_scaling(max(e.width - 20, 50))
        ),
        add="+",
    )
    return lbl


def caja_titulada(parent, titulo):
    caja = ctk.CTkFrame(parent, fg_color=COLOR_CAJA)
    ctk.CTkLabel(
        caja, text=titulo, anchor="w", font=ctk.CTkFont(weight="bold")
    ).pack(fill="x", padx=8, pady=(6, 0))
    return caja


def separador(parent, pady=(12, 6)):
    ctk.CTkFrame(parent, height=1, fg_color=COLOR_ATENUADO).pack(fill="x", pady=pady)


def crear_log(parent, root, height=7, titulo=None):
    """Log box (CTkTextbox) with the same shape as autoREM's widgets.crear_log."""
    caja = ctk.CTkFrame(parent)
    ctk.CTkLabel(
        caja, text=titulo or tr("log_box"), anchor="w"
    ).pack(fill="x", padx=6, pady=(4, 0))
    txt = ctk.CTkTextbox(
        caja,
        height=height * 20,
        wrap="word",
        font=ctk.CTkFont(family="Consolas", size=12),
        state="disabled",
    )
    txt.pack(fill="both", expand=True, padx=6, pady=6)

    def log(msg=""):
        txt.configure(state="normal")
        txt.insert("end", str(msg) + "\n")
        txt.see("end")
        txt.configure(state="disabled")
        root.update_idletasks()

    def limpiar():
        txt.configure(state="normal")
        txt.delete("1.0", "end")
        txt.configure(state="disabled")

    return caja, log, limpiar


def _battery_pct(status: dict):
    return status.get("battery_pct")


def _battery_display(status: dict) -> str:
    """`87%` or the localized 'unknown' — never a status code as a percentage."""
    pct = _battery_pct(status)
    return f"{pct}%" if pct is not None else tr("battery_unknown")


def _repo_file(name: str):
    """A license file: from the frozen exe's `_MEIPASS`, or the packaged `mizink.licenses/`.

    The files are bundled as package data so a non-editable `pip install .` can
    still show them; the PyInstaller spec also drops them at `_MEIPASS` (F-26).
    """
    from importlib import resources

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass) / name
    return resources.files("mizink.licenses").joinpath(name)


def _config_display() -> str:
    """Do not print the Windows user name from the resolved config path."""
    if os.environ.get("MIZINK_CONFIG"):
        return tr("config_env_path")
    return "~/.config/mizink/config.json"


class ListaFotos(ctk.CTkFrame):
    """One clickable row per photo; the selected row drives the preview."""

    def __init__(self, parent, on_select):
        super().__init__(parent, fg_color="transparent")
        self.fotos: list[Path] = []
        self.sel: int | None = None
        self._on_select = on_select
        self._botones: list[ctk.CTkButton] = []
        self._render()

    # -- public API ------------------------------------------------------
    def agregar(self, rutas) -> int:
        existentes = {str(p).lower() for p in self.fotos}
        added = 0
        for ruta in rutas:
            p = Path(ruta)
            if str(p).lower() not in existentes:
                self.fotos.append(p)
                existentes.add(str(p).lower())
                added += 1
        if self.sel is None and self.fotos:
            self.sel = 0
        self._render()
        self._notificar()
        return added

    def quitar(self):
        if self.sel is None:
            return
        del self.fotos[self.sel]
        self.sel = min(self.sel, len(self.fotos) - 1) if self.fotos else None
        self._render()
        self._notificar()

    def vaciar(self):
        self.fotos.clear()
        self.sel = None
        self._render()
        self._notificar()

    def quitar_primeras(self, cantidad: int):
        """Drop the first `cantidad` photos (already printed); keep the rest."""
        self.fotos = recortar_impresas(self.fotos, cantidad)
        if not self.fotos:
            self.sel = None
        elif self.sel is not None:
            self.sel = min(self.sel, len(self.fotos) - 1)
        self._render()
        self._notificar()

    def recortar(self, cantidad: int):
        """Drop the last `cantidad` photos (used by the paper-count warning)."""
        if cantidad <= 0 or not self.fotos:
            return
        del self.fotos[-cantidad:]
        if not self.fotos:
            self.sel = None
        elif self.sel is not None:
            self.sel = min(self.sel, len(self.fotos) - 1)
        self._render()
        self._notificar()

    def seleccionar(self, indice):
        if not 0 <= indice < len(self.fotos):
            return
        self.sel = indice
        self._marcar()
        self._notificar()

    def restaurar(self, rutas, sel):
        """Replace the list in place; used when the page is rebuilt for i18n."""
        self.fotos = [Path(r) for r in rutas]
        if sel is not None and 0 <= sel < len(self.fotos):
            self.sel = sel
        else:
            self.sel = 0 if self.fotos else None
        self._render()
        self._notificar()

    # -- internals -------------------------------------------------------
    def _notificar(self):
        self._on_select(self.fotos[self.sel] if self.sel is not None else None)

    def _marcar(self):
        for i, boton in enumerate(self._botones):
            boton.configure(
                fg_color=("gray75", "gray25") if i == self.sel else "transparent"
            )

    def _render(self):
        for hijo in list(self.winfo_children()):
            hijo.destroy()
        self._botones = []
        if not self.fotos:
            ctk.CTkLabel(
                self, text=tr("no_photos"), text_color=COLOR_ATENUADO
            ).pack(anchor="w", padx=6, pady=4)
            return
        for i, ruta in enumerate(self.fotos):
            boton = ctk.CTkButton(
                self,
                text=f"{i + 1}. {ruta.name}",
                anchor="w",
                fg_color="transparent",
                text_color=COLOR_TEXTO_TRANSPARENTE,
                command=lambda i=i: self.seleccionar(i),
            )
            boton.pack(fill="x", padx=2, pady=1)
            self._botones.append(boton)
        self._marcar()


class App(ctk.CTk):
    def __init__(self, fotos=None):
        super().__init__()
        prefs = self._cargar_prefs()
        i18n.set_language(prefs.get("language"))
        self.title(tr("app_title"))
        self.geometry("1120x820")
        self.minsize(980, 700)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._paginas: dict[str, ctk.CTkFrame] = {}
        self._botones_sidebar: dict[str, ctk.CTkButton] = {}
        self._busy = False
        self._cerrando = False
        self._preview_img = None
        # A CTkLabel keeps the Tk image name of the last image. Passing
        # image=None clears it in Python but leaves the underlying Tk label
        # pointing at a name that is released with the old PhotoImage; a later
        # image then fails with `image "pyimageN" does not exist`. Always clear
        # to this 1x1 transparent CTkImage instead.
        self._preview_placeholder = ctk.CTkImage(
            light_image=Image.new("RGBA", (1, 1), (0, 0, 0, 0)),
            dark_image=Image.new("RGBA", (1, 1), (0, 0, 0, 0)),
            size=(1, 1),
        )
        self._foto_actual: Path | None = None
        self._foto_size: tuple[int, int] | None = None
        self._ultima_carpeta = str(Path.home() / "Pictures")
        self._cola: queue.Queue | None = None
        self.paper_total = self._pref_int(prefs.get("paper_total"))
        self.paper_remaining = self._pref_int(prefs.get("paper_remaining"))
        self._paper_pending = False
        self._paper_pending_sheets = 1
        self._banner_visible = False
        self._cancelar: threading.Event | None = None

        # Page/status/log state lives outside the widgets so a language change
        # can rebuild the pages without losing the queue, the counter or the log.
        self._pagina_actual = "imprimir"
        self._log_lineas: list[str] = []
        # A zero-arg callable, so a language change can rebuild the label text
        # (a stored literal would stay in the old language).
        self._estado_render = lambda: tr("estado_inicial")
        self._estado_texto = self._estado_render()
        self._estado_color = COLOR_ATENUADO
        self._restaurar_pendiente: dict | None = None
        self._reconstruir_pendiente = False
        self._impresas = 0
        self._total_cola = 0

        # Keepalive: one daemon thread for the app's lifetime, driven by events.
        # `_ka_activo` is the user's switch, `_ka_pausa` releases the COM port
        # while a status query or a print needs it.
        self._ka_activo = False
        self._ka_pausa = threading.Event()
        self._ka_cola: queue.Queue = queue.Queue()
        self._ka_hilo: threading.Thread | None = None
        self._ka_cfg: tuple | None = None
        self._ka_ultimo_error: str | None = None
        self._ka_render = lambda: tr("ka_stopped")
        self._ka_texto = self._ka_render()
        self._ka_color = COLOR_ATENUADO
        self._ka_poll_activo = False
        # Serializes COM ownership between the keepalive worker and a
        # print/status operation, so they never open the port at the same time.
        self._puerto_lock = threading.Lock()
        self._puerto_bloqueado = False

        self.protocol("WM_DELETE_WINDOW", self._al_cerrar)
        self._construir_sidebar()
        self.contenedor = ctk.CTkFrame(self, fg_color="transparent")
        self.contenedor.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        self.contenedor.grid_rowconfigure(0, weight=1)
        self.contenedor.grid_columnconfigure(0, weight=1)
        self.mostrar("imprimir")
        if fotos:
            self.lista.agregar(fotos)
            self._actualizar_boton()
            self._actualizar_banner_papel()
        # One status query at startup. A printer that is off is the usual reason
        # a first contact goes unanswered, so the timeout reminds the user.
        self.after(700, self._consultar_estado_inicial)

    # -- shell -----------------------------------------------------------
    def _construir_sidebar(self):
        barra = ctk.CTkFrame(self, width=220, corner_radius=0)
        barra.grid(row=0, column=0, sticky="nsw")
        barra.grid_propagate(False)
        self._barra = barra
        ctk.CTkLabel(
            barra, text=APP, font=ctk.CTkFont(size=24, weight="bold")
        ).pack(anchor="w", padx=10, pady=(4, 0))
        ctk.CTkLabel(
            barra, text=tr("sidebar_subtitle"), text_color=COLOR_ATENUADO
        ).pack(anchor="w", padx=10, pady=(0, 10))

        for pid, titulo in (
            ("imprimir", tr("nav_print")),
            ("acerca", tr("nav_about")),
        ):
            boton = ctk.CTkButton(
                barra,
                text=titulo,
                anchor="w",
                fg_color="transparent",
                text_color=COLOR_TEXTO_TRANSPARENTE,
                command=lambda pid=pid: self.mostrar(pid),
            )
            boton.pack(fill="x", padx=6, pady=1)
            self._botones_sidebar[pid] = boton

        separador(barra)
        ctk.CTkLabel(
            barra,
            text=tr("sidebar_model"),
            text_color=COLOR_ATENUADO,
            justify="left",
            anchor="w",
        ).pack(anchor="w", padx=10)

        switch = ctk.CTkSwitch(barra, text=tr("dark_mode"), command=self._alternar_tema)
        if ctk.get_appearance_mode() == "Dark":
            switch.select()
        switch.pack(anchor="w", padx=10, pady=(24, 6))

        ctk.CTkLabel(
            barra, text=tr("language"), text_color=COLOR_ATENUADO, anchor="w"
        ).pack(anchor="w", padx=10, pady=(6, 0))
        self.menu_idioma = ctk.CTkOptionMenu(
            barra,
            values=list(i18n.LANGUAGES.values()),
            width=150,
            command=self._cambiar_idioma,
        )
        self.menu_idioma.set(i18n.language_label())
        self.menu_idioma.pack(anchor="w", padx=10, pady=(2, 0))

    def _crear_pagina(self, pid):
        frame = ctk.CTkScrollableFrame(self.contenedor)
        if pid == "imprimir":
            self._construir_imprimir(frame)
        else:
            self._construir_acerca(frame)
        self._paginas[pid] = frame
        return frame

    def mostrar(self, pid):
        self._pagina_actual = pid
        if pid not in self._paginas:
            self._crear_pagina(pid)
        for key, frame in self._paginas.items():
            if key == pid:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_remove()
        for key, boton in self._botones_sidebar.items():
            boton.configure(
                fg_color=("gray75", "gray25") if key == pid else "transparent"
            )

    def _alternar_tema(self):
        nuevo = "dark" if ctk.get_appearance_mode() == "Light" else "light"
        ctk.set_appearance_mode(nuevo)

    # -- language / page rebuild -----------------------------------------
    def _cambiar_idioma(self, etiqueta):
        """Switch language and rebuild the shell, keeping the queue and counter."""
        codigo = i18n.language_from_label(etiqueta)
        if codigo == i18n.get_language():
            return
        i18n.set_language(codigo)
        self._guardar_prefs()
        # Rebuilding destroys the menu whose callback is still on the stack, so
        # let Tk unwind the dropdown first.
        if not self._reconstruir_pendiente:
            self._reconstruir_pendiente = True
            self.after_idle(self._reconstruir_idioma)

    def _reconstruir_idioma(self):
        self._reconstruir_pendiente = False
        if self._cerrando:
            return
        self._reconstruir()

    def _snapshot(self) -> dict:
        """Everything the pages need to come back after a rebuild."""
        if not hasattr(self, "lista"):
            # The print page is not built (the user is on About); keep whatever
            # the previous rebuild saved so a second language change is safe.
            datos = dict(self._restaurar_pendiente or {})
            datos["pagina"] = self._pagina_actual
            return datos
        return {
            "pagina": self._pagina_actual,
            "fotos": [str(p) for p in self.lista.fotos],
            "sel": self.lista.sel,
            "fit": self.menu_fit.get(),
            "copias": self.menu_copias.get(),
            "papel_confirmado": bool(self.var_papel.get()),
            "impresas": self._impresas,
            "progreso": self.barra.get(),
        }

    def _aplicar_snapshot(self, datos: dict):
        ajuste = datos.get("fit")
        self.menu_fit.set(
            ajuste if ajuste in ("cover", "contain", "stretch") else "contain"
        )
        self.menu_copias.set(str(datos.get("copias") or "1"))
        self.var_papel.set(bool(datos.get("papel_confirmado")))
        self._impresas = self._pref_int(datos.get("impresas"))
        self.lista.restaurar(datos.get("fotos") or [], datos.get("sel"))
        self.barra.set(float(datos.get("progreso") or 0.0))
        self._actualizar_boton()
        if self._cancelar is not None:
            # A language change mid-print must keep Cancelar usable; a status
            # query (also _busy) has nothing to cancel.
            self.btn_cancelar.configure(state="normal")
            self.btn_estado.configure(state="disabled")
        self._pintar_papel()
        self._actualizar_banner_papel()

    def _reconstruir(self):
        """Tear down the shell and rebuild it in the new language."""
        datos = self._snapshot()
        self._barra.destroy()
        self.contenedor.destroy()
        for nombre in (
            "banner_fotos", "lbl_banner", "btn_banner", "lista", "menu_fit",
            "menu_copias", "var_papel", "lbl_papel", "btn_imprimir",
            "btn_estado", "btn_cancelar", "barra", "lbl_estado", "lbl_prev",
            "lbl_prev_info", "_cuerpo", "lbl_keepalive", "var_keepalive",
            "chk_keepalive", "btn_agregar", "btn_quitar", "btn_vaciar",
            "menu_idioma",
        ):
            if hasattr(self, nombre):
                delattr(self, nombre)
        self._paginas.clear()
        self._botones_sidebar.clear()
        self._banner_visible = False
        self._preview_img = None
        self._foto_actual = None
        self._foto_size = None

        def log_sin_widget(msg=""):
            self._log_lineas.append(str(msg))

        self._log = log_sin_widget
        self.title(tr("app_title"))
        self._construir_sidebar()
        self.contenedor = ctk.CTkFrame(self, fg_color="transparent")
        self.contenedor.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        self.contenedor.grid_rowconfigure(0, weight=1)
        self.contenedor.grid_columnconfigure(0, weight=1)
        self._restaurar_pendiente = datos
        # Build both pages, not only the visible one: a print/keepalive
        # callback can arrive while About is showing and needs the print
        # widgets to exist.
        self._crear_pagina("imprimir")
        self._crear_pagina("acerca")
        self.mostrar(datos.get("pagina") or "imprimir")

    # -- status label (survives a rebuild) -------------------------------
    def _set_estado(self, texto: str, color=None):
        self._estado_render = lambda: texto
        self._estado_texto = texto
        if color is not None:
            self._estado_color = color
        lbl = getattr(self, "lbl_estado", None)
        if lbl is not None:
            lbl.configure(text=self._estado_texto, text_color=self._estado_color)

    def _set_estado_dinamico(self, render, color=None):
        """Like _set_estado, but rebuilds the text after a language change."""
        self._set_estado(render(), color)
        self._estado_render = render

    # -- page: imprimir --------------------------------------------------
    def _construir_imprimir(self, frame):
        ctk.CTkLabel(
            frame, text=tr("print_title"), font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(4, 2))
        etiqueta_envolvente(frame, tr("print_intro")).pack(fill="x", pady=(0, 10))

        # Non-blocking warning: more photos loaded than sheets left. Lives at
        # the top of the page so a long photo list cannot hide it.
        self.banner_fotos = ctk.CTkFrame(
            frame, fg_color=("#FCF0DA", "#33280F"), corner_radius=6
        )
        self.lbl_banner = etiqueta_envolvente(
            self.banner_fotos, "", text_color=COLOR_AVISO
        )
        self.lbl_banner.pack(side="left", fill="x", expand=True, padx=8, pady=6)
        self.btn_banner = ctk.CTkButton(
            self.banner_fotos,
            text=tr("btn_adjust"),
            width=110,
            command=self._ajustar_fotos_sobrantes,
        )
        self.btn_banner.pack(side="right", padx=8, pady=6)
        self.banner_fotos.pack_forget()
        self._banner_visible = False

        cuerpo = ctk.CTkFrame(frame, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True)
        self._cuerpo = cuerpo
        for col in (0, 1):
            cuerpo.grid_columnconfigure(col, weight=1, uniform="col")
        cuerpo.grid_rowconfigure(0, weight=1)

        izq = ctk.CTkFrame(cuerpo, fg_color="transparent")
        izq.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        der = ctk.CTkFrame(cuerpo, fg_color="transparent")
        der.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        der.grid_columnconfigure(0, weight=1)
        der.grid_rowconfigure(0, weight=3)
        der.grid_rowconfigure(1, weight=1)

        # Fotos
        caja_fotos = caja_titulada(izq, tr("photos_box"))
        caja_fotos.pack(fill="x", pady=(0, 8))
        fila = ctk.CTkFrame(caja_fotos, fg_color="transparent")
        fila.pack(fill="x", padx=8, pady=(6, 2))
        self.btn_agregar = ctk.CTkButton(
            fila, text=tr("btn_add_photos"), command=self._agregar
        )
        self.btn_agregar.pack(side="left")
        self.btn_quitar = ctk.CTkButton(
            fila,
            text=tr("btn_remove"),
            width=80,
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=self._quitar,
        )
        self.btn_quitar.pack(side="left", padx=4)
        self.btn_vaciar = ctk.CTkButton(
            fila,
            text=tr("btn_clear"),
            width=80,
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=self._vaciar,
        )
        self.btn_vaciar.pack(side="left")

        self.lista = ListaFotos(caja_fotos, self._al_seleccionar)
        self.lista.pack(fill="x", padx=8, pady=(2, 8))

        # Opciones
        caja_opciones = caja_titulada(izq, tr("options_box"))
        caja_opciones.pack(fill="x", pady=(0, 0))
        fila = ctk.CTkFrame(caja_opciones, fg_color="transparent")
        fila.pack(fill="x", padx=8, pady=(8, 4))
        ctk.CTkLabel(fila, text=tr("fit_label")).pack(side="left")
        self.menu_fit = ctk.CTkOptionMenu(
            fila,
            values=["cover", "contain", "stretch"],
            width=110,
            command=self._cambiar_fit,
        )
        prefs = self._cargar_prefs()
        self.menu_fit.set(
            prefs.get("fit")
            if prefs.get("fit") in ("cover", "contain", "stretch")
            else "contain"
        )
        self.menu_fit.pack(side="left", padx=(6, 18))
        ctk.CTkLabel(fila, text=tr("copies_label")).pack(side="left")
        self.menu_copias = ctk.CTkOptionMenu(
            fila,
            values=[str(i) for i in range(1, 10)],
            width=70,
            command=lambda _value: self._actualizar_banner_papel(),
        )
        self.menu_copias.set("1")
        self.menu_copias.pack(side="left", padx=(6, 0))

        self.var_papel = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            caja_opciones,
            text=tr("paper_confirm"),
            variable=self.var_papel,
            command=self._actualizar_boton,
            text_color=COLOR_AVISO,
        ).pack(anchor="w", padx=8, pady=(4, 4))

        fila_papel = ctk.CTkFrame(caja_opciones, fg_color="transparent")
        fila_papel.pack(fill="x", padx=8, pady=(0, 4))
        ctk.CTkButton(
            fila_papel, text=tr("btn_new_pack"), width=120, command=self._nuevo_sobre
        ).pack(side="left")
        ctk.CTkButton(
            fila_papel,
            text=tr("btn_adjust_paper"),
            width=80,
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=self._ajustar_papel,
        ).pack(side="left", padx=4)

        self.lbl_papel = etiqueta_envolvente(
            caja_opciones, "", text_color=COLOR_ATENUADO
        )
        self.lbl_papel.pack(fill="x", padx=8, pady=(0, 8))
        self._pintar_papel()
        self._actualizar_banner_papel()

        # Acciones
        acciones = ctk.CTkFrame(izq, fg_color="transparent")
        acciones.pack(fill="x", pady=(10, 0))
        self.btn_imprimir = ctk.CTkButton(
            acciones, text=tr("btn_print"), command=self._imprimir, state="disabled"
        )
        self.btn_imprimir.pack(side="left")
        self.btn_estado = ctk.CTkButton(
            acciones,
            text=tr("btn_refresh"),
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=self._consultar_estado,
        )
        self.btn_estado.pack(side="left", padx=(6, 0))

        self.btn_cancelar = ctk.CTkButton(
            izq,
            text=tr("btn_cancel"),
            width=110,
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_AVISO,
            state="disabled",
            command=self._cancelar_cola,
        )
        self.btn_cancelar.pack(anchor="w", pady=(6, 0))

        self.barra = ctk.CTkProgressBar(izq, height=10)
        self.barra.set(0)
        self.barra.pack(fill="x", pady=(10, 4))
        self._estado_texto = self._estado_render()
        self.lbl_estado = etiqueta_envolvente(
            izq, self._estado_texto, text_color=self._estado_color
        )
        self.lbl_estado.pack(fill="x")

        # Keepalive: opt-in, off by default. It holds the COM link and sends
        # "retime" so the printer does not auto-power-off; that costs battery.
        caja_ka = caja_titulada(izq, tr("ka_box"))
        caja_ka.pack(fill="x", pady=(10, 0))
        self.var_keepalive = ctk.BooleanVar(value=self._ka_activo)
        self.chk_keepalive = ctk.CTkCheckBox(
            caja_ka,
            text=tr("ka_check"),
            variable=self.var_keepalive,
            command=self._alternar_keepalive,
        )
        self.chk_keepalive.pack(anchor="w", padx=8, pady=(6, 2))
        etiqueta_envolvente(
            caja_ka,
            tr("ka_warning", intervalo=int(KA_INTERVALO)),
            text_color=COLOR_AVISO,
        ).pack(fill="x", padx=8, pady=(0, 2))
        self._ka_texto = self._ka_render()
        self.lbl_keepalive = etiqueta_envolvente(
            caja_ka, self._ka_texto, text_color=self._ka_color
        )
        self.lbl_keepalive.pack(fill="x", padx=8, pady=(0, 8))

        # Vista previa
        caja_prev = caja_titulada(der, tr("preview_box"))
        caja_prev.grid(row=0, column=0, sticky="nsew")
        self.lbl_prev = ctk.CTkLabel(
            caja_prev,
            text=tr("preview_none"),
            image=self._preview_placeholder,
            width=360,
            height=460,
        )
        self.lbl_prev.pack(fill="both", expand=True, padx=8, pady=(6, 2))
        self.lbl_prev_info = ctk.CTkLabel(
            caja_prev, text="", text_color=COLOR_ATENUADO, anchor="w"
        )
        self.lbl_prev_info.pack(fill="x", padx=8, pady=(0, 2))
        ctk.CTkLabel(
            caja_prev,
            text=tr("preview_hint"),
            text_color=COLOR_ATENUADO,
            anchor="w",
            justify="left",
            wraplength=360,
        ).pack(fill="x", padx=8, pady=(0, 6))

        # Registro
        caja_log, log_fn, _ = crear_log(der, self, height=6)
        caja_log.grid(row=1, column=0, sticky="nsew", pady=(8, 0))

        def log(msg=""):
            self._log_lineas.append(str(msg))
            log_fn(msg)

        self._log = log
        for linea in list(self._log_lineas):
            log_fn(linea)

        pendiente = getattr(self, "_restaurar_pendiente", None)
        if pendiente is not None:
            self._restaurar_pendiente = None
            self._aplicar_snapshot(pendiente)
        else:
            self._actualizar_boton()
            self._actualizar_banner_papel()

    # -- page: acerca ----------------------------------------------------
    def _construir_acerca(self, frame):
        ctk.CTkLabel(
            frame, text=tr("about_title"), font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(4, 2))
        etiqueta_envolvente(frame, tr("about_intro")).pack(fill="x", pady=(0, 10))

        caja = caja_titulada(frame, tr("about_printer_box"))
        caja.pack(fill="x", pady=(0, 8))
        try:
            mac = resolve_address()
        except (SystemExit, Exception):  # noqa: BLE001
            mac = tr("about_not_configured")
        for clave, valor in (
            (tr("about_model"), tr("about_model_value")),
            (tr("about_miot"), "hannto.printer.basil"),
            ("MAC", mac),
            (tr("about_transport"), tr("about_transport_value")),
        ):
            fila = ctk.CTkFrame(caja, fg_color="transparent")
            fila.pack(fill="x", padx=8, pady=1)
            ctk.CTkLabel(fila, text=f"{clave}:", width=90, anchor="w").pack(side="left")
            ctk.CTkLabel(fila, text=valor, anchor="w", text_color=COLOR_ATENUADO).pack(
                side="left"
            )

        caja = caja_titulada(frame, tr("about_config_box"))
        caja.pack(fill="x", pady=(0, 8))
        etiqueta_envolvente(
            caja,
            tr("about_config_text", ruta=_config_display()),
            text_color=COLOR_ATENUADO,
        ).pack(fill="x", padx=8, pady=(4, 4))
        ctk.CTkButton(
            caja,
            text=tr("btn_open_config"),
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=self._abrir_config,
        ).pack(anchor="w", padx=8, pady=(0, 8))

        caja = caja_titulada(frame, tr("about_project_box"))
        caja.pack(fill="x", pady=(0, 8))
        etiqueta_envolvente(
            caja,
            tr("about_project_text", fork=GITHUB_FORK, upstream=GITHUB_UPSTREAM),
            text_color=COLOR_ATENUADO,
        ).pack(fill="x", padx=8, pady=(4, 4))
        fila = ctk.CTkFrame(caja, fg_color="transparent")
        fila.pack(fill="x", padx=8, pady=(0, 8))
        ctk.CTkButton(fila, text=tr("btn_fork_github"), command=self._abrir_github).pack(
            side="left"
        )
        ctk.CTkButton(
            fila,
            text=tr("btn_upstream"),
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=lambda: webbrowser.open(GITHUB_UPSTREAM),
        ).pack(side="left", padx=(6, 0))

        caja = caja_titulada(frame, tr("about_licenses_box"))
        caja.pack(fill="x", pady=(0, 8))
        etiqueta_envolvente(
            caja,
            tr("about_licenses_text"),
            text_color=COLOR_ATENUADO,
        ).pack(fill="x", padx=8, pady=(4, 4))
        fila = ctk.CTkFrame(caja, fg_color="transparent")
        fila.pack(fill="x", padx=8, pady=(0, 8))
        for texto, nombre in (
            ("LICENSE", "LICENSE"),
            ("NOTICE", "NOTICE"),
            (tr("btn_third_party"), "THIRD_PARTY_NOTICES.md"),
        ):
            ctk.CTkButton(
                fila,
                text=texto,
                width=90,
                fg_color="transparent",
                border_width=1,
                text_color=COLOR_TEXTO_TRANSPARENTE,
                command=lambda nombre=nombre: self._mostrar_licencia(nombre),
            ).pack(side="left", padx=(0, 4))

        caja = caja_titulada(frame, tr("about_paper_box"))
        caja.pack(fill="x", pady=(0, 8))
        etiqueta_envolvente(
            caja,
            tr("about_paper_text"),
            text_color=COLOR_ATENUADO,
        ).pack(fill="x", padx=8, pady=(4, 8))

    def _abrir_config(self):
        carpeta = _CONFIG_PATH.parent
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            os.startfile(str(carpeta))  # type: ignore[attr-defined]
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(tr("config_dialog"), str(e))

    def _abrir_github(self):
        webbrowser.open(GITHUB_FORK)

    def _mostrar_licencia(self, nombre: str):
        try:
            texto = _repo_file(nombre).read_text(encoding="utf-8")
        except OSError as e:  # noqa: BLE001
            texto = tr("license_read_error", nombre=nombre, error=e)
        win = ctk.CTkToplevel(self)
        win.title(nombre)
        win.geometry("760x620")
        win.transient(self)
        txt = ctk.CTkTextbox(
            win, wrap="word", font=ctk.CTkFont(family="Consolas", size=12)
        )
        txt.pack(fill="both", expand=True, padx=10, pady=10)
        txt.insert("1.0", texto)
        txt.configure(state="disabled")

    # -- file list / preview ---------------------------------------------
    def _agregar(self):
        inicial = self._ultima_carpeta if Path(self._ultima_carpeta).is_dir() else None
        rutas = filedialog.askopenfilenames(
            title=tr("choose_photos"), filetypes=_tipos_foto(), initialdir=inicial
        )
        if not rutas:
            return
        self._ultima_carpeta = str(Path(rutas[0]).parent)
        added = self.lista.agregar(rutas)
        self._impresas = 0  # a changed list is a new queue
        self._log(tr("photos_added", n=added))
        self._actualizar_boton()
        self._actualizar_banner_papel()

    def _quitar(self):
        self.lista.quitar()
        self._impresas = 0
        self._actualizar_boton()
        self._actualizar_banner_papel()

    def _vaciar(self):
        self.lista.vaciar()
        self._impresas = 0
        self._actualizar_boton()
        self._actualizar_banner_papel()

    def _al_seleccionar(self, ruta: Path | None):
        self._foto_actual = ruta
        if ruta is None:
            self._foto_size = None
            self.lbl_prev.configure(
                image=self._preview_placeholder, text=tr("preview_none")
            )
            self.lbl_prev_info.configure(text="")
            self._preview_img = None
            return
        try:
            with Image.open(ruta) as src:
                # Report the EXIF-rotated size, matching what prepare() prints (F-23).
                self._foto_size = ImageOps.exif_transpose(src).size
            self._actualizar_preview()
        except Exception as e:  # noqa: BLE001
            self.lbl_prev.configure(
                image=self._preview_placeholder, text=tr("preview_open_error")
            )
            self.lbl_prev_info.configure(text=str(e))
            self._preview_img = None

    def _cargar_prefs(self) -> dict:
        try:
            datos = json.loads(_PREFS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return datos if isinstance(datos, dict) else {}

    def _guardar_prefs(self) -> None:
        try:
            datos = self._cargar_prefs()
            if hasattr(self, "menu_fit"):
                datos["fit"] = self.menu_fit.get()
            datos["paper_total"] = self.paper_total
            datos["paper_remaining"] = self.paper_remaining
            datos["language"] = i18n.get_language()
            _PREFS_PATH.parent.mkdir(parents=True, exist_ok=True)
            _PREFS_PATH.write_text(
                json.dumps(datos, indent=2) + "\n", encoding="utf-8"
            )
        except OSError:
            pass  # preferencia, nunca bloquea una impresión

    @staticmethod
    def _pref_int(value) -> int:
        try:
            return max(0, int(value))
        except (TypeError, ValueError):
            return 0

    def _pintar_papel(self):
        if self.paper_total <= 0:
            texto = tr("paper_off")
            color = COLOR_ATENUADO
        else:
            texto = tr(
                "paper_left", restantes=self.paper_remaining, total=self.paper_total
            )
            color = COLOR_AVISO if self.paper_remaining <= 2 else COLOR_ATENUADO
        self.lbl_papel.configure(text=texto, text_color=color)

    def _nuevo_sobre(self):
        total = simpledialog.askinteger(
            tr("new_pack_title"),
            tr("new_pack_question"),
            parent=self,
            initialvalue=self.paper_total or 10,
            minvalue=1,
            maxvalue=50,
        )
        if not total:
            return
        restantes = total
        if self._paper_pending and messagebox.askyesno(
            tr("pending_job_title"),
            tr("pending_job_question", n=self._paper_pending_sheets),
        ):
            restantes = max(0, total - self._paper_pending_sheets)
        self._paper_pending = False
        self.paper_total = total
        self.paper_remaining = restantes
        self._guardar_prefs()
        self._pintar_papel()
        self._actualizar_banner_papel()

    def _ajustar_papel(self):
        restantes = simpledialog.askinteger(
            tr("adjust_paper_title"),
            tr("adjust_paper_question"),
            parent=self,
            initialvalue=self.paper_remaining,
            minvalue=0,
            maxvalue=50,
        )
        if restantes is None:
            return
        self.paper_remaining = restantes
        self.paper_total = max(self.paper_total, restantes)
        self._paper_pending = False
        self._guardar_prefs()
        self._pintar_papel()
        self._actualizar_banner_papel()

    def _copias(self) -> int:
        try:
            return max(1, int(self.menu_copias.get()))
        except (TypeError, ValueError):
            return 1

    def _actualizar_banner_papel(self):
        """Non-blocking notice when the *pending* photos need more sheets left.

        It counts the photos still queued (total minus the ones this queue has
        already printed), not the whole list: the sheets of the printed photos
        are already gone from the counter, so the old full-list count made the
        banner pop up mid-queue even when the rest fitted.
        """
        if getattr(self, "banner_fotos", None) is None:
            return
        copias = self._copias()
        pendientes = fotos_pendientes(len(self.lista.fotos), self._impresas)
        necesarias = hojas_necesarias(pendientes, copias)
        if self.paper_total <= 0 or pendientes <= 0:
            mostrar = False
        else:
            mostrar = necesarias > self.paper_remaining
            if mostrar:
                if self.paper_remaining <= 0:
                    self.lbl_banner.configure(text=tr("banner_no_paper"))
                    self.btn_banner.configure(
                        text=tr("btn_new_pack"), width=110, command=self._nuevo_sobre
                    )
                else:
                    detalle = (
                        tr("banner_detail", fotos=pendientes, copias=copias)
                        if copias > 1
                        else ""
                    )
                    self.lbl_banner.configure(
                        text=tr(
                            "banner_need",
                            necesarias=necesarias,
                            detalle=detalle,
                            restantes=self.paper_remaining,
                        )
                    )
                    self.btn_banner.configure(
                        text=tr("btn_adjust"),
                        width=90,
                        command=self._ajustar_fotos_sobrantes,
                    )
        if mostrar and not self._banner_visible:
            self.banner_fotos.pack(
                fill="x", pady=(0, 8), before=getattr(self, "_cuerpo", None)
            )
            self._banner_visible = True
        elif not mostrar and self._banner_visible:
            self.banner_fotos.pack_forget()
            self._banner_visible = False

    def _ajustar_fotos_sobrantes(self):
        copias = self._copias()
        pendientes = fotos_pendientes(len(self.lista.fotos), self._impresas)
        max_fotos = self.paper_remaining // copias
        if max_fotos < 1:
            messagebox.showwarning(
                tr("adjust_photos_title"),
                tr(
                    "adjust_photos_none_fit",
                    copias=copias,
                    restantes=self.paper_remaining,
                ),
            )
            return
        sobrantes = pendientes - max_fotos
        if sobrantes <= 0:
            self._actualizar_banner_papel()
            return
        mensaje = tr(
            "adjust_photos_confirm",
            sobrantes=sobrantes,
            restantes=self.paper_remaining,
            copias=copias,
        )
        if not messagebox.askyesno(tr("adjust_photos_title"), mensaje):
            return
        self.lista.recortar(sobrantes)
        self._log(tr("adjust_photos_done", n=sobrantes))
        self._actualizar_boton()
        self._actualizar_banner_papel()

    def _cambiar_fit(self, _valor):
        self._actualizar_preview()
        self._guardar_prefs()

    def _actualizar_preview(self):
        """Show the prepared 1040x1560 frame, so the preview matches the print.

        `prepare()` is the same function `Printer.print_image` uses: `cover`
        centre-crops, `contain` pads and `stretch` distorts. Without this the
        preview showed the whole source while `cover` cropped its edges.
        """
        ruta = self._foto_actual
        if ruta is None:
            return
        try:
            ajuste = self.menu_fit.get()
            jpeg = prepare(str(ruta), fit=ajuste)
            im = Image.open(io.BytesIO(jpeg)).convert("RGB")
            im.thumbnail((360, 460), Image.LANCZOS)
            self._preview_img = ctk.CTkImage(
                light_image=im, dark_image=im, size=im.size
            )
            self.lbl_prev.configure(image=self._preview_img, text="")
            if self._foto_size:
                w, h = self._foto_size
                self.lbl_prev_info.configure(
                    text=tr(
                        "preview_info",
                        nombre=ruta.name,
                        ancho=w,
                        alto=h,
                        ajuste=ajuste,
                    )
                )
            else:
                self.lbl_prev_info.configure(
                    text=tr("preview_info_short", nombre=ruta.name, ajuste=ajuste)
                )
        except Exception as e:  # noqa: BLE001
            self.lbl_prev.configure(
                image=self._preview_placeholder, text=tr("preview_prepare_error")
            )
            self.lbl_prev_info.configure(text=str(e))
            self._preview_img = None

    def _actualizar_boton(self):
        listo = bool(self.lista.fotos) and bool(self.var_papel.get()) and not self._busy
        self.btn_imprimir.configure(state="normal" if listo else "disabled")
        self._actualizar_controles_cola()

    def _actualizar_controles_cola(self):
        """Lock the list and keepalive while a printer operation owns the port."""
        estado = "disabled" if self._busy else "normal"
        for nombre in (
            "btn_agregar", "btn_quitar", "btn_vaciar", "chk_keepalive",
            "btn_banner", "menu_fit", "menu_copias",
        ):
            widget = getattr(self, nombre, None)
            if widget is not None:
                widget.configure(state=estado)

    # -- keepalive -------------------------------------------------------
    def _alternar_keepalive(self):
        if self.var_keepalive.get():
            cfg = self._resolver()
            if cfg is None:
                self.var_keepalive.set(False)
                return
            self._ka_cfg = cfg
            self._ka_activo = True
            self._ka_pausa.clear()
            self._ka_ultimo_error = None
            if self._ka_hilo is None or not self._ka_hilo.is_alive():
                self._ka_hilo = threading.Thread(
                    target=self._ka_worker, daemon=True
                )
                self._ka_hilo.start()
            self._set_ka_estado_dinamico(
                lambda: tr("ka_connecting"), COLOR_ATENUADO
            )
            self._log(tr("ka_started_log", intervalo=int(KA_INTERVALO)))
            if not self._ka_poll_activo:
                self._ka_poll_activo = True
                self._poll_keepalive()
        else:
            self._ka_activo = False
            self._set_ka_estado_dinamico(
                lambda: tr("ka_stopped"), COLOR_ATENUADO
            )
            self._log(tr("ka_stopped_log"))

    def _ka_worker(self):
        """Hold the printer awake while the checkbox is on.

        Runs for the app's lifetime: ``_ka_activo`` is the switch and
        ``_ka_pausa`` releases the COM port for a status query or a print.
        The worker never touches Tk; it reports through ``_ka_cola``.
        """
        while not self._cerrando:
            if not self._ka_activo or self._ka_cfg is None or self._ka_pausa.is_set():
                time.sleep(0.2)
                continue
            if not self._puerto_lock.acquire(timeout=0.5):
                time.sleep(0.2)
                continue
            address, cipher, port = self._ka_cfg
            try:
                with Printer(address, cipher, port=port) as p:
                    self._ka_cola.put(("conectado", None))
                    while (
                        not self._cerrando
                        and self._ka_activo
                        and not self._ka_pausa.is_set()
                    ):
                        # Short timeouts: a bad link must not block a print
                        # that is waiting for this port. Re-check the pause
                        # between the two RPCs so a print starts quickly.
                        p.rpc("retime", [], timeout=3.0)
                        if self._cerrando or self._ka_pausa.is_set():
                            break
                        status = p.status(timeout=3.0)
                        self._ka_cola.put(("estado", status))
                        self._esperar_ka(KA_INTERVALO)
            except Exception as e:  # noqa: BLE001
                self._ka_cola.put(("error", e))
                self._esperar_ka(5.0)
            finally:
                self._puerto_lock.release()

    def _esperar_ka(self, segundos: float):
        """Poll for stop/pause/close, waking within ~0.2 s."""
        fin = time.monotonic() + segundos
        while time.monotonic() < fin:
            if self._cerrando or not self._ka_activo or self._ka_pausa.is_set():
                return
            time.sleep(0.2)

    def _poll_keepalive(self):
        if self._cerrando:
            return
        try:
            while True:
                tipo, carga = self._ka_cola.get_nowait()
                if not self._ka_activo:
                    # A message queued while/after keepalive was disabled is stale;
                    # drop it so it cannot overwrite the "off" label (F-19).
                    continue
                if tipo == "estado":
                    self._set_ka_estado_dinamico(
                        lambda status=carga: self._texto_keepalive(status)
                    )
                elif tipo == "conectado":
                    self._set_ka_estado_dinamico(
                        lambda: tr("ka_connecting"), COLOR_ATENUADO
                    )
                elif tipo == "error":
                    texto = str(carga)
                    if texto != self._ka_ultimo_error:
                        self._ka_ultimo_error = texto
                        self._log(tr("ka_error", error=texto))
                    self._set_ka_estado_dinamico(
                        lambda error=texto: tr("ka_error", error=error),
                        COLOR_AVISO,
                    )
        except queue.Empty:
            pass
        if self._ka_activo or not self._ka_cola.empty():
            self.after(250, self._poll_keepalive)
        else:
            self._ka_poll_activo = False

    def _texto_keepalive(self, status: dict) -> str:
        status = status if isinstance(status, dict) else {}
        return tr(
            "ka_active", bateria=_battery_display(status),
            error=status.get("error") or 0
        )

    def _set_ka_estado(self, texto: str, color=None):
        self._ka_render = lambda: texto
        self._ka_texto = texto
        if color is not None:
            self._ka_color = color
        lbl = getattr(self, "lbl_keepalive", None)
        if lbl is not None:
            lbl.configure(text=self._ka_texto, text_color=self._ka_color)

    def _set_ka_estado_dinamico(self, render, color=None):
        self._set_ka_estado(render(), color)
        self._ka_render = render

    def _pausar_keepalive(self, continuar):
        """Take the COM port before a query/print, then run ``continuar``."""
        if self._ka_activo:
            self._ka_pausa.set()
            self._set_estado_dinamico(lambda: tr("ka_pausing"), COLOR_ATENUADO)
        if self._puerto_lock.acquire(blocking=False):
            # Fast path: the keepalive worker is not connected.
            self._puerto_bloqueado = True
            continuar()
            return
        intentos = 0

        def poll():
            nonlocal intentos
            if self._cerrando:
                return
            # The worker holds the lock while it owns the COM port; get it
            # before opening a second connection.
            if self._puerto_lock.acquire(blocking=False):
                self._puerto_bloqueado = True
                continuar()
                return
            intentos += 1
            if intentos > 150:  # ~15 s
                messagebox.showerror(
                    tr("ka_pause_title"), tr("ka_pause_timeout")
                )
                self._ka_pausa.clear()
                self._busy = False
                self._cancelar = None
                self.btn_cancelar.configure(state="disabled")
                self.btn_estado.configure(state="normal")
                self._actualizar_boton()
                self._set_estado_dinamico(
                    lambda: tr("ka_pause_timeout"), COLOR_ERROR
                )
                return
            self.after(100, poll)

        self.after(100, poll)

    def _reanudar_keepalive(self):
        """End of a port operation: hand the COM link back to the keepalive."""
        if self._ka_activo:
            self._ka_pausa.clear()
        if self._puerto_bloqueado:
            self._puerto_bloqueado = False
            try:
                self._puerto_lock.release()
            except RuntimeError:
                pass

    # -- printer operations ----------------------------------------------
    def _resolver(self, silencioso: bool = False):
        try:
            return resolve_address(), resolve_cipher(), resolve_port()
        except (SystemExit, Exception) as e:  # noqa: BLE001
            if not silencioso:
                messagebox.showerror(
                    tr("config_dialog"), tr("config_unreadable", error=e)
                )
            return None

    def _en_hilo(self, trabajo, al_terminar):
        """Run `trabajo()` off the GUI thread; call `al_terminar(res, err)` on it.

        `after` is never called from the worker: Tk is not thread-safe (same
        pattern as autoREM's runner.en_hilo, queue + poll).
        """
        q: queue.Queue = queue.Queue()

        def worker():
            try:
                q.put((trabajo(), None))
            except Exception as e:  # noqa: BLE001
                q.put((None, e))

        threading.Thread(target=worker, daemon=True).start()

        def poll():
            if self._cerrando:
                return
            try:
                res, err = q.get_nowait()
            except queue.Empty:
                self.after(60, poll)
                return
            al_terminar(res, err)

        self.after(60, poll)

    def _consultar_estado(self, automatico: bool = False):
        if self._busy:
            return
        cfg = self._resolver(silencioso=automatico)
        if cfg is None:
            return
        address, cipher, port = cfg
        self._busy = True
        self._actualizar_boton()
        self.btn_estado.configure(state="disabled")
        timeout = STARTUP_TIMEOUT if automatico else 15.0

        def trabajo():
            with Printer(address, cipher, port=port) as p:
                return p.status(timeout=timeout)

        def listo(status, err):
            self._busy = False
            self._actualizar_boton()
            self.btn_estado.configure(state="normal")
            self._reanudar_keepalive()
            if err is not None:
                if automatico:
                    self._aviso_encender(err)
                else:
                    self._error_estado(err)
                return
            self._pintar_estado(status)
            self._log(tr("status_prefix", estado=self._texto_estado(status)))

        def lanzar():
            self._set_estado_dinamico(lambda: tr("status_checking"), COLOR_ATENUADO)
            self._en_hilo(trabajo, listo)

        self._pausar_keepalive(lanzar)

    def _consultar_estado_inicial(self):
        """First status query, right after the window is up."""
        if self._cerrando or self._busy:
            return
        self._consultar_estado(automatico=True)

    def _aviso_encender(self, err):
        """The startup query failed: the printer is off most of the time."""
        self._log(f"ERROR: {err}")
        self._log(tr("startup_hint_log", segundos=int(STARTUP_TIMEOUT)))
        self._set_estado_dinamico(lambda: tr("startup_hint_status"), COLOR_AVISO)
        messagebox.showwarning(
            tr("startup_title"),
            tr("startup_hint", segundos=int(STARTUP_TIMEOUT)),
        )

    def _texto_estado(self, status: dict) -> str:
        error = status.get("error") or 0
        return tr(
            "status_text",
            categoria=status.get("category"),
            subcategoria=status.get("sub_category"),
            bateria=_battery_display(status),
            error=error,
        )

    def _pintar_estado(self, status: dict):
        error = status.get("error") or 0
        self._set_estado_dinamico(
            lambda: tr("status_prefix", estado=self._texto_estado(status)),
            COLOR_AVISO if error else COLOR_ATENUADO,
        )

    def _error_estado(self, err):
        self._set_estado_dinamico(
            lambda: tr("status_error", error=err), COLOR_ERROR
        )
        self._log(f"ERROR: {err}")
        messagebox.showerror(tr("status_error_title"), str(err))

    def _imprimir(self):
        if self._busy:
            return
        if not self.lista.fotos:
            messagebox.showwarning(tr("no_photos_title"), tr("no_photos_message"))
            return
        if not self.var_papel.get():
            messagebox.showwarning(tr("paper_title"), tr("paper_gate_message"))
            return
        cfg = self._resolver()
        if cfg is None:
            return
        address, cipher, port = cfg
        fotos = [str(p) for p in self.lista.fotos]
        ajuste = self.menu_fit.get()
        copias = int(self.menu_copias.get())

        self._busy = True
        self._cancelar = threading.Event()
        self._actualizar_boton()
        self.btn_cancelar.configure(state="normal")
        self.btn_estado.configure(state="disabled")
        self.barra.set(0)
        self._log("")
        self._log(tr("print_start", n=len(fotos), ajuste=ajuste, copias=copias))
        self._total_cola = len(fotos)
        self._impresas = 0
        self._actualizar_banner_papel()
        self._cola = queue.Queue()
        self._pausar_keepalive(
            lambda: self._lanzar_impresion(
                address, cipher, port, fotos, ajuste, copias
            )
        )

    def _lanzar_impresion(self, address, cipher, port, fotos, ajuste, copias):
        self._set_estado_dinamico(lambda: tr("connecting"), COLOR_ATENUADO)

        def trabajo():
            jobs = []
            cancelado = False
            try:
                with Printer(address, cipher, port=port) as p:
                    self._cola.put(("estado", p.status()))
                    for i, foto in enumerate(fotos, 1):
                        if self._cancelar is not None and self._cancelar.is_set():
                            cancelado = True
                            break
                        self._cola.put(
                            ("log", f"[{i}/{len(fotos)}] {Path(foto).name}")
                        )
                        outcome = p.print_image(
                            foto,
                            copies=copias,
                            fit=ajuste,
                            # A 2x3 ZINK print takes ~50 s; 120 s bounds how long
                            # a stuck poll can keep the COM port open.
                            timeout=120.0,
                            on_progress=lambda a, b: self._cola.put(
                                ("prog", (a, b))
                            ),
                            on_status=lambda s: self._cola.put(("evento", s)),
                        )
                        if outcome.timed_out:
                            raise PrinterError(
                                f"print job {outcome.job_id} did not report finished "
                                f"within 120s (last state: "
                                f"{outcome.job_state or 'unknown'})"
                            )
                        jobs.append(outcome.job_id)
                        # One photo (with its copies) finished: decrement now,
                        # while the rest of the queue keeps printing, instead
                        # of waiting for the whole queue. Count the sheets the
                        # printer reports, not the requested copies (F-08).
                        sheets = hojas_consumidas(outcome.prt_copies, copias)
                        self._cola.put(("hecho", (i, len(fotos), sheets)))
                        if self._cancelar is not None and self._cancelar.is_set():
                            cancelado = True
                            break
                # Announce the end only after the connection is closed, so the
                # keepalive cannot reopen the port while it is still held.
                if cancelado:
                    self._cola.put(("cancelado", jobs))
                else:
                    self._cola.put(("fin", jobs))
            except Exception as e:  # noqa: BLE001
                # Carry the sheets the failed job likely consumed, so a no-paper
                # error can offer the right correction (F-08).
                outcome = getattr(e, "outcome", None)
                sheets = hojas_consumidas(
                    outcome.prt_copies if outcome is not None else None, copias
                )
                self._cola.put(("err", (e, sheets)))

        threading.Thread(target=trabajo, daemon=True).start()
        self._poll_impresion()

    def _poll_impresion(self):
        if self._cerrando:
            return
        try:
            while True:
                tipo, carga = self._cola.get_nowait()
                if tipo == "log":
                    self._log(carga)
                elif tipo == "prog":
                    actual, total = carga
                    self.barra.set(actual / total if total else 0)
                    self._set_estado_dinamico(
                        lambda a=actual, t=total: tr("sending", actual=a, total=t)
                    )
                elif tipo == "estado":
                    self._pintar_estado(carga)
                elif tipo == "evento":
                    self._evento(carga)
                elif tipo == "hecho":
                    indice, total, sheets = carga
                    # Update the queue position *before* the counter, so the
                    # banner judges the photos that are still pending.
                    self._impresas = max(self._impresas, indice)
                    self._descontar_papel(sheets)
                    self._log(
                        tr(
                            "printed_row",
                            indice=indice,
                            total=total,
                            restantes=self.paper_remaining,
                        )
                    )
                elif tipo == "fin":
                    self._fin_impresion(carga)
                    return
                elif tipo == "cancelado":
                    self._cola_cancelada(carga)
                    return
                elif tipo == "err":
                    self._error_impresion(carga)
                    return
        except queue.Empty:
            pass
        self.after(80, self._poll_impresion)

    def _evento(self, status: dict):
        if "event" in status:
            evento = status.get("event", {})
            self._log(tr("event_log", metodo=evento.get("method", "?")))
            return
        self._pintar_estado(status)
        error = status.get("error") or 0
        if error:
            self._log(f"  {self._texto_estado(status)}")

    def _descontar_papel(self, copias: int) -> None:
        """Consume `copias` sheets from the optional counter, right away."""
        if self.paper_total <= 0:
            return
        self.paper_remaining = max(0, self.paper_remaining - copias)
        self._guardar_prefs()
        self._pintar_papel()
        self._actualizar_banner_papel()

    def _recortar_impresas(self):
        """Drop the photos this run already printed; the next Imprimir resumes.

        After a cancel or a mid-queue error the completed photos must leave the
        list, otherwise pressing Imprimir again reprints them (F-07).
        """
        n = min(self._impresas, len(self.lista.fotos))
        if n <= 0:
            return
        self.lista.quitar_primeras(n)
        self._impresas = 0
        self._log(tr("trimmed_printed", n=n))
        self._actualizar_boton()
        self._actualizar_banner_papel()

    def _cancelar_cola(self):
        """Stop sending the rest of the queue after the current photo finishes."""
        if not self._busy or self._cancelar is None:
            return
        self._cancelar.set()
        self.btn_cancelar.configure(state="disabled")
        self._set_estado_dinamico(lambda: tr("cancel_after_current"), COLOR_AVISO)
        self._log(tr("cancel_requested"))

    def _cola_cancelada(self, jobs):
        self._busy = False
        self._cancelar = None
        self.btn_cancelar.configure(state="disabled")
        self.btn_estado.configure(state="normal")
        self._pintar_papel()
        self._actualizar_banner_papel()
        self._actualizar_boton()
        self._reanudar_keepalive()
        self._set_estado_dinamico(
            lambda x=len(jobs), y=self._total_cola: tr(
                "cancelled_status", x=x, y=y
            ),
            COLOR_AVISO,
        )
        self._log(tr("cancelled_log", jobs=jobs))
        self._recortar_impresas()

    def _fin_impresion(self, jobs):
        self._busy = False
        self._cancelar = None
        self.btn_cancelar.configure(state="disabled")
        self._pintar_papel()
        self._actualizar_banner_papel()
        self._actualizar_boton()
        self.btn_estado.configure(state="normal")
        self._reanudar_keepalive()
        self.barra.set(1.0)
        impresas, total = len(jobs), self._total_cola
        self._set_estado_dinamico(
            lambda x=impresas, y=total: tr("printed_summary", x=x, y=y), COLOR_OK
        )
        self._log(tr("done_log", jobs=jobs))
        messagebox.showinfo(
            tr("done_title"),
            tr("done_message", x=impresas, y=total, jobs=jobs),
        )
        if total and impresas == total and messagebox.askyesno(
            tr("done_title"), tr("done_clear_question")
        ):
            self._vaciar()
            self._log(tr("done_cleared"))

    def _error_impresion(self, carga):
        err, sheets = carga
        self._busy = False
        self._cancelar = None
        self.btn_cancelar.configure(state="disabled")
        texto = str(err)
        if any(code in texto for code in ("-7101", "-7103", "-7105")):
            self._paper_pending = True
            self._paper_pending_sheets = sheets
            self._log(tr("no_paper_log"))
        self._actualizar_boton()
        self.btn_estado.configure(state="normal")
        self._reanudar_keepalive()
        self.barra.set(0)
        # The queue also ends on an error: keep the "printed x of y" report.
        impresas = self._impresas
        resumen = (
            tr("printed_summary", x=impresas, y=self._total_cola)
            if impresas
            else ""
        )
        self._set_estado_dinamico(
            lambda: tr("status_error", error=err), COLOR_ERROR
        )
        self._log(f"ERROR: {err}")
        if resumen:
            self._log(resumen)
        self._recortar_impresas()
        messagebox.showerror(
            tr("print_error_title"),
            f"{err}\n\n{resumen}" if resumen else str(err),
        )

    def _al_cerrar(self):
        # Only a running print (not a status query) can leave work half done, so
        # ask only when `_cancelar` is set (it is None during a status query).
        if self._cancelar is not None and not messagebox.askyesno(
            tr("closing_title"),
            tr("closing_question"),
            icon="warning",
            default="no",
        ):
            return
        self._cerrando = True
        self._ka_activo = False
        self._ka_pausa.set()
        self.destroy()


_MUTEX = None


def _instancia_unica():
    """Refuse a second GUI: the printer accepts one SPP/COM link at a time."""
    global _MUTEX
    if sys.platform != "win32":
        return True
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.SetLastError(0)
    _MUTEX = kernel32.CreateMutexW(None, False, "Local\\mizink-gui")
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(_MUTEX)
        _MUTEX = None
        messagebox.showwarning(APP, tr("single_instance_message"))
        return False
    return True


def _prefs_idioma():
    """Language from gui.json, before App exists (for the instance warning)."""
    try:
        datos = json.loads(_PREFS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return datos.get("language") if isinstance(datos, dict) else None


def main():
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")
    i18n.set_language(_prefs_idioma())
    if not _instancia_unica():
        return
    fotos = [arg for arg in sys.argv[1:] if Path(arg).is_file()]
    App(fotos=fotos).mainloop()


if __name__ == "__main__":
    main()
