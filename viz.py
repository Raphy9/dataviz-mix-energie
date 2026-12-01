"""Tool make_dashboard : dashboard Plotly (3 graphiques) enregistré en HTML dans assets/."""
import html
import os
import re

import plotly.graph_objects as go
from langchain_core.tools import tool
from plotly.subplots import make_subplots

from energie_utils import (ANNEE_MAX, ANNEE_MIN, BASE_DIR, INDICATEURS, charger, liste_pays, nom_fr,
                           resoudre_indicateur, resoudre_pays)

ASSETS_DIR = os.path.join(BASE_DIR, "assets")

# palette catégorielle validée daltonisme (ordre fixe, jamais recyclée) ; max 8 pays
SOURCE = "Source : Our World in Data, Energy dataset (Ember, Energy Institute, EIA)"

PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
# Une couleur par filière, la même partout : violet nucléaire, vert éolien, bleu hydraulique, jaune
# solaire, rouge gaz, gris sombre charbon. L'ordre (bas carbone d'abord) est celui des empilements ;
# les voisins restent distinguables pour les daltoniens (vérifié avec le validateur de palette).
FILIERES = [("part_nucleaire_elec", "Nucléaire", "#6250d6"),
            ("part_eolien_elec", "Éolien", "#1baf7a"),
            ("part_hydro_elec", "Hydraulique", "#2a78d6"),
            ("part_solaire_elec", "Solaire", "#eda100"),
            ("part_gaz_elec", "Gaz", "#e34948"),
            ("part_charbon_elec", "Charbon", "#52514e")]


def construire_dashboard(countries, indicator="part_renouvelables_elec", year=ANNEE_MAX, title=""):
    """Construit la figure. Retourne (fig, pays, inconnus, indicateur) ou un message d'erreur (str)."""
    df = charger()
    ind = resoudre_indicateur(indicator)
    if ind is None:
        return f"Indicateur '{indicator}' inconnu. Clés valides : {list(INDICATEURS)}"
    connus = df["pays"].unique()
    pays, inconnus = [], []
    for nom in liste_pays(countries):
        p = resoudre_pays(nom, connus)
        (pays if p else inconnus).append(p or nom)
    pays = list(dict.fromkeys(pays))[:8]
    if not pays:
        return f"Aucun pays reconnu dans '{countries}'. Utilise les noms anglais (ex 'Germany')."
    year = int(year)
    title = html.unescape(title or "").strip()  # les petits modèles écrivent parfois l&#39;électricité
    couleurs = {p: PALETTE[i] for i, p in enumerate(pays)}
    dfy = df[(df["annee"] == year) & (df["pays"].isin(pays))].set_index("pays").reindex(pays)
    noms = [nom_fr(p) for p in pays]  # affichage en français ; les données gardent le nom anglais

    fig = make_subplots(
        rows=2, cols=2, specs=[[{"colspan": 2}, None], [{}, {}]], vertical_spacing=0.16,
        horizontal_spacing=0.16,
        subplot_titles=[f"{INDICATEURS[ind]}, {ANNEE_MIN}–{ANNEE_MAX}",
                        f"Mix électrique {year} (%)", f"Intensité carbone {year} (gCO2/kWh)"])
    fig.update_annotations(font_size=13)  # titres des trois graphiques

    for p, nom_affiche in zip(pays, noms, strict=True):
        s = df[df["pays"] == p]
        fig.add_trace(go.Scatter(x=s["annee"], y=s[ind], mode="lines", name=nom_affiche,
                                 line=dict(color=couleurs[p], width=2), legend="legend",
                                 hovertemplate=f"{nom_affiche}<br>%{{x}} : %{{y:.1f}}<extra></extra>"),
                      row=1, col=1)

        fin = s.dropna(subset=[ind]).tail(1)
        if len(pays) <= 5 and not fin.empty:  # étiquette directe en bout de courbe
            fig.add_annotation(x=fin["annee"].iloc[0], y=fin[ind].iloc[0], text=nom_affiche, showarrow=False,
                               xanchor="left", xshift=4, font=dict(size=11, color="#52514e"), row=1, col=1)

    for col, nom, coul in FILIERES:
        fig.add_trace(go.Bar(y=noms, x=dfy[col], name=nom, orientation="h", legend="legend2",
                             marker=dict(color=coul, line=dict(color="white", width=2)),
                             hovertemplate=f"{nom} : %{{x:.1f}} %<extra></extra>"), row=2, col=1)

    fig.add_trace(go.Bar(y=noms, x=dfy["intensite_carbone_gco2_kwh"], orientation="h", showlegend=False,
                         marker_color="#A0937D",  # neutre, distinct des couleurs de filières
                         text=dfy["intensite_carbone_gco2_kwh"].round(0), textposition="outside",
                         cliponaxis=False,
                         hovertemplate="%{y} : %{x:.0f} gCO2/kWh<extra></extra>"), row=2, col=2)

    fig.update_layout(barmode="stack", template="plotly_white", height=820,
                      title=title or f"Électricité : {', '.join(noms)}",
                      legend=dict(title="Pays", x=1.02, y=1, yanchor="top", traceorder="normal"),
                      legend2=dict(title="Filières", x=1.02, y=0.42, yanchor="top", traceorder="normal"),
                      margin=dict(t=90, r=170, b=70))
    fig.add_annotation(text=SOURCE, x=0, y=-0.08, xref="paper", yref="paper", xanchor="left",
                       showarrow=False, font=dict(size=11, color="#8A8F88"))
    fig.update_yaxes(autorange="reversed", row=2, col=1)
    fig.update_yaxes(autorange="reversed", row=2, col=2)
    fig.update_xaxes(range=[0, 100], row=2, col=1)
    intensite_max = dfy["intensite_carbone_gco2_kwh"].max()
    if intensite_max == intensite_max:  # pas NaN : on laisse la place des étiquettes à droite des barres
        fig.update_xaxes(range=[0, intensite_max * 1.2], row=2, col=2)
    fig.update_xaxes(range=[ANNEE_MIN, ANNEE_MAX + 3.5], row=1, col=1)

    return fig, pays, inconnus, ind


