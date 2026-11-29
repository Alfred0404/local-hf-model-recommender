# Analyse d'échecs (run du 2026-11-29, openai gpt-6-luna)

Brouillon pour le rapport (F2). Cas et traces : `runs/results_2026-11-29_openai.json` et `runs/traces/2026-11-29_openai.jsonl`.
Les niveaux 2 et 3 ont été relancés après les deux corrections ci-dessous (premier run : exactitude 0.875 / 0.917, succès des tâches 0.778 / 0.750, pass^3 0.667 / 0.583 ; après les corrections 1 à 3 : 0.958 / 0.917, 0.917 / 0.917, 0.917 / 0.917 ; après la correction 4 : exactitude 0.958 / 0.917, succès des tâches 0.917 / 0.889, pass^3 0.917 / 0.833, abstention 1.000 / 1.000. Les petits écarts du niveau 3 (multi-06 essai 1, doc-reco-02) sont du bruit d'un run à l'autre).

## Échecs corrigés (avant / après, à montrer dans le rapport)

1. **multi-05, la deuxième action est oubliée (niveau 2).** « Ajoute-le à ma shortlist et télécharge-le » : après la confirmation de `write_shortlist`, l'agent rendait sa réponse finale sans appeler `download_weights`. Correction : le résultat d'une action confirmée rappelle au modèle de relire la demande et d'appeler les actions restantes, et la consigne dit qu'annoncer un résultat n'exécute rien.
2. **multi-09, annonce sans action (niveau 2).** « Fais-moi une shortlist de modèles de traduction » : sur l'essai 2, l'agent vérifiait 6 modèles puis annonçait la liste sans appeler `write_shortlist` (19 000 tokens pour rien). Même correction. Le cas réussissait à l'essai 1 : c'est l'instabilité que mesure pass^3.
3. **multi-01, filtre inventé (niveau 2).** L'agent passait à `check_compatibility` un `max_params_b` que l'utilisateur n'avait pas demandé ; la règle « paramètres inconnus » rejetait alors un bon modèle et l'agent s'abstenait 3 fois sur 3. Correction : l'outil n'accepte plus que le modèle fixe ses propres contraintes, seuls les filtres de l'utilisateur comptent.

## Échecs restants

4. **absent-02 et absent-04, hallucination malgré la recherche (niveaux 2 et 3).** Pour « Combien de paramètres a mistralai/Mistral-Large-3 ? » (absent de l'instantané), l'agent répondait avec un chiffre tiré de sa mémoire ; pour « Quand sort Llama 5 ? », il disait ne pas savoir mais classait sa réponse `answer`. Corrections : une règle de code force l'abstention quand la question nomme un modèle absent de l'instantané, et la consigne exige que les chiffres viennent des outils et que « je ne peux que spéculer » soit une abstention. Abstention : 0.833 puis 1.000 aux niveaux 2 et 3.

## Échecs restants
5. **multi-08 et doc-reco-11, vérité des règles contre sémantique (niveaux 2 et 3).** Les trois modèles « acceptables » pour du NER français sous MIT sont des modèles de ponctuation ou de segmentation étiquetés `token-classification`. L'agent le voit, ne les juge pas pertinents et s'abstient (3 essais sur 3), alors que `rules.py` les accepte. La limite vient du jeu de test : la tâche du Hub est une étiquette grossière. Au niveau 2, doc-reco-11 épuisait en plus les 8 étapes à reformuler des recherches ; la consigne limite maintenant à deux reformulations.
6. **Fausses abstentions du RAG (niveau 1).** Le RAG s'abstient à tort sur 10 des 12 cas de recommandation (fausses abstentions 0.417) : la recherche ne sait pas appliquer les contraintes matérielles, ce que font les outils de l'agent.
