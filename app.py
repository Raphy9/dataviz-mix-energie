"""Interface Streamlit « Courant » : un seul écran, sans défilement de page.
- À gauche, l'assistant : on pose une question, l'agent appelle ses tools et répond.
- À droite, le tableau de bord : une phrase qui résume, un indicateur, une période, et cinq graphiques
  (carte, évolution, mix électrique, classement, variation). Les pays se choisissent sur la carte.
  Il fonctionne sans le modèle, et il se règle tout seul sur ce que l'agent vient de consulter.

Lancement : python -m streamlit run app.py   (Ollama doit tourner : ollama serve)
"""
import asyncio
import html
import os
import queue
import re
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import openai
import streamlit as st

import viz
from agent import (LLM_BASE_URL, LLM_MODEL, LOG_PATH, MODELE_SECOURS, SERVER_PATH, modele_actif,
                   modeles_installes, run_agent)
from energie_utils import (ANNEE_MAX, ANNEE_MIN, INDICATEURS, charger, liste_pays, nom_fr,
                           resoudre_indicateur, resoudre_pays)

EXEMPLES = [
    "Quelle est l'intensité carbone de l'électricité en France en 2024 ?",
    "Compare l'évolution de la part des renouvelables en France et en Allemagne depuis 2000, "
    "puis génère un dashboard.",
    "Et la Pologne ? Refais le même dashboard en l'ajoutant aux deux pays précédents.",
]
ENCRE, GRIS, TRAIT, JAUNE = "#14181B", "#646A66", "#D3D6CF", "#FFD21F"
TITRES = viz.POLICE
MAX_PAYS = 6
HAUT = "8.2rem"  # place prise par les réglages au-dessus des graphiques
# Le fond de carte (frontières) est servi depuis static/ et non depuis internet : la carte marche hors ligne.
CONFIG_CARTE = {"displayModeBar": False, "scrollZoom": False, "topojsonURL": "/app/static/"}
SANS_BARRE = {"displayModeBar": False}


