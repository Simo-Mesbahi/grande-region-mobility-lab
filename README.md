# Grande Région Mobility Lab

Plateforme de mobilité multimodale pour le Luxembourg et les communes limitrophes
de Belgique, de France et d’Allemagne. Le périmètre inclut les pôles de correspondance
configurés dans les quatre pays. Le calcul d’itinéraires utilise une journée
d’horaires publiée et une estimation de la marche entre arrêts proches.

## Plateforme

- [Grande Région Mobility Lab](https://grande-region-mobility-lab.pages.dev)
- **Réseau** — carte, audit de couverture par commune et calcul d’itinéraires.
- **Données** — sources et licences, périodes publiées, effectifs reconstitués par source, volumes réels d’entraînement, de calibration, de sélection et de test, variables et définition de la cible. La vue se met à jour avec les rapports de benchmark publiés.
- **Analyses** — séries journalières, distribution du risque, carte de chaleur
  horaire et percentiles de retard par gare.
- **Modèles** — résultats des références et des modèles calibrés, courbes
  précision-rappel, fiabilité des probabilités et résultats par pays.
- **Simulation** — prédictions conservées pour des cas du test chronologique,
  seuil d’alerte et comparaison avec l’issue reconstituée.

L’interface s’ouvre en anglais et propose le français, le luxembourgeois,
l’allemand et le néerlandais de Belgique. Le choix reste enregistré dans le
navigateur. Le paramètre de lien `lang` permet d’ouvrir un écran dans une langue
précise, par exemple [le benchmark allemand en français](https://grande-region-mobility-lab.pages.dev/?lang=fr&archives=allemagne#modeles).

## Reproduire sur CPU

~~~sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
mkdir -p dist
cp -R web/. dist/
python -m mobilitylab all
python -m mobilitylab.release dist/data
python -m http.server 8000 -d dist
~~~

Les options permettent de fixer la date du graphe, la fenêtre quotidienne SNCF
et le nombre d’éditions Infrabel. Les données brutes et le modèle sérialisé sont
conservés dans .cache. Le site publie les résultats agrégés et un échantillon
de cas de test.

~~~sh
python -m unittest discover -s tests -v
npm test
~~~

## Sources et évaluation

Le référentiel harmonisé [SIG Grande Région 2026](https://data.public.lu/fr/datasets/municipalities-in-the-greater-region-2026/)
établit les limites communales. Une tolérance géographique d’environ 50 à 80 m
gère les petits décalages entre les cadastres aux frontières. La règle inclut
les communes du Luxembourg, les communes retenues par ce contrôle de proximité
et les pôles listés dans la configuration. Les comparaisons d’horaires
s’appuient sur les sources cataloguées dans conf/sources.json.

Les observations proviennent de [Train Nomade d’après SNCF Voyageurs](https://www.data.gouv.fr/datasets/retards-observes-des-trains-sncf-train-par-train-et-arret-par-arret),
sous licence ODbL 1.0, et des [fichiers mensuels d’Infrabel](https://opendata.infrabel.be/explore/dataset/stiptheid-gegevens-maandelijksebestanden/).
Les extraits d’observations Train Nomade sont reproduits avec cette attribution
et la licence ODbL. La redistribution des résultats conserve la provenance des
flux. Les horaires GTFS renseignent la desserte planifiée. Les observations
disponibles déterminent les possibilités de validation par pays.

Une correspondance est réputée irréalisable quand les horaires constatés
laissent moins de cinq minutes de transfert. La reconstruction utilise des
paires de trains distinctes à la même gare, avec un départ prévu entre cinq et
quarante minutes après l’arrivée. Les annulations SNCF figurent dans les
comptages de qualité et sont écartées du modèle d’échec horaire. L’issue
reconstituée repose sur les trains et l’hypothèse de transfert. Les validations
précisent la période et les effectifs de test.

Le modèle emploie la marge planifiée, la gare, l’heure, le jour et le contexte
de desserte. Aucune valeur de retard final n’entre dans les variables du
modèle. La sélection minimise le score de Brier en validation, après
calibration sur une période distincte. La précision moyenne, le Brier, le
rappel à budget fixe et un intervalle par rééchantillonnage des jours sont
calculés sur le test. Le simulateur rejoue ces probabilités historiques.
Les horaires archivés peuvent refléter des adaptations mises en place le
jour même. Un modèle à horizon temps réel nécessitera des instantanés
horodatés capturés avant la décision.

### Archives ferroviaires allemandes

Le sélecteur d’historique propose un benchmark séparé pour les gares allemandes
du périmètre. Les coordonnées du [catalogue IRIS](https://github.com/derf/Travel-Status-DE-IRIS/blob/master/share/stations.json)
sont croisées avec les polygones du SIG Grande Région. Les archives mensuelles
[Deutsche Bahn Timetables collectées par Piet Brömmel](https://huggingface.co/datasets/piebro/deutsche-bahn-data)
fournissent les horaires et les révisions, sous licence CC BY 4.0.

La reconstruction retient la dernière révision explicite de chaque arrivée et
de chaque départ quand sa collecte est horodatée à partir de l’événement prévu
et révisé. Elle choisit le premier départ planifié vers la destination avant
de vérifier la présence de la révision. Une révision manquante exclut le cas.
Le tableau de bord affiche les effectifs planifiés et admissibles. Les résultats
mesurent la marge horaire selon l’archive DB et la règle de cinq minutes. Leur
précision dépend des révisions disponibles, de la fréquence de collecte et de
la résolution à la minute. Le simulateur rejoue des cas du test chronologique.

~~~sh
pip install -r requirements-germany.txt
python -m mobilitylab.germany
~~~

Le workflow allemand vérifie les archives les 6 et 16 de chaque mois, à
03 h 41 UTC. Il réévalue le modèle lorsqu’une source a changé, lors d’un changement
de code concerné sur main ou sur demande. Une vérification sans nouvelle édition
conserve la version précédente. Le résultat versionné est publié dans la branche
germany-data. Le site dispose également d’un instantané embarqué. Le modèle et les
empreintes de ses sources sont disponibles dans l’artefact germany-model.

## Mise à jour et coûts

La tâche GitHub Actions fonctionne sur des runners publics standard. Les
horaires sont recalculés quotidiennement, et l’entraînement se lance le
dimanche ou manuellement. Les fichiers d’une exécution validée sont publiés
ensemble dans la branche générée published-data. Un candidat entraîné sur des
sources devenues moins complètes peut être conservé comme expérience sans remplacer
le modèle publié. Le site lit cette branche
et conserve un instantané de secours. La branche ne contient que des
instantanés générés et les derniers scores de validation et de test.
Les modèles sérialisés restent téléchargeables dans les artefacts du workflow
pendant 14 jours.

Cloudflare Pages héberge les fichiers statiques. Le backend de calcul utilise le
CPU des runners et les données publiques. La migration PostgreSQL préparée dans
supabase/migrations crée un registre privé avec des droits d’écriture et de
lecture limités au rôle de service. La plateforme fonctionne pendant l’attente
d’un emplacement gratuit Supabase.
