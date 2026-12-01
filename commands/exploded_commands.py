"""
commands/exploded_commands.py
Pipeline di automazione COM per Autodesk Inventor:
- Esplosione non distruttiva su copia dell'assieme (.iam) per gruppi (Livello 1) e sottogruppi
- Creazione tavola multipagina (.idw) su template aziendale MODELLO_TAVOLA.idw:
    * Foglio 1: Assieme Principale esploso (vista isometrica, distinta strutturata, pallinatura)
    * Fogli 2..N: Un foglio per ciascun sottogruppo esploso nei suoi ricambi
- Esportazione PDF vettoriale multipagina per clienti e gestionale Angeleri
- Esportazione Distinta Componenti in CSV + Excel (.xlsx)
- Lettura e modifica interattiva delle pallinature (recupero numerazione storica es. M1-0002 con nuovi codici)
"""

import csv
import math
import os
from typing import Any, Dict, List, Optional, Tuple

from commands.drawing_commands import (
    MAPPA_FORMATI_FOGLIO,
    MAPPA_ORIENTAMENTO,
    compila_campi_cartiglio,
    get_inventor_app_safe,
    get_template_path,
    kA3DrawingSheetSize,
    kAssemblyDocumentObject,
    kCustomDrawingSheetSize,
    kDrawingDocumentObject,
    kLandscapePageOrientation,
    kPartDocumentObject,
)

# ViewOrientationTypeEnum
kIsoTopRightViewOrientation = 10759
kIsoTopLeftViewOrientation = 10760

# DrawingViewStyleEnum
kHiddenLineRemovedDrawingViewStyle = 32258
kShadedDrawingViewStyle = 32259

# PartsListLevelEnum
kStructured = 46593
kPartsOnly = 46594

# PDF Translator AddIn & Print Options
PDF_ADDIN_GUID = "{0AC6FD96-2F4D-42CE-8BE0-8AEA580399E4}"
kPrintAllSheets = 14082
kFileBrowseIOMechanism = 13059


def _nome_file_sicuro(nome: str, max_len: int = 40) -> str:
    """Restituisce un nome sicuro per file e fogli Inventor."""
    pulito = "".join(c if c.isalnum() or c in ("-", "_", " ") else "_" for c in str(nome)).strip()
    return (pulito or "Gruppo")[:max_len]


def _estrai_centro_e_diagonale(occ) -> Optional[Tuple[Tuple[float, float, float], float]]:
    """Calcola centro (x, y, z) e diagonale di ingombro di una ComponentOccurrence."""
    try:
        rb = occ.RangeBox
        pmin = rb.MinPoint
        pmax = rb.MaxPoint
        cx = (pmin.X + pmax.X) * 0.5
        cy = (pmin.Y + pmax.Y) * 0.5
        cz = (pmin.Z + pmax.Z) * 0.5
        dx = pmax.X - pmin.X
        dy = pmax.Y - pmin.Y
        dz = pmax.Z - pmin.Z
        diag = math.sqrt(dx * dx + dy * dy + dz * dz)
        return (cx, cy, cz), diag
    except Exception:
        return None


def _sopprimi_vincoli_copia(asm_def) -> None:
    """Sopprime tutti i vincoli e giunti nella copia esplosa per liberare i gradi di libertà."""
    try:
        for i in range(1, asm_def.Constraints.Count + 1):
            try:
                asm_def.Constraints.Item(i).Suppressed = True
            except Exception:
                pass
    except Exception:
        pass
    try:
        for i in range(1, asm_def.Joints.Count + 1):
            try:
                asm_def.Joints.Item(i).Suppressed = True
            except Exception:
                pass
    except Exception:
        pass


