"""Fonctions partagées : nettoyage, chargement, résolution des noms de pays et d'indicateurs."""
import difflib
import functools
import json
import os
import unicodedata

import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RAW_PATH = os.path.join(BASE_DIR, "data", "owid-energy-data.csv")
CLEAN_PATH = os.path.join(BASE_DIR, "data", "energie_clean.csv")
NOMS_FR_PATH = os.path.join(BASE_DIR, "data", "pays_fr.json")

ANNEE_MIN, ANNEE_MAX = 2000, 2024
AGREGATS = {"World": "Monde", "European Union (27)": "Union européenne (27)"}

# colonne OWID -> nom français
COLONNES = {
    "country": "pays",
    "year": "annee",
    "iso_code": "code_iso",
    "population": "population",
    "gdp": "pib",
    "electricity_generation": "production_elec_twh",
    "per_capita_electricity": "elec_par_hab_kwh",
    "energy_per_capita": "energie_par_hab_kwh",
    "carbon_intensity_elec": "intensite_carbone_gco2_kwh",
    "low_carbon_share_elec": "part_bas_carbone_elec",
    "renewables_share_elec": "part_renouvelables_elec",
    "nuclear_share_elec": "part_nucleaire_elec",
    "fossil_share_elec": "part_fossiles_elec",
    "coal_share_elec": "part_charbon_elec",
    "gas_share_elec": "part_gaz_elec",
    "hydro_share_elec": "part_hydro_elec",
    "wind_share_elec": "part_eolien_elec",
    "solar_share_elec": "part_solaire_elec",
    "renewables_share_energy": "part_renouvelables_energie",
}

INDICATEURS = {
    "part_renouvelables_elec": "Part des renouvelables dans l'électricité (%)",
    "part_nucleaire_elec": "Part du nucléaire dans l'électricité (%)",
    "part_fossiles_elec": "Part des fossiles dans l'électricité (%)",
    "part_bas_carbone_elec": "Part bas carbone (nucléaire + renouvelables) dans l'électricité (%)",
    "part_charbon_elec": "Part du charbon dans l'électricité (%)",
    "part_gaz_elec": "Part du gaz dans l'électricité (%)",
    "part_hydro_elec": "Part de l'hydraulique dans l'électricité (%)",
    "part_eolien_elec": "Part de l'éolien dans l'électricité (%)",
    "part_solaire_elec": "Part du solaire dans l'électricité (%)",
    "intensite_carbone_gco2_kwh": "Intensité carbone de l'électricité (gCO2/kWh)",
    "elec_par_hab_kwh": "Production d'électricité par habitant (kWh)",
    "energie_par_hab_kwh": "Consommation d'énergie primaire par habitant (kWh)",
    "production_elec_twh": "Production d'électricité (TWh)",
    "part_renouvelables_energie": "Part des renouvelables dans l'énergie primaire (%)",
    "pib_par_hab": "PIB par habitant (USD constants, jusqu'en 2022)",
}

# noms français courants -> nom anglais OWID
ALIAS_PAYS = {
    "allemagne": "Germany", "espagne": "Spain", "italie": "Italy", "royaume uni": "United Kingdom",
    "angleterre": "United Kingdom", "etats unis": "United States", "usa": "United States",
    "chine": "China", "inde": "India", "japon": "Japan", "bresil": "Brazil", "russie": "Russia",
    "suede": "Sweden", "norvege": "Norway", "danemark": "Denmark", "finlande": "Finland",
    "pologne": "Poland", "belgique": "Belgium", "suisse": "Switzerland", "pays bas": "Netherlands",
    "autriche": "Austria", "grece": "Greece", "irlande": "Ireland", "islande": "Iceland",
    "mexique": "Mexico", "australie": "Australia", "afrique du sud": "South Africa",
    "coree du sud": "South Korea", "turquie": "Turkey", "arabie saoudite": "Saudi Arabia",
    "maroc": "Morocco", "algerie": "Algeria", "egypte": "Egypt", "nouvelle zelande": "New Zealand",
    "republique tcheque": "Czechia", "tchequie": "Czechia", "hongrie": "Hungary", "roumanie": "Romania",
    "monde": "World", "union europeenne": "European Union (27)", "ue": "European Union (27)",
    "eu": "European Union (27)", "ue27": "European Union (27)", "ue 27": "European Union (27)",
}


def _norm(txt: str) -> str:
    txt = unicodedata.normalize("NFKD", str(txt)).encode("ascii", "ignore").decode()
    return " ".join(txt.lower().replace("-", " ").replace("'", " ").split())


