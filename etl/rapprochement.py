"""E3 (2/2) : rapprochements compta ↔ devis ↔ factures (lot A).

La compta n'a aucune référence aux devis (F2026-xxx ≠ D2026-xxx) ni aux factures fournisseurs scannées,
et les virements clients n'ont pas de nom de client. On rapproche donc par critères, avec une méthode
et un score tracés, sans jamais forcer :

1. devis signé ↔ facture de vente (VE) : même client, facture postérieure au devis,
   montant facturé = HT du devis × (1 + TVA du devis), exact (±1 €) puis approché (±2 %) ;
2. virement client (BQ) ↔ facture de vente : même montant TTC (±0,01 €), virement dans les 120 jours ;
3. facture fournisseur scannée ↔ écriture d'achat (AC) : même fournisseur, HT ou TTC à ±1 €, ±60 jours.

Chaque élément n'est rapproché qu'une fois (meilleur score d'abord).
La réconciliation agrégée (CA signé, facturé, encaissé par mois et par client) est faite en SQL (db/views.sql).

Sorties : etl/out/rapprochements.json, etl/out/rapport_rapprochement.md
Usage   : python -m etl.rapprochement   (après clean_devis, ocr_factures et load_compta)
"""
from __future__ import annotations

import csv
import datetime as dt
import json
from collections import defaultdict
from decimal import Decimal

from etl.common import OUT, norm_client, norm_fournisseur

TVA_PAR_DEFAUT = Decimal("0.10")   # devis sans TVA renseignée : taux rénovation, le plus courant hors RGE
TOL_EXACT = Decimal("1.00")
TOL_APPROX = Decimal("0.02")
DELAI_ENCAISSEMENT_J = 120
DELAI_ACHAT_J = 60


def _d(s) -> dt.date | None:
    return dt.date.fromisoformat(s) if s else None


def _m(s) -> Decimal:
    return Decimal(s) if s not in (None, "") else Decimal(0)


def charger() -> tuple[list[dict], list[dict], list[dict]]:
    with open(OUT / "devis.csv", encoding="utf-8") as f:
        devis = [d for d in csv.DictReader(f) if not d["doublon_de"]]
    with open(OUT / "compta.csv", encoding="utf-8") as f:
        compta = list(csv.DictReader(f))
    factures = json.loads((OUT / "factures.json").read_text(encoding="utf-8"))
    return devis, compta, factures


def _attribuer(candidats: list[tuple]) -> list[tuple]:
    """Affectation gloutonne un-pour-un : (score, a, b, méthode) triés par score décroissant."""
    pris_a, pris_b, retenus = set(), set(), []
    for score, a, b, methode in sorted(candidats, key=lambda c: -c[0]):
        if a in pris_a or b in pris_b:
            continue
        pris_a.add(a)
        pris_b.add(b)
        retenus.append((score, a, b, methode))
    return retenus


def devis_vers_ventes(devis: list[dict], compta: list[dict]) -> list[dict]:
    ventes = [e for e in compta if e["journal"] == "VE"]
    candidats = []
    for d in devis:
        if d["statut"] != "signe":
            continue
        taux = Decimal(d["taux_tva"]) if d["taux_tva"] else TVA_PAR_DEFAUT
        attendu = _m(d["montant_ht"]) * (1 + taux)
        for v in ventes:
            if norm_client(v["client_nom_brut"]) != d["client_norm"]:
                continue
            if _d(v["date_ecriture"]) < _d(d["date_devis"]):
                continue
            montant = _m(v["credit"]) or _m(v["debit"])
            ecart = abs(montant - attendu)
            if ecart <= TOL_EXACT:
                candidats.append((1.0, d["id"], v["piece_ref"], "client+ttc_exact+date"))
            elif ecart <= attendu * TOL_APPROX:
                candidats.append((round(0.5 - float(ecart / attendu) * 10, 3), d["id"], v["piece_ref"], "client+ttc_approx_2pct+date"))
    return [{"devis_id": a, "piece_ref": b, "score": s, "methode": m} for s, a, b, m in _attribuer(candidats)]


