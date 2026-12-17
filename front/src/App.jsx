import React, { useState } from 'react'
import TableauDeBord from './pages/TableauDeBord.jsx'
import PreDevis from './pages/PreDevis.jsx'
import Referentiel from './pages/Referentiel.jsx'
import Alertes from './pages/Alertes.jsx'
import Devis from './pages/Devis.jsx'

const ONGLETS = [
  ['tableau', 'Tableau de bord', TableauDeBord],
  ['predevis', 'Pré-devis', PreDevis],
  ['referentiel', 'Référentiel', Referentiel],
  ['alertes', 'Alertes', Alertes],
  ['devis', 'Devis', Devis],
]

export default function App() {
  const [onglet, setOnglet] = useState(() => window.location.hash.slice(1) || 'tableau')
  const aller = (id) => { setOnglet(id); window.location.hash = id }
  const Page = (ONGLETS.find(([id]) => id === onglet) || ONGLETS[0])[2]
  return (
    <div className="app">
      <nav className="menu">
        <div className="marque"><span className="marque-les">Les</span>Ateliers Michel<span className="point">.</span></div>
        <div className="marque-sous">Copilote : pré-devis, devis et alertes</div>
        {ONGLETS.map(([id, libelle]) => (
          <button key={id} className={'menu-item' + (id === onglet ? ' actif' : '')} onClick={() => aller(id)}>{libelle}</button>
        ))}
        <div className="pied-menu">Données fictives du pack</div>
      </nav>
      <main className="contenu"><Page aller={aller} /></main>
    </div>
  )
}
