import React, { useCallback, useEffect, useState } from 'react'

// Charge une ressource et expose { donnees, erreur, chargement, recharger }.
export function useChargement(fonction, deps) {
  const [etat, setEtat] = useState({ donnees: null, erreur: null, chargement: true })
  const charger = useCallback(() => {
    setEtat((e) => ({ ...e, chargement: true, erreur: null }))
    fonction().then((donnees) => setEtat({ donnees, erreur: null, chargement: false }))
      .catch((erreur) => setEtat({ donnees: null, erreur: erreur.message, chargement: false }))
  }, deps) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { charger() }, [charger])
  return { ...etat, recharger: charger }
}

export function Etat({ chargement, erreur }) {
  if (chargement) return <p className="discret">Chargement…</p>
  if (erreur) return <p className="erreur">{erreur}</p>
  return null
}

export function Carte({ titre, valeur, alerte, aide }) {
  return (
    <div className={'carte-kpi' + (alerte ? ' alerte' : '')} title={aide}>
      <div className="kpi-titre">{titre}</div>
      <div className="kpi-valeur">{valeur}</div>
    </div>
  )
}

export function Gravite({ g }) {
  return <span className={'badge ' + g}>{g}</span>
}

export function Statut({ s }) {
  const libelles = { brouillon: 'Brouillon', envoye: 'Envoyé', relance: 'Relancé', signe: 'Signé', perdu: 'Perdu',
    a_refaire: 'À refaire', inconnu: 'Sans statut', a_valider: 'À valider', valide: 'Validé', rejete: 'Rejeté' }
  return <span className={'statut ' + s}>{libelles[s] || s}</span>
}
