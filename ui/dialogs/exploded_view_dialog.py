"""
ui/dialogs/exploded_view_dialog.py
Finestra di dialogo modale per configurare la generazione dell'esploso multipagina (.idw + PDF + Excel):
- Formato (A2, A3 default, A4) e Orientamento (Orizzontale / Verticale)
- Struttura (Assieme + Sottogruppi vs Solo Assieme Liv. 1)
- Modalità esplosione (Lungo Assi X/Y/Z vs Radiale) + Slider Fattore (1.2 - 2.5)
- Opzioni esportazione PDF multipagina, CSV/Excel e apertura automatica Editor Pallinature
"""

from typing import Any, Callable, Dict
import customtkinter as ctk


class ExplodedViewDialog(ctk.CTkToplevel):
    """Dialog modale di configurazione per la generazione dell'esploso multipagina."""

    def __init__(self, parent, on_confirm: Callable[[Dict[str, Any]], None]):
        super().__init__(parent)

        self.title("Esploso Ricambi Multipagina - Configurazione")
        self.geometry("500x640")
        self.resizable(False, False)

        self.transient(parent)
        self.grab_set()

        self.on_confirm = on_confirm

        self.main_frame = ctk.CTkFrame(self, corner_radius=12, fg_color="#181824")
        self.main_frame.pack(fill="both", expand=True, padx=15, pady=15)

        self.lbl_title = ctk.CTkLabel(
            self.main_frame,
            text="Genera Esploso Ricambi & Distinta",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color="#38bdf8",
        )
        self.lbl_title.pack(pady=(14, 2))

        self.lbl_subtitle = ctk.CTkLabel(
            self.main_frame,
            text="Crea copie esplose da assieme .iam, tavola .idw multipagina, PDF e Excel",
            font=ctk.CTkFont(size=12),
            text_color="#94a3b8",
        )
        self.lbl_subtitle.pack(pady=(0, 12))

        # 1. Formato Foglio
        self._aggiungi_label("Formato Foglio:")
        self.seg_formato = ctk.CTkSegmentedButton(
            self.main_frame,
            values=["A2", "A3", "A4"],
            selected_color="#2563eb",
            selected_hover_color="#1d4ed8",
            unselected_color="#334155",
            unselected_hover_color="#475569",
            height=30,
        )
        self.seg_formato.set("A3")
        self.seg_formato.pack(fill="x", padx=25, pady=(0, 10))

        # 2. Orientamento
        self._aggiungi_label("Orientamento:")
        self.seg_orient = ctk.CTkSegmentedButton(
            self.main_frame,
            values=["Orizzontale", "Verticale"],
            selected_color="#2563eb",
            selected_hover_color="#1d4ed8",
            unselected_color="#334155",
            unselected_hover_color="#475569",
            height=30,
        )
        self.seg_orient.set("Orizzontale")
        self.seg_orient.pack(fill="x", padx=25, pady=(0, 10))

        # 3. Struttura Livelli
        self._aggiungi_label("Struttura Fogli:")
        self.seg_struttura = ctk.CTkSegmentedButton(
            self.main_frame,
            values=["Assieme + Sottogruppi", "Solo Assieme (Liv. 1)"],
            selected_color="#2563eb",
            selected_hover_color="#1d4ed8",
            unselected_color="#334155",
            unselected_hover_color="#475569",
            height=30,
        )
        self.seg_struttura.set("Assieme + Sottogruppi")
        self.seg_struttura.pack(fill="x", padx=25, pady=(0, 10))

        # 4. Modalità Esplosione
        self._aggiungi_label("Direzione Esplosione:")
        self.seg_modalita = ctk.CTkSegmentedButton(
            self.main_frame,
            values=["Lungo Assi X/Y/Z", "Radiale"],
            selected_color="#2563eb",
            selected_hover_color="#1d4ed8",
            unselected_color="#334155",
            unselected_hover_color="#475569",
            height=30,
        )
        self.seg_modalita.set("Lungo Assi X/Y/Z")
        self.seg_modalita.pack(fill="x", padx=25, pady=(0, 10))

        # 5. Fattore Esplosione
        slider_hdr = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        slider_hdr.pack(fill="x", padx=25, pady=(4, 2))

        ctk.CTkLabel(
            slider_hdr,
            text="Fattore Spaziatura Esplosione:",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#f1f5f9",
        ).pack(side="left")

        self.lbl_fattore_val = ctk.CTkLabel(
            slider_hdr,
            text="1.6x",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#38bdf8",
        )
        self.lbl_fattore_val.pack(side="right")

        self.slider_fattore = ctk.CTkSlider(
            self.main_frame,
            from_=1.2,
            to=2.5,
            number_of_steps=13,
            command=self._on_slider_change,
        )
        self.slider_fattore.set(1.6)
        self.slider_fattore.pack(fill="x", padx=25, pady=(2, 12))

        # 6. Opzioni Output & Editor Pallinature
        self.chk_pdf = ctk.CTkCheckBox(
            self.main_frame,
            text="Esporta PDF vettoriale multipagina",
            font=ctk.CTkFont(size=12),
            text_color="#e2e8f0",
        )
        self.chk_pdf.select()
        self.chk_pdf.pack(anchor="w", padx=25, pady=4)

        self.chk_distinta = ctk.CTkCheckBox(
            self.main_frame,
            text="Esporta Distinta Componenti CSV + Excel (.xlsx)",
            font=ctk.CTkFont(size=12),
            text_color="#e2e8f0",
        )
        self.chk_distinta.select()
        self.chk_distinta.pack(anchor="w", padx=25, pady=4)

        self.chk_editor = ctk.CTkCheckBox(
            self.main_frame,
            text="Apri Editor Pallinature al termine (per numeri storici)",
            font=ctk.CTkFont(size=12),
            text_color="#38bdf8",
        )
        self.chk_editor.select()
        self.chk_editor.pack(anchor="w", padx=25, pady=(4, 14))

        # 7. Pulsanti Azione
        self.btn_frame = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        self.btn_frame.pack(fill="x", padx=25, pady=(6, 12))
        self.btn_frame.grid_columnconfigure((0, 1), weight=1)

        self.btn_cancel = ctk.CTkButton(
            self.btn_frame,
            text="Annulla",
            font=ctk.CTkFont(size=13),
            height=38,
            fg_color="#475569",
            hover_color="#64748b",
            command=self.destroy,
        )
        self.btn_cancel.grid(row=0, column=0, padx=(0, 8), sticky="ew")

        self.btn_confirm = ctk.CTkButton(
            self.btn_frame,
            text="Genera Esploso",
            font=ctk.CTkFont(size=13, weight="bold"),
            height=38,
            fg_color="#10b981",
            hover_color="#059669",
            command=self._conferma,
        )
        self.btn_confirm.grid(row=0, column=1, padx=(8, 0), sticky="ew")

        self.lift()
        self.focus_force()

    def _aggiungi_label(self, testo: str) -> None:
        ctk.CTkLabel(
            self.main_frame,
            text=testo,
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#f1f5f9",
        ).pack(anchor="w", padx=25, pady=(4, 2))

    def _on_slider_change(self, val: float) -> None:
        self.lbl_fattore_val.configure(text=f"{round(float(val), 1)}x")

    def _conferma(self) -> None:
        config = {
            "formato_foglio": self.seg_formato.get(),
            "orientamento": self.seg_orient.get(),
            "includi_sottogruppi": self.seg_struttura.get() == "Assieme + Sottogruppi",
            "modalita_esplosione": "radiale" if self.seg_modalita.get() == "Radiale" else "assi",
            "fattore_esplosione": round(float(self.slider_fattore.get()), 2),
            "esporta_pdf": bool(self.chk_pdf.get()),
            "esporta_distinta": bool(self.chk_distinta.get()),
            "apri_editor": bool(self.chk_editor.get()),
        }
        self.destroy()
        if self.on_confirm:
            self.on_confirm(config)
