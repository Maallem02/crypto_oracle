"""Co-pilote Volume Profile — étape 1 du plan « co-pilote d'abord » (2026-11-01).

Il ne passe AUCUN ordre. Il guette sur BTC et l'or les configurations VAH / VAL
avec confirmation M15 (le cœur mécanique de la méthode de l'utilisateur), les
affiche dans l'app, et enregistre la décision de l'utilisateur (prendre /
passer) avec le graphique du moment. But : ~100-200 décisions pour mesurer son
avantage, puis apprendre à un modèle à choisir comme lui.

    journal  table cp_alerts
    état     features/vp_copilot/cp_state.json (alertes on/off, réglages)
    API      /trading/cp/status | start | stop | settings | decide | result | alerts | alert/{id}
"""