CASE = f"calc((100vh - {HAUT} - 1rem) / 2)"  # hauteur d'un graphique : deux rangées remplissent l'écran
CSS = f"""
<style>
[data-testid="stHeader"], [data-testid="stSidebarCollapsedControl"] {{ display: none; }}
.block-container {{ max-width: 100%; padding: 1.1rem 1.5rem 0; }}
[data-testid="stMain"] {{ overflow: hidden; }}
label p {{ font-size: .78rem !important; color: {GRIS}; }}

/* assistant, à gauche */
.marque {{ font-family: {TITRES}; font-size: 1.5rem; font-weight: 600; letter-spacing: -.01em; margin: 0;
    line-height: 1.1; }}
.marque b {{ display: inline-block; width: .5rem; height: .5rem; background: {JAUNE}; margin-left: .2rem; }}
.etat {{ font-size: .76rem; color: {GRIS}; margin: .2rem 0 0; }}
.etat i {{ display: inline-block; width: .42rem; height: .42rem; border-radius: 50%;
    margin: 0 .35rem .05rem 0; background: #2E8B57; }}
.etat i.ko {{ background: #C0392B; }}
.etat i.absent {{ background: transparent; box-shadow: inset 0 0 0 1.5px {GRIS}; }}
.etat span[title=""] {{ color: {ENCRE}; }}
.etat span:has(i.absent) {{ cursor: help; }}
.etat span {{ margin-right: .9rem; }}
.st-key-nouveau button {{ width: 2.3rem; height: 2.3rem; min-height: 0; padding: 0; border-radius: 50%;
    margin-left: auto; background: transparent; border: 1px solid {TRAIT}; }}
.st-key-nouveau button:hover {{ background: {ENCRE}; border-color: {ENCRE}; color: #FFFFFF; }}
.st-key-nouveau button span {{ transition: transform .25s ease; }}
.st-key-nouveau button:hover span {{ transform: rotate(90deg); }}
[data-testid="stLayoutWrapper"]:has(> .st-key-fil), .st-key-fil {{
    height: calc(100vh - 11.6rem) !important; max-height: none !important; flex: none !important; }}
.st-key-fil {{ border: 0; border-top: 2px solid {ENCRE}; border-radius: 0; padding: 1rem .1rem 0 0; }}
.st-key-fil [data-stale="true"] {{ display: none; }}
.st-key-fil [data-testid="stChatMessage"] {{ background: transparent; padding: 0; gap: 0; }}
.st-key-fil [data-testid^="stChatMessageAvatar"] {{ display: none; }}
[class*="st-key-question_"] [data-testid="stChatMessage"] {{ background: {ENCRE}; border-radius: .5rem;
    padding: .5rem .85rem; width: fit-content; max-width: 92%; margin-left: auto; }}
[class*="st-key-question_"] [data-testid="stChatMessage"] p {{ color: #FFFFFF; }}
[class*="st-key-question_"], [class*="st-key-reponse_"] {{ animation: arrivee .28s ease-out both; }}
.st-key-fil [data-testid="stMarkdownContainer"] {{ font-size: .92rem; line-height: 1.55; }}
.st-key-fil table {{ font-size: .8rem; }}
[class*="st-key-apercu_"] {{ border: 1px solid {TRAIT}; border-radius: .5rem; padding: .4rem .3rem 0;
    background: #FFFFFF; }}
.accueil h2 {{ font-family: {TITRES}; font-weight: 600; font-size: 1.15rem; padding: 0; margin: 0 0 .35rem; }}
.accueil p {{ color: {GRIS}; font-size: .9rem; line-height: 1.5; margin: 0 0 .5rem; }}
[class*="st-key-suggestions"] button {{ background: transparent;
    transition: border-color .15s, background .15s; }}
[class*="st-key-suggestions"] button:hover {{ background: #FFFFFF; border-color: {ENCRE}; color: {ENCRE}; }}
[class*="st-key-suggestions"] button > div {{ width: 100%; justify-content: flex-start; }}
[class*="st-key-suggestions"] button p {{ text-align: left; font-weight: 400; font-size: .86rem; }}
[data-testid="stChatInput"] > div {{ background: #FFFFFF; border: 1px solid {TRAIT}; }}

/* tableau de bord, à droite */
.phrase {{ font-family: {TITRES}; font-size: clamp(1.1rem, 1.55vw, 1.55rem); font-weight: 500;
    line-height: 1.28; margin: 0; height: 2.56em; display: flex; align-items: flex-end; overflow: hidden;
    letter-spacing: -.005em; }}
.phrase mark {{ background: linear-gradient({JAUNE}, {JAUNE}) no-repeat 0 88% / 100% 42%;
    color: inherit; padding: 0 .12em; font-weight: 600; white-space: nowrap;
    animation: surlignage .5s ease-out both; }}
[class*="st-key-case_"] {{ height: {CASE}; border-top: 2px solid {ENCRE}; padding: .45rem 0 0;
    overflow: hidden; gap: .1rem; }}
[class*="st-key-case_"] .stPlotlyChart, [class*="st-key-case_"] .stPlotlyChart > div,
[class*="st-key-case_"] .js-plotly-plot {{ height: calc({CASE} - 2.3rem) !important; }}
.titre-case {{ font-family: {TITRES}; font-size: .95rem; font-weight: 600; margin: 0; color: {ENCRE};
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; line-height: 1.6rem; }}
.titre-case span {{ font-weight: 400; color: {GRIS}; margin-left: .3rem; }}
.st-key-outils_carte {{ gap: .2rem; justify-content: flex-end; }}
.st-key-outils_carte button {{ min-height: 0; height: 1.6rem; padding: 0 .5rem; border: 1px solid {TRAIT};
    background: transparent; }}
.st-key-outils_carte button p {{ font-size: .78rem; }}
.st-key-outils_carte button:hover {{ background: {ENCRE}; border-color: {ENCRE}; color: #FFFFFF; }}
.vide {{ color: {GRIS}; font-size: .85rem; margin-top: 1.5rem; }}

/* mouvement : une réponse arrive, le surlignage se trace quand la phrase change */
@keyframes arrivee {{ from {{ opacity: 0; transform: translateY(6px); }}
    to {{ opacity: 1; transform: none; }} }}
@keyframes surlignage {{ from {{ background-size: 0 42%; }} to {{ background-size: 100% 42%; }} }}
@media (prefers-reduced-motion: reduce) {{ * {{ animation: none !important; transition: none !important; }} }}
</style>
"""


# ---------- disponibilité d'Ollama et du serveur MCP ----------
@st.cache_data(ttl=15, show_spinner=False)
def etat_ollama():
    """(disponible, message, installés). Bloquant seulement si Ollama est éteint ou n'a aucun des
    deux modèles : sinon l'agent passe sur MODELE_SECOURS sans rien signaler dans le chat."""
    installes = modeles_installes()
    if installes is None:
        base = LLM_BASE_URL.rstrip("/")
        return False, f"Ollama ne répond pas sur `{base}`. Lance `ollama serve`, puis recharge la page.", \
            set()
    if modele_actif(installes).split(":")[0] not in installes:
        return False, f"Aucun modèle installé. Lance `ollama pull {LLM_MODEL}`.", installes
    return True, "", installes


