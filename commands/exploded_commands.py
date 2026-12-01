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
kArbitraryViewOrientation = 10763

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


def _cattura_camera_home(inv_app, doc):
    """
    Cattura l'oggetto Camera corrispondente alla vista 'Casa' (Home ViewCube) del documento 3D.
    Ritorna la Camera configurata oppure None se non disponibile.
    """
    if doc is None:
        return None
    v = None
    created_temp = False
    try:
        if doc.Views.Count > 0:
            v = doc.Views.Item(1)
        else:
            v = doc.Views.Add()
            created_temp = True
            v.Activate()

        v.GoHome()
        v.Fit()
        cam_src = v.Camera
        try:
            cam_copy = inv_app.TransientObjects.CreateCamera()
            cam_copy.Eye = cam_src.Eye
            cam_copy.Target = cam_src.Target
            cam_copy.UpVector = cam_src.UpVector
            cam_copy.Perspective = False
            cam_copy.ApplyWithoutTransition()
            if created_temp:
                try:
                    v.Close()
                except Exception:
                    pass
            return cam_copy
        except Exception:
            return cam_src
    except Exception:
        if created_temp and v is not None:
            try:
                v.Close()
            except Exception:
                pass
        return None


def _camera_per_sottoassieme(inv_app, cam_main, mat_mondo, sub_doc):
    """
    Calcola una Camera per `sub_doc` che riproduce esattamente lo stesso orientamento
    3D che il sottoassieme ha all'interno dell'assieme principale nella vista Home.
    """
    if cam_main is None or mat_mondo is None:
        return cam_main
    try:
        tg = inv_app.TransientGeometry
        mat_inv = mat_mondo.Copy()
        mat_inv.Invert()

        eye_m = cam_main.Eye
        tgt_m = cam_main.Target
        dir_vec = tg.CreateVector(eye_m.X - tgt_m.X, eye_m.Y - tgt_m.Y, eye_m.Z - tgt_m.Z)
        dir_vec.TransformBy(mat_inv)
        if dir_vec.Length > 1e-6:
            dir_vec.Normalize()

        up_m = cam_main.UpVector
        up_vec = tg.CreateVector(up_m.X, up_m.Y, up_m.Z)
        up_vec.TransformBy(mat_inv)
        if up_vec.Length > 1e-6:
            up_vec.Normalize()

        cx, cy, cz, dist_cam = 0.0, 0.0, 0.0, 100.0
        try:
            rb = sub_doc.ComponentDefinition.RangeBox
            pmin, pmax = rb.MinPoint, rb.MaxPoint
            cx = (pmin.X + pmax.X) * 0.5
            cy = (pmin.Y + pmax.Y) * 0.5
            cz = (pmin.Z + pmax.Z) * 0.5
            diag = math.sqrt(
                (pmax.X - pmin.X) ** 2 + (pmax.Y - pmin.Y) ** 2 + (pmax.Z - pmin.Z) ** 2
            )
            dist_cam = max(diag * 2.0, 20.0)
        except Exception:
            pass

        tgt_local = tg.CreatePoint(cx, cy, cz)
        eye_local = tg.CreatePoint(
            cx + dir_vec.X * dist_cam,
            cy + dir_vec.Y * dist_cam,
            cz + dir_vec.Z * dist_cam,
        )

        cam_sub = inv_app.TransientObjects.CreateCamera()
        cam_sub.Target = tgt_local
        cam_sub.Eye = eye_local
        cam_sub.UpVector = up_vec
        cam_sub.Perspective = False
        cam_sub.ApplyWithoutTransition()
        return cam_sub
    except Exception:
        return cam_main