def nettoyer(df_raw: pd.DataFrame):
    """Applique les étapes de nettoyage. Retourne (df, journal) où journal = [(étape, effet)]."""
    journal = []
    df = df_raw.copy()

    n = len(df)
    est_pays = df["iso_code"].notna() & (df["iso_code"].str.len() == 3)
    df = df[est_pays | df["country"].isin(AGREGATS)]
    journal.append(("Garder pays (code ISO-3) + Monde + UE27", f"{n} → {len(df)} lignes"))

    n = len(df)
    df = df[df["year"].between(ANNEE_MIN, ANNEE_MAX)]
    journal.append((f"Filtrer {ANNEE_MIN}–{ANNEE_MAX}", f"{n} → {len(df)} lignes"))

    nc = df.shape[1]
    df = df[list(COLONNES)].rename(columns=COLONNES)
    journal.append(("Sélection + renommage FR des colonnes", f"{nc} → {df.shape[1]} colonnes"))

    n = len(df)
    df = df.drop_duplicates(subset=["pays", "annee"])
    journal.append(("Doublons (pays, année)", f"{n - len(df)} supprimé(s)"))

    n = len(df)
    cols_elec = [c for c in df.columns if c.endswith("_elec")] + ["intensite_carbone_gco2_kwh"]
    df = df.dropna(subset=cols_elec, how="all")
    journal.append(("Lignes sans aucun indicateur électrique", f"{n} → {len(df)} lignes"))

    df["pib_par_hab"] = (df["pib"] / df["population"]).round(0)
    df["type"] = df["pays"].map(lambda p: "agrégat" if p in AGREGATS else "pays")
    df["annee"] = df["annee"].astype(int)
    df["population"] = df["population"].astype("Int64")
    journal.append(("Ajout pib_par_hab, type ; typage int", "+2 colonnes"))

    df = df.sort_values(["pays", "annee"]).reset_index(drop=True)
    return df, journal


def charger() -> pd.DataFrame:
    """Charge le CSV nettoyé (le reconstruit depuis le brut s'il n'existe pas).
    Le fichier n'est relu que s'il a changé sur le disque ; chaque appel reçoit sa propre copie."""
    if not os.path.exists(CLEAN_PATH):
        df, _ = nettoyer(pd.read_csv(RAW_PATH))
        df.to_csv(CLEAN_PATH, index=False)
    return _lire_clean(os.path.getmtime(CLEAN_PATH)).copy()


@functools.lru_cache(maxsize=1)
def _lire_clean(_mtime: float) -> pd.DataFrame:
    return pd.read_csv(CLEAN_PATH)


def resoudre_pays(nom: str, connus):
    """Retourne le nom OWID du pays parmi `connus` (noms existants), ou None.
    Gère les noms français, les accents et les fautes légères."""
    connus = list(connus)
    if nom in connus:
        return nom
    n = _norm(nom)
    if n in ALIAS_PAYS:
        return ALIAS_PAYS[n]
    par_norm = {_norm(p): p for p in connus}
    if n in par_norm:
        return par_norm[n]
    proche = difflib.get_close_matches(n, list(par_norm) + list(ALIAS_PAYS), n=1, cutoff=0.8)
    if proche:
        return par_norm.get(proche[0]) or ALIAS_PAYS[proche[0]]
    return None


def resoudre_indicateur(nom: str):
    """Retourne la clé d'indicateur, ou None. Accepte un nom approximatif."""
    if nom in INDICATEURS:
        return nom
    n = _norm(nom).replace(" ", "_")
    for cle in INDICATEURS:
        if n == cle or n in cle:
            return cle
    proche = difflib.get_close_matches(n, list(INDICATEURS), n=1, cutoff=0.6)
    return proche[0] if proche else None


def liste_pays(arg) -> list:
    """'France, Germany' ou ['France', 'Germany'] -> liste."""
    if isinstance(arg, str):
        arg = arg.strip("[]").replace(";", ",").split(",")
    return [str(p).strip().strip("'\"") for p in arg if str(p).strip()]


@functools.lru_cache(maxsize=1)
def _noms_fr():
    with open(NOMS_FR_PATH, encoding="utf-8") as f:
        return json.load(f)


def nom_fr(pays: str) -> str:
    """Nom français d'un pays pour l'affichage (les données et les tools gardent le nom anglais OWID)."""
    return _noms_fr().get(pays, pays)
