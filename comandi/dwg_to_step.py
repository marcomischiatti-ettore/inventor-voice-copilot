"""
comandi/dwg_to_step.py
Modulo vocale e programmatico per convertire un file DWG/DXF (o una cartella)
in parte 3D Inventor (.ipt) ed esportarlo in STEP (.step).
"""

import re
from typing import Any, Dict

from commands.dwg_to_step_commands import (
    DEFAULT_GREENMIX_DIR,
    converti_cartella_dwg_batch,
    importa_dwg_in_parte_e_step,
    scansiona_cartella_dwg,
)


def analizza_frase_vocale(frase: str) -> Dict[str, Any]:
    """Estrae spessore in mm, modalità e eventuale percorso file dalla frase vocale/testuale."""
    f = frase.strip()
    fl = f.lower()

    spessore_mm = 10.0
    m_sp = re.search(r"(?:spessore|sp\.?|da)\s*(\d+(?:[.,]\d+)?)\s*(?:mm)?", fl)
    if m_sp:
        spessore_mm = float(m_sp.group(1).replace(",", "."))

    modalita = "solo_schizzo" if ("solo schizzo" in fl or "senza estrudere" in fl) else "estrudi"

    m_path = re.search(r'([A-Za-z]:\\[^\s"]+\.(?:dwg|dxf)|\\\\[^\s"]+\.(?:dwg|dxf))', f, re.IGNORECASE)
    dwg_path = m_path.group(1) if m_path else ""

    return {
        "dwg_path": dwg_path,
        "spessore_mm": spessore_mm,
        "modalita": modalita,
    }


def esegui_comando(frase_vocale: str, test_mode: bool = False, part_doc=None) -> Dict[str, Any]:
    """Esegue la conversione DWG -> IPT/STEP su percorso esplicito oppure sul primo campione in test_mode."""
    params = analizza_frase_vocale(frase_vocale)
    dwg_path = params["dwg_path"]

    if dwg_path:
        return importa_dwg_in_parte_e_step(
            dwg_path=dwg_path,
            spessore_mm=params["spessore_mm"],
            modalita=params["modalita"],
            test_mode=test_mode,
        )

    if test_mode:
        return importa_dwg_in_parte_e_step(
            dwg_path="campione_14303A.dwg",
            spessore_mm=params["spessore_mm"],
            modalita=params["modalita"],
            test_mode=True,
        )

    return {
        "successo": False,
        "errore": (
            "Indica il percorso di un file .dwg/.dxf nel comando oppure usa il pulsante "
            "'📦 Converti DWG → 3D / STEP' nella scheda Messa in Tavola per scegliere i file."
        ),
    }
