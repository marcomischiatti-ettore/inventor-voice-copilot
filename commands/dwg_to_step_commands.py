"""
commands/dwg_to_step_commands.py
Importazione e conversione batch/singola da disegni 2D AutoCAD (.dwg / .dxf)
a parti 3D Inventor (.ipt) ed esportazione STEP (.step), calibrata sui layer
tecnici aziendali (es. GREENMIX_DWG / Contaldi).
"""

import os
from typing import Any, Dict, List, Optional

from commands.drawing_commands import (
    get_inventor_app_safe,
    kAssemblyDocumentObject,
    kPartDocumentObject,
)

# Translator Add-In GUIDs Autodesk Inventor
DWG_TRANSLATOR_GUID = "{C24E3AC2-122E-11D5-8E91-0010B541CD80}"
DXF_TRANSLATOR_GUID = "{C24E3AC4-122E-11D5-8E91-0010B541CD80}"
STEP_TRANSLATOR_GUID = "{90AF7F40-0C01-11D5-8E83-0010B541CD80}"
STEP_TRANSLATOR_GUID_ALT = "{90AF7F40-0C01-11D5-8E91-0010B541CD80}"

# Inventor Enums
kFileBrowseIOMechanism = 13059
kJoinOperation = 20481
kPositiveExtentDirection = 20993
kSymmetricExtentDirection = 20995

DEFAULT_EXCLUDED_LAYERS: List[str] = [
    "QUOTA",
    "QUOTE",
    "ASSE",
    "ASSI",
    "NASCOSTA",
    "NASCOSTE",
    "FILETTO",
    "FILETTI",
    "CARTIGLIO",
    "TESTO",
    "TESTI",
    "DIM",
    "DEFPOINTS",
    "VIEWPORT",
    "SQUADRATURA",
    "TRATTEGGIO",
    "CAMPITURA",
    "HATCH",
    "SIMBOLI",
]

DEFAULT_GREENMIX_DIR = (
    r"\\Angeleri_new\TEBO\LAVORO ANGELERI\02 DISTINTE BASI E COSTI\02 CONTALDI\04 Greenmix GM\GREENMIX_DWG"
)

_SKIP_DIR_TOKENS = ("old", "fuori_produz", "prototipo", "se_")


def _nome_file_sicuro(nome: str, max_len: int = 80) -> str:
    """Restituisce un nome file valido rimuovendo caratteri non ammessi su Windows."""
    pulito = "".join(c if c.isalnum() or c in ("-", "_", ".", " ") else "_" for c in str(nome)).strip()
    return (pulito or "Parte")[:max_len]


def leggi_versione_dwg(file_path: str) -> str:
    """Legge i primi 6 byte ASCII dell'header DWG (es. AC1014) oppure restituisce 'DXF'."""
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".dxf":
        return "DXF"
    try:
        with open(file_path, "rb") as f:
            hdr = f.read(6).decode("ascii", errors="replace").strip()
            return hdr or "DWG"
    except Exception:
        return "DWG"


def scansiona_cartella_dwg(folder_path: str, includi_old: bool = False) -> List[Dict[str, Any]]:
    """
    Scansiona ricorsivamente `folder_path` alla ricerca di file .dwg e .dxf.
    Se `includi_old` è False, esclude le cartelle storiche/fuori produzione/schemi elettrici.
    """
    if not folder_path or not os.path.exists(folder_path):
        return []

    risultati: List[Dict[str, Any]] = []
    for root, dirs, files in os.walk(folder_path):
        if not includi_old:
            dirs[:] = [
                d
                for d in dirs
                if not any(tok in d.lower() for tok in _SKIP_DIR_TOKENS)
            ]

        rel_dir = os.path.relpath(root, folder_path)
        files_lower = {f.lower() for f in files}

        for fname in sorted(files):
            ext = os.path.splitext(fname)[1].lower()
            if ext not in (".dwg", ".dxf"):
                continue

            full_path = os.path.join(root, fname)
            codice = os.path.splitext(fname)[0]
            ha_pdf = f"{codice.lower()}.pdf" in files_lower
            if not ha_pdf:
                # Controlla anche eventuale PDF con prefisso simile (es. 14303A*.pdf)
                prefix = codice.split("_")[0].lower()
                ha_pdf = any(fn.endswith(".pdf") and fn.startswith(prefix) for fn in files_lower) if prefix else False

            try:
                size_kb = round(os.path.getsize(full_path) / 1024.0, 1)
            except Exception:
                size_kb = 0.0

            rel_path = fname if rel_dir == "." else os.path.join(rel_dir, fname)
            risultati.append({
                "path": full_path,
                "filename": fname,
                "rel_path": rel_path,
                "codice": codice,
                "versione": leggi_versione_dwg(full_path),
                "ha_pdf": ha_pdf,
                "size_kb": size_kb,
            })

    return risultati