def _separa_aabb_iterativo(
    boxes: List[Tuple[float, float, float, float, float, float]],
    anchored_idx: int,
    center: Tuple[float, float, float],
    margin: float,
    max_iter: int = 3,
) -> List[Tuple[float, float, float]]:
    """
    Separa iterativamente eventuali bounding box AABB ancora sovrapposti spingendoli
    lungo l'asse di penetrazione minima verso l'esterno rispetto al centro globale.
    Restituisce gli offset aggiuntivi (dx, dy, dz) per ciascun box.
    """
    n = len(boxes)
    offsets = [[0.0, 0.0, 0.0] for _ in range(n)]
    cur = [list(b) for b in boxes]
    gx, gy, gz = center

    for _ in range(max_iter):
        changed = False
        for i in range(n):
            for j in range(i + 1, n):
                bi, bj = cur[i], cur[j]
                ox = min(bi[3], bj[3]) - max(bi[0], bj[0]) + margin
                oy = min(bi[4], bj[4]) - max(bi[1], bj[1]) + margin
                oz = min(bi[5], bj[5]) - max(bi[2], bj[2]) + margin
                if ox <= 0.0 or oy <= 0.0 or oz <= 0.0:
                    continue

                overlaps = [(ox, 0), (oy, 1), (oz, 2)]
                overlap, axis = min(overlaps, key=lambda x: x[0])

                ci = (bi[axis] + bi[axis + 3]) * 0.5
                cj = (bj[axis] + bj[axis + 3]) * 0.5
                g_ax = (gx, gy, gz)[axis]

                # Determina il verso che preserva l'ordine lungo l'asse
                dir_ij = 1.0 if cj >= ci else -1.0
                if abs(cj - ci) < 1e-6:
                    dir_ij = 1.0 if (cj - g_ax) >= 0 else -1.0

                if i == anchored_idx:
                    move_i, move_j = 0.0, dir_ij * overlap
                elif j == anchored_idx:
                    move_i, move_j = -dir_ij * overlap, 0.0
                else:
                    move_i, move_j = -0.5 * dir_ij * overlap, 0.5 * dir_ij * overlap

                if move_i != 0.0:
                    cur[i][axis] += move_i
                    cur[i][axis + 3] += move_i
                    offsets[i][axis] += move_i
                    changed = True
                if move_j != 0.0:
                    cur[j][axis] += move_j
                    cur[j][axis + 3] += move_j
                    offsets[j][axis] += move_j
                    changed = True

        if not changed:
            break

    return [tuple(o) for o in offsets]


