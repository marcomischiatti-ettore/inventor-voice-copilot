"""
comandi/iproperties_batch.py
Comando vocale/testuale per impostare in blocco le iProperties personalizzate
sui componenti selezionati in Inventor (SelectSet) o sulla parte attiva.

Proprietà personalizzate supportate:
- Aspetto
- Codice int.
- Codice_EX
- Colore
- Commercio
- Formato
- Fornitore
- Tipologia
- Unitario
"""

import os
import re
from typing import Any, Dict, List, Tuple

from commands.drawing_commands import (
    get_inventor_app_safe,
    kAssemblyDocumentObject,
    kPartDocumentObject,
)

# Mappa alias (ordinati dal più specifico al più breve) -> Nome esatto iProperty in Inventor
PROPRIETA_CUSTOM_ALIASES: List[Tuple[str, str]] = [
    ("codice interno", "Codice int."),
    ("codice int.", "Codice int."),
    ("codice int", "Codice int."),
    ("codice_ex", "Codice_EX"),
    ("codice ex", "Codice_EX"),
    ("codice esterno", "Codice_EX"),
    ("tipologia", "Tipologia"),
    ("fornitore", "Fornitore"),
    ("commercio", "Commercio"),
    ("unitario", "Unitario"),
    ("aspetto", "Aspetto"),
    ("formato", "Formato"),
    ("colore", "Colore"),
]

NOMI_PROPRIETA_SUPPORTATE = [
    "Aspetto",
    "Codice int.",
    "Codice_EX",
    "Colore",
    "Commercio",
    "Formato",
    "Fornitore",
    "Tipologia",
    "Unitario",
]


def analizza_frase_vocale(frase: str) -> Dict[str, str]:
    """
    Estrae coppie {NomeEsattoProprieta: Valore} dalla frase preservando maiuscole/minuscole
    del valore (es. 'Ral 2000', 'Bucciato', 'MATTI', 'Carpenteria').
    """
    if not frase or not frase.strip():
        return {}

    # Costruisce regex unica per individuare tutte le parole chiave delle proprietà
    alt_patterns = [re.escape(alias).replace(r"\ ", r"\s+") for alias, _ in PROPRIETA_CUSTOM_ALIASES]
    alias_to_canon = {alias: canon for alias, canon in PROPRIETA_CUSTOM_ALIASES}
    kw_regex = re.compile(
        r"(?<!\w)(" + "|".join(alt_patterns) + r")(?:\s*[:=]\s*|\s+)",
        re.IGNORECASE,
    )

    matches = list(kw_regex.finditer(frase))
    if not matches:
        return {}

    risultato: Dict[str, str] = {}
    for idx, m in enumerate(matches):
        raw_key = re.sub(r"\s+", " ", m.group(1).strip().lower())
        canon_key = alias_to_canon.get(raw_key)
        if not canon_key:
            continue

        start_val = m.end()
        end_val = matches[idx + 1].start() if (idx + 1) < len(matches) else len(frase)
        val_raw = frase[start_val:end_val].strip()

        # Rimuove eventuali connettori finali prima della proprietà successiva o frasi di chiusura
        val_raw = re.sub(r"[,;]+$", "", val_raw).strip()
        if (idx + 1) < len(matches):
            val_raw = re.sub(r"\s+(?:e|ed)\s*$", "", val_raw, flags=re.IGNORECASE).strip()
        val_raw = re.sub(
            r"\s+(?:su\s+selezione|sui\s+selezionati|sui\s+carter|su\s+tutti)\s*$",
            "",
            val_raw,
            flags=re.IGNORECASE,
        ).strip()

        # Rimuove eventuali virgolette esterne
        if len(val_raw) >= 2 and val_raw[0] == val_raw[-1] and val_raw[0] in ('"', "'"):
            val_raw = val_raw[1:-1].strip()

        if val_raw != "":
            risultato[canon_key] = val_raw

    return risultato