def esporta_step(inv_app, doc, step_path: str, protocol: int = 214) -> bool:
    """Esporta un PartDocument / AssemblyDocument in formato STEP (.step) tramite Inventor."""
    os.makedirs(os.path.dirname(os.path.abspath(step_path)), exist_ok=True)
    step_addin = None
    for guid in (STEP_TRANSLATOR_GUID, STEP_TRANSLATOR_GUID_ALT):
        try:
            cand = inv_app.ApplicationAddIns.ItemById(guid)
            if cand is not None:
                step_addin = cand
                break
        except Exception:
            continue

    if step_addin is not None:
        try:
            to = inv_app.TransientObjects
            context = to.CreateTranslationContext()
            context.Type = kFileBrowseIOMechanism
            options = to.CreateNameValueMap()
            data_medium = to.CreateDataMedium()
            data_medium.FileName = step_path

            if step_addin.HasSaveCopyAsOptions(doc, context, options):
                options.Value["ApplicationProtocol"] = protocol

            step_addin.SaveCopyAs(doc, context, options, data_medium)
            if os.path.exists(step_path):
                return True
        except Exception:
            pass

    try:
        doc.SaveAs(step_path, True)
        return os.path.exists(step_path)
    except Exception:
        return False


def _esegui_import_nello_schizzo(inv_app, part_doc, o_sk, file_path: str, unita: str, layer_esclusi: List[str]) -> None:
    """Importa le entità DWG/DXF dentro `o_sk` usando il TranslatorAddIn nativo di Inventor."""
    ext = os.path.splitext(file_path)[1].lower()
    guid = DXF_TRANSLATOR_GUID if ext == ".dxf" else DWG_TRANSLATOR_GUID
    translator = inv_app.ApplicationAddIns.ItemById(guid)

    to = inv_app.TransientObjects
    data_medium = to.CreateDataMedium()
    data_medium.FileName = file_path

    def _tenta_apertura(usa_filtro_layer: bool) -> None:
        context = to.CreateTranslationContext()
        context.Type = kFileBrowseIOMechanism
        context.OpenIntoExisting = o_sk

        options = to.CreateNameValueMap()
        if usa_filtro_layer and layer_esclusi:
            options.Add("SelectedLayers", ",".join(layer_esclusi))
            options.Add("InvertLayersSelection", True)
        else:
            options.Add("SelectedLayers", "")
            options.Add("InvertLayersSelection", True)

        options.Add("FileUnits", unita)
        options.Add("ConstrainEndPoints", True)
        translator.Open(data_medium, context, options, part_doc)

    o_sk.Edit()
    try:
        try:
            _tenta_apertura(usa_filtro_layer=True)
        except Exception:
            # Fallback senza filtro layer nel caso alcuni layer non esistano o causino errore nel DWG R14
            _tenta_apertura(usa_filtro_layer=False)
    finally:
        try:
            o_sk.ExitEdit()
        except Exception:
            pass


def _conta_contorni_esterni(profile) -> int:
    """Conta quanti ProfilePath indipendenti aggiungono materiale (contorni esterni chiusi)."""
    esterni = 0
    try:
        for i in range(1, profile.Count + 1):
            path = profile.Item(i)
            try:
                if getattr(path, "AddsMaterial", True):
                    esterni += 1
            except Exception:
                esterni += 1
    except Exception:
        pass
    return esterni


