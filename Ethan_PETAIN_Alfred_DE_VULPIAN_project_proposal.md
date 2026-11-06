# **Thème : "Conseiller de modèles Hugging Face"**
> un assistant qui recommande des modèles ouverts selon la tâche visée et la configuration matérielle de l'utilisateur *(RAM, GPU/VRAM, langue, licence, latence)*.

**Corpus RAG** : un instantané figé et daté d'environ 500 fiches de modèles Hugging Face *(model cards)* couvrant une dizaine de tâches *(LLM conversationnels, embeddings, classification, traduction, reconnaissance vocale…)*, avec la documentation du Hub sur la quantification et les licences, et des résultats de benchmarks publics *(MTEB, scores déclarés dans les fiches)*.

**Outils de l'agent :** recherche de modèles *(API du Hub ou instantané)*, estimation de la mémoire nécessaire à partir du nombre de paramètres et de la taille des fichiers quantifiés, vérification de compatibilité par des règles métier codées *(mémoire suffisante, licence autorisée, tâche et langue correspondantes)*, et comparaison de benchmarks.

**Actions soumises à confirmation :** l'écriture de la configuration du projet *(ou de la shortlist)* et le téléchargement des poids du modèle *(plusieurs Go, irréversible)*.

**Évaluation :** les recommandations finales sont vérifiées par du code au regard des contraintes de l'utilisateur *(le modèle proposé doit faire partie de l'ensemble des modèles acceptables)*, ce qui rend les résultats reproductibles avec python eval.py.