def pastilles():
    """Ligne d'état : modèle utilisé, modèle voulu s'il manque (rond vide), serveur MCP."""
    ok, _, installes = etat_ollama()
    if not ok:
        items = [("ko", "Ollama", "")]
    else:
        actif = modele_actif(installes)
        items = [("", actif, "")]
        if actif != LLM_MODEL:
            items.append(("absent", LLM_MODEL, f"{LLM_MODEL} non installé ({MODELE_SECOURS} utilisé "
                                               f"à la place) : ollama pull {LLM_MODEL}"))
    items.append(("" if etat_mcp()[0] else "ko", "Serveur MCP", ""))
    return "".join(f'<span title="{aide}"><i class="{classe}"></i>{nom}</span>'
                   for classe, nom, aide in items)


def etat_mcp():
    """(disponible, message). Le serveur est lancé à chaque question : on vérifie que son fichier existe."""
    if os.path.exists(SERVER_PATH):
        return True, ""
    return False, f"`{os.path.basename(SERVER_PATH)}` est introuvable : l'agent n'a plus accès aux données."


def services_indisponibles():
    return [etat[1] for etat in (etat_ollama(), etat_mcp()) if not etat[0]]


def causes(exc):
    """Le client MCP (anyio) regroupe les erreurs dans un ExceptionGroup : on récupère les vraies causes."""
    sous = getattr(exc, "exceptions", None)
    return [c for e in sous for c in causes(e)] if sous else [exc]


def message_erreur(exc):
    """Traduit une exception de l'agent en (message clair pour l'utilisateur, détail technique)."""
    cs = causes(exc)
    detail = "\n".join(f"{type(e).__module__}.{type(e).__name__}: {e}" for e in cs)
    if any(isinstance(e, (openai.APIConnectionError, httpx.ConnectError)) for e in cs):
        msg = "Ollama ne répond pas. Lance `ollama serve`, puis repose la question."
    elif any(isinstance(e, openai.NotFoundError) for e in cs):
        modele = modele_actif()
        msg = f"Le modèle `{modele}` n'est pas installé. Lance `ollama pull {modele}`."
    elif any(isinstance(e, openai.APIError) for e in cs):
        msg = "Le modèle a renvoyé une réponse inexploitable. Reformule la question."
    elif any(type(e).__module__.split(".")[0] in ("mcp", "anyio") or isinstance(e, OSError) for e in cs):
        msg = f"Le serveur MCP ne répond pas ou s'est arrêté. Détail dans `{os.path.basename(LOG_PATH)}`."
    else:
        msg = "L'agent s'est arrêté sur une erreur inattendue."
    return msg, detail


# ---------- réglages du tableau de bord ----------
# Mots de la question -> indicateur, quand les tools appelés n'en précisent pas (ex : country_profile).
# L'ordre compte : « bas carbone » doit être reconnu avant « carbone ».
MOTS_CLES = [("bas carbone", "part_bas_carbone_elec"), ("decarbon", "part_bas_carbone_elec"),
             ("carbone", "intensite_carbone_gco2_kwh"), ("co2", "intensite_carbone_gco2_kwh"),
             ("renouvelable", "part_renouvelables_elec"), ("nucleaire", "part_nucleaire_elec"),
             ("fossile", "part_fossiles_elec"), ("charbon", "part_charbon_elec"), ("gaz", "part_gaz_elec"),
             ("solaire", "part_solaire_elec"), ("eolien", "part_eolien_elec"),
             ("hydrau", "part_hydro_elec"), ("pib", "pib_par_hab")]


@st.cache_data(show_spinner=False)
def donnees():
    return charger()


def etat_initial():
    reglages = {"d_ind": "part_renouvelables_elec", "d_pays": ["France", "Germany", "Poland"],
                "d_periode": (ANNEE_MIN, ANNEE_MAX), "messages": [],
                "thread_id": str(uuid.uuid4())}
    for cle, valeur in reglages.items():
        st.session_state.setdefault(cle, valeur)


def annee_valide(valeur, defaut):
    try:
        return min(max(int(valeur), ANNEE_MIN), ANNEE_MAX)
    except (TypeError, ValueError):
        return defaut