def importa_dwg_in_parte_e_step(
    dwg_path: str,
    spessore_mm: Optional[float] = 10.0,
    modalita: str = "estrudi",
    unita: str = "Millimeters",
    layer_esclusi: Optional[List[str]] = None,
    output_dir: Optional[str] = None,
    esporta_step_file: bool = True,
    chiudi_dopo: bool = False,
    forza_multivista: bool = False,
    test_mode: bool = False,
) -> Dict[str, Any]:
    """
    Importa un file .dwg/.dxf nello schizzo XY di una nuova parte (.ipt).
    Se `modalita == "estrudi"`, verifica prima il numero di contorni esterni chiusi:
    - 1 solo contorno esterno -> estrude allo spessore ed esporta .ipt + .step.
    - Più contorni esterni (tavola multi-vista, es. 14308A) -> salva lo schizzo pulito nel .ipt
      senza estrudere tutto il foglio (a meno che `forza_multivista=True`).
    """
    codice = _nome_file_sicuro(os.path.splitext(os.path.basename(dwg_path))[0], 80)
    target_dir = output_dir or os.path.join(os.path.dirname(dwg_path) or os.getcwd(), "OUT_3D_STEP")
    ipt_path = os.path.join(target_dir, f"{codice}.ipt")
    step_path = os.path.join(target_dir, f"{codice}.step") if esporta_step_file else ""

    if test_mode:
        stato = "estruso_step" if (modalita == "estrudi" and spessore_mm and spessore_mm > 0) else "solo_schizzo"
        return {
            "successo": True,
            "stato": stato,
            "codice": codice,
            "dwg_path": dwg_path,
            "ipt_path": ipt_path,
            "step_path": step_path if stato == "estruso_step" else "",
            "forza_multivista": forza_multivista,
            "dettagli": (
                f"Simulazione conversione DWG -> 3D completata per '{codice}': "
                f"stato={stato}, spessore={spessore_mm} mm, unità={unita}"
            ),
            "errore": None,
        }

    if not os.path.exists(dwg_path):
        return {"successo": False, "stato": "errore", "codice": codice, "errore": f"File non trovato: {dwg_path}"}

    inv_app = get_inventor_app_safe()
    if not inv_app:
        return {
            "successo": False,
            "stato": "errore",
            "codice": codice,
            "errore": "Impossibile connettersi ad Autodesk Inventor.",
        }

    os.makedirs(target_dir, exist_ok=True)
    esclusi = layer_esclusi if layer_esclusi is not None else list(DEFAULT_EXCLUDED_LAYERS)

    part_doc = None
    try:
        try:
            tmpl = inv_app.FileManager.GetTemplateFile(kPartDocumentObject)
        except Exception:
            tmpl = ""

        part_doc = inv_app.Documents.Add(kPartDocumentObject, tmpl, True)
        comp_def = part_doc.ComponentDefinition
        xy_plane = comp_def.WorkPlanes.Item(3)
        o_sk = comp_def.Sketches.Add(xy_plane)

        _esegui_import_nello_schizzo(inv_app, part_doc, o_sk, dwg_path, unita, esclusi)

        stato = "solo_schizzo"
        avviso = ""

        if modalita == "estrudi" and spessore_mm and float(spessore_mm) > 0:
            try:
                profile = o_sk.Profiles.AddForSolid()
                outer_loops = _conta_contorni_esterni(profile)
                if outer_loops > 1 and not forza_multivista:
                    stato = "solo_schizzo_multivista"
                    avviso = (
                        f"DWG multi-vista ({outer_loops} contorni esterni): estrusione automatica saltata. "
                        "Seleziona in Inventor solo il profilo della vista desiderata ed estrudi/rivoluziona."
                    )
                else:
                    dist_cm = float(spessore_mm) / 10.0
                    extrudes = comp_def.Features.ExtrudeFeatures
                    try:
                        extrudes.AddByDistanceExtent(profile, dist_cm, kPositiveExtentDirection, kJoinOperation)
                    except Exception:
                        ext_def = extrudes.CreateExtrudeDefinition(profile, kJoinOperation)
                        ext_def.SetDistanceExtent(dist_cm, kPositiveExtentDirection)
                        extrudes.Add(ext_def)
                    stato = "estruso"
            except Exception as ex_extr:
                stato = "solo_schizzo_fallback"
                avviso = f"Profilo non estruso automaticamente (tavola multi-vista o contorno aperto): {ex_extr}"

        try:
            part_doc.Update2(True)
        except Exception:
            try:
                part_doc.Update()
            except Exception:
                pass

        part_doc.SaveAs(ipt_path, False)

        step_creato = ""
        if esporta_step_file and comp_def.SurfaceBodies.Count > 0:
            if esporta_step(inv_app, part_doc, step_path):
                step_creato = step_path
                if stato == "estruso":
                    stato = "estruso_step"

        if not chiudi_dopo:
            try:
                inv_app.ActiveView.Fit()
            except Exception:
                pass

        return {
            "successo": True,
            "stato": stato,
            "codice": codice,
            "dwg_path": dwg_path,
            "ipt_path": ipt_path,
            "step_path": step_creato,
            "avviso": avviso,
            "dettagli": (
                f"[{codice}] Stato: {stato} | IPT: {ipt_path}"
                + (f" | STEP: {step_creato}" if step_creato else "")
                + (f" | Nota: {avviso}" if avviso else "")
            ),
            "errore": None,
        }
    except Exception as e:
        return {"successo": False, "stato": "errore", "codice": codice, "dwg_path": dwg_path, "errore": str(e)}
    finally:
        if chiudi_dopo and part_doc is not None:
            try:
                part_doc.Close(True)
            except Exception:
                pass