@tool
def make_dashboard(countries: str, indicator: str = "part_renouvelables_elec", year: int = ANNEE_MAX,
                   title: str = "") -> str:
    """Génère un dashboard HTML (3 graphiques) pour comparer des pays et l'enregistre dans assets/ :
    évolution d'un indicateur 2000-2024, mix électrique de l'année choisie, intensité carbone de l'année.
    À appeler à CHAQUE demande de dashboard ou de graphique, y compris pour refaire ou compléter un
    dashboard existant : un dashboard n'existe que si ce tool a été appelé pendant la question en cours.
    Args:
        countries: Pays séparés par des virgules (ex 'France, Germany, World'), 2 à 8 pays.
        indicator: Clé d'indicateur pour la courbe d'évolution (ex 'part_renouvelables_elec').
        year: Année du mix électrique (2000-2024).
        title: Titre du dashboard (optionnel).
    """
    try:
        return _sauver_dashboard(countries, indicator, year, title)
    except Exception as e:  # noqa: BLE001 — le tool renvoie un message au lieu de planter l'agent
        return f"Erreur dans make_dashboard : {type(e).__name__} : {e}. Vérifie les arguments."


# Arguments invalides (ex : year='abc', liste au lieu d'un texte) : le LLM reçoit un message qui lui
# dit quoi corriger, au lieu d'une exception.
make_dashboard.handle_validation_error = (
    "Arguments invalides. Attendu : countries = texte de pays séparés par des virgules "
    "(ex 'France, Germany'), indicator = clé d'indicateur, year = entier entre 2000 et 2024.")
make_dashboard.handle_tool_error = True


def _sauver_dashboard(countries, indicator, year, title):
    """Enregistre la figure en HTML et renvoie le texte lu par le LLM : chemin + résumé chiffré."""
    res = construire_dashboard(countries, indicator, year, title)
    if isinstance(res, str):
        return res
    fig, pays, inconnus, ind = res
    year = int(year)
    os.makedirs(ASSETS_DIR, exist_ok=True)
    chemin = chemin_dashboard(pays, year)
    fig.write_html(chemin, include_plotlyjs="cdn")
    fig.write_html(os.path.join(ASSETS_DIR, "dashboard.html"), include_plotlyjs="cdn")  # dernier dashboard

    msg = (f"Dashboard sauvegardé : assets/{os.path.basename(chemin)} "
           f"({len(pays)} pays, indicateur {ind}, année {year})")
    # Le résumé chiffré fait partie de l'observation : sans lui, le LLM inventait les valeurs des pays
    # ajoutés en cours de conversation (notebook, section 9, cas 1).
    msg += f". Valeurs de {ind} : " + " ; ".join(_resume(pays, ind))
    if inconnus:
        msg += f". Pays ignorés (introuvables) : {inconnus}"
    # Sans cette consigne, llama3.2 réécrivait parfois un faux code HTML/JavaScript au lieu de répondre.
    msg += (". Le dashboard est déjà affiché à l'utilisateur : n'écris aucun code. Réponds en 1 ou 2 phrases "
            "avec ces valeurs.")
    return msg