def regler_sur(etapes, question=""):
    """Règle le tableau de bord sur ce que l'agent vient de consulter (pays, indicateur, années).
    Retourne True si un réglage a changé."""
    avant = (st.session_state.d_ind, list(st.session_state.d_pays), st.session_state.d_periode)
    connus = donnees()["pays"].unique()
    indicateur_vu = False
    for etape in etapes:
        args = etape.args if isinstance(etape.args, dict) else {}
        ind = resoudre_indicateur(str(args["indicator"])) if args.get("indicator") else None
        if ind:
            st.session_state.d_ind, indicateur_vu = ind, True
        noms = liste_pays(args.get("countries") or args.get("country") or [])
        pays = [p for p in dict.fromkeys(resoudre_pays(n, connus) for n in noms) if p][:MAX_PAYS]
        if pays:
            st.session_state.d_pays = pays
        debut, fin = st.session_state.d_periode
        debut = annee_valide(args.get("start"), debut)
        fin = annee_valide(args.get("end", args.get("year")), fin)
        st.session_state.d_periode = (min(debut, fin), max(debut, fin))
    if etapes and not indicateur_vu:  # ex : country_profile ne reçoit pas d'indicateur
        texte = sans_accents(question)
        trouve = next((ind for mot, ind in MOTS_CLES if mot in texte), None)
        if trouve:
            st.session_state.d_ind = trouve
    return avant != (st.session_state.d_ind, list(st.session_state.d_pays), st.session_state.d_periode)


def sans_accents(texte):
    return unicodedata.normalize("NFKD", texte.lower()).encode("ascii", "ignore").decode()


def appliquer_clic_en_attente():
    """Un clic sur la carte ajoute ou retire le pays. À faire avant de créer le sélecteur de pays."""
    pays = st.session_state.pop("clic_en_attente", None)
    if pays is None:
        return
    choisis = list(st.session_state.d_pays)
    if pays in choisis:
        choisis.remove(pays)
    elif len(choisis) < MAX_PAYS:
        choisis.append(pays)
    st.session_state.d_pays = choisis


# ---------- assistant ----------
# Ce que l'agent est en train de faire, affiché pendant qu'il travaille.
EN_COURS = {
    "describe_dataset": "L'agent consulte la liste des indicateurs…",
    "country_profile": "L'agent lit le profil du pays…",
    "top_countries": "L'agent calcule le classement…",
    "compare_trend": "L'agent compare les évolutions…",
    "make_dashboard": "L'agent construit le dashboard…",
}


def interroger_agent(question, etat=None):
    """Appelle l'agent et renvoie le message assistant à afficher et à garder dans l'historique.
    `etat` (un st.status) affiche en direct le tool que l'agent est en train d'appeler."""
    problemes = services_indisponibles()
    if problemes:
        return {"role": "assistant", "content": " ".join(problemes), "erreur": True}
    tools_lances = queue.Queue()  # rempli par l'agent (autre thread), lu ici pour mettre l'écran à jour
    appel = run_agent(question, st.session_state.thread_id, suivi=tools_lances.put)
    try:
        with ThreadPoolExecutor(max_workers=1) as executeur:
            futur = executeur.submit(asyncio.run, appel)
            while not futur.done():
                try:
                    tool = tools_lances.get(timeout=0.2)
                except queue.Empty:
                    continue
                if etat is not None:
                    etat.update(label=EN_COURS.get(tool, "L'agent interroge les données…"))
            reponse, etapes = futur.result()
    except Exception as exc:  # noqa: BLE001
        etat_ollama.clear()
        msg, detail = message_erreur(exc)
        return {"role": "assistant", "content": msg, "detail": detail, "erreur": True}
    return {"role": "assistant", "content": reponse, "etapes": etapes}


def suggerer(question):
    st.session_state.question_suggeree = question


def boutons_suggestions(questions):
    with st.container(key=f"suggestions_{len(st.session_state.messages)}"):
        for q in questions:
            st.button(q, key=f"sugg_{q}", on_click=suggerer, args=(q,), width="stretch")


def nouvelle_conversation():
    """Nouveau thread_id : l'agent repart sans mémoire."""
    st.session_state.thread_id = str(uuid.uuid4())
    st.session_state.messages = []


