import React, { useEffect, useState } from 'react'
import { api, eur, pct, dateFr, h } from '../api.js'
import { Etat, Statut, useChargement } from '../components.jsx'

const VIDE = { notes: '', client: '', adresse_chantier: '', etage: '', sans_ascenseur: false, logement_plus_2_ans: '',
  type_pose: '', hyper_centre: false, nb_poseurs: '', temps_aller_min: '', distance_aller_km: '' }

const nombre = (v) => (v === '' || v === null || v === undefined ? null : Number(v))
const troisEtats = (v) => (v === 'oui' ? true : v === 'non' ? false : null)

function saisieVersApi(s) {
  return {
    notes: s.notes, client: s.client || null, adresse_chantier: s.adresse_chantier || null,
    etage: nombre(s.etage), sans_ascenseur: s.sans_ascenseur || null, logement_plus_2_ans: troisEtats(s.logement_plus_2_ans),
    type_pose: s.type_pose || null, hyper_centre: s.hyper_centre || null, nb_poseurs: nombre(s.nb_poseurs),
    temps_aller_min: nombre(s.temps_aller_min), distance_aller_km: nombre(s.distance_aller_km),
  }
}

function Saisie({ onFiche }) {
  const [s, setS] = useState(VIDE)
  const [attente, setAttente] = useState(false)
  const [erreur, setErreur] = useState(null)
  const { donnees: exemples } = useChargement(() => api.get('/predevis/exemples'), [])
  const maj = (k) => (e) => setS({ ...s, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const envoyer = async (ev) => {
    ev.preventDefault()
    setAttente(true); setErreur(null)
    const debut = performance.now()
    try {
      const p = await api.post('/predevis/extract', saisieVersApi(s))
      onFiche({ ...p, duree_s: (performance.now() - debut) / 1000 })
    } catch (e) { setErreur(e.message) }
    setAttente(false)
  }
  return (
    <form className="panneau saisie" onSubmit={envoyer}>
      <h2>1. Notes de chantier</h2>
      {exemples && (
        <p className="discret">Notes du pack :{' '}
          {exemples.map((n) => <button type="button" key={n.fichier} className="puce" onClick={() => setS({ ...VIDE, notes: n.notes })}>{n.fichier}</button>)}
        </p>
      )}
      <textarea rows={8} value={s.notes} onChange={maj('notes')} placeholder="Collez ou dictez les notes prises sur le chantier…" required />
      <div className="champs">
        <label>Client<input value={s.client} onChange={maj('client')} /></label>
        <label>Adresse du chantier<input value={s.adresse_chantier} onChange={maj('adresse_chantier')} /></label>
        <label>Type de pose
          <select value={s.type_pose} onChange={maj('type_pose')}>
            <option value="">d'après les notes</option><option value="depose_totale">Dépose totale</option>
            <option value="renovation">Pose en rénovation</option><option value="neuf">Pose en neuf</option>
            <option value="agencement">Agencement sur mesure</option>
          </select>
        </label>
        <label>Logement de plus de 2 ans
          <select value={s.logement_plus_2_ans} onChange={maj('logement_plus_2_ans')}>
            <option value="">d'après les notes</option><option value="oui">oui</option><option value="non">non</option>
          </select>
        </label>
        <label>Étage<input type="number" min="-2" max="30" value={s.etage} onChange={maj('etage')} /></label>
        <label className="case"><input type="checkbox" checked={s.sans_ascenseur} onChange={maj('sans_ascenseur')} /> sans ascenseur</label>
        <label className="case"><input type="checkbox" checked={s.hyper_centre} onChange={maj('hyper_centre')} /> hyper-centre / ABF</label>
        <label>Poseurs<input type="number" min="1" max="6" value={s.nb_poseurs} onChange={maj('nb_poseurs')} /></label>
        <label>Trajet aller (min)<input type="number" min="0" value={s.temps_aller_min} onChange={maj('temps_aller_min')} /></label>
        <label>Distance aller (km)<input type="number" min="0" value={s.distance_aller_km} onChange={maj('distance_aller_km')} /></label>
      </div>
      {erreur && <p className="erreur">{erreur}</p>}
      <button className="principal" disabled={attente || !s.notes.trim()}>{attente ? 'Lecture des notes…' : 'Préparer la fiche chiffrée'}</button>
    </form>
  )
}

function Fiche({ p, onMaj }) {
  const f = p.fiche
  const modifiable = p.statut === 'a_valider'
  const [corr, setCorr] = useState({ heures_chantier: '', nb_poseurs: '', temps_aller_min: '', distance_aller_km: '', remise_pct: '', commentaire: '' })
  const [lignes, setLignes] = useState(null)
  const [produits, setProduits] = useState([])
  const [message, setMessage] = useState(null)
  const [attente, setAttente] = useState(false)
  const [motif, setMotif] = useState('')
  const [validePar, setValidePar] = useState('Bruno')
  useEffect(() => { api.get('/referentiel/produits').then((r) => setProduits(r.produits)).catch(() => {}) }, [])
  useEffect(() => { setLignes(p.extraction.extraction.lignes.map((l) => ({ ...l }))) }, [p.id, p.extraction])

  const action = async (fn) => {
    setAttente(true); setMessage(null)
    try { onMaj(await fn()) } catch (e) { setMessage(e.message) }
    setAttente(false)
  }
  const recalculer = () => action(() => api.post(`/predevis/${p.id}/recalculer`, {
    corrections: Object.fromEntries(Object.entries(corr).map(([k, v]) => [k, k === 'commentaire' ? (v || null) : nombre(v)])),
    lignes: lignes.map((l) => ({ ...l, quantite: Number(l.quantite) || 1, reference: l.reference || null })),
  }))
  const t = f.totaux
  const tva = (l) => l.tva || {}
  return (
    <div className="fiche">
      <section className="panneau">
        <h2>2. Fiche chiffrée n° {p.id} <Statut s={p.statut} />
          {p.duree_s && <span className="discret"> · préparée en {p.duree_s.toFixed(1)} s</span>}</h2>
        <p>{f.client || 'Client non renseigné'} · {f.adresse_chantier || 'adresse non renseignée'} · {f.nb_poseurs} poseur(s), {f.nb_jours} jour(s)
          {f.depose_totale ? ' · dépose totale' : f.depose_totale === false ? ' · pose sans dépose' : ''}
          {f.logement_plus_2_ans === true ? ' · logement > 2 ans' : f.logement_plus_2_ans === false ? ' · logement < 2 ans' : ''}</p>
        {f.alertes.length > 0 && (
          <div className="a-verifier">
            <h3>À vérifier avant de valider ({f.alertes.length})</h3>
            <ul>{f.alertes.map((a, i) => <li key={i}>{a}</li>)}</ul>
          </div>
        )}
        <table>
          <thead><tr><th>Ouvrage</th><th>Qté</th><th>Cotes</th><th>Fournitures HT</th><th>Pose</th><th>TVA</th><th>Accord · source</th></tr></thead>
          <tbody>
            {f.lignes.map((l, i) => l.trouve ? (
              <tr key={i}>
                <td>{l.designation}<br /><small>{l.reference} · {l.fournisseur} · relevé : « {l.designation_relevee} »</small></td>
                <td>{l.quantite}</td>
                <td>{l.dimensions_relevees || '—'}<br /><small>catalogue : {l.dimensions_catalogue}</small></td>
                <td>{eur(l.fournitures_ht)}<br /><small>{eur(l.prix_unitaire_ht)} / u</small></td>
                <td>{h(l.heures_pose)}{l.heures_depose ? ` + ${h(l.heures_depose)} dépose` : ''}<br /><small>{eur(l.main_oeuvre_ht)}</small></td>
                <td><b>{pct(tva(l).taux)}</b><br /><small>{tva(l).regle} : {tva(l).raison}</small></td>
                <td>{l.accord}<br /><small>{l.source}</small></td>
              </tr>
            ) : (
              <tr key={i} className="non-trouve"><td colSpan={7}><b>Non trouvé dans le référentiel :</b> {l.designation || l.reference} ({l.quantite}) : non chiffré</td></tr>
            ))}
          </tbody>
        </table>
        <div className="deux-colonnes">
          <table className="postes">
            <tbody>
              <tr><td>Fournitures</td><td>{eur(f.postes.fournitures_ht)}</td></tr>
              <tr><td>Main-d'œuvre ({h(f.heures_pose)} pose + {h(f.heures_depose)} dépose = {h(f.heures_chantier)})</td><td>{eur(f.postes.main_oeuvre_ht)}</td></tr>
              <tr><td>Déplacement · {f.regle_deplacement}</td><td>{eur(f.postes.frais_deplacement_ht)}</td></tr>
              <tr><td>Restauration</td><td>{eur(f.postes.frais_restauration_ht)}</td></tr>
              <tr><td>Équipement ({f.equipement})</td><td>{eur(f.postes.equipement_logistique_ht)}</td></tr>
              <tr><td>Surcharge énergie (3,5 % fournitures + déplacement)</td><td>{eur(f.postes.surcharge_energetique_ht)}</td></tr>
            </tbody>
          </table>
          <table className="totaux">
            <tbody>
              {t.remise_pct > 0 && <tr><td>Remise {t.remise_pct} %</td><td>− {eur(t.remise_ht)}</td></tr>}
              <tr><td><b>Total HT</b></td><td><b>{eur(t.total_ht)}</b></td></tr>
              {t.tva_par_taux.map((g, i) => (
                <tr key={i}><td>TVA {g.taux === null ? 'à choisir' : pct(g.taux)} sur {eur(g.base_ht)} <small>({g.regles.join(', ')})</small></td><td>{eur(g.tva)}</td></tr>
              ))}
              <tr className="ttc"><td><b>Total TTC</b></td><td><b>{t.total_ttc === null ? 'TVA à justifier' : eur(t.total_ttc)}</b></td></tr>
            </tbody>
          </table>
        </div>
        <details><summary>Sources ({f.sources.length}) et hypothèses</summary>
          <ul>{f.sources.map((s, i) => <li key={i}><small>{s}</small></li>)}</ul>
          <ul>{f.hypotheses.map((s, i) => <li key={i}><small>{s}</small></li>)}</ul>
          <p style={{ whiteSpace: 'pre-line' }}><small>{f.bloc_juridique}</small></p>
        </details>
      </section>

      {modifiable && lignes && (
        <section className="panneau">
          <h2>3. Corriger, puis valider ou rejeter</h2>
          <table>
            <thead><tr><th>Relevé</th><th>Référence</th><th>Qté</th><th>Cotes</th></tr></thead>
            <tbody>
              {lignes.map((l, i) => (
                <tr key={i}>
                  <td>{l.designation}</td>
                  <td><select value={l.reference || ''} onChange={(e) => setLignes(lignes.map((x, j) => j === i ? { ...x, reference: e.target.value } : x))}>
                    <option value="">— hors référentiel —</option>
                    {produits.map((pr) => <option key={pr.ref} value={pr.ref}>{pr.ref} · {pr.designation}</option>)}
                  </select></td>
                  <td><input type="number" min="1" max="50" value={l.quantite} onChange={(e) => setLignes(lignes.map((x, j) => j === i ? { ...x, quantite: e.target.value } : x))} /></td>
                  <td><input value={l.dimensions || ''} placeholder="115 x 125 cm" onChange={(e) => setLignes(lignes.map((x, j) => j === i ? { ...x, dimensions: e.target.value || null } : x))} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="champs">
            {[['heures_chantier', 'Heures de chantier'], ['nb_poseurs', 'Poseurs'], ['temps_aller_min', 'Trajet aller (min)'],
              ['distance_aller_km', 'Distance aller (km)'], ['remise_pct', 'Remise commerciale (%)']].map(([k, lib]) => (
              <label key={k}>{lib}<input type="number" min="0" step="any" value={corr[k]} placeholder="garder" onChange={(e) => setCorr({ ...corr, [k]: e.target.value })} /></label>
            ))}
            <label className="large">Commentaire<input value={corr.commentaire} onChange={(e) => setCorr({ ...corr, commentaire: e.target.value })} /></label>
          </div>
          <div className="actions">
            <button disabled={attente} onClick={recalculer}>Recalculer</button>
            <span className="sep" />
            <label>Validé par <input value={validePar} onChange={(e) => setValidePar(e.target.value)} size={10} /></label>
            <button className="principal" disabled={attente} onClick={() => action(() => api.post(`/predevis/${p.id}/valider`, { valide_par: validePar }))}>
              Valider ce prix</button>
            <span className="sep" />
            <input value={motif} onChange={(e) => setMotif(e.target.value)} placeholder="motif du rejet" />
            <button className="danger" disabled={attente || !motif.trim()} onClick={() => action(() => api.post(`/predevis/${p.id}/rejeter`, { motif }))}>Rejeter</button>
          </div>
          <p className="discret">Rien n'est envoyé au client depuis cet écran : la validation crée un devis « brouillon ». L'envoi se fait ensuite, depuis l'onglet Devis.</p>
          {message && <p className="erreur">{message}</p>}
        </section>
      )}
      {p.statut === 'valide' && <p className="info">Validé par {p.valide_par} le {dateFr(p.valide_le)} : devis <b>{p.devis_id}</b> créé en brouillon.</p>}
      {p.statut === 'rejete' && <p className="info">Rejeté par {p.valide_par} le {dateFr(p.valide_le)}.</p>}
    </div>
  )
}

export default function PreDevis() {
  const [p, setP] = useState(null)
  const liste = useChargement(() => api.get('/predevis'), [p && p.id, p && p.statut])
  const ouvrir = async (id) => setP(await api.get(`/predevis/${id}`))
  return (
    <>
      <h1>Pré-devis</h1>
      {!p ? <Saisie onFiche={setP} /> : <button className="lien" onClick={() => setP(null)}>← Nouveau pré-devis</button>}
      {p && <Fiche p={p} onMaj={setP} />}
      <section className="panneau">
        <h2>Pré-devis récents</h2>
        <Etat chargement={liste.chargement} erreur={liste.erreur} />
        {liste.donnees && liste.donnees.length === 0 && <p className="discret">Aucun pré-devis pour l'instant.</p>}
        {liste.donnees && liste.donnees.length > 0 && (
          <table>
            <thead><tr><th>N°</th><th>Date</th><th>Client</th><th>Total HT</th><th>Total TTC</th><th>Statut</th><th /></tr></thead>
            <tbody>
              {liste.donnees.slice(0, 15).map((x) => (
                <tr key={x.id}><td>{x.id}</td><td>{dateFr(x.created_at)}</td><td>{x.client || '—'}</td><td>{eur(x.total_ht)}</td>
                  <td>{eur(x.total_ttc)}</td><td><Statut s={x.statut} />{x.devis_id && <small> · {x.devis_id}</small>}</td>
                  <td><button className="petit" onClick={() => ouvrir(x.id)}>Ouvrir</button></td></tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  )
}
