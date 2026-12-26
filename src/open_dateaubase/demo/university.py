"""The people, laboratories and bench instruments the two research projects share."""

from __future__ import annotations

import open_dateaubase.demo._vocab as v
from ._entry import Book

COMPANY = "Université du Nord-Est, water research group"
CHEMISTRY = "chemistry"
VIROLOGY = "virology"


def load(book: Book) -> None:
    for key, first, last, role, functions in [
        ("c.dumont", "Claire", "Dumont", v.PROFESSOR, "Leads the group"),
        ("a.haddad", "Amir", "Haddad", v.POSTDOC, "Wastewater surveillance: RT-qPCR and weekly bulletins"),
        ("l.fortin", "Lucie", "Fortin", v.PHD, "Wastewater surveillance: sampling sites and flow normalisation"),
        ("m.nowak", "Marek", "Nowak", v.PHD, "Pilot plant: aeration control"),
        ("i.sato", "Ines", "Sato", v.PHD, "Pilot plant: optical monitoring of primary effluent"),
        ("j.ouellet", "Julie", "Ouellet", v.RESEARCH_PROFESSIONAL, "Pilot plant manager, keeps the logbook"),
        ("t.rivera", "Tomás", "Rivera", v.TECHNICIAN, "Laboratory and pilot plant technician"),
    ]:
        book.person(key, first, last, role, COMPANY, functions)
    book.laboratory(CHEMISTRY, "Water group chemistry laboratory", "Solids, COD, nutrients, spectroscopy, microscopy")
    book.laboratory(VIROLOGY, "Water group virology laboratory", "Biosafety level 2: virus concentration, RNA extraction, RT-qPCR")
    for identifier, model, serial in [
        ("DR-LAB", "photometer", "1965512"),
        ("BAL-LAB", "balance", "C009134"),
        ("HQ-LAB", "portable meter", "160500128"),
        ("CFX-1", "qPCR instrument", "795BR02217"),
        ("EEM-1", "spectrofluorometer", "MY19420003"),
        ("MIC-1", "microscope", "1F62208"),
    ]:
        book.item(identifier, model, serial, COMPANY)
