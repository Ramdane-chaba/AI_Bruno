"""E4 et E11 : détection des anomalies et génération des alertes (lot A).

Chaque règle est une fonction (cur, date_ref) -> liste d'alertes. Les alertes sont recalculées entièrement
à chaque passage (table `alerte` vidée puis remplie) : idempotent.
Le champ `source` dit toujours quelle règle ou quelle donnée a produit l'alerte (réponse sourcée).

Usage : python -m etl.alertes [--date AAAA-MM-JJ]   (après etl.load_sql)
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
from decimal import Decimal

from etl.regles import charger_contexte, eligibilite_tva

SEUIL_SANS_REPONSE_J = 10
SEUIL_ACCORD_J = 30
SEUIL_HEURES = Decimal("1.20")        # heures réelles > prévues + 20 %
SEUIL_PRIX_ACHAT = Decimal("1.05")    # prix facturé > tarif perso + 5 %
REDUIT = Decimal("0.055")


def _pct(taux: Decimal) -> str:
    """0.055 -> '5,5 %' ; 0.10 -> '10 %'."""
    return f"{taux * 100:.1f}".rstrip("0").rstrip(".").replace(".", ",") + " %"


def A(type_, gravite, objet_type, objet_id, message, source) -> dict:
    return {"type": type_, "gravite": gravite, "objet_type": objet_type, "objet_id": str(objet_id),
            "message": message, "source": source}


def _devis(cur, where: str = "TRUE", params=()) -> list[dict]:
    cur.execute(f"""SELECT d.id, d.statut, d.taux_tva, d.rge_declare, d.attestation_tva, d.date_devis, d.montant_ht,
                           c.nom_brut, c.type_client, d.source, d.numero_brut, d.client_id
                    FROM devis d LEFT JOIN client c ON c.id = d.client_id
                    WHERE d.doublon_de IS NULL AND {where}""", params)
    cols = ["id", "statut", "taux_tva", "rge_declare", "attestation", "date", "montant", "client", "type_client",
            "source", "numero_brut", "client_id"]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


# ---------------------------------------------------------------- TVA (piste 4)

def regle_tva(cur, date_ref) -> list[dict]:
    produits, regles = charger_contexte(cur)
    alertes = []
    for d in _devis(cur, "d.statut <> 'perdu'"):
        actif = d["statut"] in ("signe", "envoye", "relance", "a_refaire", "inconnu")
        if d["taux_tva"] is None:
            if actif:
                alertes.append(A("tva_non_renseignee", "attention", "devis", d["id"],
                                 f"{d['id']} ({d['client']}, {d['montant']} € HT) : taux de TVA non renseigné.",
                                 "suivi des devis, colonne « TVA? »"))
            continue
        if d["type_client"] == "collectivite" and d["taux_tva"] < Decimal("0.20"):
            alertes.append(A("tva_reduite_client_professionnel", "critique", "devis", d["id"],
                             f"{d['id']} : {d['client']} est une collectivité (locaux non résidentiels) mais le devis est à "
                             f"{_pct(d['taux_tva'])} au lieu de 20 %.", "TVA-NEUF-AGENC-06"))
        if d["taux_tva"] != REDUIT:
            continue
        if d["attestation"] is False:
            alertes.append(A("tva_reduite_sans_attestation", "critique", "devis", d["id"],
                             f"{d['id']} ({d['client']}) : TVA à 5,5 % mais attestation de TVA réduite NON FOURNIE.",
                             f"devis PDF {d['numero_brut']} ; CGI art. 278-0 bis A"))
        elif d["attestation"] is None and d["statut"] == "signe":
            alertes.append(A("tva_reduite_attestation_a_verifier", "attention", "devis", d["id"],
                             f"{d['id']} ({d['client']}, signé) : TVA à 5,5 % ; aucune trace de l'attestation de TVA réduite.",
                             "suivi des devis (pas de colonne attestation)"))
        if d["source"] == "suivi_devis_xlsx" and not d["rge_declare"]:
            alertes.append(A("mention_rge_absente", "attention", "devis", d["id"],
                             f"{d['id']} : TVA à 5,5 % sans mention RGE ; la mention obligatoire doit figurer sur le devis.",
                             "Regles_RGE_2026, colonne Mention_Obligatoire_Devis"))
        cur.execute("SELECT designation, ref_produit FROM devis_ligne WHERE devis_id = %s AND alias IS NOT NULL", (d["id"],))
        non_eligibles = []
        for designation, ref in cur.fetchall():
            e = eligibilite_tva(ref, None, produits, regles)
            if not e["eligible_reduit"]:
                non_eligibles.append(f"{designation} ({e['raison']})")
        if non_eligibles:
            alertes.append(A("tva_reduite_produit_non_eligible", "critique", "devis", d["id"],
                             f"{d['id']} ({d['client']}) à 5,5 % contient des ouvrages non éligibles : " + "; ".join(non_eligibles) + ".",
                             "règles RGE-FEN-01 à RGE-VOLET-04 ; produit_alias"))
    return alertes


# ---------------------------------------------------------------- suivi commercial (module 4)

def regle_suivi_devis(cur, date_ref) -> list[dict]:
    alertes = []
    limite = date_ref - dt.timedelta(days=SEUIL_SANS_REPONSE_J)
    for d in _devis(cur, "d.statut IN ('envoye', 'relance') AND d.date_devis < %s", (limite,)):
        jours = (date_ref - d["date"]).days
        alertes.append(A("devis_sans_reponse", "attention", "devis", d["id"],
                         f"{d['id']} ({d['client']}, {d['montant']} € HT) sans réponse depuis {jours} jours ({d['statut']}).",
                         f"statut « {d['statut']} » et date du devis {d['date']} (seuil {SEUIL_SANS_REPONSE_J} jours)"))
    for d in _devis(cur, "d.statut = 'inconnu' AND d.source = 'suivi_devis_xlsx'"):
        alertes.append(A("statut_inconnu", "info", "devis", d["id"],
                         f"{d['id']} ({d['client']}) : statut vide dans le suivi, à renseigner.", "suivi des devis, colonne « statut »"))
    # doublons suspects : même client, même objet, même montant
    cur.execute("""SELECT MIN(id), array_agg(id ORDER BY id) FROM devis
                   WHERE doublon_de IS NULL AND source = 'suivi_devis_xlsx'
                   GROUP BY client_id, lower(objet_brut), montant_ht HAVING COUNT(*) > 1""")
    for premier, ids in cur.fetchall():
        alertes.append(A("doublon_suspect", "info", "devis", premier,
                         f"Devis {', '.join(ids)} : même client, même objet, même montant. Doublon ?", "suivi des devis"))
    # même numéro utilisé par un devis PDF et une ligne du suivi pour des clients différents
    cur.execute("""SELECT p.id, p.numero_brut, cp.nom_brut, s.id, cs.nom_brut
                   FROM devis p JOIN devis s ON s.id = regexp_replace(p.id, '-PDF$', '') AND s.source = 'suivi_devis_xlsx'
                   JOIN client cp ON cp.id = p.client_id JOIN client cs ON cs.id = s.client_id
                   WHERE p.source = 'devis_pdf' AND p.client_id <> s.client_id""")
    for pid, num, cp, sid, cs in cur.fetchall():
        alertes.append(A("numero_devis_en_conflit", "attention", "devis", pid,
                         f"Le numéro {num} du devis PDF ({cp}) correspond à {sid} du suivi, établi pour {cs}.",
                         "04-Devis-anciens et suivi des devis"))
    return alertes


def regle_devis_pdf(cur, date_ref) -> list[dict]:
    cur.execute("SELECT id, remarque FROM devis WHERE source = 'devis_pdf' AND remarque LIKE 'contrôle :%'")
    return [A("devis_pdf_incoherent", "attention", "devis", i, f"{i} : {r[len('contrôle : '):]}", "04-Devis-anciens")
            for i, r in cur.fetchall()]


# ---------------------------------------------------------------- fournisseurs et achats

def regle_accords(cur, date_ref) -> list[dict]:
    alertes = []
    cur.execute("SELECT f.nom, a.actif, a.remise_pct, a.date_fin FROM accord a JOIN fournisseur f ON f.id = a.fournisseur_id")
    for nom, actif, remise, fin in cur.fetchall():
        if not actif or (fin and fin < date_ref):
            alertes.append(A("accord_expire", "attention", "fournisseur", nom,
                             f"Accord-cadre {nom} expiré (fin {fin}) : les produits {nom} sont désormais hors accord.",
                             "Accords_Fournisseurs"))
        elif fin and (fin - date_ref).days <= SEUIL_ACCORD_J:
            alertes.append(A("accord_expire_bientot", "attention", "fournisseur", nom,
                             f"Accord-cadre {nom} (remise {remise} %) expire le {fin}, dans {(fin - date_ref).days} jours : à renégocier.",
                             "Accords_Fournisseurs"))
    return alertes


def regle_achats(cur, date_ref) -> list[dict]:
    alertes = []
    cur.execute("""SELECT f.numero, f.fichier_source, f.methode_extraction, f.controle FROM facture_fournisseur f
                   WHERE f.statut_extraction <> 'ok'""")
    for numero, fichier, methode, controle in cur.fetchall():
        alertes.append(A("facture_extraction_a_verifier", "attention", "facture_fournisseur", numero,
                         f"Facture {numero} ({fichier}) : lecture à confirmer par Bruno : {controle}.",
                         f"extraction {methode} ; contrôle de cohérence"))
    cur.execute("""SELECT f.numero, fo.nom, f.date_facture, f.total_ht, f.mention, f.ecriture_compta_id, f.fichier_source,
                          EXISTS (SELECT 1 FROM accord a WHERE a.fournisseur_id = f.fournisseur_id AND a.actif AND a.date_fin >= f.date_facture)
                   FROM facture_fournisseur f JOIN fournisseur fo ON fo.id = f.fournisseur_id""")
    for numero, fourn, date_f, ht, mention, ecriture, fichier, sous_accord in cur.fetchall():
        if ecriture is None:
            alertes.append(A("facture_non_comptabilisee", "attention", "facture_fournisseur", numero,
                             f"Facture {fourn} {numero} du {date_f} ({ht} € HT) introuvable dans l'export comptable.",
                             f"{fichier} ; export_compta_2026_cabinet.csv (journal AC)"))
        if not sous_accord:
            alertes.append(A("achat_hors_accord", "info", "facture_fournisseur", numero,
                             f"Facture {fourn} {numero} : fournisseur sans accord-cadre actif, aucune remise négociée.",
                             "Accords_Fournisseurs"))
        m = re.search(r"(\d{1,2})/(\d{1,2})", mention or "")
        if m and "pay" in (mention or "").lower():
            date_paiement = dt.date(date_f.year, int(m.group(2)), int(m.group(1)))
            if date_paiement < date_f:
                alertes.append(A("paiement_incoherent", "attention", "facture_fournisseur", numero,
                                 f"Facture {fourn} {numero} datée du {date_f} annotée « {mention} » : paiement antérieur à la facture.",
                                 fichier))
    cur.execute("""SELECT f.numero, fo.nom, l.ref_brute, l.pu_ht, l.prix_achat_ref
                   FROM facture_fournisseur_ligne l JOIN facture_fournisseur f ON f.id = l.facture_id
                   JOIN fournisseur fo ON fo.id = f.fournisseur_id
                   WHERE l.prix_achat_ref IS NOT NULL AND l.pu_ht > l.prix_achat_ref * %s""", (SEUIL_PRIX_ACHAT,))
    for numero, fourn, ref, pu, ref_prix in cur.fetchall():
        alertes.append(A("prix_achat_hausse", "attention", "facture_fournisseur", numero,
                         f"{fourn} {numero}, {ref} : facturé {pu} € HT contre {ref_prix} € au tarif perso (+{(pu / ref_prix - 1) * 100:.1f} %).",
                         "onglet « tarifs perso » du suivi des devis"))
    return alertes


# ---------------------------------------------------------------- chantiers et compta

def regle_poses(cur, date_ref) -> list[dict]:
    cur.execute("""SELECT p.id, p.semaine, p.jour, p.equipe, c.nom_brut, p.ouvrage, p.heures_prevues, p.heures_reelles, p.note
                   FROM pose p LEFT JOIN client c ON c.id = p.client_id
                   WHERE p.heures_reelles > p.heures_prevues * %s ORDER BY p.semaine""", (SEUIL_HEURES,))
    return [A("heures_pose_depassees", "attention", "pose", pid,
              f"S{sem} {jour}, {client}, {ouvrage} ({equipe}) : {hr} h réelles pour {hp} h prévues (+{(hr / hp - 1) * 100:.0f} %)"
              + (f", note « {note} »" if note else "") + ".",
              f"planning poses 2026 (seuil +{(SEUIL_HEURES - 1) * 100:.0f} %)")
            for pid, sem, jour, equipe, client, ouvrage, hp, hr, note in cur.fetchall()]


def regle_compta(cur, date_ref) -> list[dict]:
    cur.execute("""SELECT a, COUNT(*), SUM(COALESCE(NULLIF(debit, 0), credit))
                   FROM ecriture_compta, unnest(string_to_array(anomalie, '|')) a GROUP BY a ORDER BY a""")
    libelles = {"avoir_au_debit": "avoirs fournisseurs passés au débit (ils devraient diminuer les achats)",
                "debit_et_credit": "écritures avec débit et crédit à la fois",
                "montant_vide": "écritures sans montant",
                "encaissement_au_credit": "virements clients passés au crédit du compte banque",
                "libelle_incertain": "libellés incertains (« ? »)"}
    return [A("ecriture_compta_anomalie", "info", "compta", a, f"{n} {libelles.get(a, a)} (total {total} €). À signaler au cabinet.",
              "export_compta_2026_cabinet.csv") for a, n, total in cur.fetchall()]


REGLES = [regle_tva, regle_suivi_devis, regle_devis_pdf, regle_accords, regle_achats, regle_poses, regle_compta]


def generer(cur, date_ref: dt.date) -> list[dict]:
    alertes = [a for regle in REGLES for a in regle(cur, date_ref)]
    cur.execute("DELETE FROM alerte")
    for a in alertes:
        cur.execute("INSERT INTO alerte (type, gravite, objet_type, objet_id, message, source) VALUES (%s,%s,%s,%s,%s,%s)",
                    (a["type"], a["gravite"], a["objet_type"], a["objet_id"], a["message"], a["source"]))
    return alertes


def main(argv=None) -> None:
    from collections import Counter

    from etl.load_sql import connexion
    p = argparse.ArgumentParser()
    p.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    a = p.parse_args(argv or [])
    with connexion() as conn, conn.cursor() as cur:
        alertes = generer(cur, a.date)
        conn.commit()
    for (t, g), n in sorted(Counter((x["type"], x["gravite"]) for x in alertes).items()):
        print(f"{g:>9} {t:<38} {n}")


if __name__ == "__main__":
    import sys
    main(sys.argv[1:])