def esplodi_assieme_copia(
    inv_app,
    asm_doc,
    output_dir: str,
    fattore_esplosione: float = 1.6,
    modalita: str = "assi",
) -> str:
    """
    Salva una copia non distruttiva '<Nome>_ESPLOSO.iam' in output_dir e trasla
    le occorrenze di primo livello verso l'esterno lungo gli assi o radialmente.
    """
    os.makedirs(output_dir, exist_ok=True)
    base_name = os.path.splitext(getattr(asm_doc, "DisplayName", "Assieme"))[0]
    copy_path = os.path.join(output_dir, f"{_nome_file_sicuro(base_name, 60)}_ESPLOSO.iam")

    asm_doc.SaveAs(copy_path, True)
    copy_doc = inv_app.Documents.Open(copy_path, False)

    try:
        asm_def = copy_doc.ComponentDefinition
        _sopprimi_vincoli_copia(asm_def)

        occs = asm_def.Occurrences
        dati_occs = []
        for i in range(1, occs.Count + 1):
            occ = occs.Item(i)
            try:
                if not occ.Visible or occ.Suppressed:
                    continue
            except Exception:
                continue
            info = _estrai_centro_e_diagonale(occ)
            if info is not None:
                dati_occs.append((occ, info[0], info[1]))

        if len(dati_occs) > 1:
            # Centro geometrico globale dell'assieme
            gx = sum(d[1][0] for d in dati_occs) / len(dati_occs)
            gy = sum(d[1][1] for d in dati_occs) / len(dati_occs)
            gz = sum(d[1][2] for d in dati_occs) / len(dati_occs)

            # Individua l'occorrenza più centrale / grande da mantenere ancorata
            ancora = min(
                dati_occs,
                key=lambda d: (
                    (d[1][0] - gx) ** 2 + (d[1][1] - gy) ** 2 + (d[1][2] - gz) ** 2
                ) / max(d[2], 0.1),
            )[0]

            tg = inv_app.TransientGeometry
            k_esp = max(float(fattore_esplosione) - 1.0, 0.2)

            for idx, (occ, (cx, cy, cz), diag) in enumerate(dati_occs):
                try:
                    occ.Grounded = False
                except Exception:
                    pass

                if occ == ancora:
                    try:
                        occ.Grounded = True
                    except Exception:
                        pass
                    continue

                vx, vy, vz = cx - gx, cy - gy, cz - gz
                dist = math.sqrt(vx * vx + vy * vy + vz * vz)

                if dist < 1e-4:
                    # Componenti concentrici: distribuisci lungo un asse alternato
                    asse = idx % 3
                    vx = 1.0 if asse == 0 else 0.0
                    vy = 1.0 if asse == 1 else 0.0
                    vz = 1.0 if asse == 2 else 0.0
                    dist = 1.0

                step_extra = max(diag * 0.35 * k_esp, 1.5)
                if modalita == "radiale":
                    tx = vx * k_esp + (vx / dist) * step_extra
                    ty = vy * k_esp + (vy / dist) * step_extra
                    tz = vz * k_esp + (vz / dist) * step_extra
                else:
                    # Esplosione pulita lungo l'asse cartesiano dominante
                    ax, ay, az = abs(vx), abs(vy), abs(vz)
                    tx = ty = tz = 0.0
                    if ax >= ay and ax >= az:
                        segno = 1.0 if vx >= 0 else -1.0
                        tx = vx * k_esp + segno * step_extra
                    elif ay >= ax and ay >= az:
                        segno = 1.0 if vy >= 0 else -1.0
                        ty = vy * k_esp + segno * step_extra
                    else:
                        segno = 1.0 if vz >= 0 else -1.0
                        tz = vz * k_esp + segno * step_extra

                try:
                    mat = occ.Transformation
                    vec_attuale = mat.Translation
                    nuovo_vec = tg.CreateVector(
                        vec_attuale.X + tx,
                        vec_attuale.Y + ty,
                        vec_attuale.Z + tz,
                    )
                    mat.SetTranslation(nuovo_vec)
                    occ.Transformation = mat
                except Exception:
                    pass

                try:
                    occ.Grounded = True
                except Exception:
                    pass

        copy_doc.Update2(True)
        copy_doc.Save()
    finally:
        try:
            copy_doc.Close(True)
        except Exception:
            pass

    return copy_path


