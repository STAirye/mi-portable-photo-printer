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
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

import customtkinter as ctk
from PIL import Image

from .config import resolve_address, resolve_cipher, resolve_port
from .image import prepare
from .printer import Printer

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
_CONFIG_PATH = Path(
    os.environ.get("MIZINK_CONFIG", Path.home() / ".config" / "mizink" / "config.json")
)
_PREFS_PATH = Path(
    os.environ.get("MIZINK_GUI_CONFIG", Path.home() / ".config" / "mizink" / "gui.json")
)
GITHUB_FORK = "https://github.com/STAirye/mi-portable-photo-printer"
GITHUB_UPSTREAM = "https://github.com/fliptheweb/mi-portable-photo-printer"
_LICENSE_FILES = ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md")
_TIPOS_FOTO = [
    ("Imágenes", "*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff"),
    ("Todos", "*.*"),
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


def crear_log(parent, root, height=7):
    """Log box (CTkTextbox) with the same shape as autoREM's widgets.crear_log."""
    caja = ctk.CTkFrame(parent)
    ctk.CTkLabel(caja, text="Registro", anchor="w").pack(fill="x", padx=6, pady=(4, 0))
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
    value = status.get("battery_pct")
    return value if value is not None else status.get("battery")


def _repo_file(name: str) -> Path:
    """A license file, from the source tree or from PyInstaller's _MEIPASS."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / name


def _config_display() -> str:
    """Do not print the Windows user name from the resolved config path."""
    if os.environ.get("MIZINK_CONFIG"):
        return "ruta configurada por MIZINK_CONFIG"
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
    def agregar(self, rutas):
        existentes = {str(p).lower() for p in self.fotos}
        for ruta in rutas:
            p = Path(ruta)
            if str(p).lower() not in existentes:
                self.fotos.append(p)
                existentes.add(str(p).lower())
        if self.sel is None and self.fotos:
            self.sel = 0
        self._render()
        self._notificar()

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
                self, text="(ninguna foto)", text_color=COLOR_ATENUADO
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
        self.title(f"{APP} — imprimir fotos")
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
        prefs = self._cargar_prefs()
        self.paper_total = self._pref_int(prefs.get("paper_total"))
        self.paper_remaining = self._pref_int(prefs.get("paper_remaining"))
        self._paper_pending = False
        self._banner_visible = False
        self._cancelar: threading.Event | None = None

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

    # -- shell -----------------------------------------------------------
    def _construir_sidebar(self):
        barra = ctk.CTkFrame(self, width=220, corner_radius=0)
        barra.grid(row=0, column=0, sticky="nsw")
        barra.grid_propagate(False)
        ctk.CTkLabel(
            barra, text=APP, font=ctk.CTkFont(size=24, weight="bold")
        ).pack(anchor="w", padx=10, pady=(4, 0))
        ctk.CTkLabel(
            barra, text="Xiaomi photo printer", text_color=COLOR_ATENUADO
        ).pack(anchor="w", padx=10, pady=(0, 10))

        for pid, titulo in (("imprimir", "Imprimir"), ("acerca", "Acerca de")):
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
            text="Modelo XMKDDYJ01HT\nhannto.printer.basil\nSPP por COM",
            text_color=COLOR_ATENUADO,
            justify="left",
            anchor="w",
        ).pack(anchor="w", padx=10)

        switch = ctk.CTkSwitch(barra, text="Modo oscuro", command=self._alternar_tema)
        if ctk.get_appearance_mode() == "Dark":
            switch.select()
        switch.pack(anchor="w", padx=10, pady=(24, 10))

    def mostrar(self, pid):
        if pid not in self._paginas:
            frame = ctk.CTkScrollableFrame(self.contenedor)
            if pid == "imprimir":
                self._construir_imprimir(frame)
            else:
                self._construir_acerca(frame)
            self._paginas[pid] = frame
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

    # -- page: imprimir --------------------------------------------------
    def _construir_imprimir(self, frame):
        ctk.CTkLabel(
            frame, text="Imprimir fotos", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(4, 2))
        etiqueta_envolvente(
            frame,
            "Elige las fotos, revisa la vista previa y confirma que hay papel. "
            "La impresora imprime una por una; si se queda sin papel, el trabajo se corta.",
        ).pack(fill="x", pady=(0, 10))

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
            text="Ajustar",
            width=110,
            command=self._ajustar_fotos_sobrantes,
        )
        self.btn_banner.pack(side="right", padx=8, pady=6)
        self.banner_fotos.pack_forget()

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
        caja_fotos = caja_titulada(izq, "Fotos")
        caja_fotos.pack(fill="x", pady=(0, 8))
        fila = ctk.CTkFrame(caja_fotos, fg_color="transparent")
        fila.pack(fill="x", padx=8, pady=(6, 2))
        ctk.CTkButton(fila, text="Agregar fotos…", command=self._agregar).pack(side="left")
        ctk.CTkButton(
            fila,
            text="Quitar",
            width=80,
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=self._quitar,
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            fila,
            text="Vaciar",
            width=80,
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=self._vaciar,
        ).pack(side="left")

        self.lista = ListaFotos(caja_fotos, self._al_seleccionar)
        self.lista.pack(fill="x", padx=8, pady=(2, 8))

        # Opciones
        caja_opciones = caja_titulada(izq, "Opciones")
        caja_opciones.pack(fill="x", pady=(0, 0))
        fila = ctk.CTkFrame(caja_opciones, fg_color="transparent")
        fila.pack(fill="x", padx=8, pady=(8, 4))
        ctk.CTkLabel(fila, text="Ajuste:").pack(side="left")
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
        ctk.CTkLabel(fila, text="Copias:").pack(side="left")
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
            text="Confirmo que hay papel cargado",
            variable=self.var_papel,
            command=self._actualizar_boton,
            text_color=COLOR_AVISO,
        ).pack(anchor="w", padx=8, pady=(4, 4))

        fila_papel = ctk.CTkFrame(caja_opciones, fg_color="transparent")
        fila_papel.pack(fill="x", padx=8, pady=(0, 4))
        ctk.CTkButton(
            fila_papel, text="Nuevo sobre…", width=120, command=self._nuevo_sobre
        ).pack(side="left")
        ctk.CTkButton(
            fila_papel,
            text="Ajustar…",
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
            acciones, text="Imprimir", command=self._imprimir, state="disabled"
        )
        self.btn_imprimir.pack(side="left")
        self.btn_estado = ctk.CTkButton(
            acciones,
            text="Actualizar estado",
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=self._consultar_estado,
        )
        self.btn_estado.pack(side="left", padx=(6, 0))

        self.btn_cancelar = ctk.CTkButton(
            izq,
            text="Cancelar cola",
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
        self.lbl_estado = etiqueta_envolvente(
            izq,
            "Sin consultar. La bandeja vacía solo se detecta cuando la impresora "
            "intenta alimentar papel.",
            text_color=COLOR_ATENUADO,
        )
        self.lbl_estado.pack(fill="x")

        # Vista previa
        caja_prev = caja_titulada(der, "Vista previa")
        caja_prev.grid(row=0, column=0, sticky="nsew")
        self.lbl_prev = ctk.CTkLabel(
            caja_prev,
            text="(sin foto)",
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
            text="La vista previa muestra el encuadre final 1040×1560. "
            "«cover» recorta los bordes; «contain» agrega franjas.",
            text_color=COLOR_ATENUADO,
            anchor="w",
            justify="left",
            wraplength=360,
        ).pack(fill="x", padx=8, pady=(0, 6))

        # Registro
        caja_log, self._log, self._limpiar_log = crear_log(der, self, height=6)
        caja_log.grid(row=1, column=0, sticky="nsew", pady=(8, 0))

    # -- page: acerca ----------------------------------------------------
    def _construir_acerca(self, frame):
        ctk.CTkLabel(
            frame, text="Acerca de mizink", font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w", pady=(4, 2))
        etiqueta_envolvente(
            frame,
            "GUI local para imprimir fotos en la Xiaomi Mi Portable Photo Printer "
            "(XMKDDYJ01HT, hannto.printer.basil) sin la app Mi Home. Usa el mismo "
            "transporte Bluetooth SPP por COM que el CLI.",
        ).pack(fill="x", pady=(0, 10))

        caja = caja_titulada(frame, "Impresora")
        caja.pack(fill="x", pady=(0, 8))
        try:
            mac = resolve_address()
        except (SystemExit, Exception):  # noqa: BLE001
            mac = "(sin configurar)"
        for clave, valor in (
            ("Modelo", "XMKDDYJ01HT (ZINK 2×3 pulgadas)"),
            ("MIoT", "hannto.printer.basil"),
            ("MAC", mac),
            ("Transporte", "Bluetooth Classic, SPP sobre el COM saliente"),
        ):
            fila = ctk.CTkFrame(caja, fg_color="transparent")
            fila.pack(fill="x", padx=8, pady=1)
            ctk.CTkLabel(fila, text=f"{clave}:", width=90, anchor="w").pack(side="left")
            ctk.CTkLabel(fila, text=valor, anchor="w", text_color=COLOR_ATENUADO).pack(
                side="left"
            )

        caja = caja_titulada(frame, "Configuración")
        caja.pack(fill="x", pady=(0, 8))
        etiqueta_envolvente(
            caja,
            f"Archivo: {_config_display()}\n"
            "El token no se muestra ni se registra. Si falta o es inválido, usa "
            "«Actualizar estado» para ver el error.",
            text_color=COLOR_ATENUADO,
        ).pack(fill="x", padx=8, pady=(4, 4))
        ctk.CTkButton(
            caja,
            text="Abrir carpeta de configuración",
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=self._abrir_config,
        ).pack(anchor="w", padx=8, pady=(0, 8))

        caja = caja_titulada(frame, "Proyecto")
        caja.pack(fill="x", pady=(0, 8))
        etiqueta_envolvente(
            caja,
            "Este fork agrega el transporte Windows/Linux y esta GUI sobre "
            "fliptheweb/mi-portable-photo-printer (MIT).\n"
            f"Fork: {GITHUB_FORK}\nUpstream: {GITHUB_UPSTREAM}",
            text_color=COLOR_ATENUADO,
        ).pack(fill="x", padx=8, pady=(4, 4))
        fila = ctk.CTkFrame(caja, fg_color="transparent")
        fila.pack(fill="x", padx=8, pady=(0, 8))
        ctk.CTkButton(fila, text="GitHub del fork", command=self._abrir_github).pack(
            side="left"
        )
        ctk.CTkButton(
            fila,
            text="Upstream",
            fg_color="transparent",
            border_width=1,
            text_color=COLOR_TEXTO_TRANSPARENTE,
            command=lambda: webbrowser.open(GITHUB_UPSTREAM),
        ).pack(side="left", padx=(6, 0))

        caja = caja_titulada(frame, "Licencias")
        caja.pack(fill="x", pady=(0, 8))
        etiqueta_envolvente(
            caja,
            "mizink y este fork: MIT (Copyright (c) 2026 mizink contributors; "
            "cambios del fork, Copyright (c) 2026 STAirye).\n"
            "Dependencias: pyserial BSD-3, Pillow MIT-CMU, customtkinter MIT, "
            "darkdetect BSD-3, Python PSF, Tcl/Tk BSD-style; PyInstaller "
            "GPL-2.0+exception (solo build).",
            text_color=COLOR_ATENUADO,
        ).pack(fill="x", padx=8, pady=(4, 4))
        fila = ctk.CTkFrame(caja, fg_color="transparent")
        fila.pack(fill="x", padx=8, pady=(0, 8))
        for texto, nombre in (
            ("LICENSE", "LICENSE"),
            ("NOTICE", "NOTICE"),
            ("Terceros", "THIRD_PARTY_NOTICES.md"),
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

        caja = caja_titulada(frame, "Papel y errores")
        caja.pack(fill="x", pady=(0, 8))
        etiqueta_envolvente(
            caja,
            "No hay contador de hojas: la impresora solo avisa cuando un trabajo "
            "intenta alimentar y no encuentra papel (error -7101 en esta unidad; "
            "-7103/-7105 en la familia Pro). El CLI y esta GUI cortan el trabajo y "
            "muestran el código en vez de esperar a que venza el tiempo de espera.\n"
            "Si el paquete es nuevo, la primera pasada puede ser la ZINK Smart Sheet "
            "de calibración; la maneja el firmware, no la app.",
            text_color=COLOR_ATENUADO,
        ).pack(fill="x", padx=8, pady=(4, 8))

    def _abrir_config(self):
        carpeta = _CONFIG_PATH.parent
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            os.startfile(str(carpeta))  # type: ignore[attr-defined]
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Configuración", str(e))

    def _abrir_github(self):
        webbrowser.open(GITHUB_FORK)

    def _mostrar_licencia(self, nombre: str):
        try:
            texto = _repo_file(nombre).read_text(encoding="utf-8")
        except OSError as e:  # noqa: BLE001
            texto = f"No pude leer {nombre}: {e}"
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
            title="Elegir fotos", filetypes=_TIPOS_FOTO, initialdir=inicial
        )
        if not rutas:
            return
        self._ultima_carpeta = str(Path(rutas[0]).parent)
        self.lista.agregar(rutas)
        self._log(f"Agregadas {len(rutas)} foto(s).")
        self._actualizar_boton()
        self._actualizar_banner_papel()

    def _quitar(self):
        self.lista.quitar()
        self._actualizar_boton()
        self._actualizar_banner_papel()

    def _vaciar(self):
        self.lista.vaciar()
        self._actualizar_boton()
        self._actualizar_banner_papel()

    def _al_seleccionar(self, ruta: Path | None):
        self._foto_actual = ruta
        if ruta is None:
            self._foto_size = None
            self.lbl_prev.configure(
                image=self._preview_placeholder, text="(sin foto)"
            )
            self.lbl_prev_info.configure(text="")
            self._preview_img = None
            return
        try:
            with Image.open(ruta) as src:
                self._foto_size = src.size
            self._actualizar_preview()
        except Exception as e:  # noqa: BLE001
            self.lbl_prev.configure(
                image=self._preview_placeholder, text="(no se pudo abrir)"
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
            datos["fit"] = self.menu_fit.get()
            datos["paper_total"] = self.paper_total
            datos["paper_remaining"] = self.paper_remaining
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
            texto = "Contador de papel apagado. «Nuevo sobre…» para activarlo."
            color = COLOR_ATENUADO
        else:
            texto = (
                f"Quedan {self.paper_remaining} usos en bandeja "
                f"(sobre de {self.paper_total})."
            )
            color = COLOR_AVISO if self.paper_remaining <= 2 else COLOR_ATENUADO
        self.lbl_papel.configure(text=texto, text_color=color)

    def _nuevo_sobre(self):
        total = simpledialog.askinteger(
            "Nuevo sobre",
            "¿Cuántas hojas trae el sobre?",
            parent=self,
            initialvalue=self.paper_total or 10,
            minvalue=1,
            maxvalue=50,
        )
        if not total:
            return
        restantes = total
        if self._paper_pending and messagebox.askyesno(
            "Trabajo pendiente",
            "El trabajo que quedó cortado puede salir solo al recargar papel.\n"
            "¿Descontar 1 hoja?",
        ):
            restantes = max(0, total - 1)
        self._paper_pending = False
        self.paper_total = total
        self.paper_remaining = restantes
        self._guardar_prefs()
        self._pintar_papel()
        self._actualizar_banner_papel()

    def _ajustar_papel(self):
        restantes = simpledialog.askinteger(
            "Ajustar papel",
            "¿Cuántas hojas quedan en la bandeja?",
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
        """Non-blocking notice when more photos are loaded than sheets remain."""
        if not hasattr(self, "banner_fotos"):
            return
        copias = self._copias()
        necesarias = len(self.lista.fotos) * copias
        if self.paper_total <= 0 or not self.lista.fotos:
            mostrar = False
        else:
            mostrar = necesarias > self.paper_remaining
            if mostrar:
                if self.paper_remaining <= 0:
                    self.lbl_banner.configure(
                        text=(
                            "No quedan hojas en bandeja. "
                            "Carga un sobre nuevo para seguir imprimiendo."
                        )
                    )
                    self.btn_banner.configure(
                        text="Nuevo sobre…", width=110, command=self._nuevo_sobre
                    )
                else:
                    detalle = (
                        f" ({len(self.lista.fotos)} fotos × {copias} copias)"
                        if copias > 1
                        else ""
                    )
                    self.lbl_banner.configure(
                        text=(
                            f"Las fotos cargadas necesitan {necesarias} hojas{detalle} "
                            f"y quedan {self.paper_remaining}. "
                            "¿Quieres ajustar las fotos cargadas?"
                        )
                    )
                    self.btn_banner.configure(
                        text="Ajustar",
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
        max_fotos = self.paper_remaining // copias
        if max_fotos < 1:
            messagebox.showwarning(
                "Ajustar fotos",
                f"Con {copias} copia(s) no entra ninguna foto en "
                f"{self.paper_remaining} hojas. Baja las copias o carga un sobre nuevo.",
            )
            return
        sobrantes = len(self.lista.fotos) - max_fotos
        if sobrantes <= 0:
            self._actualizar_banner_papel()
            return
        mensaje = (
            f"¿Quitar las últimas {sobrantes} foto(s) para que entren en "
            f"{self.paper_remaining} hojas con {copias} copia(s)?"
        )
        if not messagebox.askyesno("Ajustar fotos", mensaje):
            return
        self.lista.recortar(sobrantes)
        self._log(f"Se quitaron {sobrantes} foto(s) para ajustar al papel.")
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
                    text=f"{ruta.name}  ·  {w}×{h} px  →  1040×1560 ({ajuste})"
                )
            else:
                self.lbl_prev_info.configure(text=f"{ruta.name}  ·  {ajuste}")
        except Exception as e:  # noqa: BLE001
            self.lbl_prev.configure(
                image=self._preview_placeholder, text="(no se pudo preparar)"
            )
            self.lbl_prev_info.configure(text=str(e))
            self._preview_img = None

    def _actualizar_boton(self):
        listo = bool(self.lista.fotos) and bool(self.var_papel.get()) and not self._busy
        self.btn_imprimir.configure(state="normal" if listo else "disabled")

    # -- printer operations ----------------------------------------------
    def _resolver(self):
        try:
            return resolve_address(), resolve_cipher(), resolve_port()
        except (SystemExit, Exception) as e:  # noqa: BLE001
            messagebox.showerror("Configuración", f"No pude leer la configuración:\n{e}")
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

    def _consultar_estado(self):
        if self._busy:
            return
        cfg = self._resolver()
        if cfg is None:
            return
        address, cipher, port = cfg
        self._busy = True
        self._actualizar_boton()
        self.btn_estado.configure(state="disabled")
        self.lbl_estado.configure(text="Consultando estado…", text_color=COLOR_ATENUADO)

        def trabajo():
            with Printer(address, cipher, port=port) as p:
                return p.status()

        def listo(status, err):
            self._busy = False
            self._actualizar_boton()
            self.btn_estado.configure(state="normal")
            if err is not None:
                self._error_estado(err)
                return
            self._pintar_estado(status)
            self._log(f"Estado: {self._texto_estado(status)}")

        self._en_hilo(trabajo, listo)

    def _texto_estado(self, status: dict) -> str:
        error = status.get("error") or 0
        return (
            f"{status.get('category')}/{status.get('sub_category')} · "
            f"batería {_battery_pct(status)}% · error {error}"
        )

    def _pintar_estado(self, status: dict):
        error = status.get("error") or 0
        self.lbl_estado.configure(
            text=f"Impresora: {self._texto_estado(status)}",
            text_color=COLOR_AVISO if error else COLOR_ATENUADO,
        )

    def _error_estado(self, err):
        self.lbl_estado.configure(text=f"Error: {err}", text_color=COLOR_ERROR)
        self._log(f"ERROR: {err}")
        messagebox.showerror("No pude consultar la impresora", str(err))

    def _imprimir(self):
        if self._busy:
            return
        if not self.lista.fotos:
            messagebox.showwarning("Sin fotos", "Agrega al menos una foto.")
            return
        if not self.var_papel.get():
            messagebox.showwarning(
                "Papel",
                "Marca «Confirmo que hay papel cargado» antes de imprimir.",
            )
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
        self.lbl_estado.configure(text="Conectando…", text_color=COLOR_ATENUADO)
        self._log("")
        self._log(f"Imprimiendo {len(fotos)} foto(s) · ajuste={ajuste} · copias={copias}")
        self._cola = queue.Queue()

        def trabajo():
            try:
                with Printer(address, cipher, port=port) as p:
                    self._cola.put(("estado", p.status()))
                    jobs = []
                    cancelado = False
                    for i, foto in enumerate(fotos, 1):
                        if self._cancelar is not None and self._cancelar.is_set():
                            cancelado = True
                            break
                        self._cola.put(
                            ("log", f"[{i}/{len(fotos)}] {Path(foto).name}")
                        )
                        jobs.append(
                            p.print_image(
                                foto,
                                copies=copias,
                                fit=ajuste,
                                # A 2x3 ZINK print takes ~50 s; 120 s bounds how long
                                # a stuck poll can keep COM3 open.
                                timeout=120.0,
                                on_progress=lambda a, b: self._cola.put(
                                    ("prog", (a, b))
                                ),
                                on_status=lambda s: self._cola.put(("evento", s)),
                            )
                        )
                        # One photo (with its copies) finished: decrement now,
                        # while the rest of the queue keeps printing, instead
                        # of waiting for the whole queue.
                        self._cola.put(("hecho", (i, len(fotos), copias)))
                        if self._cancelar is not None and self._cancelar.is_set():
                            cancelado = True
                            break
                if cancelado:
                    self._cola.put(("cancelado", jobs))
                else:
                    self._cola.put(("fin", jobs))
            except Exception as e:  # noqa: BLE001
                self._cola.put(("err", e))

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
                    self.lbl_estado.configure(text=f"Enviando {actual}/{total}")
                elif tipo == "estado":
                    self._pintar_estado(carga)
                elif tipo == "evento":
                    self._evento(carga)
                elif tipo == "hecho":
                    indice, total, copias = carga
                    self._descontar_papel(copias)
                    self._log(
                        f"  [{indice}/{total}] impresa; "
                        f"quedan {self.paper_remaining} usos."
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
            self._log(f"evento: {evento.get('method', '?')}")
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

    def _cancelar_cola(self):
        """Stop sending the rest of the queue after the current photo finishes."""
        if not self._busy or self._cancelar is None:
            return
        self._cancelar.set()
        self.btn_cancelar.configure(state="disabled")
        self.lbl_estado.configure(
            text="Cancelando después de la foto actual…", text_color=COLOR_AVISO
        )
        self._log(
            "Cancelación solicitada: se detiene al terminar la foto actual "
            "(la impresora ya tiene ese trabajo)."
        )

    def _cola_cancelada(self, jobs):
        self._busy = False
        self._cancelar = None
        self.btn_cancelar.configure(state="disabled")
        self.btn_estado.configure(state="normal")
        self._pintar_papel()
        self._actualizar_banner_papel()
        self._actualizar_boton()
        self.lbl_estado.configure(
            text=f"Cola cancelada. Se imprimieron {len(jobs)} foto(s).",
            text_color=COLOR_AVISO,
        )
        self._log(f"Cola cancelada; job_id(s)={jobs}")

    def _fin_impresion(self, jobs):
        self._busy = False
        self._cancelar = None
        self.btn_cancelar.configure(state="disabled")
        self._pintar_papel()
        self._actualizar_banner_papel()
        self._actualizar_boton()
        self.btn_estado.configure(state="normal")
        self.barra.set(1.0)
        self.lbl_estado.configure(
            text=f"Listo. job_id(s)={jobs}", text_color=COLOR_OK
        )
        self._log(f"OK job_id(s)={jobs}")
        messagebox.showinfo("Listo", f"Trabajo(s) enviado(s): {jobs}")

    def _error_impresion(self, err):
        self._busy = False
        self._cancelar = None
        self.btn_cancelar.configure(state="disabled")
        texto = str(err)
        if any(code in texto for code in ("-7101", "-7103", "-7105")):
            self._paper_pending = True
            self._log(
                "  (sin papel: el trabajo puede reanudarse al recargar; "
                "después ajusta el contador con «Ajustar…»)"
            )
        self._actualizar_boton()
        self.btn_estado.configure(state="normal")
        self.barra.set(0)
        self.lbl_estado.configure(text=f"Error: {err}", text_color=COLOR_ERROR)
        self._log(f"ERROR: {err}")
        messagebox.showerror("Error al imprimir", str(err))

    def _al_cerrar(self):
        if self._busy and not messagebox.askyesno(
            "Impresión en curso",
            "¿Cerrar igual? El trabajo puede quedar a medias.",
            icon="warning",
            default="no",
        ):
            return
        self._cerrando = True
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
        messagebox.showwarning(
            "mizink",
            "Ya hay una ventana de mizink abierta.\n\n"
            "El puerto COM3 solo admite una conexión a la vez. Cierra la otra "
            "ventana (o termina mizink-gui.exe desde el Administrador de tareas) "
            "y vuelve a abrir esta.",
        )
        return False
    return True


def main():
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")
    if not _instancia_unica():
        return
    fotos = [arg for arg in sys.argv[1:] if Path(arg).is_file()]
    App(fotos=fotos).mainloop()


if __name__ == "__main__":
    main()