def converti_cartella_dwg_batch(
    righe_file: List[Dict[str, Any]],
    output_dir: str,
    layer_esclusi: Optional[List[str]] = None,
    chiudi_dopo: bool = True,
    test_mode: bool = False,
) -> Dict[str, Any]:
    """
    Converte in batch una lista di file DWG/DXF configurati (path, spessore_mm, modalita)
    salvando tutti i file .ipt e .step dentro `output_dir`.
    """
    risultati: List[Dict[str, Any]] = []
    estrusi = 0
    solo_schizzo = 0
    errori = 0

    for riga in righe_file:
        dwg_path = riga.get("path", "")
        spessore = riga.get("spessore_mm", 10.0)
        modalita = riga.get("modalita", "estrudi")

        res = importa_dwg_in_parte_e_step(
            dwg_path=dwg_path,
            spessore_mm=spessore,
            modalita=modalita,
            layer_esclusi=layer_esclusi,
            output_dir=output_dir,
            esporta_step_file=True,
            chiudi_dopo=chiudi_dopo,
            test_mode=test_mode,
        )
        risultati.append(res)

        if not res.get("successo"):
            errori += 1
        elif "estruso" in res.get("stato", ""):
            estrusi += 1
        else:
            solo_schizzo += 1

    totale = len(righe_file)
    dettagli = (
        f"Conversione batch completata su {totale} file:\n"
        f"- Estrusi + STEP: {estrusi}\n"
        f"- Solo Schizzo (.ipt): {solo_schizzo}\n"
        f"- Errori: {errori}\n"
        f"- Cartella Output: {output_dir}"
    )

    return {
        "successo": errori < totale or totale == 0,
        "totale": totale,
        "estrusi": estrusi,
        "solo_schizzo": solo_schizzo,
        "errori": errori,
        "risultati": risultati,
        "dettagli": dettagli,
        "errore": None if errori < totale or totale == 0 else "Tutti i file hanno riportato errori.",
    }


def esporta_step_documento_attivo(
    output_dir: Optional[str] = None,
    test_mode: bool = False,
) -> Dict[str, Any]:
    """
    Esporta in formato STEP (.step) la parte (.ipt) o l'assieme (.iam) attualmente attivo in Inventor,
    salvandolo nella stessa cartella del documento o in `output_dir`.
    """
    if test_mode:
        target = output_dir or os.getcwd()
        step_sim = os.path.join(target, "Parte_Attiva_Simulata.step")
        return {
            "successo": True,
            "step_path": step_sim,
            "dettagli": f"Simulazione export STEP completata: {step_sim}",
            "errore": None,
        }

    inv_app = get_inventor_app_safe()
    if not inv_app:
        return {"successo": False, "errore": "Impossibile connettersi ad Autodesk Inventor."}

    doc = None
    try:
        active_doc = inv_app.ActiveDocument
        if active_doc and active_doc.DocumentType in (kPartDocumentObject, kAssemblyDocumentObject):
            doc = active_doc
    except Exception:
        pass

    if doc is None:
        return {
            "successo": False,
            "errore": "Nessuna parte (.ipt) o assieme (.iam) attivo in Inventor!",
        }

    full_name = getattr(doc, "FullFileName", "") or ""
    disp_name = getattr(doc, "DisplayName", "Modello")
    codice = _nome_file_sicuro(os.path.splitext(os.path.basename(full_name or disp_name))[0], 80)
    target_dir = output_dir or (os.path.dirname(full_name) if full_name else os.getcwd())
    step_path = os.path.join(target_dir, f"{codice}.step")

    try:
        doc.Save()
    except Exception:
        pass

    if esporta_step(inv_app, doc, step_path):
        return {
            "successo": True,
            "step_path": step_path,
            "dettagli": f"STEP esportato con successo: {step_path}",
            "errore": None,
        }

    return {"successo": False, "errore": f"Errore durante l'esportazione STEP in {step_path}"}
