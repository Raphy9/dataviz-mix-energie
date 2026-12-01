"""Agent ReAct (LangGraph) connecté au serveur MCP energie via MultiServerMCPClient (stdio),
plus le tool local make_dashboard (viz.py).

Point d'entrée, utilisé par le notebook et par app.py :
    async def run_agent(question, thread_id) -> (reponse: str, etapes: list[str])
Chaque étape est le texte "tool(arguments) -> début de l'observation".

Modèle : llama3.2 via Ollama (API compatible OpenAI). qwen2.5:7b est préféré s'il est installé :
plus fiable que llama3.2 (3 B de paramètres) pour enchaîner les tools, voir la section 9 du notebook.
Configurable dans .env :
    LLM_MODEL=qwen2.5:7b   LLM_BASE_URL=http://localhost:11434/v1   LLM_API_KEY=ollama
"""
import asyncio
import functools
import logging
import os
import re
import sys
import threading
import warnings

import httpx
import langchain_mcp_adapters.sessions as _mcp_sessions
import openai
from langchain_core.tools import StructuredTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.prebuilt import create_react_agent
from mcp.client.stdio import stdio_client

from energie_utils import BASE_DIR, INDICATEURS
from viz import make_dashboard

warnings.filterwarnings("ignore", category=DeprecationWarning)
for _nom in ("httpx", "httpx2", "openai", "langchain_openai", "mcp"):
    logging.getLogger(_nom).setLevel(logging.WARNING)
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(BASE_DIR, ".env"))
except ImportError:
    pass

# ---------- configuration ----------
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "ollama")  # Ollama n'exige pas de vraie clé
LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:7b")  # modèle voulu
MODELE_SECOURS = "llama3.2"  # utilisé si le modèle voulu n'est pas installé dans Ollama


def modeles_installes():
    """Noms (sans étiquette) des modèles installés dans Ollama ; None si Ollama ne répond pas."""
    try:
        reponse = httpx.get(f"{LLM_BASE_URL.rstrip('/')}/models", timeout=3)
        reponse.raise_for_status()
    except Exception:  # noqa: BLE001
        return None
    return {m.get("id", "").split(":")[0] for m in reponse.json().get("data", [])}


def modele_actif(installes=None):
    """LLM_MODEL s'il est installé, sinon MODELE_SECOURS s'il l'est. Choisi à chaque question :
    un `ollama pull` fait pendant que l'appli tourne est pris en compte sans la relancer."""
    installes = modeles_installes() if installes is None else installes
    for modele in (LLM_MODEL, MODELE_SECOURS):
        if installes and modele.split(":")[0] in installes:
            return modele
    return LLM_MODEL

SERVER_PATH = os.path.join(BASE_DIR, "mcp_energie_server.py")
LOG_PATH = os.path.join(BASE_DIR, "mcp_server.log")
MAX_ETAPES = 25  # limite de la boucle ReAct (appels au LLM + appels de tools)

CONNEXIONS = {
    "energie": {
        "transport": "stdio",
        "command": sys.executable,  # même interpréteur que l'appelant (venv), jamais "python" en dur
        "args": [SERVER_PATH],
        "cwd": BASE_DIR,
    }
}

# Le stderr du sous-processus MCP est écrit dans un fichier log. Sous Jupyter (Windows), sys.stderr
# n'est pas un vrai fichier et le lancement du sous-processus échouerait sans cette redirection.
_ERRLOG = open(LOG_PATH, "a", encoding="utf-8")  # noqa: SIM115 — ouvert pour toute la durée du programme
_mcp_sessions.stdio_client = functools.partial(stdio_client, errlog=_ERRLOG)

MEMOIRE = MemorySaver()  # partagée entre les appels : même thread_id = même conversation

