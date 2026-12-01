"""
ui/dialogs/balloon_editor_dialog.py
Editor interattivo delle pallinature per l'esploso multipagina:
- Permette di modificare manualmente il numero di posizione/pallino mantenendo i nuovi codici Angeleri
  (utile per riprendere le numerazioni storiche degli esplosi vecchi, es. M1-0002).
- Supporta importazione ed esportazione della mappatura Codice -> Posizione via CSV.
- Applica le modifiche alla tavola .idw in Inventor e rigenera PDF + CSV/Excel aggiornati.
"""

import csv
from tkinter import filedialog
from typing import Any, Callable, Dict, List
import customtkinter as ctk


class BalloonEditorDialog(ctk.CTkToplevel):
    """Tabella editabile per rimappare i numeri di pallino e aggiornare la tavola .idw."""

    def __init__(
        self,
        parent,
        righe: List[Dict[str, Any]],
        nome_disegno: str = "Esploso.idw",
        on_apply: Callable[[List[Dict[str, Any]], bool, bool], None] = None,
    ):
        super().__init__(parent)

        self.title(f"Editor Pallinature - {nome_disegno}")
        self.geometry("860x600")
        self.minsize(760, 480)

        self.transient(parent)
        self.grab_set()

        self.righe_originali = [dict(r) for r in righe]
        self.on_apply = on_apply
        self.entry_widgets: List[ctk.CTkEntry] = []

        self.main_frame = ctk.CTkFrame(self, corner_radius=12, fg_color="#181824")
        self.main_frame.pack(fill="both", expand=True, padx=14, pady=14)

        # Header
        self.lbl_title = ctk.CTkLabel(
            self.main_frame,
            text=f"Editor Pallinature & Distinta — {nome_disegno}",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color="#38bdf8",
        )
        self.lbl_title.pack(pady=(12, 2))

        self.lbl_subtitle = ctk.CTkLabel(
            self.main_frame,
            text="Modifica i numeri nella colonna 'Posizione (Editabile)' per riprendere i riferimenti degli esplosi storici mantenendo la codifica nuova.",
            font=ctk.CTkFont(size=12),
            text_color="#94a3b8",
        )
        self.lbl_subtitle.pack(pady=(0, 10))

        # Toolbar CSV
        self.toolbar = ctk.CTkFrame(self.main_frame, fg_color="#1e293b", corner_radius=8)
        self.toolbar.pack(fill="x", padx=16, pady=(0, 10))

        self.btn_import_csv = ctk.CTkButton(
            self.toolbar,
            text="📥 Importa Mappatura CSV",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=32,
            fg_color="#2563eb",
            hover_color="#1d4ed8",
            command=self._importa_csv,
        )
        self.btn_import_csv.pack(side="left", padx=8, pady=6)

        self.btn_export_csv = ctk.CTkButton(
            self.toolbar,
            text="💾 Salva Mappatura CSV",
            font=ctk.CTkFont(size=12, weight="bold"),
            height=32,
            fg_color="#475569",
            hover_color="#64748b",
            command=self._esporta_csv,
        )
        self.btn_export_csv.pack(side="left", padx=4, pady=6)

        self.lbl_status = ctk.CTkLabel(
            self.toolbar,
            text=f"{len(self.righe_originali)} righe caricate",
            font=ctk.CTkFont(size=12),
            text_color="#cbd5e1",
        )
        self.lbl_status.pack(side="right", padx=12)

        # Intestazione tabella
        self.hdr_frame = ctk.CTkFrame(self.main_frame, fg_color="#0f172a", corner_radius=6)
        self.hdr_frame.pack(fill="x", padx=16, pady=(0, 4))
        col_specs = [
            ("Foglio", 170),
            ("Posizione (Editabile)", 135),
            ("Codice (Nuovo)", 175),
            ("Descrizione", 250),
            ("Q.tà", 60),
        ]
        for idx, (titolo, width) in enumerate(col_specs):
            lbl = ctk.CTkLabel(
                self.hdr_frame,
                text=titolo,
                width=width,
                anchor="w",
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color="#38bdf8",
            )
            lbl.grid(row=0, column=idx, padx=6, pady=6, sticky="w")

        # Corpo scrollabile
        self.scroll_frame = ctk.CTkScrollableFrame(self.main_frame, fg_color="#111827", corner_radius=8)
        self.scroll_frame.pack(fill="both", expand=True, padx=16, pady=(0, 10))

        self._popola_tabella()

        # Footer opzioni & applica
        self.footer = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        self.footer.pack(fill="x", padx=16, pady=(2, 10))

        self.chk_pdf = ctk.CTkCheckBox(
            self.footer,
            text="Rigenera PDF multipagina",
            font=ctk.CTkFont(size=12),
            text_color="#e2e8f0",
        )
        self.chk_pdf.select()
        self.chk_pdf.pack(side="left", padx=(0, 14))

        self.chk_excel = ctk.CTkCheckBox(
            self.footer,
            text="Rigenera CSV + Excel",
            font=ctk.CTkFont(size=12),
            text_color="#e2e8f0",
        )
        self.chk_excel.select()
        self.chk_excel.pack(side="left")

        self.btn_apply = ctk.CTkButton(
            self.footer,
            text="✅ Applica a Tavola & Rigenera PDF/Excel",
            font=ctk.CTkFont(size=13, weight="bold"),
            height=38,
            fg_color="#10b981",
            hover_color="#059669",
            command=self._applica,
        )
        self.btn_apply.pack(side="right")

        self.btn_close = ctk.CTkButton(
            self.footer,
            text="Chiudi",
            font=ctk.CTkFont(size=12),
            height=38,
            width=90,
            fg_color="#475569",
            hover_color="#64748b",
            command=self.destroy,
        )
        self.btn_close.pack(side="right", padx=8)

        self.lift()
        self.focus_force()

    def _popola_tabella(self) -> None:
        self.entry_widgets.clear()
        if not self.righe_originali:
            ctk.CTkLabel(
                self.scroll_frame,
                text="Nessuna riga distinta trovata nel disegno attivo.",
                text_color="#94a3b8",
            ).pack(pady=30)
            return

        for row_idx, r in enumerate(self.righe_originali):
            bg = "#1e293b" if row_idx % 2 == 0 else "#172033"
            row_fr = ctk.CTkFrame(self.scroll_frame, fg_color=bg, corner_radius=4)
            row_fr.pack(fill="x", pady=2, padx=2)

            ctk.CTkLabel(
                row_fr,
                text=str(r.get("Foglio", ""))[:24],
                width=170,
                anchor="w",
                font=ctk.CTkFont(size=11),
                text_color="#cbd5e1",
            ).grid(row=0, column=0, padx=6, pady=4, sticky="w")

            entry = ctk.CTkEntry(
                row_fr,
                width=135,
                height=28,
                font=ctk.CTkFont(size=12, weight="bold"),
                fg_color="#0f172a",
                text_color="#38bdf8",
                border_color="#334155",
            )
            entry.insert(0, str(r.get("Posizione", "")))
            entry.grid(row=0, column=1, padx=6, pady=4, sticky="w")
            self.entry_widgets.append(entry)

            ctk.CTkLabel(
                row_fr,
                text=str(r.get("Codice", ""))[:26],
                width=175,
                anchor="w",
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color="#f8fafc",
            ).grid(row=0, column=2, padx=6, pady=4, sticky="w")

            ctk.CTkLabel(
                row_fr,
                text=str(r.get("Descrizione", ""))[:36],
                width=250,
                anchor="w",
                font=ctk.CTkFont(size=11),
                text_color="#cbd5e1",
            ).grid(row=0, column=3, padx=6, pady=4, sticky="w")

            ctk.CTkLabel(
                row_fr,
                text=str(r.get("Quantita", "")),
                width=60,
                anchor="w",
                font=ctk.CTkFont(size=11),
                text_color="#cbd5e1",
            ).grid(row=0, column=4, padx=6, pady=4, sticky="w")

    def _raccogli_righe(self) -> List[Dict[str, Any]]:
        risultato = []
        for idx, r in enumerate(self.righe_originali):
            copia = dict(r)
            if idx < len(self.entry_widgets):
                copia["Posizione"] = self.entry_widgets[idx].get().strip()
            risultato.append(copia)
        return risultato

    def _importa_csv(self) -> None:
        path = filedialog.askopenfilename(
            title="Seleziona file CSV con mappatura Codice -> Posizione",
            filetypes=[("File CSV", "*.csv"), ("Tutti i file", "*.*")],
        )
        if not path:
            return

        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                sample = f.read(2048)
                f.seek(0)
                delim = ";" if sample.count(";") >= sample.count(",") else ","
                reader = csv.DictReader(f, delimiter=delim)
                mappa_cod_pos: Dict[str, str] = {}
                for row in reader:
                    norm = {str(k).strip().lower(): str(v).strip() for k, v in row.items() if k}
                    cod = norm.get("codice") or norm.get("part number") or norm.get("articolo") or ""
                    pos = norm.get("posizione") or norm.get("pos") or norm.get("item") or ""
                    if cod and pos:
                        mappa_cod_pos[cod.lower()] = pos

            aggiornati = 0
            for idx, r in enumerate(self.righe_originali):
                cod_riga = str(r.get("Codice", "")).strip().lower()
                if cod_riga in mappa_cod_pos and idx < len(self.entry_widgets):
                    self.entry_widgets[idx].delete(0, "end")
                    self.entry_widgets[idx].insert(0, mappa_cod_pos[cod_riga])
                    aggiornati += 1

            self.lbl_status.configure(text=f"Importato CSV: {aggiornati} posizioni aggiornate", text_color="#4ade80")
        except Exception as e:
            self.lbl_status.configure(text=f"Errore importazione CSV: {e}", text_color="#f87171")

    def _esporta_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Salva mappatura pallinature in CSV",
            defaultextension=".csv",
            filetypes=[("File CSV", "*.csv")],
        )
        if not path:
            return

        try:
            righe = self._raccogli_righe()
            colonne = ["Foglio", "Posizione", "Codice", "Descrizione", "Quantita", "Materiale"]
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=colonne, delimiter=";", extrasaction="ignore")
                writer.writeheader()
                for r in righe:
                    writer.writerow({k: r.get(k, "") for k in colonne})
            self.lbl_status.configure(text=f"Mappatura salvata in {path}", text_color="#4ade80")
        except Exception as e:
            self.lbl_status.configure(text=f"Errore salvataggio CSV: {e}", text_color="#f87171")

    def _applica(self) -> None:
        righe_aggiornate = self._raccogli_righe()
        rigenera_pdf = bool(self.chk_pdf.get())
        rigenera_excel = bool(self.chk_excel.get())
        self.destroy()
        if self.on_apply:
            self.on_apply(righe_aggiornate, rigenera_pdf, rigenera_excel)
