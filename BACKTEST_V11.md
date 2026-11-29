# FootPredict V11 — analyse historique hors ligne

## Source gratuite

Depuis le remplacement d'API-FOOTBALL, FootPredict utilise **TheSportsDB v1**, avec la clé publique gratuite `123`. Aucune clé payante n'est requise. Les historiques accessibles avec cette formule sont très limités, souvent à **15 événements par ligue/saison** pour `eventsseason`, et **un seul ancien match à domicile** via `eventslast`.

## Collecter un petit échantillon

Depuis le dossier `api/` :

```bash
python -m app.services.collect_history --league 4328 --season 2024-2025 --league 4335 --season 2024-2025 --output history.json
```

Les IDs de ligue correspondent maintenant à **TheSportsDB**, pas aux IDs API-FOOTBALL. Le fichier ne contient que les rencontres terminées avec un score complet.

## Tester les probabilités hors ligne

```bash
python -m app.services.backtest --input history.json --limit 1000 --output backtest-report.json
```

Le rapport contient le nombre réel de matchs évaluables, l'exactitude 1X2, le Brier et la log-loss si l'échantillon est suffisant. **Le plus souvent, cet échantillon gratuit n'est pas suffisamment fourni** : l'évaluation sera alors limitée, voire nulle. Ne publiez pas un pourcentage de fiabilité à partir de ce petit échantillon.

Les tests unitaires utilisent des données simulées et ne prouvent pas une efficacité sur des rencontres réelles. Les matchs à la même heure ne servent jamais d'historique entre eux. Les blessures, confrontations directes et compositions ne sont pas toutes couvertes par l'API gratuite.

## Important

Le workflow manuel de backtest GitHub utilise désormais uniquement les endpoints publics TheSportsDB. Aucun appel à l'ancien API-FOOTBALL n'est effectué par ces scripts. Une validation sérieuse sur 1 000 matchs réels nécessitera un jeu de données historiques indépendant et complet.
