# Trading fictif : test de 3 semaines (500 €)

Simulation **sans argent réel** d'une méthode de trading court terme sur les actions
américaines, séances du 9 au 30 décembre 2026. Aucun ordre n'est jamais envoyé à un courtier.
Ce n'est pas un conseil en investissement.

- `skills/` : les 11 skills « trader » (MIT, github.com/Jakeschincariol/day-trader-skill, voir `skills/LICENSE`).
- `trader/config.json` : budget 575 $ (≈ 500 €), perte max 10 $ par trade, gain/risque minimum 1,5.
- `trader/paper.py` : la shortlist (règle fixe) et la simulation des séances.
- `trader/shortlists/AAAA-MM-JJ.json` : les 10 titres de chaque séance.
- `trader/state/paper_journal.json` : le résultat de chaque trade fictif.
- `trader/rapports/` : les rapports en français.

Commandes (depuis la racine du dépôt) :

```
python trader/paper.py simulate     # bilan des séances finies qui n'en ont pas encore
python trader/paper.py shortlist    # shortlist de la prochaine séance (après scan.py daily)
python trader/paper.py journal      # cumul
```
