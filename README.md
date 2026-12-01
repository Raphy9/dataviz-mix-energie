# Courant, assistant d'analyse du mix électrique mondial

Assistant conversationnel qui répond en langage naturel à des questions sur la décarbonation de l'électricité (≈ 210 pays, 2000-2024) et affiche les résultats en graphiques Plotly.

## 1. Jeu de données

| | |
|---|---|
| **Source** | Our World in Data — Energy dataset, https://github.com/owid/energy-data (récupéré le 24/11/2026) |
| **Licence** | CC BY 4.0 (données OWID) ; sources primaires : Ember, Energy Institute, U.S. EIA, Maddison Project |
| **Taille brute** | 23 377 lignes × 130 colonnes (1900-2025, pays et agrégats) |
| **Après nettoyage** | 5 321 lignes × 21 colonnes : 213 pays + Monde + UE27, 2000-2024 |
| **Colonnes principales** | parts du nucléaire, des renouvelables (hydraulique, éolien, solaire) et des fossiles (charbon, gaz) dans la production ; intensité carbone (gCO2/kWh) ; électricité par habitant ; population ; PIB par habitant |
| **Données personnelles** | aucune (statistiques nationales agrégées) |

Détail des colonnes, couverture et limites : [`data/SOURCE.md`](data/SOURCE.md). Nettoyage justifié étape par étape : section 4 du notebook.

**Pourquoi ce jeu :** un·e chargé·e d'études énergie-climat veut comparer rapidement la décarbonation de l'électricité entre pays sans manipuler un CSV de 130 colonnes.

## 2. Questions auxquelles le projet répond

1. Comment la part des renouvelables a-t-elle évolué depuis 2000 en France, en Allemagne, dans l'UE et dans le monde, et cela suffit-il à juger leur décarbonation ?
2. Quels pays ont l'électricité la moins carbonée en 2024, et grâce à quelles filières ?
3. Les pays riches produisent-ils plus d'électricité par habitant, et est-elle moins carbonée ?

## 3. Architecture

![Architecture](assets/architecture.png)

| Fichier | Rôle |
|---|---|
| `mcp_energie_server.py` | Serveur MCP (FastMCP, stdio). 4 tools qui renvoient une `str` : `describe_dataset`, `country_profile`, `top_countries`, `compare_trend`. Requêtes DuckDB écrites comme des textes constants : toutes les valeurs, indicateur compris, passent par des paramètres liés (table au format long). Un tool qui échoue renvoie un message, sans arrêter le serveur. |
| `viz.py` | Tool local `make_dashboard` (`@tool`) : 3 graphiques Plotly enregistrés en HTML dans `assets/` (le dernier est aussi copié dans `assets/dashboard.html`). Renvoie le chemin et un résumé chiffré. Contient aussi les fonctions des 5 graphiques du tableau de bord de l'interface. |
| `agent.py` | Agent ReAct (`create_react_agent`) connecté au serveur par `MultiServerMCPClient` (serveur lancé avec `sys.executable`). System prompt : ordre d'appel des tools imposé, interdiction d'inventer des chiffres, exemple de question de suivi. Mémoire `MemorySaver` par `thread_id`. Expose `async run_agent(question, thread_id) -> (reponse, etapes)`. |
| `app.py` | Interface Streamlit « Courant », un seul écran sans défilement. À gauche, l'assistant : chat avec historique, tool en cours affiché pendant que l'agent travaille, puis sous chaque réponse l'aperçu du dashboard de `make_dashboard` (agrandissable et téléchargeable en HTML) et la liste des tools appelés. À droite, le tableau de bord : une phrase qui résume les données affichées, l'indicateur, la période (année de début et de fin) et 5 graphiques (carte, évolution, mix électrique, classement, variation). Les pays se choisissent en cliquant sur la carte. Il fonctionne sans le modèle et se règle sur ce que l'agent vient de consulter. Message clair si Ollama ou le serveur MCP est indisponible. |
| `static/world_110m.json` | Fond de carte (frontières, source plotly.js / Natural Earth) servi en local : la carte s'affiche sans connexion internet. |
| `.streamlit/config.toml` | Thème de l'interface (couleurs, polices). |
| `energie_utils.py` | Nettoyage et résolution des noms de pays et d'indicateurs (partagé par tous les composants). |
| `data/pays_fr.json` | Noms français des pays, pour l'affichage seulement (les données et les tools gardent les noms anglais d'OWID). |
| `notebooks/01_exploration.ipynb` | Exploration, nettoyage, tests des tools et de l'agent, limites. |

Chemin d'une question : Streamlit → `run_agent` → le LLM choisit un tool → appel MCP (JSON-RPC sur stdin/stdout) → requête DuckDB → texte renvoyé au LLM → éventuellement `make_dashboard` (appel Python direct) → réponse et dashboard affichés dans le chat ; le tableau de bord de droite se règle sur les tools appelés.