def _estrai_documenti_da_select_set(active_doc) -> List[Any]:
    """Estrae i documenti univoci (.ipt / .iam) dagli oggetti selezionati in Inventor SelectSet."""
    docs = []
    visti = set()

    def _aggiungi(doc):
        if doc is None:
            return
        try:
            if doc.DocumentType not in (kPartDocumentObject, kAssemblyDocumentObject):
                return
            key = (getattr(doc, "FullFileName", "") or getattr(doc, "DisplayName", "")).lower()
            if key and key not in visti:
                visti.add(key)
                docs.append(doc)
        except Exception:
            pass

    try:
        sel = active_doc.SelectSet
        for i in range(1, sel.Count + 1):
            item = sel.Item(i)
            trovato = False
            try:
                _aggiungi(item.Definition.Document)
                trovato = True
            except Exception:
                pass
            if not trovato:
                try:
                    _aggiungi(item.ContainingOccurrence.Definition.Document)
                    trovato = True
                except Exception:
                    pass
            if not trovato:
                try:
                    if hasattr(item, "DocumentType"):
                        _aggiungi(item)
                except Exception:
                    pass
    except Exception:
        pass

    return docs


def applica_iproperties_batch(
    proprieta: Dict[str, str],
    test_mode: bool = False,
    part_doc=None,
) -> Dict[str, Any]:
    """
    Scrive le iProperties personalizzate sui componenti selezionati in Inventor (SelectSet)
    oppure sul documento parte attivo, saltando in sicurezza i file di sola lettura.
    """
    if not proprieta:
        return {
            "successo": False,
            "errore": (
                "Nessuna proprietà riconosciuta nella richiesta. "
                f"Proprietà supportate: {', '.join(NOMI_PROPRIETA_SUPPORTATE)}."
            ),
        }

    if test_mode:
        riepilogo = ", ".join(f"{k}='{v}'" for k, v in proprieta.items())
        return {
            "successo": True,
            "proprieta": proprieta,
            "aggiornati": ["Simulazione_Componente_1.ipt", "Simulazione_Componente_2.ipt"],
            "saltati": [],
            "dettagli": f"Simulazione aggiornamento iProperties su SelectSet completata: {riepilogo}",
            "errore": None,
        }

    inv_app = get_inventor_app_safe()
    if not inv_app:
        return {"successo": False, "errore": "Impossibile collegarsi ad Autodesk Inventor."}

    active_doc = part_doc
    if active_doc is None:
        try:
            active_doc = inv_app.ActiveDocument
        except Exception:
            active_doc = None

    if active_doc is None:
        return {"successo": False, "errore": "Nessun documento attivo in Inventor."}

    target_docs = _estrai_documenti_da_select_set(active_doc)
    if not target_docs:
        try:
            if active_doc.DocumentType == kPartDocumentObject:
                target_docs = [active_doc]
        except Exception:
            pass

    if not target_docs:
        return {
            "successo": False,
            "errore": (
                "Nessun componente selezionato in Inventor! "
                "Seleziona uno o più componenti (in 3D o nell'albero) prima di eseguire il comando."
            ),
        }

    aggiornati: List[str] = []
    saltati: List[str] = []

    for doc in target_docs:
        nome_doc = getattr(doc, "DisplayName", "Documento")
        full_path = getattr(doc, "FullFileName", "")

        if full_path and os.path.exists(full_path) and not os.access(full_path, os.W_OK):
            saltati.append(f"{nome_doc} (sola lettura)")
            continue

        try:
            prop_set = doc.PropertySets.Item("Inventor User Defined Properties")
            for k, v in proprieta.items():
                try:
                    prop_set.Item(k).Value = str(v)
                except Exception:
                    prop_set.Add(str(v), k)
            aggiornati.append(nome_doc)
        except Exception as e:
            saltati.append(f"{nome_doc} ({e})")

    riepilogo_props = ", ".join(f"{k}='{v}'" for k, v in proprieta.items())
    dettagli = (
        f"iProperties applicate ({riepilogo_props}):\n"
        f"- Componenti aggiornati ({len(aggiornati)}): {', '.join(aggiornati) if aggiornati else 'Nessuno'}"
    )
    if saltati:
        dettagli += f"\n- Saltati ({len(saltati)}): {', '.join(saltati)}"

    return {
        "successo": len(aggiornati) > 0,
        "proprieta": proprieta,
        "aggiornati": aggiornati,
        "saltati": saltati,
        "dettagli": dettagli,
        "errore": None if aggiornati else "Nessun componente aggiornabile (tutti in sola lettura o non validi).",
    }


def esegui_comando(frase_vocale: str, test_mode: bool = False, part_doc=None) -> Dict[str, Any]:
    """Entry point standard per il dispatcher vocale/testuale di Copilot."""
    props = analizza_frase_vocale(frase_vocale)
    return applica_iproperties_batch(props, test_mode=test_mode, part_doc=part_doc)
