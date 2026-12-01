"""
comandi/drawing_exploded_view.py
Modulo vocale e programmatico per la creazione dell'esploso multipagina (.idw + PDF + CSV/Excel)
da assieme attivo in Autodesk Inventor.
"""

import re
from typing import Any, Dict

from commands.exploded_commands import crea_esploso_multipagina_da_assieme


def analizza_frase_vocale(frase: str) -> Dict[str, Any]:
    """Estrae parametri opzionali (formato, orientamento, sottogruppi, modalità) dalla frase."""
    f = frase.lower().strip()

    formato = "A3"
    m_f = re.search(r"\b(a[2345])\b", f)
    if m_f:
        formato = m_f.group(1).upper()

    orientamento = "Orizzontale"
    if "vertical" in f or "portrait" in f:
        orientamento = "Verticale"

    includi_sottogruppi = True
    if "solo assieme" in f or "livello 1" in f or "senza sottogruppi" in f:
        includi_sottogruppi = False

    modalita = "assi"
    if "radial" in f:
        modalita = "radiale"

    return {
        "formato_foglio": formato,
        "orientamento": orientamento,
        "includi_sottogruppi": includi_sottogruppi,
        "modalita_esplosione": modalita,
    }


def esegui_comando(frase_vocale: str, test_mode: bool = False, part_doc=None) -> Dict[str, Any]:
    """Esegue la pipeline di generazione esploso multipagina dal comando vocale/testuale."""
    params = analizza_frase_vocale(frase_vocale)
    return crea_esploso_multipagina_da_assieme(
        formato_foglio=params["formato_foglio"],
        orientamento=params["orientamento"],
        includi_sottogruppi=params["includi_sottogruppi"],
        modalita_esplosione=params["modalita_esplosione"],
        esporta_pdf=True,
        esporta_distinta=True,
        test_mode=test_mode,
    )