def chemin_dashboard(pays, year):
    """Fichier HTML d'un dashboard : assets/dashboard_<pays>_<année>.html."""
    slug = re.sub(r"[^a-z0-9]+", "_", "_".join(pays).lower())[:60]
    return os.path.join(ASSETS_DIR, f"dashboard_{slug}_{int(year)}.html")


def _resume(pays, ind):
    """Première et dernière valeur connues de l'indicateur, et variation en points, pour chaque pays."""
    df = charger()
    lignes = []
    for p in pays:
        s = df[df["pays"] == p].set_index("annee")[ind].dropna()
        if len(s):
            lignes.append(f"{p} {s.index[0]}: {s.iloc[0]:.1f}, {s.index[-1]}: {s.iloc[-1]:.1f} "
                          f"(variation {s.iloc[-1] - s.iloc[0]:+.1f} pts)")
    return lignes


# ====================== modules du tableau de bord de l'interface (app.py) ======================
# Une teinte par famille d'indicateurs, pour lire une carte sans regarder la légende :
# brun-rouge = ça émet (plus c'est foncé, plus c'est carboné), vert = bas carbone, violet = nucléaire,
# bleu = quantités neutres (production, PIB). Cinq classes du clair au foncé, jamais d'arc-en-ciel.
TEINTES = {
    "carbone": ["#F3DDBD", "#EDB57C", "#DE8648", "#B9512B", "#7D2A1A"],
    "vert": ["#D9EDDB", "#A3D5B0", "#5FB587", "#278A62", "#0E5A42"],
    "violet": ["#E4DFF7", "#BDB1EC", "#8E7EDF", "#6250D6", "#3B2E96"],
    "bleu": ["#DCE9F8", "#A9CBF2", "#5B9BE3", "#2A78D6", "#184F95"],
}
SANS_DONNEE = "#E2E4DF"
GRIS_AUTRES = "#B8B6AE"
ENCRE = "#14181B"
POLICE = "Bahnschrift, 'DIN Alternate', 'Segoe UI', system-ui, sans-serif"  # chiffres et libellés
# indicateur -> (teinte, sens du progrès : +1 une hausse est un progrès, -1 une baisse, 0 neutre)
FAMILLES = {
    "intensite_carbone_gco2_kwh": ("carbone", -1), "part_fossiles_elec": ("carbone", -1),
    "part_charbon_elec": ("carbone", -1), "part_gaz_elec": ("carbone", -1),
    "part_bas_carbone_elec": ("vert", 1), "part_renouvelables_elec": ("vert", 1),
    "part_hydro_elec": ("vert", 1), "part_eolien_elec": ("vert", 1), "part_solaire_elec": ("vert", 1),
    "part_renouvelables_energie": ("vert", 1), "part_nucleaire_elec": ("violet", 0),
}
SEUILS_FIXES = {"intensite_carbone_gco2_kwh": [0, 100, 250, 450, 650, 900]}


def unite(ind):
    if ind.startswith("part_"):
        return "%"
    return {"intensite_carbone_gco2_kwh": "gCO2/kWh", "elec_par_hab_kwh": "kWh", "energie_par_hab_kwh": "kWh",
            "production_elec_twh": "TWh", "pib_par_hab": "USD"}.get(ind, "")


def sens_progres(ind):
    return FAMILLES.get(ind, ("bleu", 0))[1]


def classes(df, ind):
    """(seuils, couleurs) : 5 classes pour la carte et le classement, identiques pour toutes les années
    afin que les couleurs restent comparables quand on change d'année."""
    couleurs = TEINTES[FAMILLES.get(ind, ("bleu", 0))[0]]
    if ind in SEUILS_FIXES:
        return SEUILS_FIXES[ind], couleurs
    if ind.startswith("part_"):
        return [0, 20, 40, 60, 80, 100], couleurs
    haut = df.loc[df["type"] == "pays", ind].quantile(0.95)
    pas = float(f"{haut / 5:.1g}")  # pas arrondi à un chiffre significatif
    return [round(pas * k, 6) for k in range(6)], couleurs


def _couleur_de_classe(valeur, seuils, couleurs):
    return couleurs[max(0, min(sum(valeur >= s for s in seuils[1:-1]), len(couleurs) - 1))]


def _compact(fig, **layout):
    """Mise en forme commune : la figure remplit sa case, marges serrées, texte discret."""
    reglages = dict(template="plotly_white", autosize=True, margin=dict(l=6, r=10, t=6, b=6),
                    font=dict(size=11.5, family=POLICE, color=ENCRE), paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)", hoverlabel=dict(bgcolor="white", font_family=POLICE))
    reglages |= layout
    fig.update_layout(**reglages)
    return fig


