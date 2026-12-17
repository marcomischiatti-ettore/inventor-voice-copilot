"""
ui/dialogs/dwg_to_step_dialog.py
Finestra di dialogo modale per importare file DWG/DXF (singoli o in batch da cartella)
in Inventor come parti 3D (.ipt) ed esportarle in formato STEP (.step).
"""

import os
from tkinter import filedialog
from typing import Any, Callable, Dict, List, Optional
import customtkinter as ctk

from commands.dwg_to_step_commands import (
    DEFAULT_EXCLUDED_LAYERS,
    DEFAULT_GREENMIX_DIR,
    leggi_versione_dwg,
    scansiona_cartella_dwg,
)


class DwgToStepDialog(ctk.CTkToplevel):
    """Modale di scansione, configurazione spessori/azioni e conversione DWG/DXF -> IPT/STEP."""

    def __init__(
        self,
        parent,
        on_start: Callable[[List[Dict[str, Any]], str, List[str], bool], None],
        initial_folder: Optional[str] = None,
    ):
        super().__init__(parent)

        self.title("Convertitore DWG / DXF → 3D Inventor (.IPT + .STEP)")
        self.geometry("980x700")
        self.minsize(860, 560)

        self.transient(parent)
        self.grab_set()

        self.on_start = on_start
        self.righe_dati: List[Dict[str, Any]] = []
        self.row_controls: List[Dict[str, Any]] = []

        src_default = initial_folder or (
            DEFAULT_GREENMIX_DIR if os.path.exists(DEFAULT_GREENMIX_DIR) else os.getcwd()
        )
        out_default = os.path.join(src_default, "OUT_3D_STEP")

        self.main_frame = ctk.CTkFrame(self, corner_radius=12, fg_color="#181824")
        self.main_frame.pack(fill="both", expand=True, padx=14, pady=14)

        # Header
        ctk.CTkLabel(
            self.main_frame,
            text="Importa DWG / DXF → Parte 3D (.IPT) & STEP",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color="#38bdf8",
        ).pack(pady=(12, 2))

        ctk.CTkLabel(
            self.main_frame,
            text="Importa i disegni 2D filtrando quote/cartiglio. I DWG multi-vista vengono salvati come schizzo pulito (.ipt) per selezionare in sicurezza la vista in Inventor.",
            font=ctk.CTkFont(size=12),
            text_color="#94a3b8",
        ).pack(pady=(0, 10))

        # 1. Pannello Percorsi & Opzioni Scan
        top_box = ctk.CTkFrame(self.main_frame, fg_color="#1e293b", corner_radius=8)
        top_box.pack(fill="x", padx=16, pady=(0, 8))
        top_box.grid_columnconfigure(1, weight=1)

        # Riga Sorgente
        ctk.CTkLabel(top_box, text="Cartella DWG:", font=ctk.CTkFont(size=12, weight="bold"), text_color="#e2e8f0").grid(
            row=0, column=0, padx=(10, 6), pady=(8, 4), sticky="w"
        )
        self.ent_src = ctk.CTkEntry(top_box, height=30, fg_color="#0f172a", border_color="#334155")
        self.ent_src.insert(0, src_default)
        self.ent_src.grid(row=0, column=1, padx=4, pady=(8, 4), sticky="ew")

        src_btns = ctk.CTkFrame(top_box, fg_color="transparent")
        src_btns.grid(row=0, column=2, padx=(4, 10), pady=(8, 4))
        ctk.CTkButton(src_btns, text="📂 Sfoglia", width=90, height=30, command=self._sfoglia_sorgente).pack(side="left", padx=2)
        ctk.CTkButton(src_btns, text="🔄 Scansiona", width=95, height=30, fg_color="#2563eb", command=self._scansiona).pack(
            side="left", padx=2
        )
        ctk.CTkButton(src_btns, text="📄 Singolo File", width=105, height=30, fg_color="#475569", command=self._scegli_singolo).pack(
            side="left", padx=2
        )

        # Riga Output
        ctk.CTkLabel(top_box, text="Cartella Output:", font=ctk.CTkFont(size=12, weight="bold"), text_color="#e2e8f0").grid(
            row=1, column=0, padx=(10, 6), pady=4, sticky="w"
        )
        self.ent_out = ctk.CTkEntry(top_box, height=30, fg_color="#0f172a", border_color="#334155")
        self.ent_out.insert(0, out_default)
        self.ent_out.grid(row=1, column=1, padx=4, pady=4, sticky="ew")
        ctk.CTkButton(top_box, text="💾 Sfoglia Output", width=130, height=30, fg_color="#475569", command=self._sfoglia_output).grid(
            row=1, column=2, padx=(4, 10), pady=4, sticky="w"
        )

        # Riga Layer esclusi + Checkboxes
        ctk.CTkLabel(top_box, text="Layer esclusi:", font=ctk.CTkFont(size=12, weight="bold"), text_color="#e2e8f0").grid(
            row=2, column=0, padx=(10, 6), pady=(4, 8), sticky="w"
        )
        self.ent_layers = ctk.CTkEntry(top_box, height=28, fg_color="#0f172a", border_color="#334155")
        self.ent_layers.insert(0, ", ".join(DEFAULT_EXCLUDED_LAYERS))
        self.ent_layers.grid(row=2, column=1, padx=4, pady=(4, 8), sticky="ew")

        chk_box = ctk.CTkFrame(top_box, fg_color="transparent")
        chk_box.grid(row=2, column=2, padx=(4, 10), pady=(4, 8), sticky="w")
        self.chk_old = ctk.CTkCheckBox(chk_box, text="Includi OLD/Prot.", font=ctk.CTkFont(size=11), command=self._scansiona)
        self.chk_old.pack(side="left", padx=(0, 8))
        self.chk_close = ctk.CTkCheckBox(chk_box, text="Chiudi parti batch", font=ctk.CTkFont(size=11))
        self.chk_close.select()
        self.chk_close.pack(side="left")

        # 2. Barra azioni rapide globali
        quick_bar = ctk.CTkFrame(self.main_frame, fg_color="#111827", corner_radius=8)
        quick_bar.pack(fill="x", padx=16, pady=(0, 8))

        ctk.CTkLabel(quick_bar, text="Spessore default (mm):", font=ctk.CTkFont(size=12), text_color="#cbd5e1").pack(
            side="left", padx=(10, 4), pady=6
        )
        self.ent_def_sp = ctk.CTkEntry(quick_bar, width=65, height=28, fg_color="#0f172a")
        self.ent_def_sp.insert(0, "10")
        self.ent_def_sp.pack(side="left", padx=4, pady=6)

        self.opt_def_mod = ctk.CTkOptionMenu(
            quick_bar,
            values=["Solo Schizzo", "Estrudi + STEP"],
            width=140,
            height=28,
            fg_color="#334155",
        )
        self.opt_def_mod.set("Solo Schizzo")
        self.opt_def_mod.pack(side="left", padx=6, pady=6)

        ctk.CTkButton(quick_bar, text="Applica a tutti", width=110, height=28, fg_color="#2563eb", command=self._applica_a_tutti).pack(
            side="left", padx=4, pady=6
        )
        ctk.CTkButton(quick_bar, text="Sel. Tutti", width=85, height=28, fg_color="#475569", command=lambda: self._imposta_selezione(True)).pack(
            side="left", padx=4, pady=6
        )
        ctk.CTkButton(quick_bar, text="Nessuno", width=80, height=28, fg_color="#475569", command=lambda: self._imposta_selezione(False)).pack(
            side="left", padx=4, pady=6
        )

        self.lbl_status = ctk.CTkLabel(quick_bar, text="Pronto", font=ctk.CTkFont(size=12), text_color="#38bdf8")
        self.lbl_status.pack(side="right", padx=12)

        # 3. Intestazione tabella
        hdr = ctk.CTkFrame(self.main_frame, fg_color="#0f172a", corner_radius=6)
        hdr.pack(fill="x", padx=16, pady=(0, 3))
        cols = [("Sel", 40), ("File DWG / DXF", 380), ("Ver.", 70), ("PDF", 55), ("Spess. (mm)", 100), ("Azione", 150)]
        for idx, (tit, w) in enumerate(cols):
            ctk.CTkLabel(hdr, text=tit, width=w, anchor="w", font=ctk.CTkFont(size=12, weight="bold"), text_color="#38bdf8").grid(
                row=0, column=idx, padx=6, pady=5, sticky="w"
            )

        # 4. Corpo scrollabile
        self.scroll_frame = ctk.CTkScrollableFrame(self.main_frame, fg_color="#111827", corner_radius=8)
        self.scroll_frame.pack(fill="both", expand=True, padx=16, pady=(0, 10))

        # 5. Footer
        footer = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        footer.pack(fill="x", padx=16, pady=(0, 10))

        ctk.CTkButton(
            footer,
            text="Annulla",
            width=110,
            height=38,
            fg_color="#475569",
            hover_color="#64748b",
            command=self.destroy,
        ).pack(side="left")

        ctk.CTkButton(
            footer,
            text="⚙️ Avvia Conversione DWG → IPT/STEP",
            height=38,
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="#10b981",
            hover_color="#059669",
            command=self._avvia,
        ).pack(side="right")

        # Scansione iniziale se cartella esistente
        if os.path.exists(src_default):
            self.after(50, self._scansiona)

        self.lift()
        self.focus_force()

    def _sfoglia_sorgente(self) -> None:
        folder = filedialog.askdirectory(title="Seleziona cartella contenente file DWG/DXF")
        if folder:
            self.ent_src.delete(0, "end")
            self.ent_src.insert(0, folder)
            self.ent_out.delete(0, "end")
            self.ent_out.insert(0, os.path.join(folder, "OUT_3D_STEP"))
            self._scansiona()

    def _sfoglia_output(self) -> None:
        folder = filedialog.askdirectory(title="Seleziona cartella di destinazione (.ipt / .step)")
        if folder:
            self.ent_out.delete(0, "end")
            self.ent_out.insert(0, folder)

    def _scegli_singolo(self) -> None:
        fp = filedialog.askopenfilename(
            title="Seleziona un file DWG o DXF",
            filetypes=[("Disegni CAD", "*.dwg *.dxf"), ("Tutti i file", "*.*")],
        )
        if not fp:
            return
        folder = os.path.dirname(fp)
        fname = os.path.basename(fp)
        codice = os.path.splitext(fname)[0]
        ha_pdf = os.path.exists(os.path.join(folder, f"{codice}.pdf"))
        self.righe_dati = [{
            "path": fp,
            "filename": fname,
            "rel_path": fname,
            "codice": codice,
            "versione": leggi_versione_dwg(fp),
            "ha_pdf": ha_pdf,
            "size_kb": round(os.path.getsize(fp) / 1024.0, 1),
        }]
        self.ent_src.delete(0, "end")
        self.ent_src.insert(0, folder)
        self.ent_out.delete(0, "end")
        self.ent_out.insert(0, os.path.join(folder, "OUT_3D_STEP"))
        self._popola_tabella(seleziona_tutti=True)

    def _scansiona(self) -> None:
        folder = self.ent_src.get().strip()
        includi_old = bool(self.chk_old.get())
        self.righe_dati = scansiona_cartella_dwg(folder, includi_old=includi_old)
        self._popola_tabella(seleziona_tutti=False)

    def _popola_tabella(self, seleziona_tutti: bool = False) -> None:
        for w in self.scroll_frame.winfo_children():
            w.destroy()
        self.row_controls.clear()

        if not self.righe_dati:
            self.lbl_status.configure(text="0 file DWG/DXF trovati", text_color="#fbbf24")
            ctk.CTkLabel(
                self.scroll_frame,
                text="Nessun file .dwg o .dxf trovato nel percorso indicato.",
                text_color="#94a3b8",
            ).pack(pady=30)
            return

        sp_def = self.ent_def_sp.get().strip() or "10"
        mod_def = self.opt_def_mod.get()

        for idx, item in enumerate(self.righe_dati):
            bg = "#1e293b" if idx % 2 == 0 else "#172033"
            row_fr = ctk.CTkFrame(self.scroll_frame, fg_color=bg, corner_radius=4)
            row_fr.pack(fill="x", pady=2, padx=2)

            chk = ctk.CTkCheckBox(row_fr, text="", width=40)
            if seleziona_tutti:
                chk.select()
            chk.grid(row=0, column=0, padx=6, pady=4, sticky="w")

            ctk.CTkLabel(
                row_fr,
                text=item["rel_path"][-54:],
                width=380,
                anchor="w",
                font=ctk.CTkFont(size=11),
                text_color="#f8fafc",
            ).grid(row=0, column=1, padx=6, pady=4, sticky="w")

            ctk.CTkLabel(
                row_fr,
                text=item.get("versione", "DWG"),
                width=70,
                anchor="w",
                font=ctk.CTkFont(size=11),
                text_color="#94a3b8",
            ).grid(row=0, column=2, padx=6, pady=4, sticky="w")

            ctk.CTkLabel(
                row_fr,
                text="Sì" if item.get("ha_pdf") else "No",
                width=55,
                anchor="w",
                font=ctk.CTkFont(size=11),
                text_color="#4ade80" if item.get("ha_pdf") else "#94a3b8",
            ).grid(row=0, column=3, padx=6, pady=4, sticky="w")

            ent_sp = ctk.CTkEntry(row_fr, width=100, height=26, fg_color="#0f172a", border_color="#334155")
            ent_sp.insert(0, sp_def)
            ent_sp.grid(row=0, column=4, padx=6, pady=4, sticky="w")

            opt_mod = ctk.CTkOptionMenu(
                row_fr,
                values=["Solo Schizzo", "Estrudi + STEP"],
                width=150,
                height=26,
                fg_color="#334155",
            )
            ext = os.path.splitext(item.get("filename", ""))[1].lower()
            opt_mod.set("Estrudi + STEP" if ext == ".dxf" else "Solo Schizzo")
            opt_mod.grid(row=0, column=5, padx=6, pady=4, sticky="w")

            self.row_controls.append({
                "item": item,
                "chk": chk,
                "ent_sp": ent_sp,
                "opt_mod": opt_mod,
            })

        self.lbl_status.configure(text=f"{len(self.righe_dati)} file pronti", text_color="#4ade80")

    def _applica_a_tutti(self) -> None:
        sp = self.ent_def_sp.get().strip() or "10"
        mod = self.opt_def_mod.get()
        for rc in self.row_controls:
            rc["ent_sp"].delete(0, "end")
            rc["ent_sp"].insert(0, sp)
            rc["opt_mod"].set(mod)

    def _imposta_selezione(self, attiva: bool) -> None:
        for rc in self.row_controls:
            if attiva:
                rc["chk"].select()
            else:
                rc["chk"].deselect()

    def _avvia(self) -> None:
        selezionati: List[Dict[str, Any]] = []
        for rc in self.row_controls:
            if not rc["chk"].get():
                continue
            sp_txt = rc["ent_sp"].get().strip().replace(",", ".")
            try:
                sp_val = float(sp_txt) if sp_txt else 10.0
            except ValueError:
                sp_val = 10.0
            mod_str = "estrudi" if rc["opt_mod"].get() == "Estrudi + STEP" else "solo_schizzo"
            selezionati.append({
                "path": rc["item"]["path"],
                "codice": rc["item"]["codice"],
                "spessore_mm": sp_val,
                "modalita": mod_str,
            })

        if not selezionati:
            self.lbl_status.configure(text="Seleziona almeno 1 file!", text_color="#f87171")
            return

        output_dir = self.ent_out.get().strip()
        raw_layers = self.ent_layers.get().strip()
        layer_esclusi = [x.strip() for x in raw_layers.split(",") if x.strip()]
        chiudi_dopo = bool(self.chk_close.get())

        self.destroy()
        if self.on_start:
            self.on_start(selezionati, output_dir, layer_esclusi, chiudi_dopo)