# ---------- dashboard de make_dashboard, affiché dans le chat ----------
def figure_dashboard(args):
    """Refait la figure de make_dashboard à partir des arguments que le LLM lui a passés."""
    permis = ("countries", "indicator", "year", "title")
    try:
        res = viz.construire_dashboard(**{k: v for k, v in dict(args).items() if k in permis})
    except Exception:  # noqa: BLE001  le fichier HTML reste téléchargeable
        return None
    return None if isinstance(res, str) else res[0]


@st.dialog("Dashboard généré par l'agent", width="large")
def agrandir_dashboard(args):
    fig = figure_dashboard(args)
    if fig is not None:
        fig.update_layout(height=560)
        st.plotly_chart(fig, width="stretch", theme=None, config=SANS_BARRE)


def resume_dashboard(args):
    """Une phrase sur les données du dashboard, calculée à partir des données (pas par le modèle), ex :
    « Part des renouvelables de 2000 à 2024 : France 13 % → 27 % (+14 pts), Allemagne 6 % → 59 %… »"""
    try:
        permis = ("countries", "indicator", "year", "title")
        res = viz.construire_dashboard(**{k: v for k, v in dict(args).items() if k in permis})
        _, pays, _, ind = res
    except Exception:  # noqa: BLE001
        return "Dashboard généré."
    df, parties, annees = donnees(), [], set()
    ecart = "pts" if viz.unite(ind) == "%" else viz.unite(ind)
    for p in pays:
        s = df[df["pays"] == p].set_index("annee")[ind].dropna()
        if len(s):
            annees |= {s.index[0], s.index[-1]}
            parties.append(f"{nom_fr(p)} {nombre(s.iloc[0], ind)} → {nombre(s.iloc[-1], ind)} "
                           f"({s.iloc[-1] - s.iloc[0]:+.0f} {ecart})")
    if not parties:
        return "Dashboard généré."
    return f"{libelle_court(ind)} de {min(annees)} à {max(annees)} : {', '.join(parties)}."


def resume_observation(observation):
    """Résultat d'un tool en quelques lignes : pour une série, seulement la variation de chaque pays."""
    lignes = []
    for ligne in observation.splitlines()[:8]:
        if "| variation" in ligne:  # « - France : 2000: 12.7, … | variation 2000→2024 : +14.4 pts »
            ligne = f"{ligne.split(' : ')[0]} : {ligne.split('| ')[1]}"
        lignes.append(ligne.strip())
    return "  \n".join(lignes)


def afficher_dashboard(args, chemin, nom, cle):
    """Aperçu du dashboard dans la réponse, avec Agrandir (fenêtre) et Télécharger (fichier HTML)."""
    fig = figure_dashboard(args)
    if fig is not None:
        fig.update_layout(height=330, showlegend=False, title=None, font=dict(size=9),
                          margin=dict(l=0, r=8, t=22, b=0))
        fig.update_annotations(font_size=10)
        fig.layout.annotations = [a for a in fig.layout.annotations if not str(a.text).startswith("Source")]
        with st.container(key=f"apercu_{cle}"):
            st.plotly_chart(fig, width="stretch", theme=None, config=SANS_BARRE, key=f"fig_{cle}")
    with st.container(horizontal=True, key=f"actions_{cle}"):
        if fig is not None and st.button("Agrandir", key=f"agr_{cle}", type="tertiary",
                                         icon=":material/open_in_full:"):
            agrandir_dashboard(args)
        with open(chemin, "rb") as f:
            st.download_button("Télécharger (HTML)", f.read(), file_name=nom, mime="text/html",
                               key=f"dl_{cle}", type="tertiary", icon=":material/download:",
                               help=f"Enregistré dans assets/{nom}")


CODE = re.compile(r"```.*?(```|$)|<!DOCTYPE.*|<(html|head|body|script|div|canvas|style)\b.*"
                  r"|\b(const|let|var)\s+\w+\s*=.*|document\.\w+.*", re.DOTALL | re.IGNORECASE)
# Appel de tool écrit en texte au lieu d'être exécuté, ex : « 1. compare_trend(countries="France", …) »
APPEL_ECRIT = re.compile(r"^\s*(\d+\.\s*)?(describe_dataset|country_profile|top_countries|compare_trend"
                         r"|make_dashboard)\s*\(.*$", re.MULTILINE)