def carte_monde(df, ind, annee, pays_choisis=()):
    """Carte du monde d'un indicateur pour une année, en 5 classes de couleur ; les pays choisis sont
    entourés. Retourne (figure, lignes tracées) : la ligne n°i correspond au point n°i de la carte."""
    seuils, couleurs = classes(df, ind)
    d = df[(df["annee"] == int(annee)) & (df["type"] == "pays")].dropna(subset=[ind, "code_iso"])
    d = d.reset_index(drop=True)
    zmax = seuils[-1]
    paliers = []  # échelle en escalier : chaque classe a une couleur unie
    for k, couleur in enumerate(couleurs):
        paliers += [[seuils[k] / zmax, couleur], [seuils[k + 1] / zmax, couleur]]
    net = dict(marker=dict(opacity=1))  # un clic ne doit pas estomper les autres pays
    fig = go.Figure(go.Choropleth(
        locations=d["code_iso"], z=d[ind].clip(upper=zmax), customdata=d[ind], text=d["pays"].map(nom_fr),
        zmin=0, zmax=zmax, colorscale=paliers, marker=dict(line=dict(color="white", width=0.4)),
        selected=net, unselected=net,
        colorbar=dict(thickness=9, len=0.62, x=1, xanchor="right", y=0.5, outlinewidth=0,
                      tickvals=seuils, ticktext=[f"{s:g}" for s in seuils[:-1]] + [f"{seuils[-1]:g}+"],
                      tickfont=dict(size=10), title=dict(text=unite(ind), side="top", font=dict(size=10))),
        hovertemplate=f"<b>%{{text}}</b><br>%{{customdata:.0f}} {unite(ind)}<extra></extra>"))
    choisis = d[d["pays"].isin(list(pays_choisis))]
    if not choisis.empty:  # contour sombre autour des pays choisis
        fig.add_trace(go.Choropleth(
            locations=choisis["code_iso"], z=[0] * len(choisis), showscale=False, hoverinfo="skip",
            colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(0,0,0,0)"]],
            marker=dict(line=dict(color=ENCRE, width=1.6))))
    fig.add_annotation(text=str(int(annee)), x=0.01, y=0.04, xref="paper", yref="paper", showarrow=False,
                       font=dict(size=34, color="#B4B8B0", family=POLICE))
    fig.add_annotation(text=SOURCE, x=1, y=0.02, xref="paper", yref="paper", xanchor="right",
                       showarrow=False, font=dict(size=10, color="#8A8F88"))
    fig.update_geos(projection_type="natural earth", showframe=False, showcoastlines=False,
                    showland=True, landcolor=SANS_DONNEE, showcountries=False, bgcolor="rgba(0,0,0,0)",
                    lataxis_range=[-56, 84], domain=dict(x=[0, 0.93], y=[0, 1]))
    return _compact(fig, dragmode=False, margin=dict(l=0, r=0, t=0, b=0)), d


def couleurs_pays(pays):
    """Couleur de chaque pays choisi, dans l'ordre de la sélection (palette validée daltonisme)."""
    return {p: PALETTE[i % len(PALETTE)] for i, p in enumerate(pays)}