def _punto_perimetro_pallino(tg, iso_view, idx: int, tot: int):
    """Calcola un punto esterno ordinato lungo il perimetro della vista isometrica."""
    cx = iso_view.Center.X
    cy = iso_view.Center.Y
    vw = max(getattr(iso_view, "Width", 10.0), 4.0)
    vh = max(getattr(iso_view, "Height", 10.0), 4.0)
    margine = 1.8

    lato = idx % 4
    passo = (idx // 4) / max(tot / 4.0, 1.0) - 0.45
    if lato == 0:  # Destra
        return tg.CreatePoint2d(cx + vw * 0.5 + margine, cy + passo * vh * 0.8)
    if lato == 1:  # Sinistra
        return tg.CreatePoint2d(cx - vw * 0.5 - margine, cy + passo * vh * 0.8)
    if lato == 2:  # Alto
        return tg.CreatePoint2d(cx + passo * vw * 0.8, cy + vh * 0.5 + margine)
    # Basso
    return tg.CreatePoint2d(cx + passo * vw * 0.8, cy - vh * 0.5 - margine)


def aggiungi_pallinatura_automatica(inv_app, sheet, iso_view) -> int:
    """
    Aggiunge un pallino per ciascuna occorrenza unica di primo livello visibile nella vista,
    distribuendo i leader attorno alla vista per ridurre le sovrapposizioni.
    """
    if iso_view is None:
        return 0

    try:
        ref_doc = iso_view.ReferencedDocumentDescriptor.ReferencedDocument
        occs = ref_doc.ComponentDefinition.Occurrences
    except Exception:
        return 0

    tg = inv_app.TransientGeometry
    to = inv_app.TransientObjects

    occorrenze_valide = []
    visti_doc = set()
    for i in range(1, occs.Count + 1):
        occ = occs.Item(i)
        try:
            if not occ.Visible or occ.Suppressed:
                continue
            doc_key = occ.Definition.Document.FullFileName.lower()
            if doc_key in visti_doc:
                continue
            visti_doc.add(doc_key)
            occorrenze_valide.append(occ)
        except Exception:
            continue

    count = 0
    tot = max(len(occorrenze_valide), 1)
    for idx, occ in enumerate(occorrenze_valide):
        try:
            curves = iso_view.DrawingCurves(occ)
            if curves.Count == 0:
                continue
            curve = curves.Item(1)
            try:
                intent = sheet.CreateGeometryIntent(curve)
            except Exception:
                intent = sheet.CreateGeometryIntent(curve, getattr(curve, "MidPoint", None))

            pt_ext = _punto_perimetro_pallino(tg, iso_view, idx, tot)
            leader_pts = to.CreateObjectCollection()
            leader_pts.Add(pt_ext)
            leader_pts.Add(intent)
            sheet.Balloons.Add(leader_pts)
            count += 1
        except Exception:
            continue

    return count


def _mappa_colonne_parts_list(parts_list) -> Dict[str, int]:
    """Mappa flessibilmente gli indici di colonna della PartsList (italiano/inglese)."""
    mappa: Dict[str, int] = {}
    try:
        cols = parts_list.PartsListColumns
        for c_idx in range(1, cols.Count + 1):
            titolo = str(cols.Item(c_idx).Title).strip().lower()
            if titolo in ("item", "pos", "pos.", "posizione", "n.", "rif", "rif.") or "pos" in titolo or "item" in titolo:
                mappa.setdefault("Posizione", c_idx)
            elif any(k in titolo for k in ("part number", "codice", "numero parte", "articolo", "cod.")):
                mappa.setdefault("Codice", c_idx)
            elif any(k in titolo for k in ("description", "descrizione", "descr.")):
                mappa.setdefault("Descrizione", c_idx)
            elif any(k in titolo for k in ("qty", "q.t", "quantit")):
                mappa.setdefault("Quantita", c_idx)
            elif any(k in titolo for k in ("material", "materiale", "mat.")):
                mappa.setdefault("Materiale", c_idx)
    except Exception:
        pass
    return mappa


def _estrai_righe_parts_list_foglio(sheet) -> List[Dict[str, Any]]:
    """Estrae tutte le righe della prima PartsList presente su uno Sheet."""
    righe: List[Dict[str, Any]] = []
    if sheet.PartsLists.Count == 0:
        return righe

    pl = sheet.PartsLists.Item(1)
    mappa = _mappa_colonne_parts_list(pl)
    sheet_name = getattr(sheet, "Name", "Foglio")

    for r_idx in range(1, pl.PartsListRows.Count + 1):
        row = pl.PartsListRows.Item(r_idx)
        try:
            if not row.Visible:
                continue
        except Exception:
            pass

        def _val(chiave: str, fallback_idx: int) -> str:
            c_i = mappa.get(chiave, fallback_idx)
            try:
                if 1 <= c_i <= row.Count:
                    return str(row.Item(c_i).Value).strip()
            except Exception:
                pass
            return ""

        righe.append({
            "Foglio": sheet_name,
            "RowIndex": r_idx,
            "Posizione": _val("Posizione", 1),
            "Quantita": _val("Quantita", 2),
            "Codice": _val("Codice", 3),
            "Descrizione": _val("Descrizione", 4),
            "Materiale": _val("Materiale", 5) if "Materiale" in mappa else "",
        })
    return righe


def esporta_pdf_multipagina(inv_app, draw_doc, pdf_path: str) -> bool:
    """Esporta tutti i fogli del DrawingDocument in un unico PDF vettoriale multipagina."""
    os.makedirs(os.path.dirname(os.path.abspath(pdf_path)), exist_ok=True)
    try:
        pdf_addin = inv_app.ApplicationAddIns.ItemById(PDF_ADDIN_GUID)
        to = inv_app.TransientObjects
        context = to.CreateTranslationContext()
        context.Type = kFileBrowseIOMechanism
        options = to.CreateNameValueMap()
        data_medium = to.CreateDataMedium()
        data_medium.FileName = pdf_path

        if pdf_addin.HasSaveCopyAsOptions(draw_doc, context, options):
            options.Value["All_Color_AS_Black"] = 0
            options.Value["Remove_Line_Weights"] = 0
            options.Value["Vector_Resolution"] = 400
            options.Value["Sheet_Range"] = kPrintAllSheets

        pdf_addin.SaveCopyAs(draw_doc, context, options, data_medium)
        return os.path.exists(pdf_path)
    except Exception:
        try:
            draw_doc.SaveAs(pdf_path, True)
            return os.path.exists(pdf_path)
        except Exception:
            return False


def esporta_distinta_csv_excel(righe: List[Dict[str, Any]], base_path: str) -> Tuple[str, str]:
    """
    Esporta la distinta esplosa in CSV (separatore ';', utf-8-sig) ed Excel (.xlsx) con openpyxl.
    Colonne: Foglio, Posizione, Codice, Descrizione, Quantita, Materiale.
    """
    os.makedirs(os.path.dirname(os.path.abspath(base_path)), exist_ok=True)
    colonne = ["Foglio", "Posizione", "Codice", "Descrizione", "Quantita", "Materiale"]

    csv_path = f"{base_path}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=colonne, delimiter=";", extrasaction="ignore")
        writer.writeheader()
        for r in righe:
            writer.writerow({k: r.get(k, "") for k in colonne})

    xlsx_path = f"{base_path}.xlsx"
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Distinta Esplosi"

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    ws.append(colonne)
    for col_idx in range(1, len(colonne) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for r in righe:
        ws.append([r.get(k, "") for k in colonne])

    for col_cells in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col_cells), default=10)
        ws.column_dimensions[col_cells[0].column_letter].width = min(max(max_len + 4, 12), 45)

    wb.save(xlsx_path)
    return csv_path, xlsx_path