def nettoyer_reponse(texte):
    """Ce que le modèle écrit et qui n'a rien à faire dans le chat : du code recopié (HTML, JavaScript…)
    et des tableaux année par année. Le dashboard est déjà affiché au-dessus."""
    texte = html.unescape(texte)  # le modèle écrit parfois &lt;html&gt;
    texte = sans_tableaux(APPEL_ECRIT.sub("", CODE.sub("", texte)))
    phrases = [ligne for ligne in texte.splitlines() if ligne.strip()]
    if all(ligne.rstrip().endswith(":") for ligne in phrases):  # il ne reste qu'une annonce (« Voici… : »)
        return ""
    return texte


def sans_tableaux(texte):
    """Retire les tableaux markdown que le modèle écrit parfois malgré le prompt (une ligne par année),
    avec le titre qui les annonce : les séries sont déjà dans le dashboard."""
    lignes = [ligne.rstrip() for ligne in texte.splitlines()]
    tableau = [ligne.lstrip().startswith("|") for ligne in lignes]
    garde = []
    for k, ligne in enumerate(lignes):
        if tableau[k]:
            continue
        suivantes = zip(tableau[k + 1:], lignes[k + 1:], strict=True)
        suite = next((t for t, txt in suivantes if txt.strip()), False)
        if ligne.lstrip().startswith("#") and suite:  # titre d'un tableau retiré
            continue
        garde.append(f"**{ligne.lstrip('# ').strip()}**" if ligne.lstrip().startswith("#") else ligne)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(garde)).strip()


def dashboards(etapes):
    """Dashboards réellement créés pendant la réponse : {nom du fichier: arguments}, sans doublon."""
    trouves = {}
    for etape in etapes:
        if etape.nom == "make_dashboard" and "assets/" in etape.observation:
            nom = etape.observation.split("assets/")[1].split(" ")[0]
            if os.path.exists(os.path.join(viz.ASSETS_DIR, nom)):
                trouves[nom] = etape.args
    return trouves


def afficher_reponse(m, cle):
    """Le dashboard d'abord (c'est ce que l'utilisateur cherche), puis le texte du modèle."""
    etapes = m.get("etapes") or []
    for nom, args in dashboards(etapes).items():
        afficher_dashboard(args, os.path.join(viz.ASSETS_DIR, nom), nom, f"{cle}_{nom}")
    if m.get("erreur"):
        st.error(m["content"])
    else:
        # Un lien markdown vers assets/ ne mène nulle part dans Streamlit : on garde le chemin en texte.
        texte = re.sub(r"\[([^\]]*)\]\((?:\./)?assets/[^)]*\)", r"`\1`", nettoyer_reponse(m["content"]))
        if texte:
            st.markdown(texte)
        elif dashboards(etapes):  # le modèle n'a écrit que du code : une phrase tirée des données
            st.markdown(resume_dashboard(list(dashboards(etapes).values())[-1]))
        elif etapes:  # pas de dashboard : le résultat du dernier tool, en version courte
            st.caption(f"Le modèle n'a pas rédigé de réponse. Résultat de {etapes[-1].nom} :")
            st.markdown(resume_observation(etapes[-1].observation))
        else:
            st.caption("Le modèle n'a pas rédigé de réponse.")
    if m.get("detail"):
        with st.expander("Détail technique"):
            st.code(m["detail"], language=None)
    echecs = [e for e in etapes if e.nom == "make_dashboard" and "assets/" not in e.observation]
    if echecs and not dashboards(etapes):
        st.warning(f"make_dashboard a échoué : {echecs[-1].observation[:200]}")
    if m.get("dashboard_regle"):
        st.caption("Le tableau de bord, à droite, affiche maintenant ces données.")
    if etapes:
        noms = ", ".join(dict.fromkeys(e.nom for e in etapes))
        with st.expander(f"Tools appelés : {noms}"):
            for etape in etapes:
                st.code(f"{etape.nom}({etape.args})", language="python", wrap_lines=True)
                st.caption(f"Résultat : {etape.observation[:160]}…")


def afficher_message(m, cle):
    genre = "question" if m["role"] == "user" else "reponse"
    with st.container(key=f"{genre}_{cle}"), st.chat_message(m["role"]):
        if m["role"] == "user":
            st.markdown(m["content"])
        else:
            afficher_reponse(m, cle)


