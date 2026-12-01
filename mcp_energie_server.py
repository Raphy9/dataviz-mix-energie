"""Serveur MCP (FastMCP, transport stdio) : analyse du mix électrique mondial (OWID, 2000-2024).

Lancement manuel : python mcp_energie_server.py
- Chaque tool retourne une str (observation lue par le LLM), jamais un DataFrame.
- Requêtes SQL (DuckDB) : textes constants, toutes les valeurs passent par des paramètres liés (?).
  La table est au format long (une ligne par pays, année, indicateur) : l'indicateur demandé est
  donc lui aussi une valeur liée, jamais un nom de colonne inséré dans la requête.
- Un tool qui échoue renvoie un message lisible au lieu de faire planter le serveur.
"""
import functools

import duckdb
from mcp.server.fastmcp import FastMCP

from energie_utils import (ANNEE_MAX, ANNEE_MIN, INDICATEURS, charger, liste_pays, resoudre_indicateur,
                           resoudre_pays)

mcp = FastMCP("energie")

SQL_RESUME = "SELECT count(DISTINCT (pays, annee)), count(DISTINCT pays) FILTER (WHERE type = ?) FROM mesures"
SQL_PAYS = "SELECT DISTINCT pays FROM mesures"
SQL_PROFIL = "SELECT indicateur, valeur FROM mesures WHERE pays = ? AND annee = ?"
SQL_ANNEES = "SELECT min(annee), max(annee) FROM mesures WHERE pays = ?"
SQL_SERIE = "SELECT annee, valeur FROM mesures WHERE pays = ? AND indicateur = ? AND annee BETWEEN ? AND ?"
_SQL_TOP = ("SELECT pays, valeur FROM mesures WHERE indicateur = ? AND annee = ? AND type = ? "
            "AND coalesce(population, 0) >= ? ORDER BY valeur {sens}, pays LIMIT ?")
SQL_TOP = {True: _SQL_TOP.format(sens="ASC"), False: _SQL_TOP.format(sens="DESC")}  # deux textes constants


@functools.lru_cache(maxsize=1)
def _base():
    """Base DuckDB en mémoire, chargée une seule fois : table `mesures` au format long,
    sans les valeurs manquantes."""
    df = charger()
    mesures = df.melt(id_vars=["pays", "annee", "type", "population"], value_vars=list(INDICATEURS),
                      var_name="indicateur", value_name="valeur").dropna(subset=["valeur"])
    con = duckdb.connect()
    con.register("mesures_df", mesures)
    con.execute("CREATE TABLE mesures AS SELECT * FROM mesures_df")
    con.unregister("mesures_df")
    return con


def _sql(requete, parametres=()):
    """Exécute une requête constante avec ses paramètres liés et renvoie toutes les lignes."""
    return _base().cursor().execute(requete, list(parametres)).fetchall()


@functools.lru_cache(maxsize=1)
def _pays_connus():
    return tuple(ligne[0] for ligne in _sql(SQL_PAYS))


def _robuste(fn):
    """Transforme toute exception en message texte : le serveur ne plante pas, le LLM peut se corriger."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            return f"Erreur dans {fn.__name__} : {type(e).__name__} : {e}. Vérifie les arguments."
    return wrapper


def _err_indicateur(nom):
    return f"Indicateur '{nom}' inconnu. Utilise une de ces clés exactes : {list(INDICATEURS)}"


def _err_pays(nom):
    return (f"Pays '{nom}' introuvable. Utilise le nom anglais (ex : 'Germany', 'United States', "
            f"'World', 'European Union (27)').")


def _fmt(x, unite="%"):
    return "n.d." if x is None else f"{x:.1f} {unite}"


@mcp.tool()
@_robuste
def describe_dataset() -> str:
    """Décrit le jeu de données : période, nombre de pays et liste des indicateurs disponibles.
    À appeler EN PREMIER si tu ne connais pas les noms d'indicateurs."""
    n_lignes, n_pays = _sql(SQL_RESUME, ["pays"])[0]
    lignes = [f"Mix électrique mondial (Our World in Data), {ANNEE_MIN}-{ANNEE_MAX}.",
              f"{n_lignes} lignes (pays x année), {n_pays} pays + agrégats 'World' et 'European Union (27)'.",
              "Noms de pays en anglais. Indicateurs disponibles (clé : description) :"]
    lignes += [f"- {k} : {v}" for k, v in INDICATEURS.items()]
    return "\n".join(lignes)