def _calcola_traslazioni_esplosione(
    boxes: List[Tuple[float, float, float, float, float, float]],
    modalita: str = "assi",
    fattore_esplosione: float = 1.6,
) -> Tuple[int, List[Tuple[float, float, float]]]:
    """
    Calcola in modo deterministico l'indice dell'occorrenza ancorata e le traslazioni
    (tx, ty, tz) per ciascun AABB mantenendo l'ordine spaziale 3D senza incroci.
    """
    n = len(boxes)
    if n <= 1:
        return 0, [(0.0, 0.0, 0.0) for _ in range(n)]

    gxmin = min(b[0] for b in boxes)
    gymin = min(b[1] for b in boxes)
    gzmin = min(b[2] for b in boxes)
    gxmax = max(b[3] for b in boxes)
    gymax = max(b[4] for b in boxes)
    gzmax = max(b[5] for b in boxes)

    gx = (gxmin + gxmax) * 0.5
    gy = (gymin + gymax) * 0.5
    gz = (gzmin + gzmax) * 0.5
    asm_diag = math.sqrt((gxmax - gxmin) ** 2 + (gymax - gymin) ** 2 + (gzmax - gzmin) ** 2)

    centri = []
    diags = []
    for b in boxes:
        cx = (b[0] + b[3]) * 0.5
        cy = (b[1] + b[4]) * 0.5
        cz = (b[2] + b[5]) * 0.5
        d = math.sqrt((b[3] - b[0]) ** 2 + (b[4] - b[1]) ** 2 + (b[5] - b[2]) ** 2)
        centri.append((cx, cy, cz))
        diags.append(d)

    anchored_idx = min(
        range(n),
        key=lambda i: (
            (centri[i][0] - gx) ** 2 + (centri[i][1] - gy) ** 2 + (centri[i][2] - gz) ** 2
        ) / max(diags[i], 0.1),
    )

    k_esp = max(float(fattore_esplosione) - 1.0, 0.2)
    base_shifts: List[List[float]] = []

    for i in range(n):
        if i == anchored_idx:
            base_shifts.append([0.0, 0.0, 0.0])
            continue

        cx, cy, cz = centri[i]
        vx, vy, vz = cx - gx, cy - gy, cz - gz
        dist = math.sqrt(vx * vx + vy * vy + vz * vz)

        if dist < 1e-3:
            segno_z = 1.0 if (i % 2 == 0) else -1.0
            step_z = ((i // 2) + 1) * 0.12 * max(asm_diag, 1.0) * k_esp
            base_shifts.append([0.0, 0.0, segno_z * step_z])
        elif modalita == "radiale":
            base_shifts.append([vx * k_esp, vy * k_esp, vz * k_esp])
        else:
            ax, ay, az = abs(vx), abs(vy), abs(vz)
            k_sec = 0.35 * k_esp
            if ax >= ay and ax >= az:
                base_shifts.append([vx * k_esp, vy * k_sec, vz * k_sec])
            elif ay >= ax and ay >= az:
                base_shifts.append([vx * k_sec, vy * k_esp, vz * k_sec])
            else:
                base_shifts.append([vx * k_sec, vy * k_sec, vz * k_esp])

    moved_boxes = [
        (
            boxes[i][0] + base_shifts[i][0],
            boxes[i][1] + base_shifts[i][1],
            boxes[i][2] + base_shifts[i][2],
            boxes[i][3] + base_shifts[i][0],
            boxes[i][4] + base_shifts[i][1],
            boxes[i][5] + base_shifts[i][2],
        )
        for i in range(n)
    ]

    margin = max(0.05 * asm_diag, 2.0)
    extra = _separa_aabb_iterativo(moved_boxes, anchored_idx, (gx, gy, gz), margin=margin, max_iter=3)

    final_shifts = [
        (
            base_shifts[i][0] + extra[i][0],
            base_shifts[i][1] + extra[i][1],
            base_shifts[i][2] + extra[i][2],
        )
        for i in range(n)
    ]
    return anchored_idx, final_shifts


def esplodi_assieme_copia(
    inv_app,
    asm_doc,
    output_dir: str,
    fattore_esplosione: float = 1.6,
    modalita: str = "assi",
) -> str:
    """
    Salva una copia non distruttiva '<Nome>_ESPLOSO.iam' in output_dir e trasla
    le occorrenze di primo livello verso l'esterno lungo gli assi o radialmente
    preservando l'ordine spaziale ed evitando sovrapposizioni tra bounding box.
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
        valid_occs = []
        boxes: List[Tuple[float, float, float, float, float, float]] = []
        for i in range(1, occs.Count + 1):
            occ = occs.Item(i)
            try:
                if not occ.Visible or occ.Suppressed:
                    continue
                rb = occ.RangeBox
                pmin, pmax = rb.MinPoint, rb.MaxPoint
                boxes.append((pmin.X, pmin.Y, pmin.Z, pmax.X, pmax.Y, pmax.Z))
                valid_occs.append(occ)
            except Exception:
                continue

        if len(valid_occs) > 1:
            anchored_idx, shifts = _calcola_traslazioni_esplosione(
                boxes, modalita=modalita, fattore_esplosione=fattore_esplosione
            )
            tg = inv_app.TransientGeometry

            for idx, occ in enumerate(valid_occs):
                try:
                    occ.Grounded = False
                except Exception:
                    pass

                if idx != anchored_idx:
                    tx, ty, tz = shifts[idx]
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


def _punto_su_curva(curve):
    """Restituisce un Point2d valido su una DrawingCurve (inclusi archi/ellissi/spline)."""
    for attr in ("MidPoint", "StartPoint", "EndPoint", "CenterPoint"):
        try:
            pt = getattr(curve, attr, None)
            if pt is not None:
                _ = pt.X, pt.Y
                return pt
        except Exception:
            continue
    return None


def _occ_primo_livello(occ):
    """Risale la gerarchia ParentOccurrence fino all'occorrenza di primo livello."""
    cur = occ
    for _ in range(25):
        try:
            parent = getattr(cur, "ParentOccurrence", None)
            if parent is None:
                break
            cur = parent
        except Exception:
            break
    return cur


def _distribuisci_slot_perimetro(
    n: int,
    cx: float,
    cy: float,
    vw: float,
    vh: float,
    sheet_w: float,
    sheet_h: float,
    avail_w: Optional[float] = None,
) -> List[Tuple[float, float]]:
    """
    Genera `n` posizioni equidistanti lungo il perimetro rettangolare attorno alla vista,
    ordinate per angolo crescente attorno a (cx, cy) per evitare incroci e sovrapposizioni.
    """
    if n <= 0:
        return []

    max_right = min(sheet_w - 1.8, (2.5 + avail_w + 1.5) if avail_w else (sheet_w - 1.8))
    x0 = max(cx - vw * 0.5 - 1.8, 1.8)
    x1 = max(min(cx + vw * 0.5 + 1.8, max_right), x0 + 2.0)
    y0 = max(cy - vh * 0.5 - 1.8, 2.2)
    y1 = max(min(cy + vh * 0.5 + 1.8, sheet_h - 1.8), y0 + 2.0)

    w_rect = x1 - x0
    h_rect = y1 - y0
    perim = 2.0 * (w_rect + h_rect)

    pts: List[Tuple[float, float]] = []
    for k in range(n):
        d = ((k + 0.5) / n) * perim
        if d < w_rect:
            px, py = x0 + d, y1
        elif d < w_rect + h_rect:
            px, py = x1, y1 - (d - w_rect)
        elif d < 2.0 * w_rect + h_rect:
            px, py = x1 - (d - (w_rect + h_rect)), y0
        else:
            px, py = x0, y0 + (d - (2.0 * w_rect + h_rect))
        pts.append((px, py))

    pts.sort(key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
    return pts


def aggiungi_pallinatura_automatica(
    inv_app,
    sheet,
    iso_view,
    avail_w: Optional[float] = None,
) -> int:
    """
    Scansiona le DrawingCurves della vista isometrica, sceglie per ogni occorrenza unica
    di primo livello la curva più esterna (leader più corti) e distribuisce i pallini
    equidistanti lungo il perimetro della vista in ordine angolare senza incroci.
    """
    if iso_view is None:
        return 0

    tg = inv_app.TransientGeometry
    to = inv_app.TransientObjects

    cx = getattr(getattr(iso_view, "Center", None), "X", sheet.Width * 0.35)
    cy = getattr(getattr(iso_view, "Center", None), "Y", sheet.Height * 0.50)
    vw = max(getattr(iso_view, "Width", 10.0), 4.0)
    vh = max(getattr(iso_view, "Height", 10.0), 4.0)

    migliori_per_occ: Dict[str, Tuple[float, Any, Any]] = {}

    try:
        curves = iso_view.DrawingCurves
        for c_idx in range(1, curves.Count + 1):
            try:
                curve = curves.Item(c_idx)
                mg = getattr(curve, "ModelGeometry", None)
                occ = getattr(mg, "ContainingOccurrence", None) if mg is not None else None
                if occ is None:
                    continue

                top_occ = _occ_primo_livello(occ)
                try:
                    if not top_occ.Visible or top_occ.Suppressed:
                        continue
                    doc_key = top_occ.Definition.Document.FullFileName.lower()
                except Exception:
                    continue

                pt_2d = _punto_su_curva(curve)
                if pt_2d is None:
                    continue

                dist2 = (pt_2d.X - cx) ** 2 + (pt_2d.Y - cy) ** 2
                prev = migliori_per_occ.get(doc_key)
                if prev is None or dist2 > prev[0]:
                    migliori_per_occ[doc_key] = (dist2, curve, pt_2d)
            except Exception:
                continue
    except Exception:
        return 0

    if not migliori_per_occ:
        return 0

    candidati = []
    for _, curve, pt_2d in migliori_per_occ.values():
        angolo = math.atan2(pt_2d.Y - cy, pt_2d.X - cx)
        candidati.append((angolo, curve, pt_2d))

    candidati.sort(key=lambda item: item[0])
    slots = _distribuisci_slot_perimetro(
        len(candidati), cx, cy, vw, vh, sheet.Width, sheet.Height, avail_w=avail_w
    )

    count = 0
    for (_, curve, pt_2d), (sx, sy) in zip(candidati, slots):
        try:
            try:
                intent = sheet.CreateGeometryIntent(curve, pt_2d)
            except Exception:
                intent = sheet.CreateGeometryIntent(curve)

            pt_ext = tg.CreatePoint2d(sx, sy)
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


def _prepara_foglio_base(
    draw_doc,
    sheet,
    formato_foglio: str,
    orientamento: str,
) -> None:
    """Configura formato, orientamento, bordo lineare e cartiglio PRIMA di misurare sheet.Width/Height."""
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


def _popola_foglio_esploso(
    inv_app,
    draw_doc,
    sheet,
    exploded_iam_path: str,
    formato_foglio: str,
    orientamento: str,
    livello_parts_list: int = kStructured,
    home_camera=None,
) -> Tuple[List[Dict[str, Any]], int]:
    """
    Prepara il foglio, inserisce vista isometrica con orientamento Home dell'assieme esploso,
    inserisce la Distinta Componenti (PartsList) misurandone la larghezza, calcola la scala
    ottimale senza limite artificiale, ricentra la vista e applica la pallinatura automatica.
    """
    _prepara_foglio_base(draw_doc, sheet, formato_foglio, orientamento)

    exp_doc = inv_app.Documents.Open(exploded_iam_path, False)
    try:
        tg = inv_app.TransientGeometry
        w, h = sheet.Width, sheet.Height
        pos_iso = tg.CreatePoint2d(w * 0.35, h * 0.50)

        iso_view = None
        if home_camera is not None:
            try:
                iso_view = sheet.DrawingViews.AddBaseView(
                    exp_doc,
                    pos_iso,
                    1.0,
                    kArbitraryViewOrientation,
                    kHiddenLineRemovedDrawingViewStyle,
                    "",
                    home_camera,
                )
            except Exception:
                iso_view = None

        if iso_view is None:
            iso_view = sheet.DrawingViews.AddBaseView(
                exp_doc,
                pos_iso,
                1.0,
                kIsoTopRightViewOrientation,
                kHiddenLineRemovedDrawingViewStyle,
            )

        # Inserimento PartsList in alto a destra e misura larghezza reale
        pos_list = tg.CreatePoint2d(w - 1.5, h - 1.5)
        pl_w = 13.0
        try:
            try:
                pl = sheet.PartsLists.Add(iso_view, pos_list, livello_parts_list)
            except Exception:
                pl = sheet.PartsLists.Add(iso_view, pos_list)
            try:
                rb = pl.RangeBox
                pl_w = max(abs(rb.MaxPoint.X - rb.MinPoint.X), 8.0)
            except Exception:
                pass
        except Exception:
            pass

        # Calcola area utile a sinistra della distinta e scala senza limite artificiale 0.05
        vw = max(getattr(iso_view, "Width", 1.0), 0.01)
        vh = max(getattr(iso_view, "Height", 1.0), 0.01)
        avail_w = max(w - pl_w - 5.5, w * 0.42)
        avail_h = max(h - 6.0, h * 0.58)
        scala_fit = min(avail_w / vw, avail_h / vh) * 0.82
        if scala_fit > 0:
            iso_view.Scale = round(min(max(scala_fit, 0.002), 2.0), 4)

        try:
            iso_view.Position = tg.CreatePoint2d(2.5 + avail_w * 0.5, 2.5 + avail_h * 0.5)
        except Exception:
            pass

        n_pallini = aggiungi_pallinatura_automatica(inv_app, sheet, iso_view, avail_w=avail_w)
        scala_str = getattr(iso_view, "ScaleString", "1 : 1")
        compila_campi_cartiglio(
            sheet=sheet,
            draw_doc=draw_doc,
            model_doc=exp_doc,
            formato_foglio=formato_foglio,
            scala_str=scala_str,
        )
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

    # 1. Cattura camera Home dell'assieme aperto ed esplode la copia principale
    home_cam_main = _cattura_camera_home(inv_app, asm_doc)
    exp_main_path = esplodi_assieme_copia(
        inv_app, asm_doc, target_dir, fattore_esplosione=fattore_esplosione, modalita=modalita_esplosione
    )

    # 2. Individua eventuali sottogruppi .iam unici (Livello 1 + eventuali annidati Livello 2)
    #    mantenendo la matrice di trasformazione rispetto all'assieme principale per preservarne l'orientamento
    sottogruppi_docs = []
    home_cams_sub = []
    if includi_sottogruppi:
        visti_sub = set()

        def _raccogli_sottogruppi(occs_col, mat_parent, depth: int):
            if depth > 2:
                return
            for i in range(1, occs_col.Count + 1):
                occ = occs_col.Item(i)
                try:
                    if not occ.Visible or occ.Suppressed:
                        continue
                    sub_doc = occ.Definition.Document
                    if sub_doc.DocumentType != kAssemblyDocumentObject:
                        continue

                    mat_occ = occ.Transformation.Copy()
                    if mat_parent is not None:
                        mat_world = mat_parent.Copy()
                        mat_world.TransformBy(mat_occ)
                    else:
                        mat_world = mat_occ

                    sub_key = sub_doc.FullFileName.lower()
                    if sub_key not in visti_sub:
                        visti_sub.add(sub_key)
                        sottogruppi_docs.append(sub_doc)
                        home_cams_sub.append(
                            _camera_per_sottoassieme(inv_app, home_cam_main, mat_world, sub_doc)
                        )
                    _raccogli_sottogruppi(occ.SubOccurrences, mat_world, depth + 1)
                except Exception:
                    continue

        try:
            _raccogli_sottogruppi(asm_doc.ComponentDefinition.Occurrences, None, 1)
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
            inv_app,
            draw_doc,
            sheet1,
            exp_main_path,
            formato_foglio,
            orientamento,
            kStructured,
            home_camera=home_cam_main,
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

            cam_sub = home_cams_sub[idx_sub - 1] if (idx_sub - 1) < len(home_cams_sub) else home_cam_main
            r_sub, p_sub = _popola_foglio_esploso(
                inv_app,
                draw_doc,
                new_sheet,
                exp_sub_path,
                formato_foglio,
                orientamento,
                kPartsOnly,
                home_camera=cam_sub,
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
