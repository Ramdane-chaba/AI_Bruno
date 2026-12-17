import React, { useState } from 'react'
import { api, eur, pct, dateFr } from '../api.js'
import { Etat, Statut, useChargement } from '../components.jsx'
import { Question } from './Referentiel.jsx'

const MOIS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.']
const ORDRE_STATUTS = ['envoye', 'relance', 'a_refaire', 'signe', 'perdu', 'inconnu']
const LIBELLES_STATUTS = { envoye: 'Envoyés', relance: 'Relancés', a_refaire: 'À refaire', signe: 'Signés', perdu: 'Perdus', inconnu: 'Sans statut' }

const eurCourt = (n) => (n || 0).toLocaleString('fr-FR', { notation: 'compact', maximumFractionDigits: 1 }) + ' €'

// Graduation « ronde » juste au-dessus du maximum.
function plafond(max) {
  const p = 10 ** Math.floor(Math.log10(Math.max(max, 1)))
  return [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map((m) => m * p).find((v) => v >= max)
}

function Kpi({ titre, valeur, sous, ton, onClick, jauge }) {
  const Balise = onClick ? 'button' : 'div'
  return (
    <Balise className={'kpi' + (ton ? ' ' + ton : '') + (onClick ? ' cliquable' : '')} onClick={onClick}>
      <div className="kpi-titre">{titre}</div>
      <div className="kpi-valeur">{valeur}</div>
      {jauge !== undefined && <div className="jauge"><div style={{ width: `${Math.round(jauge * 100)}%` }} /></div>}
      {sous && <div className="kpi-sous">{sous}</div>}
    </Balise>
  )
}

function GraphiqueCA({ mois, previsionnel }) {
  const [survol, setSurvol] = useState(null)
  const barres = mois.map((m) => ({
    libelle: MOIS[new Date(m.mois).getMonth()], valeur: m.ca_signe_ht, nb: m.nb_signes, prev: false,
  }))
  barres.push({ libelle: 'à venir', valeur: previsionnel || 0, prev: true })
  const haut = plafond(Math.max(...barres.map((b) => b.valeur || 0)))
  const graduations = [haut, haut / 2, 0]
  const iMax = barres.reduce((im, b, i) => (!b.prev && b.valeur > barres[im].valeur ? i : im), 0)
  return (
    <div className="graphique">
      <div className="legende">
        <span><i className="pastille serie-1" />CA signé HT par mois</span>
        <span><i className="pastille serie-2" />CA prévisionnel HT</span>
      </div>
      <div className="zone-graphique">
        <div className="axe-y">{graduations.map((g) => <span key={g}>{eurCourt(g)}</span>)}</div>
        <div className="trace" onMouseLeave={() => setSurvol(null)}>
          {graduations.map((g) => <div key={g} className="grille" style={{ bottom: `${(100 * g) / haut}%` }} />)}
          {barres.map((b, i) => (
            <div key={i} className={'colonne' + (survol === i ? ' survol' : '')} onMouseEnter={() => setSurvol(i)}>
              {(i === iMax || b.prev) && <span className="etiquette">{eurCourt(b.valeur)}</span>}
              <div className={'barre ' + (b.prev ? 'serie-2' : 'serie-1')} style={{ height: `${(100 * (b.valeur || 0)) / haut}%` }} />
              {survol === i && (
                <div className={'infobulle' + (i >= barres.length - 2 ? ' a-droite' : '')}>
                  <strong>{b.prev ? 'Prévisionnel' : b.libelle}</strong>
                  <span>{eur(b.valeur)} HT</span>
                  {!b.prev && <span>{b.nb} devis signé{b.nb > 1 ? 's' : ''}</span>}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
      <div className="axe-x">{barres.map((b, i) => <span key={i}>{b.libelle}</span>)}</div>
    </div>
  )
}

function Pipeline({ repartition }) {
  const parStatut = Object.fromEntries(repartition.map((r) => [r.statut, r]))
  const lignes = ORDRE_STATUTS.filter((s) => parStatut[s]).map((s) => parStatut[s])
  const max = Math.max(1, ...lignes.map((l) => l.nb))
  return (
    <div className="pipeline">
      {lignes.map((l) => (
        <div key={l.statut} className="ligne-pipeline" title={`${l.nb} devis · ${eur(l.montant_ht)} HT`}>
          <span className="nom">{LIBELLES_STATUTS[l.statut] || l.statut}</span>
          <span className="piste"><span className="remplissage" style={{ width: `${(100 * l.nb) / max}%` }} /></span>
          <span className="nb">{l.nb}</span>
          <span className="montant">{eurCourt(l.montant_ht)}</span>
        </div>
      ))}
    </div>
  )
}

function APrioriser({ aller }) {
  const alertes = useChargement(() => api.get('/alertes', { gravite: 'critique' }), [])
  const predevis = useChargement(() => api.get('/predevis'), [])
  const aValider = (predevis.donnees || []).filter((p) => p.statut === 'a_valider')
  return (
    <section className="panneau">
      <div className="titre-panneau">
        <h2>À traiter en priorité</h2>
      </div>
      <h3 className="sous-titre">Pré-devis à valider <span className="compteur">{aValider.length}</span></h3>
      <Etat chargement={predevis.chargement} erreur={predevis.erreur} />
      {predevis.donnees && (aValider.length === 0 ? <p className="discret">Aucun pré-devis en attente.</p> : (
        <ul className="liste-taches">
          {aValider.slice(0, 3).map((p) => (
            <li key={p.id} onClick={() => aller('predevis')}>
              <span>Fiche n° {p.id} · {p.client || 'client non renseigné'}<small>{dateFr(p.created_at)} · {p.nb_alertes} point(s) à vérifier</small></span>
              <strong>{eur(p.total_ht)} HT</strong>
            </li>
          ))}
        </ul>
      ))}
      <h3 className="sous-titre">Alertes critiques <span className="compteur rouge">{alertes.donnees?.total ?? '…'}</span></h3>
      <Etat chargement={alertes.chargement} erreur={alertes.erreur} />
      {alertes.donnees && (
        <ul className="liste-taches">
          {alertes.donnees.alertes.slice(0, 4).map((a) => (
            <li key={a.id} onClick={() => aller('alertes')}>
              <span className="critique">{a.message}</span>
            </li>
          ))}
        </ul>
      )}
      <button className="lien" onClick={() => aller('alertes')}>Toutes les alertes →</button>
    </section>
  )
}

function Anciennete({ jours }) {
  const ton = jours > 90 ? 'rouge' : jours > 30 ? 'orange' : ''
  return <span className={'anciennete ' + ton}>{jours} j</span>
}

export default function TableauDeBord({ aller }) {
  const [semaine, setSemaine] = useState('10')
  const { donnees: d, erreur, chargement } = useChargement(() => api.get('/dashboard', { semaine }), [semaine])
  const entete = (
    <header className="entete">
      <div>
        <h1>Bonjour Bruno</h1>
        <p className="discret">
          {d ? `Situation au ${dateFr(d.date_ref)}` : 'Chargement de la situation…'}
          {d && <> · {d.kpis.devis_en_cours} devis en attente de réponse</>}
        </p>
      </div>
      <button className="principal" onClick={() => aller('predevis')}>+ Nouveau pré-devis</button>
    </header>
  )
  if (!d) return <>{entete}<Etat chargement={chargement} erreur={erreur} /></>
  const k = d.kpis
  const al = k.alertes || {}
  return (
    <>
      {entete}
      <div className="grille-kpi">
        <Kpi titre="Devis en cours" valeur={k.devis_en_cours} sous={`${eur(k.montant_en_cours_ht)} HT en jeu`}
          onClick={() => aller('devis')} />
        <Kpi titre="Taux de signature" valeur={pct(k.taux_signature, 0)} jauge={k.taux_signature || 0}
          sous={`${k.devis_signes} signés · ${k.devis_perdus} perdus`} />
        <Kpi titre="Alertes critiques" valeur={al.critique || 0} ton="alerte"
          sous={`${al.attention || 0} à surveiller · ${al.info || 0} infos`} onClick={() => aller('alertes')} />
        <Kpi titre="CA signé HT" valeur={eur(k.ca_signe_ht)} ton="positif"
          sous={`+ ${eur(k.ca_previsionnel_ht)} prévisionnel`} />
      </div>

      <div className="grille-principale">
        <section className="panneau">
          <div className="titre-panneau">
            <h2>Chiffre d'affaires</h2>
            <span className="discret" title={d.definitions.ca_previsionnel_ht}>12 derniers mois</span>
          </div>
          <GraphiqueCA mois={d.ca_mensuel} previsionnel={k.ca_previsionnel_ht} />
          <div className="mini-stats">
            <div title={d.definitions.ca_facture_ht}><span>Facturé HT</span><strong>{eur(k.ca_facture_ht)}</strong></div>
            <div title={d.definitions.ca_encaisse_ttc}><span>Encaissé TTC (borne basse)</span><strong>{eur(k.ca_encaisse_ttc)}</strong></div>
            <div title={d.definitions.ca_previsionnel_ht}><span>Prévisionnel HT</span><strong>{eur(k.ca_previsionnel_ht)}</strong></div>
          </div>
        </section>
        <div className="pile">
        <section className="panneau">
          <div className="titre-panneau">
            <h2>Devis par statut</h2>
            <span className="discret">nombre · montant HT</span>
          </div>
          <Pipeline repartition={d.repartition_statuts} />
          <p className="discret note">{d.definitions.taux_signature}</p>
        </section>
        <section className="panneau">
          <div className="titre-panneau"><h2>Question au référentiel</h2></div>
          <Question exemple="Quelle TVA pour la baie alu des Gaudin ?" />
        </section>
        </div>
      </div>

      <div className="deux-colonnes">
        <APrioriser aller={aller} />
        <section className="panneau">
          <div className="titre-panneau">
            <h2>Chantiers de la semaine</h2>
            <select value={semaine} onChange={(e) => setSemaine(e.target.value)}>
              {d.chantiers_semaine.semaines_disponibles.map((s) => <option key={s} value={s}>semaine {s}</option>)}
            </select>
          </div>
          {d.chantiers_semaine.poses.length === 0 ? <p className="discret">Aucune pose prévue.</p> : (
            <ul className="planning">
              {d.chantiers_semaine.poses.map((p) => {
                const depasse = p.heures_reelles !== null && p.heures_reelles > p.heures_prevues * 1.2
                return (
                  <li key={p.id} className={depasse ? 'depasse' : ''}>
                    <span className="jour">{p.jour}</span>
                    <span className="detail">
                      <strong>{p.client}</strong>
                      <span>{p.ouvrage}</span>
                      <small>{p.adresse} · équipe {p.equipe}</small>
                    </span>
                    <span className="heures">
                      {p.heures_prevues} h prévues
                      {p.heures_reelles !== null && <small>{p.heures_reelles} h réelles{depasse ? ' · dépassement' : ''}</small>}
                    </span>
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      </div>

      <div>
        <section className="panneau">
          <div className="titre-panneau">
            <h2>Devis en attente de réponse</h2>
            <button className="lien" onClick={() => aller('devis')}>Tous les devis →</button>
          </div>
          <table>
            <thead><tr><th>Devis</th><th>Client</th><th className="droite">Montant HT</th><th>Statut</th><th>Âge</th></tr></thead>
            <tbody>
              {d.devis_en_cours.slice(0, 10).map((v) => (
                <tr key={v.id}>
                  <td><strong>{v.id}</strong><br /><small>{dateFr(v.date_devis)}</small></td>
                  <td>{v.client}{v.ville && <><br /><small>{v.ville}</small></>}</td>
                  <td className="droite">{eur(v.montant_ht)}</td>
                  <td><Statut s={v.statut} />{v.nb_relances > 0 && <small> · {v.nb_relances} relance(s)</small>}</td>
                  <td><Anciennete jours={v.jours_depuis_devis} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </>
  )
}
