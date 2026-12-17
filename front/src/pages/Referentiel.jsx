import React, { useState } from 'react'
import { api, eur, pct } from '../api.js'
import { Etat, useChargement } from '../components.jsx'

const EXEMPLES = [
  'Quelle TVA pour la baie alu des Gaudin ?',
  'Le volet solaire Bubendorff est-il éligible à 5,5 % ?',
  "Quel fournisseur n'a plus d'accord actif ?",
  "Quelle TVA pour un volet battant bois ?",
]

export function Question({ exemple }) {
  const [question, setQuestion] = useState(exemple || '')
  const [echanges, setEchanges] = useState([])
  const [attente, setAttente] = useState(false)
  const poser = async (q) => {
    const texte = (q || question).trim()
    if (texte.length < 3) return
    setAttente(true)
    try {
      const r = await api.post('/referentiel/ask', { question: texte })
      setEchanges((e) => [...e, { question: texte, reponse: r.reponse, sources: r.sources || [] }])
    } catch (err) {
      setEchanges((e) => [...e, { question: texte, erreur: err.message }])
    }
    setAttente(false)
  }
  return (
    <div className="question">
      {echanges.map((e, i) => (
        <div key={i}>
          <div className="bulle-q">{e.question}</div>
          {e.erreur ? <div className="bulle-r erreur">{e.erreur}</div> : (
            <div className="bulle-r">
              <div style={{ whiteSpace: 'pre-line' }}>{e.reponse}</div>
              {e.sources.length > 0 && <div className="source">Sources : {e.sources.slice(0, 6).join(' · ')}</div>}
            </div>
          )}
        </div>
      ))}
      <form onSubmit={(ev) => { ev.preventDefault(); poser() }} className="ligne-question">
        <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Posez une question sur les produits, la TVA, les accords…" />
        <button disabled={attente}>{attente ? '…' : 'Demander'}</button>
      </form>
    </div>
  )
}

export default function Referentiel() {
  const { donnees, erreur, chargement } = useChargement(() => api.get('/referentiel/produits'), [])
  const [cle, setCle] = useState(0)
  return (
    <>
      <h1>Référentiel</h1>
      <section className="panneau">
        <h2>Question au référentiel</h2>
        <p className="discret">Chaque réponse cite la règle ou le produit d'où elle vient. Exemples :{' '}
          {EXEMPLES.map((q) => <button key={q} className="puce" onClick={() => setCle(q)}>{q}</button>)}
        </p>
        <Question key={cle} exemple={typeof cle === 'string' ? cle : ''} />
      </section>
      <section className="panneau">
        <h2>Catalogue</h2>
        <Etat chargement={chargement} erreur={erreur} />
        {donnees && (
          <table>
            <thead><tr><th>Référence</th><th>Désignation</th><th>Fournisseur</th><th>Prix HT</th><th>Pose</th><th>Thermique</th><th>TVA (logement &gt; 2 ans)</th><th>Source</th></tr></thead>
            <tbody>
              {donnees.produits.map((p) => (
                <tr key={p.ref}>
                  <td><b>{p.ref}</b></td><td>{p.designation}<br /><small>{p.dimensions_std}</small></td><td>{p.fournisseur}</td>
                  <td>{eur(p.prix_vente_ht)}</td><td>{p.temps_pose_h} h</td>
                  <td>{p.uw !== null ? `Uw ${p.uw}` : p.ud !== null && p.ud !== undefined ? `Ud ${p.ud}` : p.delta_r !== null ? `ΔR ${p.delta_r}` : '—'}</td>
                  <td>{pct(p.taux_tva)}<br /><small>{p.regle_tva}</small></td><td><small>{p.source_catalogue}</small></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  )
}
