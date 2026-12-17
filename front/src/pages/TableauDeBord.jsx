import React, { useState } from 'react'
import { api, eur, pct, dateFr } from '../api.js'
import { Carte, Etat, Statut, useChargement } from '../components.jsx'
import { Question } from './Referentiel.jsx'

const MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.']

function Histogramme({ mois, previsionnel }) {
  const barres = mois.map((m) => ({ libelle: MOIS[new Date(m.mois).getMonth()], valeur: m.ca_signe_ht, prev: false }))
  barres.push({ libelle: 'à venir', valeur: previsionnel, prev: true })
  const max = Math.max(1, ...barres.map((b) => b.valeur || 0))
  return (
    <div className="histogramme">
      {barres.map((b, i) => (
        <div key={i} className="colonne" title={`${b.libelle} : ${eur(b.valeur)}`}>
          <div className={'barre' + (b.prev ? ' prev' : '')} style={{ height: `${(100 * (b.valeur || 0)) / max}%` }} />
          <div className="libelle">{b.libelle}</div>
        </div>
      ))}
    </div>
  )
}

export default function TableauDeBord({ aller }) {
  const [semaine, setSemaine] = useState('10')
  const { donnees: d, erreur, chargement } = useChargement(() => api.get('/dashboard', { semaine }), [semaine])
  if (!d) return <><h1>Tableau de bord</h1><Etat chargement={chargement} erreur={erreur} /></>
  const k = d.kpis
  return (
    <>
      <h1>Tableau de bord</h1>
      <div className="grille-kpi">
        <Carte titre="Devis en cours" valeur={k.devis_en_cours} aide={d.definitions.devis_en_cours} />
        <Carte titre="Taux de signature" valeur={pct(k.taux_signature, 0)} aide={d.definitions.taux_signature} />
        <Carte titre="Alertes critiques" valeur={k.alertes.critique || 0} alerte aide="Voir l'onglet Alertes" />
        <Carte titre="CA signé HT" valeur={eur(k.ca_signe_ht)} aide={d.definitions.ca_signe_ht} />
      </div>
      <section className="panneau">
        <h2>CA signé par mois, et CA prévisionnel <span className="discret">({eur(k.ca_previsionnel_ht)} HT à venir)</span></h2>
        <Histogramme mois={d.ca_mensuel} previsionnel={k.ca_previsionnel_ht} />
        <p className="discret">
          Facturé : {eur(k.ca_facture_ht)} HT · Encaissé identifiable : {eur(k.ca_encaisse_ttc)} TTC (borne basse).{' '}
          {d.definitions.ca_previsionnel_ht}
        </p>
      </section>
      <section className="panneau">
        <h2>Question au référentiel</h2>
        <Question exemple="Quelle TVA pour la baie alu des Gaudin ?" />
      </section>
      <div className="deux-colonnes">
        <section className="panneau">
          <h2>Devis en cours ({d.devis_en_cours.length})</h2>
          <table>
            <thead><tr><th>Devis</th><th>Client</th><th>Montant HT</th><th>Statut</th><th>Âge</th></tr></thead>
            <tbody>
              {d.devis_en_cours.slice(0, 12).map((v) => (
                <tr key={v.id}><td>{v.id}<br /><small>{dateFr(v.date_devis)}</small></td><td>{v.client}</td>
                  <td>{eur(v.montant_ht)}</td><td><Statut s={v.statut} /></td><td>{v.jours_depuis_devis} j</td></tr>
              ))}
            </tbody>
          </table>
          <button className="lien" onClick={() => aller('devis')}>Tous les devis →</button>
        </section>
        <section className="panneau">
          <h2>Chantiers de la semaine{' '}
            <select value={semaine} onChange={(e) => setSemaine(e.target.value)}>
              {d.chantiers_semaine.semaines_disponibles.map((s) => <option key={s} value={s}>semaine {s}</option>)}
            </select>
          </h2>
          {d.chantiers_semaine.poses.length === 0 ? <p className="discret">Aucune pose prévue.</p> : (
            <table>
              <thead><tr><th>Jour</th><th>Équipe</th><th>Client</th><th>Ouvrage</th><th>Heures</th></tr></thead>
              <tbody>
                {d.chantiers_semaine.poses.map((p) => (
                  <tr key={p.id} className={p.heures_reelles > p.heures_prevues * 1.2 ? 'depasse' : ''}>
                    <td>{p.jour}</td><td>{p.equipe}</td><td>{p.client}<br /><small>{p.adresse}</small></td><td>{p.ouvrage}</td>
                    <td>{p.heures_prevues} h prévues{p.heures_reelles !== null ? ` · ${p.heures_reelles} h réelles` : ''}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>
    </>
  )
}
