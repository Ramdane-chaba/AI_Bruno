import React, { useState } from 'react'
import { api, eur, pct, dateFr } from '../api.js'
import { Etat, Statut, useChargement } from '../components.jsx'

const ACTIONS = { brouillon: ['envoye'], envoye: ['relance', 'signe', 'perdu'], relance: ['relance', 'signe', 'perdu'],
  a_refaire: ['envoye'], inconnu: ['envoye', 'signe', 'perdu'] }
const LIBELLES = { envoye: 'Envoyé', relance: 'Relancé', signe: 'Signé', perdu: 'Refusé' }

export default function Devis() {
  const [statut, setStatut] = useState('')
  const [source, setSource] = useState('')
  const [message, setMessage] = useState(null)
  const { donnees, erreur, chargement, recharger } = useChargement(() => api.get('/devis', { statut, source }), [statut, source])
  const changer = async (id, s) => {
    try {
      await api.patch(`/devis/${id}/statut`, { statut: s })
      setMessage(`${id} : statut « ${LIBELLES[s]} » enregistré.`)
      recharger()
    } catch (e) { setMessage(e.message) }
  }
  return (
    <>
      <h1>Devis</h1>
      <div className="filtres">
        <select value={statut} onChange={(e) => setStatut(e.target.value)}>
          <option value="">tous les statuts</option>
          {['brouillon', 'envoye', 'relance', 'signe', 'perdu', 'a_refaire', 'inconnu'].map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <select value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">toutes les sources</option>
          <option value="copilote">créés par le copilote</option>
          <option value="suivi_devis_xlsx">suivi Excel</option>
          <option value="devis_pdf">anciens devis PDF</option>
        </select>
      </div>
      {message && <p className="info">{message}</p>}
      <Etat chargement={chargement} erreur={erreur} />
      {donnees && (
        <section className="panneau">
          <h2>{donnees.length} devis</h2>
          <table>
            <thead><tr><th>Devis</th><th>Client</th><th>Objet</th><th>Montant HT</th><th>TVA</th><th>Statut</th><th>Changer le statut</th></tr></thead>
            <tbody>
              {donnees.map((v) => (
                <tr key={v.id}>
                  <td>{v.id}<br /><small>{dateFr(v.date_devis)}</small></td><td>{v.client}<br /><small>{v.ville}</small></td>
                  <td><small>{v.objet}</small></td><td>{eur(v.montant_ht)}</td><td>{v.taux_tva === null ? 'par ligne' : pct(v.taux_tva)}</td>
                  <td><Statut s={v.statut} />{v.nb_relances > 0 && <small> ({v.nb_relances} relance(s))</small>}
                    {v.nb_alertes > 0 && <><br /><small className="orange">{v.nb_alertes} alerte(s)</small></>}</td>
                  <td>{(ACTIONS[v.statut] || []).map((s) => <button key={s} className="petit" onClick={() => changer(v.id, s)}>{LIBELLES[s]}</button>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  )
}