# ---------- system prompt ----------
PROMPT = (
    "Tu es un assistant d'analyse du mix électrique mondial (données Our World in Data, 2000-2024). "
    "Tu réponds uniquement à partir de ce que renvoient tes tools.\n\n"
    "ORDRE D'APPEL DES TOOLS\n"
    "1. describe_dataset : seulement si tu ne connais pas la clé d'indicateur à utiliser.\n"
    "2. Un tool de données : country_profile (un pays, une année), top_countries (classement de pays), "
    "compare_trend (évolution ou comparaison de plusieurs pays).\n"
    "3. make_dashboard : OBLIGATOIRE dès que l'utilisateur demande un dashboard ou un graphique, y compris "
    "pour refaire, compléter ou modifier un dashboard précédent. Appelle-le après le tool de données, "
    "avec la liste complète des pays.\n\n"
    "RÈGLES\n"
    "- N'écris jamais « voici le dashboard » si tu n'as pas appelé make_dashboard pendant ce tour : "
    "un dashboard créé lors d'une question précédente ne compte pas.\n"
    "- Tout chiffre de ta réponse doit venir d'un tool. Recopie les variations telles que le tool les "
    "donne (en points, « pts »), ne les recalcule pas.\n"
    "- Arguments : pays en anglais (Allemagne -> Germany, Royaume-Uni -> United Kingdom, "
    "UE -> European Union (27), monde -> World) ; plusieurs pays dans un seul argument, séparés par des "
    f"virgules ; indicateurs avec ces clés exactes : {', '.join(INDICATEURS)}.\n"
    "- Question de suivi (« et pour… », « le même », « ajoute ») : reprends les pays, l'indicateur et "
    "l'année de l'échange précédent, et ajoute les nouveaux pays.\n"
    "- Question hors du jeu de données (autre sujet, année hors 2000-2024, prévision) : dis-le, sans "
    "appeler de tool et sans répondre de mémoire.\n"
    "- Réponds en français, en 1 ou 2 phrases. Pas de tableau ni de liste année par année : donne "
    "seulement les valeurs de début et de fin et la variation (le dashboard montre les séries). "
    "Si un dashboard est créé, donne le chemin du fichier. N'écris jamais de code (HTML, JavaScript, "
    "Python) : le tool crée le fichier et l'interface l'affiche.\n\n"
    "EXEMPLE (question de suivi)\n"
    "Après une comparaison France-Allemagne, l'utilisateur demande « Et l'Espagne ? Refais le même "
    "dashboard en l'ajoutant. » Tu appelles compare_trend avec les trois pays, puis make_dashboard avec "
    "les trois pays, puis tu réponds en une phrase avec les chiffres reçus, par exemple : « De 2000 à 2024, "
    "la part des renouvelables passe de 13 % à 27 % en France, de 6 % à 59 % en Allemagne et de 16 % à "
    "57 % en Espagne. » N'écris jamais les appels de tools dans ta réponse."
)


MSG_TROP_D_ETAPES = ("Je n'ai pas réussi à conclure sur cette question (trop d'étapes). "
                     "Reformule-la ou précise les pays.")
MSG_PAS_DE_DASHBOARD = ("\n\nAttention : aucun dashboard n'a été généré, l'agent n'a pas appelé "
                        "make_dashboard. Redemande explicitement le dashboard.")


# ---------- construction de l'agent ----------
def _llm(temperature=0):
    # max_tokens : une réponse de 2 à 5 phrases tient largement en 600 tokens. La limite coupe court
    # quand le modèle se met à écrire du code ou des tableaux, ce qui le rendait très lent.
    return ChatOpenAI(model=modele_actif(), base_url=LLM_BASE_URL, api_key=LLM_API_KEY,
                      temperature=temperature, max_tokens=600)


def _texte(contenu):
    """Le contenu d'un message peut être une liste de blocs {'type': 'text', 'text': ...}."""
    if isinstance(contenu, list):
        return " ".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in contenu)
    return str(contenu)


def _en_texte(outil):
    """Enveloppe un tool MCP pour qu'il renvoie une str simple (compatible avec tous les backends LLM)."""
    async def _appel(**kwargs):
        return _texte(await outil.ainvoke(kwargs))
    return StructuredTool.from_function(coroutine=_appel, name=outil.name, description=outil.description,
                                        args_schema=outil.args_schema)


class Etape(str):
    """Un appel de tool. S'affiche comme le texte 'nom(args) -> début de l'observation' et garde le
    détail (nom, args, observation complète) pour l'interface, qui s'en sert pour tracer un graphique."""

    def __new__(cls, nom, args, observation):
        etape = super().__new__(cls, f"{nom}({args}) -> {observation[:90].replace(chr(10), ' | ')}")
        etape.nom, etape.args, etape.observation = nom, args, observation
        return etape


def _etapes(messages):
    """Liste des appels de tools faits par l'agent, dans l'ordre."""
    observations = {m.tool_call_id: _texte(m.content) for m in messages if m.type == "tool"}
    return [Etape(appel["name"], appel["args"], observations.get(appel["id"], ""))
            for m in messages for appel in getattr(m, "tool_calls", None) or []]


