// Client de l'API du copilote. L'URL vient de VITE_API_URL (front/.env), sinon l'API locale.
const BASE = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '')

async function appel(methode, chemin, corps, params) {
  const url = new URL(BASE + chemin)
  Object.entries(params || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, v) })
  const r = await fetch(url, {
    method: methode,
    headers: corps ? { 'Content-Type': 'application/json' } : undefined,
    body: corps ? JSON.stringify(corps) : undefined,
  })
  const texte = await r.text()
  const donnees = texte ? JSON.parse(texte) : null
  if (!r.ok) {
    const detail = donnees && donnees.detail
    throw new Error(typeof detail === 'string' ? detail : `Erreur ${r.status}` + (detail ? ' : ' + JSON.stringify(detail) : ''))
  }
  return donnees
}

export const api = {
  get: (chemin, params) => appel('GET', chemin, null, params),
  post: (chemin, corps) => appel('POST', chemin, corps || {}),
  patch: (chemin, corps) => appel('PATCH', chemin, corps),
}

export const eur = (n) => n === null || n === undefined ? '—'
  : Number(n).toLocaleString('fr-FR', { style: 'currency', currency: 'EUR' })
export const pct = (n, dec = 1) => n === null || n === undefined ? '—'
  : (Number(n) * 100).toLocaleString('fr-FR', { maximumFractionDigits: dec }) + ' %'
export const dateFr = (s) => s ? new Date(s).toLocaleDateString('fr-FR') : '—'
export const h = (n) => n === null || n === undefined ? '—' : Number(n).toLocaleString('fr-FR', { maximumFractionDigits: 2 }) + ' h'