def _dati_mock_esploso() -> List[Dict[str, Any]]:
    """Dati simulati realistici (Assieme + 2 Sottogruppi) per test_mode."""
    return [
        {"Foglio": "Foglio 1 - Assieme", "RowIndex": 1, "Posizione": "1", "Codice": "M1-0002-GRP01", "Descrizione": "Gruppo Motoriduttore", "Quantita": "1", "Materiale": "Acciaio / Alluminio"},
        {"Foglio": "Foglio 1 - Assieme", "RowIndex": 2, "Posizione": "2", "Codice": "M1-0002-GRP02", "Descrizione": "Gruppo Rulliera", "Quantita": "1", "Materiale": "Inox AISI 304"},
        {"Foglio": "Gruppo - GRP01", "RowIndex": 1, "Posizione": "1", "Codice": "ANG-2026-0101", "Descrizione": "Flangia Motore", "Quantita": "1", "Materiale": "Alluminio 6082"},
        {"Foglio": "Gruppo - GRP01", "RowIndex": 2, "Posizione": "2", "Codice": "ANG-2026-0102", "Descrizione": "Albero Trasmissione", "Quantita": "1", "Materiale": "Acciaio C45"},
        {"Foglio": "Gruppo - GRP02", "RowIndex": 1, "Posizione": "1", "Codice": "ANG-2026-0201", "Descrizione": "Rullo Folle Ø50", "Quantita": "4", "Materiale": "Acciaio Zincato"},
        {"Foglio": "Gruppo - GRP02", "RowIndex": 2, "Posizione": "2", "Codice": "ANG-2026-0202", "Descrizione": "Cuscinetto 6204-2RS", "Quantita": "8", "Materiale": "Acciaio Cromo"},
    ]


def leggi_distinta_tavola(draw_doc=None, test_mode: bool = False) -> Dict[str, Any]:
    """
    Legge tutte le righe delle Distinte Componenti (PartsList) presenti su tutti i fogli
    del disegno .idw attivo, per consentire la modifica interattiva delle pallinature.
    """
    if test_mode:
        return {
            "successo": True,
            "righe": _dati_mock_esploso(),
            "nome_disegno": "M1-0002_ESPLOSI_SIMULATO.idw",
            "errore": None,
        }

    inv_app = get_inventor_app_safe()
    if not inv_app:
        return {"successo": False, "righe": [], "errore": "Impossibile connettersi ad Autodesk Inventor."}

    if draw_doc is None:
        try:
            active_doc = inv_app.ActiveDocument
            if active_doc and active_doc.DocumentType == kDrawingDocumentObject:
                draw_doc = active_doc
        except Exception:
            pass

    if draw_doc is None:
        try:
            for i in range(1, inv_app.Documents.Count + 1):
                d = inv_app.Documents.Item(i)
                if d.DocumentType == kDrawingDocumentObject and "modello" not in d.DisplayName.lower():
                    draw_doc = d
                    break
        except Exception:
            pass

    if draw_doc is None:
        return {"successo": False, "righe": [], "errore": "Nessun disegno .idw aperto in Inventor."}

    righe_totali: List[Dict[str, Any]] = []
    for s_idx in range(1, draw_doc.Sheets.Count + 1):
        sheet = draw_doc.Sheets.Item(s_idx)
        righe_totali.extend(_estrai_righe_parts_list_foglio(sheet))

    return {
        "successo": True,
        "righe": righe_totali,
        "nome_disegno": getattr(draw_doc, "DisplayName", "Tavola.idw"),
        "errore": None,
    }