def _reponse_finale(messages):
    """Texte du dernier message du LLM, ou un message explicite si l'agent n'a pas conclu."""
    dernier = messages[-1] if messages else None
    conclu = dernier is not None and dernier.type == "ai" and not dernier.tool_calls
    if not conclu or _texte(dernier.content).startswith("Sorry, need more steps"):  # texte de LangGraph
        return MSG_TROP_D_ETAPES
    return _texte(dernier.content)


async def _derouler(agent, entree, config, suivi):
    """Fait tourner la boucle ReAct. `suivi(nom_du_tool)` est appelé dès que le LLM décide d'appeler
    un tool : l'interface peut ainsi montrer en direct ce que fait l'agent."""
    async for maj in agent.astream(entree, config, stream_mode="updates"):
        for noeud in maj.values():  # maj = {nom du nœud du graphe : {"messages": [...]}}
            messages = noeud.get("messages", []) if isinstance(noeud, dict) else []
            for appel in (a for m in messages for a in getattr(m, "tool_calls", None) or []):
                if suivi:
                    suivi(appel["name"])


async def _run(question, thread_id, llm, suivi=None):
    client = MultiServerMCPClient(CONNEXIONS)
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": MAX_ETAPES}
    # Une seule session pour toute la question : le serveur MCP n'est lancé qu'une fois.
    async with client.session("energie") as session:
        tools = [_en_texte(t) for t in await load_mcp_tools(session)] + [make_dashboard]
        agent = create_react_agent(llm or _llm(), tools, prompt=PROMPT, checkpointer=MEMOIRE)
        deja_la = len((await agent.aget_state(config)).values.get("messages", []))
        try:
            await _derouler(agent, {"messages": [("human", question)]}, config, suivi)
        except openai.APIStatusError:
            # Ollama a rejeté la sortie du modèle (ex : appel de tool mal formé, erreur 500).
            # Second essai : on reprend au dernier checkpoint avec un peu de température.
            agent = create_react_agent(llm or _llm(0.4), tools, prompt=PROMPT, checkpointer=MEMOIRE)
            await _derouler(agent, None, config, suivi)
        except GraphRecursionError:
            pass  # trop d'étapes : on rend ce qui a été fait, avec un message explicite
        messages = (await agent.aget_state(config)).values.get("messages", [])

    nouveaux = messages[deja_la:]
    reponse, etapes = _reponse_finale(nouveaux), _etapes(nouveaux)
    # Garde-fou (notebook, section 9, cas 2) : signale un dashboard demandé mais jamais généré.
    # Il ne remplace pas l'agent : il empêche seulement qu'une fausse affirmation passe inaperçue.
    dashboard_demande = re.search(r"dashboard|graphique", question, re.IGNORECASE)
    if dashboard_demande and not any(e.nom == "make_dashboard" for e in etapes):
        reponse += MSG_PAS_DE_DASHBOARD
    return reponse, etapes


# ---------- exécution ----------
# L'agent tourne dans une boucle asyncio dédiée et permanente, dans un thread à part.
# - Sous Windows, seule une ProactorEventLoop sait lancer le sous-processus MCP ; la boucle de
#   Jupyter ou de Streamlit n'en est pas forcément une.
# - Elle n'est jamais fermée : les connexions HTTP du client LLM restent valides d'une question à
#   l'autre (une boucle fermée après chaque question provoquait « RuntimeError: Event loop is closed »).
_BOUCLE = None
_VERROU = threading.Lock()


def _boucle_agent():
    global _BOUCLE
    with _VERROU:
        if _BOUCLE is None:
            _BOUCLE = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
            threading.Thread(target=_BOUCLE.run_forever, name="boucle-agent", daemon=True).start()
    return _BOUCLE


async def run_agent(question: str, thread_id: str = "default", llm=None, suivi=None):
    """Pose une question à l'agent. Retourne (reponse: str, etapes: list[str]).
    `llm` permet d'injecter un autre modèle de chat (utile pour les tests).
    `suivi` est une fonction appelée avec le nom de chaque tool au moment où l'agent le lance."""
    futur = asyncio.run_coroutine_threadsafe(_run(question, thread_id, llm, suivi), _boucle_agent())
    return await asyncio.wrap_future(futur)


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "Quelle est l'intensité carbone de l'électricité en France en 2024 ?"
    reponse_cli, etapes_cli = asyncio.run(run_agent(q, "cli"))
    print("\n".join(etapes_cli), "\n\n" + reponse_cli)
