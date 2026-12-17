import React, { useState } from 'react'
import { api } from '../api.js'
import { Etat, Gravite, useChargement } from '../components.jsx'

export default function Alertes() {
  const [gravite, setGravite] = useState('critique')
  const [type, setType] = useState('')
  const { donnees, erreur, chargement } = useChargement(() => api.get('/alertes', { gravite, type }), [gravite, type])
  return (
    <>
      <h1>Alertes</h1>
      <div className="filtres">
        {['critique', 'attention', 'info', ''].map((g) => (
          <button key={g} className={'puce' + (gravite === g ? ' active' : '')} onClick={() => { setGravite(g); setType('') }}>{g || 'toutes'}</button>
        ))}
      </div>
      <Etat chargement={chargement} erreur={erreur} />
      {donnees && (
        <>
          <div className="filtres">
            {donnees.resume.map((r) => (
              <button key={r.type + r.gravite} className={'puce' + (type === r.type ? ' active' : '')} onClick={() => setType(type === r.type ? '' : r.type)}>
                {r.type.replaceAll('_', ' ')} ({r.nb})
              </button>
            ))}
          </div>
          <section className="panneau">
            <h2>{donnees.total} alerte(s)</h2>
            <table>
              <thead><tr><th>Gravité</th><th>Objet</th><th>Message</th><th>Source</th></tr></thead>
              <tbody>
                {donnees.alertes.map((a) => (
                  <tr key={a.id}><td><Gravite g={a.gravite} /></td><td>{a.objet_type}<br /><small>{a.objet_id}</small></td>
                    <td>{a.message}</td><td><small>{a.source}</small></td></tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </>
  )
}
