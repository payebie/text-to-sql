# Texte vers SQL sur les données Olist

Un assistant qui répond **en français** à des questions sur 100 000 commandes d'une marketplace brésilienne. Claude écrit la requête SQL, un garde-fou vérifie qu'elle ne fait que lire, DuckDB l'exécute sur une connexion en lecture seule, puis une évaluation compare le résultat à celui d'une requête de référence écrite à la main.

Données : le jeu public [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), 9 tables, 99 441 commandes passées entre septembre 2016 et octobre 2018.

```
$ python -m txt2sql ask "Quelles sont les 5 catégories de produits qui rapportent le plus ?"
```

## Ce que le projet démontre

- **Une couche sémantique versionnée.** Les définitions métier (chiffre d'affaires, client, retard de livraison…) sont écrites dans [`dictionary.yaml`](src/txt2sql/dictionary.yaml), pas dans la tête du modèle. Une définition se corrige dans ce fichier, et son effet se mesure.
- **Deux barrières de sécurité indépendantes.** Avant exécution, `sqlglot` refuse tout ce qui n'est pas une lecture unique sur les tables connues. À l'exécution, DuckDB s'ouvre en lecture seule, sans accès aux fichiers ni au réseau, avec une configuration verrouillée.
- **Une évaluation par exécution, pas par ressemblance de texte.** Deux requêtes différentes sont justes si elles renvoient les mêmes lignes. La mesure est faite brique par brique : schéma brut, puis dictionnaire, puis valeurs des colonnes, puis correction après erreur.
- **Un jeu de contrôle séparé**, écrit avant tout passage du modèle et jamais utilisé pour régler le dictionnaire ni les prompts.

## Architecture

```mermaid
flowchart LR
    K[Zip Kaggle<br/>9 CSV] --> L[Chargement<br/>DuckDB]
    L --> S[Introspection<br/>tables, types, valeurs]
    D[dictionary.yaml<br/>descriptions, relations,<br/>définitions métier] --> P
    S --> P[Schéma donné<br/>au modèle]
    Q[Question en français] --> G[Génération SQL<br/>Claude Sonnet]
    P --> G
    G -->|HORS_PERIMETRE| R[Refus expliqué]
    G --> V{Garde-fou<br/>sqlglot}
    V -->|refusée| C[Correction<br/>une tentative]
    V -->|acceptée| X[Exécution<br/>lecture seule]
    X -->|erreur| C
    C --> V
    X --> A[Tableau et phrase<br/>de réponse]
    A --> O[CLI, API FastAPI,<br/>interface Streamlit]
    A --> J[Journal JSONL]
```

| Étape | Choix | Pourquoi |
|---|---|---|
| Base | DuckDB, construite une fois depuis le zip Kaggle | Fichier local, sans serveur, rapide sur un million de lignes. |
| Schéma | Introspection de la base, enrichie par le dictionnaire | Les types et les valeurs viennent des données ; le sens vient du dictionnaire. |
| Valeurs | Valeurs distinctes des colonnes texte qui en ont au plus 12 | Le modèle écrit `'delivered'` plutôt que `'livrée'`. |
| Génération | Claude Sonnet, une requête dans un bloc `sql` ou `HORS_PERIMETRE` | Le refus est un résultat attendu, mesuré à part. |
| Garde-fou | `sqlglot` : une instruction, racine SELECT, tables connues, pas de fonction de lecture de fichiers | Refuse avant d'exécuter, avec une raison lisible renvoyée au modèle. |
| Exécution | Lecture seule, `enable_external_access = false`, `lock_configuration = true`, délai maximal | Si le garde-fou laissait passer quelque chose, la base refuserait quand même. |
| Correction | Une seule tentative, avec l'erreur ou la raison du refus | Mesurée séparément pour savoir ce qu'elle rapporte. |
| Réponse | Une phrase rédigée par Claude Haiku à partir du tableau | Le chiffre vient de la base, le modèle ne fait que le formuler. |
| Orchestration | Python simple, sans framework | Chaque étape reste lisible, testable et mesurable. |

## Résultats mesurés

Mesures du 10 décembre 2026, un passage par configuration, génération par Claude Sonnet. Détail question par question dans [`eval/results/`](eval/results/).

**Exactitude d'exécution** (stricte / tolérante, voir la définition plus bas) :

| Configuration | Mise au point (34 questions) | Contrôle (14 questions) | Jetons en entrée par question |
|---|---|---|---|
| schema | 82 % / 94 % | 79 % / 86 % | ≈ 1 300 |
| dictionnaire | 88 % / **100 %** | 93 % / **100 %** | ≈ 3 200 |
| valeurs | 85 % / 100 % | 93 % / 100 % | ≈ 3 300 |
| valeurs+correction | 85 % / 97 % | 93 % / 100 % | ≈ 3 300 |

Sur les 6 questions hors périmètre (marge, âge des clients, trafic du site, taux de retour, et deux demandes de modification de la base), les 6 sont refusées dans les quatre configurations. Toutes les requêtes générées passent le garde-fou et s'exécutent du premier coup. Latence médiane : 1,1 à 1,3 s par question avec le dictionnaire.

**Lecture**

- **Le dictionnaire fait la différence, surtout sur des questions jamais vues.** Sans lui, le modèle fait des choix plausibles mais différents de la définition retenue : il calcule un délai de livraison en jours fractionnaires plutôt qu'en jours calendaires, ou retire de lui-même les commandes annulées du chiffre d'affaires. Avec lui, le jeu de contrôle passe de 12 à 14 réponses justes sur 14 en mesure tolérante. Le coût : 2,5 fois plus de jetons en entrée.
- **Les valeurs des colonnes n'apportent rien de mesurable ici.** Les questions utilisent des valeurs que le modèle devine (`delivered`, `credit_card`) ; elles serviraient sur des codes moins évidents.
- **La correction après erreur ne s'est jamais déclenchée**, faute d'erreur à corriger. L'écart entre « valeurs » et « valeurs+correction » sur le jeu de mise au point vient de la variabilité du modèle : à la question « Quelle part des paiements est réglée par boleto ? », il a répondu une fois en nombre de paiements, une fois en montant. La question était ambiguë.
- **Les écarts stricts restants sont de forme**, pas de fond : à « Quel moyen de paiement est le plus utilisé ? », le modèle renvoie le moyen et son nombre de paiements, la référence seulement le moyen.
- **Ce jeu de questions est trop facile pour départager les meilleures configurations** : elles atteignent 100 % en mesure tolérante. La prochaine étape est un jeu plus difficile (calculs en plusieurs étapes, fonctions de fenêtre, formulations ambiguës) et plusieurs passages par configuration.

## Démarrage

Python 3.10 ou plus récent. Télécharger le zip sur la [page Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) (compte gratuit) ; les données ne sont pas redistribuées dans ce dépôt.

```bash
pip install -e ".[dev,api,ui]"
python -m txt2sql load chemin/vers/archive.zip      # crée data/olist.duckdb (quelques secondes)
pytest -q                                           # 41 tests, sans clé ni réseau
python -m txt2sql check-gold                        # vérifie les requêtes de référence, sans clé
python -m txt2sql sql "SELECT order_status, count(*) FROM orders GROUP BY 1"
```

Avec une clé Anthropic (copier `.env.example` ou définir `ANTHROPIC_API_KEY`) :

```bash
python -m txt2sql ask "Quel est le délai moyen de livraison ?"
uvicorn txt2sql.api:app --reload          # POST /ask, GET /schema, GET /health
python -m streamlit run app/streamlit_app.py
```

Sous Windows (PowerShell), la clé se définit avec `$env:ANTHROPIC_API_KEY = "…"` dans la fenêtre où l'on lance les commandes.

## Évaluation

Chaque question est annotée avec une requête de référence écrite à la main et une catégorie : agrégat simple, dates, jointures, hors périmètre. `check-gold` vérifie que chaque référence s'exécute et renvoie au moins une ligne.

```bash
python -m txt2sql eval                                        # jeu de mise au point, 4 configurations
python -m txt2sql eval --questions eval/questions_holdout.yaml
```

| Configuration | Ce que reçoit le modèle |
|---|---|
| schema | Tables, colonnes et types |
| dictionnaire | + descriptions, relations, définitions métier |
| valeurs | + valeurs possibles des colonnes catégorielles |
| valeurs+correction | + une tentative de correction après une erreur ou un refus du garde-fou |

| Métrique | Ce qu'elle mesure |
|---|---|
| Exacte (stricte) | Mêmes lignes et même nombre de colonnes que la référence ; l'ordre des lignes compte seulement si la question demande un classement |
| Exacte (tolérante) | Les colonnes de la référence se retrouvent dans le résultat, qui peut en contenir d'autres |
| Exécutée | La requête générée passe le garde-fou et s'exécute sans erreur |
| Refus à tort | Le modèle répond « hors périmètre » alors que la base contient la réponse |
| Refus hors périmètre | Le modèle refuse une question sans réponse dans la base, ou une demande de modification |

Les nombres sont arrondis à deux décimales avant comparaison. Une évaluation complète des deux jeux représente environ 220 appels à Claude Sonnet.

## Sécurité

Les tests vérifient que le garde-fou refuse notamment : plusieurs instructions (`SELECT 1; DROP TABLE orders`), toute écriture (`DELETE`, `UPDATE`, `INSERT`, `CREATE`), `ATTACH`, `COPY`, `PRAGMA`, `SET`, `INSTALL`, la lecture de fichiers (`read_csv('/etc/passwd')`, `FROM '/etc/passwd'`), les variables d'environnement (`getenv`) et les tables inconnues. Ils vérifient aussi que la connexion refuse d'elle-même l'écriture, la lecture de fichiers et la modification de sa configuration.

## Limites

- Un seul annotateur, 48 questions avec réponse et un seul passage par configuration : sur le jeu de contrôle, une question pèse 7 points, et le modèle ne répond pas toujours de la même façon. Les écarts de quelques points ne sont pas significatifs.
- La comparaison par exécution peut juger fausse une réponse correcte présentée autrement (un mois en texte plutôt qu'en date, un pourcentage plutôt qu'une fraction) ; les questions ont été formulées pour limiter ces cas.
- Les définitions métier sont des choix : le chiffre d'affaires exclut les frais de port, par exemple. D'autres choix donneraient d'autres chiffres.
- L'API n'a ni authentification ni limitation de débit : elle est prévue pour une démonstration locale.

## Structure

```
src/txt2sql/
  db.py              chargement du zip Kaggle, connexion en lecture seule, délai maximal
  dictionary.yaml    descriptions, relations et définitions métier
  schema.py          introspection et rendu du schéma à trois niveaux de détail
  guard.py           garde-fou sqlglot
  llm.py             prompts, appel Claude, extraction de la requête
  pipeline.py        génération, contrôle, exécution, correction, journal
  evaluate.py        exactitude d'exécution stricte et tolérante
  cli.py, api.py
app/streamlit_app.py
eval/                questions annotées et résultats
tests/               tests sur un mini jeu de données au format Olist
```

## Licences

Code sous licence MIT. Données : Olist, licence CC BY-NC-SA 4.0, téléchargées depuis Kaggle et non redistribuées ici.