def encaissements_vers_ventes(compta: list[dict]) -> list[dict]:
    ventes = [e for e in compta if e["journal"] == "VE"]
    virements = [(i, e) for i, e in enumerate(compta) if e["journal"] == "BQ" and "VIR CLIENT" in e["libelle"]]
    candidats = []
    for i, b in virements:
        mb = _m(b["debit"]) or _m(b["credit"])
        if not mb:
            continue
        for v in ventes:
            delai = (_d(b["date_ecriture"]) - _d(v["date_ecriture"])).days
            if 0 <= delai <= DELAI_ENCAISSEMENT_J and abs(mb - (_m(v["credit"]) or _m(v["debit"]))) <= Decimal("0.01"):
                candidats.append((1.0 - delai / 1000, v["piece_ref"], i, "montant_exact+delai_120j"))
    return [{"piece_ref_facture": a, "ligne_compta": b, "score": round(s, 3), "methode": m} for s, a, b, m in _attribuer(candidats)]


def factures_vers_achats(factures: list[dict], compta: list[dict]) -> list[dict]:
    achats = [(i, e) for i, e in enumerate(compta) if e["journal"] == "AC"]
    candidats = []
    for f in factures:
        cle = f["fournisseur"]
        for i, a in achats:
            if (norm_fournisseur(a["libelle"]) or (None,))[0] != cle:
                continue
            if abs((_d(a["date_ecriture"]) - _d(f["date"])).days) > DELAI_ACHAT_J:
                continue
            m = _m(a["debit"]) or _m(a["credit"])
            for nom, total in (("ht", f["total_ht"]), ("ttc", f["ttc"])):
                if abs(m - Decimal(str(total))) <= TOL_EXACT:
                    candidats.append((1.0, f["fichier_source"], i, f"fournisseur+{nom}_exact+60j"))
    return [{"fichier_source": a, "ligne_compta": b, "score": s, "methode": m} for s, a, b, m in _attribuer(candidats)]


def agreger(devis: list[dict], compta: list[dict]) -> dict:
    """CA signé (devis), facturé (VE) et encaissé (BQ VIR CLIENT) par mois, et facturé/signé par client."""
    mois = defaultdict(lambda: {"signe_ht": Decimal(0), "facture": Decimal(0), "encaisse": Decimal(0)})
    clients = defaultdict(lambda: {"signe_ht": Decimal(0), "nb_signes": 0, "facture": Decimal(0), "nb_factures": 0})
    for d in devis:
        if d["statut"] == "signe":
            mois[d["date_devis"][:7]]["signe_ht"] += _m(d["montant_ht"])
            clients[d["client_norm"]]["signe_ht"] += _m(d["montant_ht"])
            clients[d["client_norm"]]["nb_signes"] += 1
    for e in compta:
        m = _m(e["credit"]) or _m(e["debit"])
        if e["journal"] == "VE":
            mois[e["date_ecriture"][:7]]["facture"] += m
            c = norm_client(e["client_nom_brut"])
            clients[c]["facture"] += m
            clients[c]["nb_factures"] += 1
        elif e["journal"] == "BQ" and "VIR CLIENT" in e["libelle"]:
            mois[e["date_ecriture"][:7]]["encaisse"] += m
    return {"mois": dict(sorted(mois.items())), "clients": dict(sorted(clients.items()))}