def applica_pallinature_personalizzate(
    righe_modificate: List[Dict[str, Any]],
    draw_doc=None,
    esporta_pdf: bool = True,
    esporta_distinta: bool = True,
    output_dir: Optional[str] = None,
    test_mode: bool = False,
) -> Dict[str, Any]:
    """
    Applica le numerazioni pallino personalizzate (es. numeri esploso vecchio M1-0002)
    alle PartsList di ogni foglio e riallinea i pallini mantenendo la codifica nuova.
    Se richiesto, rigenera PDF multipagina e CSV/Excel aggiornati.
    """
    if test_mode:
        csv_path, xlsx_path = ("", "")
        if output_dir:
            base = os.path.join(output_dir, "Distinta_Esplosi_Aggiornata")
            csv_path, xlsx_path = esporta_distinta_csv_excel(righe_modificate, base)
        return {
            "successo": True,
            "modifiche_applicate": len(righe_modificate),
            "csv_path": csv_path,
            "xlsx_path": xlsx_path,
            "pdf_path": os.path.join(output_dir, "Esploso_Aggiornato.pdf") if (output_dir and esporta_pdf) else "",
            "dettagli": f"Simulazione aggiornamento {len(righe_modificate)} pallinature completata.",
            "errore": None,
        }

    inv_app = get_inventor_app_safe()
    if not inv_app:
        return {"successo": False, "errore": "Impossibile connettersi ad Autodesk Inventor."}

    if draw_doc is None:
        try:
            active_doc = inv_app.ActiveDocument
            if active_doc and active_doc.DocumentType == kDrawingDocumentObject:
                draw_doc = active_doc
        except Exception:
            pass

    if draw_doc is None:
        return {"successo": False, "errore": "Nessun disegno .idw attivo per applicare le pallinature."}

    # Raggruppa le righe modificate per nome foglio
    per_foglio: Dict[str, List[Dict[str, Any]]] = {}
    for r in righe_modificate:
        per_foglio.setdefault(r.get("Foglio", ""), []).append(r)

    trans = inv_app.TransactionManager.StartTransaction(draw_doc, "Copilot_ModificaPallinature")
    modifiche = 0
    try:
        for s_idx in range(1, draw_doc.Sheets.Count + 1):
            sheet = draw_doc.Sheets.Item(s_idx)
            s_name = getattr(sheet, "Name", "")
            righe_f = per_foglio.get(s_name, [])
            if not righe_f or sheet.PartsLists.Count == 0:
                continue

            pl = sheet.PartsLists.Item(1)
            mappa_col = _mappa_colonne_parts_list(pl)
            col_pos = mappa_col.get("Posizione", 1)
            col_cod = mappa_col.get("Codice", 3)

            mappa_vecchio_nuovo: Dict[str, str] = {}
            for r_mod in righe_f:
                nuova_pos = str(r_mod.get("Posizione", "")).strip()
                target_cod = str(r_mod.get("Codice", "")).strip()
                row_idx = r_mod.get("RowIndex")

                target_row = None
                if isinstance(row_idx, int) and 1 <= row_idx <= pl.PartsListRows.Count:
                    cand = pl.PartsListRows.Item(row_idx)
                    if not target_cod or str(cand.Item(col_cod).Value).strip() == target_cod:
                        target_row = cand

                if target_row is None and target_cod:
                    for rr in range(1, pl.PartsListRows.Count + 1):
                        cand = pl.PartsListRows.Item(rr)
                        try:
                            if str(cand.Item(col_cod).Value).strip() == target_cod:
                                target_row = cand
                                break
                        except Exception:
                            pass

                if target_row is not None and nuova_pos:
                    try:
                        cella_pos = target_row.Item(col_pos)
                        vecchia_pos = str(cella_pos.Value).strip()
                        if vecchia_pos != nuova_pos:
                            cella_pos.Value = nuova_pos
                            mappa_vecchio_nuovo[vecchia_pos] = nuova_pos
                            modifiche += 1
                    except Exception:
                        pass

            # Riallinea eventuali Balloon con OverrideValue divergente
            if mappa_vecchio_nuovo:
                for b_idx in range(1, sheet.Balloons.Count + 1):
                    try:
                        b = sheet.Balloons.Item(b_idx)
                        for vs_idx in range(1, b.BalloonValueSets.Count + 1):
                            bvs = b.BalloonValueSets.Item(vs_idx)
                            val_att = str(getattr(bvs, "Value", "")).strip()
                            if val_att in mappa_vecchio_nuovo:
                                bvs.OverrideValue = mappa_vecchio_nuovo[val_att]
                    except Exception:
                        pass

        trans.End()

        try:
            draw_doc.Update2(True)
        except Exception:
            try:
                draw_doc.Update()
            except Exception:
                pass

        try:
            draw_doc.Save()
        except Exception:
            pass

        doc_path = getattr(draw_doc, "FullFileName", "")
        target_dir = output_dir or (os.path.dirname(doc_path) if doc_path else os.getcwd())
        base_doc = os.path.splitext(getattr(draw_doc, "DisplayName", "Esploso"))[0]

        pdf_path = ""
        if esporta_pdf:
            pdf_path = os.path.join(target_dir, f"{_nome_file_sicuro(base_doc, 60)}.pdf")
            esporta_pdf_multipagina(inv_app, draw_doc, pdf_path)

        csv_path, xlsx_path = ("", "")
        if esporta_distinta:
            righe_aggiornate = leggi_distinta_tavola(draw_doc=draw_doc).get("righe", righe_modificate)
            csv_path, xlsx_path = esporta_distinta_csv_excel(
                righe_aggiornate,
                os.path.join(target_dir, f"{_nome_file_sicuro(base_doc, 60)}_Distinta"),
            )

        return {
            "successo": True,
            "modifiche_applicate": modifiche,
            "pdf_path": pdf_path,
            "csv_path": csv_path,
            "xlsx_path": xlsx_path,
            "dettagli": (
                f"Pallinature aggiornate ({modifiche} modifiche).\n"
                f"- PDF: {pdf_path or 'Non esportato'}\n"
                f"- Excel: {xlsx_path or 'Non esportato'}\n"
                f"- CSV: {csv_path or 'Non esportato'}"
            ),
            "errore": None,
        }
    except Exception as e:
        trans.Abort()
        return {"successo": False, "errore": f"Errore durante l'aggiornamento pallinature: {e}"}


