## 9. Précisions pour la v2

Les sections précédentes restent valables pour l'historique (run Docker v1 décrit plus haut). Pour la v2 :

- **Modèle.** Un modèle unique, MSCNN-BiLSTM-Attention ({{mod.params}} paramètres), dans la simulation, le runtime Docker et les démos. Il est fixé dans `config/modele_demo.json` (lu, jamais réécrit ; SHA-256 `{{mod.sha}}…`) : F1-macro validation {{mod.f1_val}}, test {{mod.f1_test}}.
- **Runs multi-agents.** Les runs de la v2 sont les {{f3.n_scenarios}} runs Docker v2 (`docker/output/run_<scénario>/`, `docker/RESULTATS_FIX3.md`).
  - Critères (c), (d) et (e) satisfaits partout ; (a') satisfait pour {{f3.ok.a_prime_linux_bit_a_bit}} scénarios sur {{f3.n_scenarios}}.
  - Les écarts sont expliqués : plateforme Windows / Linux, ordre de tirage du bruit corrigé pour les runs futurs, entraînement non reproductible.
  - Les pages FL Security et Intelligence du dashboard montrent encore le run v1, signalé comme historique ; le système v2 est sur les pages « Système v2 ».
- **NB09 v2.** `notebooks/09_fl_chain_mas_v2.ipynb` écrit sous de nouveaux noms (`results/metrics/09v2_*`, `results/figures/09v2_*`). Les sorties `09_*` de l'ancien NB09 ne sont ni lues ni écrites.
- **Rapport d'incident.** Rapport hybride du LLM v2 : DETECT écrit par le code, ANALYSIS, RESPOND et RECOVER rédigées par le LLM. Le choix des démos est lu dans `results/metrics/fix4c_resume.json` (`rapport_demo` = `{{f4c.rapport_demo}}`, {{f4c.criteres_ok}} critères sur {{f4c.criteres_n}}). Sans serveur LLM v2, le rapport à gabarits est affiché comme tel.
- **Verify on Blockchain.** Le lecteur lit la chaîne v2 (port `18545`) avec l'interpréteur de `C:\PFE_IOT\env_v2`. Il n'interroge que le contrat épinglé de chacun des trois runs Docker v2. Les références locales viennent des registres du run : racines de Merkle recalculées, hash des modèles globaux, votes, confiance et exclusions. L'environnement v1 `env_besu` n'est plus utilisé.
- **Paramètres du protocole dans le dashboard.** Ils sont lus dans `src_fl/config_byzantin.json` (`protocole_agents`), source unique de la v2 ; `docker/.env` n'est plus ouvert. Les empreintes épinglées de `docker/agent/contracts.py` et de `FLTrustRegistry.sol` sont celles des fichiers actuels, inchangés depuis le run Docker v2.
- **Mode présentation de demo_lab.** La mini-simulation utilise un sign-flip ×{{demo.k_presentation}}, affiché à l'écran. Avec la valeur commune ×{{b.k_commun}} (`src_fl/config_byzantin.json`), le vote ne rejette pas l'attaquant ; les tests de rejet utilisaient déjà la même intensité.
- **Environnement des démos.** Python de `C:\PFE_IOT\env_v2`, pour SHAP sur l'instance affichée et pour la lecture de la chaîne.
