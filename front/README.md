# front/ (lot C)

Interface de Bruno (React + Vite), d'après la maquette du kick-off : tableau de bord, pré-devis, référentiel,
alertes et devis.

```bash
cd front
cp .env.example .env        # VITE_API_URL : l'API locale (http://localhost:8000) ou l'URL de production
npm install
npm run dev                 # http://localhost:5173 ; l'API doit tourner : uvicorn api.app.main:app --reload
npm run build               # version statique dans front/dist (déployée sur Vercel)
```

| Onglet | Routes appelées | Ce que Bruno y fait |
|---|---|---|
| Tableau de bord | `GET /dashboard`, `POST /referentiel/ask` | indicateurs, CA par mois et prévisionnel, devis en cours, chantiers d'une semaine, question rapide |
| Pré-devis | `/predevis/*`, `GET /referentiel/produits` | notes de chantier → fiche chiffrée ; corrige (références, quantités, heures, poseurs, trajet, remise), puis **valide ou rejette** |
| Référentiel | `POST /referentiel/ask`, `GET /referentiel/produits` | questions avec réponse sourcée, catalogue et TVA de chaque produit |
| Alertes | `GET /alertes` | alertes par gravité et par type, avec leur source |
| Devis | `GET /devis`, `PATCH /devis/{id}/statut` | suivi : envoyé, relancé, signé, refusé |

Garde-fou : la validation d'un pré-devis crée un devis **brouillon** ; rien n'est envoyé au client depuis l'écran de
validation. Un devis du copilote ne peut passer « envoyé » que si son pré-devis a été validé.