def panneau_assistant():
    gauche, droite = st.columns([4, 1], vertical_alignment="center", gap="small")
    gauche.html('<p class="marque">Courant<b></b></p>')
    droite.button("", on_click=nouvelle_conversation, icon=":material/add:", key="nouveau",
                  help="Nouvelle conversation : efface l'historique et la mémoire de l'agent.")
    st.html(f'<p class="etat">{pastilles()}</p>')

    fil = st.container(key="fil", height=400, autoscroll=True)  # hauteur réelle : feuille de style
    question = st.chat_input("Pose une question")
    question = question or st.session_state.pop("question_suggeree", None)
    messages = st.session_state.messages
    with fil:
        if not messages and not question:
            for probleme in services_indisponibles():
                st.error(probleme)
            st.html('<div class="accueil"><h2>Demande, l\'agent cherche</h2>'
                    "<p>Il interroge le jeu de données énergie d'Our World in Data : 213 pays, "
                    f"de {ANNEE_MIN} à {ANNEE_MAX}, puis règle le tableau de bord sur sa réponse.</p></div>")
            boutons_suggestions(EXEMPLES[:2])
            return
        for k, m in enumerate(messages):
            afficher_message(m, k)
        if question:
            messages.append({"role": "user", "content": question})
            afficher_message(messages[-1], len(messages) - 1)
            with st.container(key=f"reponse_{len(messages)}"), st.chat_message("assistant"):
                zone = st.empty()
                message = interroger_agent(question, zone.status("L'agent réfléchit…"))
                zone.empty()
                message["dashboard_regle"] = regler_sur(message.get("etapes") or [], question)
                afficher_reponse(message, len(messages))
            messages.append(message)
        # Après une question d'exemple, proposer la suivante (la 3e est une question de suivi).
        derniere = next((m["content"] for m in reversed(messages) if m["role"] == "user"), None)
        if derniere in EXEMPLES[:-1]:
            boutons_suggestions([EXEMPLES[EXEMPLES.index(derniere) + 1]])


# ---------- tableau de bord ----------
def habiller(fig):
    """Accorde les axes d'une figure Plotly au thème de la page."""
    fig.update_xaxes(gridcolor="#E6E8E3", linecolor=TRAIT, zerolinecolor=TRAIT)
    fig.update_yaxes(gridcolor="#E6E8E3", linecolor=TRAIT, zerolinecolor=TRAIT)
    return fig


def nombre(valeur, ind):
    """« 27 % », « 336 gCO2/kWh », « 1 306 kWh » : un chiffre prêt à être lu dans une phrase."""
    unite = viz.unite(ind)
    suffixe = {"%": " %", "USD": " $"}.get(unite, f" {unite}")
    return f"{valeur:,.0f}".replace(",", " ") + suffixe.rstrip()


def phrase_cle(df, ind, pays, debut, fin):
    """La phrase en tête du tableau de bord, écrite à partir des données (sans le modèle).
    Toujours la même construction : l'indicateur, l'année de fin, puis la valeur de chaque zone.
    - aucun pays choisi : le monde ;
    - un pays (ou le monde) : sa valeur, comparée à celle du début de la période ;
    - deux ou trois pays : la valeur de chacun ;
    - davantage : la plus basse et la plus haute."""
    marque = lambda v: f"<mark>{nombre(v, ind)}</mark>"
    zones = list(pays) or ["World"]
    en_fin = df[(df["annee"] == fin) & df["pays"].isin(zones)].dropna(subset=[ind]).set_index("pays")[ind]
    connus = [z for z in zones if z in en_fin.index]
    entete = f"{libelle_court(ind)} en {fin} : "
    if not connus:
        return entete + "pas de donnée pour cette sélection."
    if len(connus) == 1:
        zone = connus[0]
        depart = df[(df["pays"] == zone) & (df["annee"] == debut)][ind].dropna()
        suite = f", contre {marque(depart.iloc[0])} en {debut}" if len(depart) and debut != fin else ""
        return f"{entete}{nom_fr(zone)} {marque(en_fin[zone])}{suite}."
    if len(connus) <= 3:
        return entete + ", ".join(f"{nom_fr(z)} {marque(en_fin[z])}" for z in connus) + "."
    bas, haut = en_fin.idxmin(), en_fin.idxmax()
    return f"{entete}de {marque(en_fin[bas])} ({nom_fr(bas)}) à {marque(en_fin[haut])} ({nom_fr(haut)})."


def tracer(fig, cle, manque):
    if fig is None or not fig.data:
        st.html(f'<p class="vide">{manque}</p>')
    else:
        st.plotly_chart(habiller(fig), width="stretch", height="stretch", theme=None, key=cle,
                        config=SANS_BARRE)