def _configura_foglio_e_cartiglio(
    draw_doc,
    sheet,
    model_doc,
    formato_foglio: str,
    orientamento: str,
    scala_str: str,
) -> None:
    """Applica formato, orientamento, bordo lineare, cartiglio Angeleri e compilazione campi."""
    sheet_size_enum = MAPPA_FORMATI_FOGLIO.get(formato_foglio.upper(), kA3DrawingSheetSize)
    orientation_enum = MAPPA_ORIENTAMENTO.get(orientamento, kLandscapePageOrientation)

    try:
        sheet.Size = sheet_size_enum
    except Exception:
        pass
    try:
        sheet.Orientation = orientation_enum
    except Exception:
        pass

    if formato_foglio.upper() == "A5":
        try:
            sheet.Size = kCustomDrawingSheetSize
            sheet.Width, sheet.Height = (21.0, 14.8) if orientation_enum == kLandscapePageOrientation else (14.8, 21.0)
        except Exception:
            pass

    if sheet.Border is None:
        aggiunto = False
        for b_idx in range(1, draw_doc.BorderDefinitions.Count + 1):
            try:
                bd = draw_doc.BorderDefinitions.Item(b_idx)
                sheet.AddBorder(bd)
                aggiunto = True
                break
            except Exception:
                pass
        if not aggiunto:
            try:
                sheet.AddDefaultBorder()
            except Exception:
                pass

    if sheet.TitleBlock is None and draw_doc.TitleBlockDefinitions.Count > 0:
        target_tb = None
        for t_idx in range(1, draw_doc.TitleBlockDefinitions.Count + 1):
            cand = draw_doc.TitleBlockDefinitions.Item(t_idx)
            if "angeleri" in cand.Name.lower() or "contorno" in cand.Name.lower():
                target_tb = cand
                break
        if target_tb is None:
            target_tb = draw_doc.TitleBlockDefinitions.Item(1)
        try:
            sheet.AddTitleBlock(target_tb)
        except Exception:
            try:
                sheet.AddTitleBlock(target_tb, 10244, [""] * 40)
            except Exception:
                pass

    compila_campi_cartiglio(
        sheet=sheet,
        draw_doc=draw_doc,
        model_doc=model_doc,
        formato_foglio=formato_foglio,
        scala_str=scala_str,
    )


def _popola_foglio_esploso(
    inv_app,
    draw_doc,
    sheet,
    exploded_iam_path: str,
    formato_foglio: str,
    orientamento: str,
    livello_parts_list: int = kStructured,
) -> Tuple[List[Dict[str, Any]], int]:
    """
    Inserisce vista isometrica auto-scalata dell'assieme esploso, Distinta Componenti (PartsList),
    pallinatura automatica e cartiglio compilato su un singolo foglio.
    """
    exp_doc = inv_app.Documents.Open(exploded_iam_path, False)
    try:
        tg = inv_app.TransientGeometry
        w, h = sheet.Width, sheet.Height
        pos_iso = tg.CreatePoint2d(w * 0.38, h * 0.50)

        iso_view = sheet.DrawingViews.AddBaseView(
            exp_doc,
            pos_iso,
            1.0,
            kIsoTopLeftViewOrientation,
            kHiddenLineRemovedDrawingViewStyle,
        )

        # Auto-scaling per far stare comodamente la vista lasciando spazio a destra per la distinta
        vw = max(getattr(iso_view, "Width", 1.0), 0.1)
        vh = max(getattr(iso_view, "Height", 1.0), 0.1)
        target_w = w * 0.52
        target_h = h * 0.68
        scala_fit = min(target_w / vw, target_h / vh)
        if scala_fit > 0:
            # Arrotonda a una scala pulita se possibile oppure imposta diretta
            iso_view.Scale = round(min(max(scala_fit, 0.05), 2.0), 3)

        # Inserimento PartsList in alto a destra
        pos_list = tg.CreatePoint2d(w - 1.5, h - 1.5)
        try:
            sheet.PartsLists.Add(iso_view, pos_list, livello_parts_list)
        except Exception:
            try:
                sheet.PartsLists.Add(iso_view, pos_list)
            except Exception:
                pass

        n_pallini = aggiungi_pallinatura_automatica(inv_app, sheet, iso_view)
        scala_str = getattr(iso_view, "ScaleString", "1 : 1")
        _configura_foglio_e_cartiglio(draw_doc, sheet, exp_doc, formato_foglio, orientamento, scala_str)
        righe = _estrai_righe_parts_list_foglio(sheet)
        return righe, n_pallini
    finally:
        try:
            exp_doc.Close(True)
        except Exception:
            pass