def fig_evolution(df, pays, ind, debut, fin):
    """Courbes de l'indicateur pour les pays choisis, entre deux années."""
    fig = go.Figure()
    for p, couleur in couleurs_pays(pays).items():
        s = df[(df["pays"] == p) & df["annee"].between(debut, fin)].dropna(subset=[ind])
        fig.add_trace(go.Scatter(x=s["annee"], y=s[ind], mode="lines", name=nom_fr(p),
                                 line=dict(color=couleur, width=2),
                                 hovertemplate=f"{nom_fr(p)} : %{{y:.1f}}<extra></extra>"))
    fig.update_yaxes(ticksuffix=" %" if unite(ind) == "%" else "", rangemode="tozero")
    fig.update_xaxes(range=[debut, max(fin, debut + 1)], dtick=max(1, (fin - debut) // 6))
    return _compact(fig, hovermode="x unified", showlegend=True,
                    legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, font=dict(size=10)))


def fig_mix(df, pays, debut, fin):
    """D'où vient l'électricité. Un seul pays : aires empilées sur la période. Plusieurs pays :
    une barre empilée par pays pour la dernière année."""
    filieres = [(col, nom, coul) for col, nom, coul in FILIERES]
    legende = dict(orientation="h", y=1.02, yanchor="bottom", x=0, font=dict(size=10), traceorder="normal")
    fig = go.Figure()
    if len(pays) == 1:
        d = df[(df["pays"] == pays[0]) & df["annee"].between(debut, fin)].sort_values("annee")
        connues = d[[col for col, _, _ in filieres]].fillna(0)
        series = [(nom, connues[col], coul) for col, nom, coul in filieres]
        series.append(("Autres", (100 - connues.sum(axis=1)).clip(lower=0), GRIS_AUTRES))
        for nom, valeurs, coul in series:
            fig.add_trace(go.Scatter(x=d["annee"], y=valeurs, name=nom, stackgroup="mix", mode="lines",
                                     line=dict(width=0.5, color="white"), fillcolor=coul,
                                     hovertemplate=f"{nom} : %{{y:.1f}} %<extra></extra>"))
        fig.update_yaxes(range=[0, 100], ticksuffix=" %")
        return _compact(fig, hovermode="x unified", legend=legende)
    d = df[(df["annee"] == fin) & df["pays"].isin(pays)].set_index("pays").reindex(pays)
    connues = d[[col for col, _, _ in filieres]].fillna(0)
    noms = [nom_fr(p) for p in pays]
    for col, nom, coul in filieres:
        fig.add_trace(go.Bar(y=noms, x=connues[col], name=nom, orientation="h",
                             marker=dict(color=coul, line=dict(color="white", width=1.5)),
                             hovertemplate=f"{nom} : %{{x:.1f}} %<extra></extra>"))
    fig.add_trace(go.Bar(y=noms, x=(100 - connues.sum(axis=1)).clip(lower=0), name="Autres", orientation="h",
                         marker=dict(color=GRIS_AUTRES, line=dict(color="white", width=1.5)),
                         hovertemplate="Autres : %{x:.1f} %<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(range=[0, 100], ticksuffix=" %")
    return _compact(fig, barmode="stack", legend=legende)


def fig_classement(df, ind, annee, pays_choisis=(), n=10):
    """Les n valeurs les plus élevées de l'année ; les barres reprennent les couleurs de la carte."""
    seuils, couleurs = classes(df, ind)
    d = df[(df["annee"] == annee) & (df["type"] == "pays") & (df["population"].fillna(0) >= 1_000_000)]
    d = d.dropna(subset=[ind]).sort_values([ind, "pays"], ascending=[False, True]).head(n)
    if d.empty:
        return None
    noms = [f"<b>{nom_fr(p)}</b>" if p in pays_choisis else nom_fr(p) for p in d["pays"]]
    etiquettes = d[ind].map(lambda x: f"{x:,.0f}".replace(",", " "))  # 1 306 et non 1,306
    fig = go.Figure(go.Bar(y=noms, x=d[ind], orientation="h", text=etiquettes,
                           marker_color=[_couleur_de_classe(x, seuils, couleurs) for x in d[ind]],
                           textposition="outside", cliponaxis=False,
                           hovertemplate=f"%{{y}} : %{{x:.1f}} {unite(ind)}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(range=[0, d[ind].max() * 1.18], showticklabels=False, showgrid=False)
    return _compact(fig)


def fig_variation(df, pays, ind, debut, fin):
    """Variation de l'indicateur entre deux années pour les pays choisis, le monde et l'UE.
    Vert = progrès, rouge = recul, gris = neutre ; le signe est toujours écrit sur la barre."""
    zones = list(dict.fromkeys([*pays, "European Union (27)", "World"]))
    noms, ecarts = [], []
    for z in zones:
        s = df[(df["pays"] == z) & df["annee"].between(debut, fin)].set_index("annee")[ind].dropna()
        if len(s) > 1:
            noms.append(nom_fr(z))
            ecarts.append(s.iloc[-1] - s.iloc[0])
    if not ecarts:
        return None
    sens = sens_progres(ind)
    progres, recul, neutre = "#278A62", "#C0392B", "#8C8A82"
    teinte = lambda e: neutre if sens == 0 or e == 0 else (progres if e * sens > 0 else recul)
    fig = go.Figure(go.Bar(y=noms, x=ecarts, orientation="h", marker_color=[teinte(e) for e in ecarts],
                           text=[f"{e:+,.0f}".replace(",", " ") for e in ecarts], textposition="outside",
                           cliponaxis=False, hovertemplate="%{y} : %{text}<extra></extra>"))
    portee = max(abs(e) for e in ecarts) * 1.45 or 1
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(range=[-portee if min(ecarts) < 0 else 0, portee if max(ecarts) > 0 else 0],
                     showticklabels=False, showgrid=False, zeroline=True, zerolinecolor="#B8B2A4")
    return _compact(fig)