def case_carte(df, ind, pays, debut, fin):
    titre, outils = st.columns([3, 2], vertical_alignment="center")
    titre.html(f'<p class="titre-case">Carte <span>{fin}, clique un pays'
               "</span></p>")
    with outils.container(horizontal=True, key="outils_carte"):
        st.button("Animer", icon=":material/play_arrow:", key="animer",
                  on_click=lambda: st.session_state.update(animation=True),
                  help=f"Fait défiler la carte de {debut} à {fin}.")
        st.button("Vider", icon=":material/close:", key="vider", disabled=not pays,
                  on_click=lambda: st.session_state.update(d_pays=[]),
                  help="Retire tous les pays choisis.")
    zone = st.empty()
    if st.session_state.pop("animation", False):  # défilement de la période, puis carte interactive
        for annee in range(debut, fin):
            zone.plotly_chart(habiller(viz.carte_monde(df, ind, annee, pays)[0]), width="stretch",
                              height="stretch", theme=None, config=CONFIG_CARTE)
            time.sleep(0.15)
    figure, lignes = viz.carte_monde(df, ind, fin, pays)
    clic = zone.plotly_chart(habiller(figure), width="stretch", height="stretch", theme=None, key="carte",
                             on_select="rerun", selection_mode="points", config=CONFIG_CARTE)
    points = [p for p in clic.selection.points if p.get("curve_number", 0) == 0] if clic else []
    clique = lignes["pays"].iloc[points[0]["point_index"]] if points else None
    if clique != st.session_state.get("dernier_clic"):  # nouveau clic : ajoute ou retire le pays
        st.session_state.dernier_clic = clique
        if clique:
            st.session_state.clic_en_attente = clique
            st.rerun()


def libelle_court(ind):
    """« Part des renouvelables dans l'électricité (%) » -> « Part des renouvelables »."""
    court = INDICATEURS[ind].split(" (")[0]
    return court.replace(" dans l'électricité", "").replace(" de l'électricité", "")


def tableau_de_bord():
    df = donnees()
    pays = list(st.session_state.d_pays)  # choisis sur la carte, ou par l'agent
    c_phrase, c_ind, c_periode = st.columns([3.3, 1.2, 1.3], vertical_alignment="bottom", gap="medium")
    ind = c_ind.selectbox("Indicateur", list(INDICATEURS), format_func=libelle_court, key="d_ind")
    debut, fin = c_periode.slider("Période", ANNEE_MIN, ANNEE_MAX, key="d_periode")
    c_phrase.html(f'<p class="phrase"><span>{phrase_cle(df, ind, pays, debut, fin)}</span></p>')

    periode = f"{debut}–{fin}"
    un_seul = nom_fr(pays[0]) if len(pays) == 1 else None
    en_quoi = "points" if viz.unite(ind) == "%" else viz.unite(ind)
    cases = [  # (clé, titre, précision, figure) ; la carte, interactive, est tracée à part
        ("evolution", "Évolution", periode, lambda: viz.fig_evolution(df, pays, ind, debut, fin)),
        ("mix", f"Mix électrique : {un_seul}" if un_seul else "Mix électrique", periode if un_seul else fin,
         lambda: viz.fig_mix(df, pays, debut, fin) if pays else None),
        ("classement", "Classement", f"{fin}, {viz.unite(ind)}",
         lambda: viz.fig_classement(df, ind, fin, pays)),
        ("variation", "Variation", f"{periode}, en {en_quoi}",
         lambda: viz.fig_variation(df, pays, ind, debut, fin)),
    ]
    haut_gauche, haut_droite = st.columns([1.15, 1], gap="medium")
    with haut_gauche, st.container(key="case_carte"):
        case_carte(df, ind, pays, debut, fin)
    bas = st.columns(3, gap="medium")
    for colonne, (cle, titre, precision, figure) in zip([haut_droite, *bas], cases, strict=True):
        with colonne, st.container(key=f"case_{cle}"):
            st.html(f'<p class="titre-case">{titre} <span>{precision}</span></p>')
            tracer(figure(), cle, "Clique un pays sur la carte." if cle in ("evolution", "mix")
                   else "Pas assez de données sur cette période.")


# ---------- page ----------
st.set_page_config(page_title="Courant, le mix électrique mondial", page_icon=":material/bolt:",
                   layout="wide",
                   initial_sidebar_state="collapsed")
st.html(CSS)
etat_initial()
appliquer_clic_en_attente()

col_assistant, col_tableau = st.columns([1, 2.45], gap="medium")
with col_assistant:
    panneau_assistant()  # traité en premier : la réponse de l'agent peut régler le tableau de bord
with col_tableau:
    tableau_de_bord()