@mcp.tool()
@_robuste
def country_profile(country: str, year: int = ANNEE_MAX) -> str:
    """Profil électrique d'un pays pour une année : mix de production (parts en %), intensité carbone,
    production par habitant.
    Args:
        country: Nom du pays (anglais de préférence, ex 'France', 'Germany', 'World').
        year: Année entre 2000 et 2024.
    """
    pays = resoudre_pays(country, _pays_connus())
    if pays is None:
        return _err_pays(country)
    year = int(year)
    v = dict(_sql(SQL_PROFIL, [pays, year]))
    if not v:
        a_min, a_max = _sql(SQL_ANNEES, [pays])[0]
        return f"Pas de données pour {pays} en {year}. Années disponibles : {a_min}-{a_max}."
    part = lambda cle: _fmt(v.get(f"part_{cle}_elec"))  # noqa: E731
    return (f"{pays} — {year}\n"
            f"Mix électrique : nucléaire {part('nucleaire')}, renouvelables {part('renouvelables')} "
            f"(hydraulique {part('hydro')}, éolien {part('eolien')}, solaire {part('solaire')}), "
            f"fossiles {part('fossiles')} (charbon {part('charbon')}, gaz {part('gaz')})\n"
            f"Part bas carbone : {part('bas_carbone')}\n"
            f"Intensité carbone : {_fmt(v.get('intensite_carbone_gco2_kwh'), 'gCO2/kWh')}\n"
            f"Production d'électricité par habitant : {_fmt(v.get('elec_par_hab_kwh'), 'kWh')}")


@mcp.tool()
@_robuste
def top_countries(indicator: str, year: int = ANNEE_MAX, n: int = 10, ascending: bool = False,
                  min_population: int = 1_000_000) -> str:
    """Classement des pays sur un indicateur pour une année (agrégats exclus).
    Args:
        indicator: Clé d'indicateur (ex 'part_renouvelables_elec', 'intensite_carbone_gco2_kwh').
        year: Année entre 2000 et 2024.
        n: Nombre de pays à retourner.
        ascending: True pour les plus faibles valeurs (ex : électricité la moins carbonée).
        min_population: Exclut les micro-États sous ce seuil d'habitants.
    """
    ind = resoudre_indicateur(indicator)
    if ind is None:
        return _err_indicateur(indicator)
    year, n, min_population = int(year), int(n), int(min_population)
    rows = _sql(SQL_TOP[bool(ascending)], [ind, year, "pays", min_population, n])
    if not rows:
        return f"Aucune donnée pour '{ind}' en {year}."
    libelle = "plus faibles" if ascending else "plus élevées"
    lignes = [f"{INDICATEURS[ind]} — {year}, {len(rows)} valeurs les {libelle} "
              f"(pays > {min_population:,} hab.) :"]
    lignes += [f"{i}. {p} : {v:.1f}" for i, (p, v) in enumerate(rows, 1)]
    return "\n".join(lignes)


@mcp.tool()
@_robuste
def compare_trend(countries: str, indicator: str, start: int = ANNEE_MIN, end: int = ANNEE_MAX,
                  step: int = 5) -> str:
    """Évolution d'un indicateur pour plusieurs pays entre deux années, avec variation en points.
    Args:
        countries: Pays séparés par des virgules (ex 'France, Germany, World').
        indicator: Clé d'indicateur (ex 'part_renouvelables_elec').
        start: Première année.
        end: Dernière année.
        step: Pas en années entre deux valeurs affichées.
    """
    ind = resoudre_indicateur(indicator)
    if ind is None:
        return _err_indicateur(indicator)
    start, end, step = int(start), int(end), max(1, int(step))
    annees = sorted(set(range(start, end + 1, step)) | {end})
    lignes = [f"{INDICATEURS[ind]} — {start} à {end}"]
    for nom in liste_pays(countries):
        pays = resoudre_pays(nom, _pays_connus())
        if pays is None:
            lignes.append(_err_pays(nom))
            continue
        valeurs = dict(_sql(SQL_SERIE, [pays, ind, start, end]))
        txt = ", ".join(f"{a}: {round(valeurs[a], 1) if a in valeurs else 'n.d.'}" for a in annees)
        connues = [(a, valeurs[a]) for a in annees if a in valeurs]
        delta = ""
        if len(connues) > 1:
            (a0, v0), (a1, v1) = connues[0], connues[-1]
            delta = f" | variation {a0}→{a1} : {v1 - v0:+.1f} pts"
        lignes.append(f"- {pays} : {txt}{delta}")
    return "\n".join(lignes)


if __name__ == "__main__":
    mcp.run()  # transport stdio : JSON-RPC sur stdin/stdout