## 4. Installation

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows ; Linux/macOS : source .venv/bin/activate
pip install -r requirements.txt
ollama pull llama3.2
ollama pull qwen2.5:7b            # optionnel, environ 4,7 Go : plus fiable, utilisé s'il est installé
```

Configuration optionnelle : copier `.env.example` en `.env` pour changer de modèle. Ollama tourne en local : aucune clé d'API n'est nécessaire, et le dépôt n'en contient aucune.

### Choix du modèle

Le modèle utilisé est `llama3.2`, celui de la consigne. L'agent préfère `qwen2.5:7b` s'il est installé dans Ollama : avec `llama3.2` (3 milliards de paramètres), il arrive que l'agent invente un chiffre ou annonce un dashboard sans appeler `make_dashboard` (notebook, section 9). `qwen2.5:7b` (7 milliards de paramètres) est plus fiable pour l'appel de tools, mais pèse environ 4,7 Go et répond plus lentement sans carte graphique. Sans qwen, l'agent utilise `llama3.2` sans message d'erreur : en haut de l'interface, le modèle utilisé a un rond plein et `qwen2.5:7b` un rond vide. Le choix est refait à chaque question ; `LLM_MODEL` dans `.env` change le modèle préféré.

## 5. Lancement

```bash
ollama serve                         # si Ollama ne tourne pas déjà
python -m streamlit run app.py
```

Notebook : `jupyter lab`, ouvrir `notebooks/01_exploration.ipynb`, puis « Redémarrer et tout exécuter ».
Agent en ligne de commande : `python agent.py "Quel est le mix électrique de la Suède en 2024 ?"`

## 6. Exemples de questions testées

Réponses obtenues avec `llama3.2` le 24/11/2026, dans Streamlit et en section 7 du notebook (même `thread_id` pour les 3 questions). Avec un petit modèle, le résultat varie d'une exécution à l'autre : les ratés observés sont décrits dans la section 9 du notebook et ci-dessous.

| Question | Tools appelés | Réponse obtenue |
|---|---|---|
| Quelle est l'intensité carbone de l'électricité en France en 2024 ? | `country_profile` | 40,5 gCO2/kWh |
| Compare l'évolution de la part des renouvelables en France et en Allemagne depuis 2000, puis génère un dashboard. | `compare_trend` puis `make_dashboard` | France 12,7 % → 27,2 % ; Allemagne 6,2 % → 58,6 % (+52,4 pts) ; dashboard `assets/dashboard_france_germany_2024.html` |
| Et la Pologne ? Refais le même dashboard en l'ajoutant aux deux pays précédents. *(suivi)* | `compare_trend` (France, Germany, Poland) puis `make_dashboard` | Pologne 1,6 % → 31,1 % (+29,5 pts) ; dashboard à 3 pays `assets/dashboard_france_germany_poland_2024.html` |

La 3ᵉ question ne précise ni l'indicateur ni la France et l'Allemagne : l'agent les retrouve grâce à la mémoire (`MemorySaver`). Sur une nouvelle conversation, la même question n'a plus de contexte.

## 7. Limites connues

Les erreurs de l'agent sont documentées en détail dans la section 9 du notebook.

- **Chiffres inventés (corrigé) :** sur la question de suivi, l'agent inventait les valeurs de la Pologne (1,1 % → 6,3 % au lieu de 1,6 % → 31,1 %), car `make_dashboard` ne renvoyait qu'un chemin de fichier. Le tool renvoie maintenant les valeurs de chaque pays.
- **Dashboard annoncé sans être généré (corrigé) :** l'agent répondait « Voici le dashboard » sans avoir appelé `make_dashboard`. Correction côté agent : prompt réécrit (ordre des tools, `make_dashboard` obligatoire, exemple de question de suivi) et description du tool précisée. Un avertissement reste affiché si le cas se reproduit.
- **Code écrit à la place de la réponse (atténué) :** `llama3.2` écrivait parfois un faux code HTML/JavaScript « pour afficher le dashboard », ou recopiait un appel de tool en texte (`1. compare_trend(...)`) au lieu de répondre. Corrections : exemple du prompt réécrit en phrases, règle « n'écris jamais de code », consigne ajoutée au résultat de `make_dashboard`, réponse limitée à 600 tokens. L'interface retire le code restant ; si rien d'exploitable ne reste, elle l'indique et affiche une phrase calculée à partir des données, jamais une réponse inventée.
- **Défauts résiduels de `llama3.2` (3 B paramètres) :** `make_dashboard` est parfois oublié à la question de suivi (l'avertissement s'affiche alors) ou appelé deux fois, la variation de la France est parfois recalculée (« +14,5 pts » au lieu de +14,4), les réponses peuvent recopier toute la série annuelle (l'interface retire les tableaux), et les pays sont parfois passés sous forme de liste Python écrite en texte (corrigé par `liste_pays()`).
- **Pas de notion de région :** « quel pays européen… » renvoie un classement mondial que le modèle doit filtrer seul.
- **Données :** version « legacy » d'OWID, 2024 incomplet pour certains pays, PIB jusqu'en 2022, parts calculées sur la production (imports et exports ignorés).
- **Biais de collecte :** les séries compilent des statistiques nationales de qualité inégale ; pour les petits pays et les années récentes, une partie des valeurs est estimée par les producteurs de données. Les 188 lignes sans aucun indicateur électrique ont été retirées, ce qui sous-représente les micro-territoires.
- **Passage à l'échelle :** chaque question relance le serveur MCP, qui recharge le CSV dans une base DuckDB en mémoire. Au-delà de quelques millions de lignes, il faudrait une base DuckDB persistante ou des fichiers Parquet.