def crea_esploso_multipagina_da_assieme(
    formato_foglio: str = "A3",
    orientamento: str = "Orizzontale",
    fattore_esplosione: float = 1.6,
    includi_sottogruppi: bool = True,
    modalita_esplosione: str = "assi",
    esporta_pdf: bool = True,
    esporta_distinta: bool = True,
    output_dir: Optional[str] = None,
    test_mode: bool = False,
) -> Dict[str, Any]:
    """
    Pipeline end-to-end da assieme .iam attivo:
    1. Crea copie esplose non distruttive (Assieme Liv. 1 + eventuali Sottogruppi .iam).
    2. Genera un .idw multipagina su MODELLO_TAVOLA.idw con vista isometrica, PartsList e pallinatura.
    3. Esporta un PDF vettoriale multipagina e i file CSV/Excel (.xlsx) della distinta.
    """
    if test_mode:
        righe_mock = _dati_mock_esploso()
        if not includi_sottogruppi:
            righe_mock = [r for r in righe_mock if r["Foglio"].startswith("Foglio 1")]

        csv_path, xlsx_path = ("", "")
        pdf_path = ""
        if output_dir and esporta_distinta:
            csv_path, xlsx_path = esporta_distinta_csv_excel(
                righe_mock,
                os.path.join(output_dir, "Esploso_Simulato_Distinta"),
            )
        if output_dir and esporta_pdf:
            pdf_path = os.path.join(output_dir, "Esploso_Simulato.pdf")

        return {
            "successo": True,
            "formato_foglio": formato_foglio,
            "orientamento": orientamento,
            "fogli_creati": 3 if includi_sottogruppi else 1,
            "idw_path": os.path.join(output_dir, "Esploso_Simulato.idw") if output_dir else "",
            "pdf_path": pdf_path,
            "csv_path": csv_path,
            "xlsx_path": xlsx_path,
            "righe_distinta": righe_mock,
            "dettagli": (
                f"Simulazione Esploso Multipagina completata: {formato_foglio} {orientamento}, "
                f"Modalità={modalita_esplosione}, Fattore={fattore_esplosione}, "
                f"Fogli={3 if includi_sottogruppi else 1}, Righe distinta={len(righe_mock)}"
            ),
            "errore": None,
        }

    inv_app = get_inventor_app_safe()
    if not inv_app:
        return {"successo": False, "errore": "Impossibile connettersi ad Autodesk Inventor."}

    asm_doc = None
    try:
        active_doc = inv_app.ActiveDocument
        if active_doc and active_doc.DocumentType == kAssemblyDocumentObject:
            asm_doc = active_doc
    except Exception:
        pass

    if asm_doc is None:
        try:
            for i in range(1, inv_app.Documents.Count + 1):
                d = inv_app.Documents.Item(i)
                if d.DocumentType == kAssemblyDocumentObject:
                    asm_doc = d
                    break
        except Exception:
            pass

    if asm_doc is None:
        return {
            "successo": False,
            "errore": "Nessun assieme (.iam) attivo o aperto in Inventor! Apri un assieme prima di generare l'esploso.",
        }

    base_asm = os.path.splitext(getattr(asm_doc, "DisplayName", "Assieme"))[0]
    asm_dir = os.path.dirname(getattr(asm_doc, "FullFileName", "")) or os.getcwd()
    target_dir = output_dir or os.path.join(asm_dir, f"Esplosi_{_nome_file_sicuro(base_asm, 40)}")
    os.makedirs(target_dir, exist_ok=True)

    # 1. Esplosione copia Assieme Principale
    exp_main_path = esplodi_assieme_copia(
        inv_app, asm_doc, target_dir, fattore_esplosione=fattore_esplosione, modalita=modalita_esplosione
    )

    # 2. Individua eventuali sottogruppi .iam unici di primo livello
    sottogruppi_docs = []
    if includi_sottogruppi:
        visti_sub = set()
        try:
            occs = asm_doc.ComponentDefinition.Occurrences
            for i in range(1, occs.Count + 1):
                occ = occs.Item(i)
                try:
                    if not occ.Visible or occ.Suppressed:
                        continue
                    sub_doc = occ.Definition.Document
                    if sub_doc.DocumentType == kAssemblyDocumentObject:
                        sub_key = sub_doc.FullFileName.lower()
                        if sub_key not in visti_sub:
                            visti_sub.add(sub_key)
                            sottogruppi_docs.append(sub_doc)
                except Exception:
                    continue
        except Exception:
            pass

    tmpl = get_template_path()
    draw_doc = inv_app.Documents.Add(kDrawingDocumentObject, tmpl, True)

    righe_totali: List[Dict[str, Any]] = []
    tot_pallini = 0

    try:
        # Foglio 1: Assieme Principale
        sheet1 = draw_doc.ActiveSheet
        try:
            sheet1.Name = "Assieme Principale"
        except Exception:
            pass

        r1, p1 = _popola_foglio_esploso(
            inv_app, draw_doc, sheet1, exp_main_path, formato_foglio, orientamento, kStructured
        )
        righe_totali.extend(r1)
        tot_pallini += p1

        # Fogli 2..N: Sottogruppi
        sheet_size_enum = MAPPA_FORMATI_FOGLIO.get(formato_foglio.upper(), kA3DrawingSheetSize)
        orientation_enum = MAPPA_ORIENTAMENTO.get(orientamento, kLandscapePageOrientation)

        for idx_sub, sub_doc in enumerate(sottogruppi_docs, start=1):
            sub_base = os.path.splitext(getattr(sub_doc, "DisplayName", f"Gruppo_{idx_sub}"))[0]
            exp_sub_path = esplodi_assieme_copia(
                inv_app, sub_doc, target_dir, fattore_esplosione=fattore_esplosione, modalita=modalita_esplosione
            )
            nome_foglio = f"Gruppo - {_nome_file_sicuro(sub_base, 24)}"
            try:
                new_sheet = draw_doc.Sheets.Add(sheet_size_enum, orientation_enum, nome_foglio)
            except Exception:
                new_sheet = draw_doc.Sheets.Add(sheet_size_enum, orientation_enum)

            r_sub, p_sub = _popola_foglio_esploso(
                inv_app, draw_doc, new_sheet, exp_sub_path, formato_foglio, orientamento, kPartsOnly
            )
            righe_totali.extend(r_sub)
            tot_pallini += p_sub

        try:
            sheet1.Activate()
        except Exception:
            pass

        try:
            draw_doc.Update2(True)
        except Exception:
            try:
                draw_doc.Update()
            except Exception:
                pass

        idw_path = os.path.join(target_dir, f"{_nome_file_sicuro(base_asm, 50)}_ESPLOSI.idw")
        draw_doc.SaveAs(idw_path, False)

        pdf_path = ""
        if esporta_pdf:
            pdf_path = os.path.join(target_dir, f"{_nome_file_sicuro(base_asm, 50)}_ESPLOSI.pdf")
            esporta_pdf_multipagina(inv_app, draw_doc, pdf_path)

        csv_path, xlsx_path = ("", "")
        if esporta_distinta:
            csv_path, xlsx_path = esporta_distinta_csv_excel(
                righe_totali,
                os.path.join(target_dir, f"{_nome_file_sicuro(base_asm, 50)}_Distinta"),
            )

        try:
            inv_app.ActiveView.Fit()
        except Exception:
            pass

        return {
            "successo": True,
            "formato_foglio": formato_foglio,
            "orientamento": orientamento,
            "fogli_creati": draw_doc.Sheets.Count,
            "pallini_inseriti": tot_pallini,
            "idw_path": idw_path,
            "pdf_path": pdf_path,
            "csv_path": csv_path,
            "xlsx_path": xlsx_path,
            "righe_distinta": righe_totali,
            "dettagli": (
                f"Esploso multipagina generato con successo!\n"
                f"- Assieme: {asm_doc.DisplayName}\n"
                f"- Fogli creati: {draw_doc.Sheets.Count} (Assieme + {len(sottogruppi_docs)} sottogruppi)\n"
                f"- Pallini inseriti: {tot_pallini} | Righe distinta: {len(righe_totali)}\n"
                f"- Tavola IDW: {idw_path}\n"
                f"- PDF Vettoriale: {pdf_path or 'Non esportato'}\n"
                f"- Excel (.xlsx): {xlsx_path or 'Non esportato'}\n"
                f"- CSV: {csv_path or 'Non esportato'}"
            ),
            "errore": None,
        }
    except Exception as e:
        return {"successo": False, "errore": f"Errore durante la generazione dell'esploso: {e}"}
