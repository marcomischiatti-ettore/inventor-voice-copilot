"""
ui/tabs/drawing_tab.py
Scheda 'Messa in Tavola' per la gestione di disegni 2D (.idw / .dwg) da parti e assiemi.
"""

from typing import Any, Callable, Dict, Optional
import customtkinter as ctk
from ui.dialogs.exploded_view_dialog import ExplodedViewDialog
from ui.dialogs.new_drawing_dialog import NewDrawingDialog

class DrawingTab(ctk.CTkFrame):
    def __init__(
        self,
        parent,
        log_callback: Callable[[str], None],
        execute_drawing_callback: Callable[[str, str, str, str], None],
        populate_titleblock_callback: Optional[Callable[[], None]] = None,
        execute_exploded_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        open_balloon_editor_callback: Optional[Callable[[], None]] = None,
        open_dwg_to_step_callback: Optional[Callable[[], None]] = None,
        export_active_step_callback: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent, fg_color="transparent")

        self.log_callback = log_callback
        self.execute_drawing_callback = execute_drawing_callback
        self.populate_titleblock_callback = populate_titleblock_callback
        self.execute_exploded_callback = execute_exploded_callback
        self.open_balloon_editor_callback = open_balloon_editor_callback
        self.open_dwg_to_step_callback = open_dwg_to_step_callback
        self.export_active_step_callback = export_active_step_callback

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # 1. Action Card Superiore
        self.card_frame = ctk.CTkFrame(self, corner_radius=12, fg_color="#181824")
        self.card_frame.grid(row=0, column=0, padx=20, pady=(15, 10), sticky="ew")
        self.card_frame.grid_columnconfigure(1, weight=1)

        self.icon_label = ctk.CTkLabel(
            self.card_frame,
            text="📐",
            font=ctk.CTkFont(size=36)
        )
        self.icon_label.grid(row=0, column=0, rowspan=2, padx=20, pady=20)

        self.title_label = ctk.CTkLabel(
            self.card_frame,
            text="Generazione Disegni 2D (.IDW / .DWG)",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color="#38bdf8",
            anchor="w"
        )
        self.title_label.grid(row=0, column=1, sticky="w", pady=(15, 2))

        self.desc_label = ctk.CTkLabel(
            self.card_frame,
            text="Crea automaticamente la messa in tavola per il componente attivo, "
                 "con calcolo scala, viste ortogonali e cartiglio aziendale auto-compilato.",
            font=ctk.CTkFont(size=12),
            text_color="#94a3b8",
            wraplength=480,
            justify="left",
            anchor="w"
        )
        self.desc_label.grid(row=1, column=1, sticky="w", pady=(0, 15))

        # Pulsanti d'azione (Crea Tavola & Compila Cartiglio)
        self.btn_box = ctk.CTkFrame(self.card_frame, fg_color="transparent")
        self.btn_box.grid(row=0, column=2, rowspan=2, padx=20, pady=15)

        self.btn_crea_tavola = ctk.CTkButton(
            self.btn_box,
            text="Crea Tavola da 3D",
            font=ctk.CTkFont(size=13, weight="bold"),
            height=36,
            fg_color="#2563eb",
            hover_color="#1d4ed8",
            command=self.apri_dialog_nuova_tavola
        )
        self.btn_crea_tavola.pack(fill="x", pady=(0, 6))

        self.btn_compila_cartiglio = ctk.CTkButton(
            self.btn_box,
            text="✍️ Compila Cartiglio Attivo",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=32,
            fg_color="#10b981",
            hover_color="#059669",
            command=self.compila_cartiglio_click
        )
        self.btn_compila_cartiglio.pack(fill="x", pady=(0, 6))

        self.btn_esploso = ctk.CTkButton(
            self.btn_box,
            text="💥 Genera Esploso PDF + Distinta",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=34,
            fg_color="#7c3aed",
            hover_color="#6d28d9",
            command=self.apri_dialog_esploso
        )
        self.btn_esploso.pack(fill="x", pady=(0, 6))

        self.btn_editor_pallini = ctk.CTkButton(
            self.btn_box,
            text="🔢 Editor Pallinature (Esploso)",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=32,
            fg_color="#0284c7",
            hover_color="#0369a1",
            command=self.apri_editor_pallinature_click
        )
        self.btn_editor_pallini.pack(fill="x", pady=(0, 6))

        self.btn_dwg_to_step = ctk.CTkButton(
            self.btn_box,
            text="📦 Converti DWG → 3D / STEP",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=32,
            fg_color="#d97706",
            hover_color="#b45309",
            command=self.apri_convertitore_dwg_click
        )
        self.btn_dwg_to_step.pack(fill="x", pady=(0, 6))

        self.btn_export_step = ctk.CTkButton(
            self.btn_box,
            text="📤 Esporta STEP Attivo",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=32,
            fg_color="#0f766e",
            hover_color="#115e59",
            command=self.esporta_step_attivo_click
        )
        self.btn_export_step.pack(fill="x")

        # 2. Informazioni & Dettagli Operativi
        self.info_frame = ctk.CTkFrame(self, corner_radius=12, fg_color="#1e1e2d")
        self.info_frame.grid(row=1, column=0, padx=20, pady=(10, 15), sticky="nsew")
        self.info_frame.grid_columnconfigure(0, weight=1)

        self.lbl_info_title = ctk.CTkLabel(
            self.info_frame,
            text="Funzionalità & Specifiche Disegno:",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#f1f5f9"
        )
        self.lbl_info_title.pack(anchor="w", padx=20, pady=(15, 10))

        features = [
            ("💥 Esploso Multipagina Ricambi", "Foglio 1 Assieme Liv. 1 + Fogli 2..N per ogni sottogruppo su copie sicure .iam."),
            ("📑 PDF Vettoriale + CSV/Excel", "Esporta un PDF multipagina e le tabelle distinta pronte per il gestionale Angeleri."),
            ("🔢 Editor Pallinature Storiche", "Modifica i numeri pallino per riprendere esplosi vecchi (es. M1-0002) coi nuovi codici."),
            ("📄 Supporto Formati & Cartiglio", "Fogli A2-A5 con bordo lineare e cartiglio aziendale Angeleri precompilato."),
            ("🔒 Non Distruttivo", "Lavora su copie dedicate dell'assieme: i file 3D originali non vengono mai alterati.")
        ]

        for tit, desc in features:
            item_box = ctk.CTkFrame(self.info_frame, fg_color="#181824", corner_radius=8)
            item_box.pack(fill="x", padx=20, pady=5)
            
            lbl_item_tit = ctk.CTkLabel(
                item_box,
                text=tit,
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color="#38bdf8",
                anchor="w"
            )
            lbl_item_tit.pack(anchor="w", padx=12, pady=(6, 1))

            lbl_item_desc = ctk.CTkLabel(
                item_box,
                text=desc,
                font=ctk.CTkFont(size=11),
                text_color="#94a3b8",
                anchor="w"
            )
            lbl_item_desc.pack(anchor="w", padx=12, pady=(0, 6))

    def apri_dialog_nuova_tavola(self):
        NewDrawingDialog(self.winfo_toplevel(), on_confirm=self._on_drawing_confirmed)

    def apri_dialog_esploso(self):
        ExplodedViewDialog(self.winfo_toplevel(), on_confirm=self._on_exploded_confirmed)

    def apri_editor_pallinature_click(self):
        if self.open_balloon_editor_callback:
            self.open_balloon_editor_callback()

    def apri_convertitore_dwg_click(self):
        if self.open_dwg_to_step_callback:
            self.open_dwg_to_step_callback()

    def esporta_step_attivo_click(self):
        if self.export_active_step_callback:
            self.export_active_step_callback()

    def compila_cartiglio_click(self):
        if self.populate_titleblock_callback:
            self.populate_titleblock_callback()

    def _on_exploded_confirmed(self, config: Dict[str, Any]):
        if self.execute_exploded_callback:
            self.execute_exploded_callback(config)

    def _on_drawing_confirmed(self, formato: str, orientamento: str, cartiglio: str, bordo: str = "Bordo di default"):
        if self.execute_drawing_callback:
            try:
                self.execute_drawing_callback(formato, orientamento, cartiglio, bordo)
            except TypeError:
                self.execute_drawing_callback(formato, orientamento, cartiglio)