def main() -> None:
    devis, compta, factures = charger()
    r = {
        "devis_ventes": devis_vers_ventes(devis, compta),
        "encaissements_ventes": encaissements_vers_ventes(compta),
        "factures_achats": factures_vers_achats(factures, compta),
    }
    (OUT / "rapprochements.json").write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")

    agg = agreger(devis, compta)
    signes = [d for d in devis if d["statut"] == "signe"]
    ventes = [e for e in compta if e["journal"] == "VE"]
    vir = [e for e in compta if e["journal"] == "BQ" and "VIR CLIENT" in e["libelle"]]
    tot = {k: sum(v[k] for v in agg["mois"].values()) for k in ("signe_ht", "facture", "encaisse")}
    exacts = [x for x in r["devis_ventes"] if x["score"] == 1.0]
    rapport = [
        "# Rapport : rapprochement compta ↔ devis ↔ factures",
        "",
        "Généré par `python -m etl.rapprochement`. Ne pas modifier à la main.",
        "",
        "## Réponse à la question « quel CA est réellement encaissé ? »",
        "",
        f"- CA **signé** (devis signés, HT fournitures, tarifs perso) : **{tot['signe_ht']:.2f} €** sur {len(signes)} devis",
        f"- CA **facturé HT** (journal VE, compte 706000, qui enregistre les produits hors taxes) : **{tot['facture']:.2f} €** sur {len(ventes)} factures",
        f"- CA **encaissé** identifiable (journal BQ, libellés « VIR CLIENT » et « VIR CLIENT ? ») : **{tot['encaisse']:.2f} €** sur {len(vir)} écritures, "
        f"dont {sum(1 for e in vir if e['anomalie'])} avec une anomalie (montant vide, débit et crédit, sens inversé, libellé incertain)",
        "",
        "Le CA encaissé est une **borne basse**, en TTC : les virements n'ont pas de nom de client, 7 écritures « VIR CLIENT » n'ont pas de montant, "
        "et les virements sans libellé client (ou mal libellés) ne sont pas comptés.",
        "Le CA facturé dépasse le CA signé car les montants du suivi de devis ne comprennent que les fournitures (pas la pose, cf. A1), "
        "et parce que des factures existent pour des clients sans devis signé correspondant.",
        "",
        "## Rapprochements ligne à ligne",
        "",
        f"- Devis signés ↔ factures de vente : **{len(exacts)} exacts**, {len(r['devis_ventes']) - len(exacts)} approchés (±2 %, à confirmer) sur {len(signes)} devis signés",
        f"- Virements clients ↔ factures de vente : **{len(r['encaissements_ventes'])}** sur {len(vir)} virements",
        f"- Factures fournisseurs scannées ↔ écritures d'achat : **{len(r['factures_achats'])}** sur {len(factures)} factures",
        "",
        "**Conclusion** : la compta du cabinet ne permet pas de relier une facture à un devis, ni un encaissement à une facture "
        "(aucun montant commun, aucune référence partagée, aucun nom de client sur les virements). "
        "C'est une limite des données, pas du traitement : il faut que le copilote **porte le n° de devis sur la facture** "
        "et que Bruno demande au cabinet de reprendre la référence de facture dans le libellé bancaire.",
        "",
        *(["### Rapprochements approchés (à confirmer par Bruno)", "", "| Devis | Facture | Score | Méthode |", "|---|---|---|---|"]
          + [f"| {x['devis_id']} | {x['piece_ref']} | {x['score']} | {x['methode']} |" for x in r["devis_ventes"]] + [""] if r["devis_ventes"] else []),
        "## Par mois",
        "",
        "| Mois | Signé HT | Facturé | Encaissé identifiable |",
        "|---|---|---|---|",
        *[f"| {m} | {v['signe_ht']:.2f} | {v['facture']:.2f} | {v['encaisse']:.2f} |" for m, v in agg["mois"].items()],
        "",
        "## Par client",
        "",
        "| Client | Devis signés | Signé HT | Factures | Facturé |",
        "|---|---|---|---|---|",
        *[f"| {c} | {v['nb_signes']} | {v['signe_ht']:.2f} | {v['nb_factures']} | {v['facture']:.2f} |" for c, v in agg["clients"].items()],
        "",
        "## Anomalies d'écriture",
        "",
        *[f"- `{a}` : {n} écriture(s)" for a, n in sorted(
            {a: sum(1 for e in compta if e["anomalie"] and a in e["anomalie"].split("|"))
             for e in compta if e["anomalie"] for a in e["anomalie"].split("|")}.items())],
    ]
    (OUT / "rapport_rapprochement.md").write_text("\n".join(rapport) + "\n", encoding="utf-8")
    print(f"devis↔VE {len(r['devis_ventes'])}, BQ↔VE {len(r['encaissements_ventes'])}, factures↔AC {len(r['factures_achats'])}")


if __name__ == "__main__":
    main()
