# Source des données

- **Nom :** Our World in Data — Energy dataset (version « legacy », fichier `owid-energy-data.csv`)
- **URL :** https://github.com/owid/energy-data (fichier brut : https://raw.githubusercontent.com/owid/energy-data/master/owid-energy-data.csv)
- **Date de récupération :** 24/11/2026 (dernière mise à jour du jeu : 27/04/2026)
- **Licence :** CC BY 4.0 pour les données produites par Our World in Data ; les données tierces restent soumises à la licence de leur auteur d'origine (voir README du dépôt).
- **Sources primaires :** Ember (Yearly Electricity Data), Energy Institute (Statistical Review of World Energy), U.S. EIA (International Energy Data), Maddison Project (PIB), OWID (population).
- **Fichier dérivé :** `energie_clean.csv`, produit par `energie_utils.nettoyer()` (pays + Monde + UE27, 2000-2024, 19 colonnes renommées en français, + `pib_par_hab`, `type`).

## Limites

- Version « legacy », plus mise à jour par OWID (méthodologie de l'énergie primaire modifiée dans la nouvelle version).
- 2024 incomplet pour certains pays (≈ 220 pays avec intensité carbone contre 237 en 2022) ; 2025 exclu car partiel.
- PIB disponible seulement jusqu'en 2022.
- Parts calculées sur la **production** d'électricité : imports/exports non pris en compte.
- Les « principales filières » du dashboard (nucléaire, hydro, éolien, solaire, gaz, charbon) ne somment pas à 100 % (pétrole, bioénergies, autres omis).
- **Biais de collecte :** OWID compile des statistiques nationales de qualité inégale (via Ember, l'Energy Institute et l'EIA) ; pour les petits pays et les années récentes, une partie des valeurs est estimée par ces producteurs. Les lignes sans aucun indicateur électrique (188) sont retirées au nettoyage, ce qui sous-représente les micro-territoires.
- **Valeurs manquantes :** non imputées. `part_renouvelables_energie` manque dans 62 % des lignes, `pib` et `pib_par_hab` dans 29 % (aucun PIB après 2022), les parts par filière dans moins de 4 %.

## Couverture

- **Périmètre :** 213 pays + 2 agrégats (`World`, `European Union (27)`), production d'électricité.
- **Période :** 2000-2024, une ligne par (pays, année) : 5 321 lignes, 21 colonnes.
- **Données personnelles :** aucune (statistiques nationales agrégées).

## Colonnes de `energie_clean.csv`

| Colonne | Colonne OWID d'origine | Description | Unité |
|---|---|---|---|
| `pays` | `country` | Nom du pays ou de l'agrégat (en anglais) | — |
| `annee` | `year` | Année | — |
| `code_iso` | `iso_code` | Code ISO 3166-1 alpha-3 (vide pour les agrégats) | — |
| `population` | `population` | Population | habitants |
| `pib` | `gdp` | PIB réel (disponible jusqu'en 2022) | USD constants |
| `production_elec_twh` | `electricity_generation` | Production d'électricité | TWh |
| `elec_par_hab_kwh` | `per_capita_electricity` | Production d'électricité par habitant | kWh |
| `energie_par_hab_kwh` | `energy_per_capita` | Consommation d'énergie primaire par habitant | kWh |
| `intensite_carbone_gco2_kwh` | `carbon_intensity_elec` | Intensité carbone de l'électricité | gCO2/kWh |
| `part_bas_carbone_elec` | `low_carbon_share_elec` | Part bas carbone (nucléaire + renouvelables) | % de la production |
| `part_renouvelables_elec` | `renewables_share_elec` | Part des renouvelables | % |
| `part_nucleaire_elec` | `nuclear_share_elec` | Part du nucléaire | % |
| `part_fossiles_elec` | `fossil_share_elec` | Part des fossiles | % |
| `part_charbon_elec` | `coal_share_elec` | Part du charbon | % |
| `part_gaz_elec` | `gas_share_elec` | Part du gaz | % |
| `part_hydro_elec` | `hydro_share_elec` | Part de l'hydraulique | % |
| `part_eolien_elec` | `wind_share_elec` | Part de l'éolien | % |
| `part_solaire_elec` | `solar_share_elec` | Part du solaire | % |
| `part_renouvelables_energie` | `renewables_share_energy` | Part des renouvelables dans l'énergie primaire (62 % de valeurs manquantes) | % |
| `pib_par_hab` | calculée : `pib / population` | PIB par habitant | USD constants |
| `type` | calculée | `pays` ou `agrégat` | — |
