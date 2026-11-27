<!-- Document généré par docs/resultats_xai1000.py (notebook 08f) à partir de docs/gabarits/RESULTATS_XAI1000.md et des fichiers de results/xai_1000 : chiffres lus dans les fichiers. Ne pas modifier à la main. -->
# Résultats XAI-1000 — robustesse de l'explicabilité (complément de NB08a v2)

Document généré par `notebooks/08f_xai_1000.ipynb` (`docs/resultats_xai1000.py`) le 2026-10-15 : chaque chiffre est lu dans un fichier de `results/xai_1000/` ou de NB08a v2. **NB08a v2 et ses sorties `08v2_*` restent les résultats principaux** ; ce complément rapporte des contrôles de robustesse tels qu'ils sortent, y compris lorsqu'ils sont moins favorables.

## 1. Protocole

- Protocole écrit et commité avant l'exécution : [docs/PROTOCOLE_XAI1000.md](PROTOCOLE_XAI1000.md).
- Modèle de démonstration `models/main_model.pth` (SHA-256 `2b4e31284edc653a…`), fenêtres de 15 pas × 39 features, 34 classes.
- Échantillon commun : 1 000 fenêtres TEST (`stratified_sample`, graine 44), identiques aux fenêtres PFI de NB08a v2. Elles servent à SHAP, PFI, ECS, fidélité globale et attention. 59 d'entre elles figurent aussi parmi les 300 fenêtres SHAP de NB08a v2 (graine 42).
- Effectifs par classe : de 1 à 62 fenêtres ; 7 classes ont moins de 5 fenêtres (BACKDOOR_MALWARE, BROWSERHIJACKING, COMMANDINJECTION, RECON-PINGSWEEP, SQLINJECTION, UPLOADING_ATTACK, XSS) : leurs résultats par classe sont peu fiables.
- Versions : shap 0.43.0, torch 2.11.0+cpu, scipy 1.17.1, numpy 1.26.4.

## 2. Reproductibilité

6 contrôles PASS sur 6, effectués avant tout nouveau calcul :

| Contrôle | Résultat | Détail |
|---|---|---|
| PFI : 39 moyennes et ecarts-types egaux a 08v2_pfi_results.csv | PASS | ecart max 0.0e+00, tolerance 1e-06 |
| PFI : F1 de reference egal a NB08a v2 | PASS | 0.8259 |
| fond SHAP : ctx.fond_seq = 100 fenetres VAL (graine 43) | PASS | 100 fenetres |
| fidelite globale (classement SHAP de NB08a v2, graine 142) egale a 08v2_fidelity_check.csv | PASS | ecart max 0.0e+00 |
| ECS de NB08a v2 recalculee a partir de 08v2_artefacts.npz | PASS | 0.8941 |
| determinisme SHAP : 3 fenetres expliquees deux fois (graine 42), valeurs identiques | PASS | (34, 3, 39), 33 s |

## 3. SHAP

- KernelExplainer, protocole de `src_fl/xai.py` inchangé : moyenne temporelle de chaque fenêtre, séquence reconstruite par répétition constante, sortie softmax ; fond de 100 fenêtres VAL (graine 43), `nsamples` = 500.
- 1 000 fenêtres expliquées en 20 lots de 50 ; graine du lot = 42 + numéro du lot. Durée de calcul : 5 494 s (5,5 s par fenêtre).
- `l1_reg` lu sur l'explainer après le calcul : `auto` ; fraction des coalitions évaluées : 4,66e-07 (39 features variables) ; régularisation appliquée : AIC (l1_reg="auto" et nsamples / max_samples < 0,2).
- Part des valeurs SHAP exactement nulles (effet de la sélection) : 28,1 %.
- Top-10 SHAP : Number, Tot sum, ack_flag_number, UDP, AVG, syn_flag_number, ack_count, ICMP, Tot size, HTTPS.

## 4. PFI

- Permutation de chaque feature entre fenêtres (sur tous les pas), 5 répétitions, graine 42, sur les 1 000 fenêtres communes. F1 macro de référence : 0,8259. Durée : 18,3 s.
- Top-10 PFI : Number, Tot sum, AVG, HTTPS, ack_count, ack_flag_number, ICMP, UDP, syn_flag_number, Protocol Type.

Classements complets (importance SHAP = |SHAP| moyen sur les classes et les fenêtres ; PFI = baisse moyenne du F1 macro) :

| Feature | Rang SHAP | Importance SHAP | Rang PFI | PFI (baisse de F1) | PFI écart-type |
|---|---|---|---|---|---|
| Number | 1 | 0,010436 | 1 | 0,165609 | 0,015475 |
| Tot sum | 2 | 0,010127 | 2 | 0,159880 | 0,025499 |
| ack_flag_number | 3 | 0,009783 | 6 | 0,126237 | 0,009150 |
| UDP | 4 | 0,008783 | 8 | 0,107157 | 0,024058 |
| AVG | 5 | 0,008541 | 3 | 0,136101 | 0,013300 |
| syn_flag_number | 6 | 0,008493 | 9 | 0,097618 | 0,016678 |
| ack_count | 7 | 0,007985 | 5 | 0,127423 | 0,015988 |
| ICMP | 8 | 0,007903 | 7 | 0,118485 | 0,016761 |
| Tot size | 9 | 0,007443 | 14 | 0,084603 | 0,020775 |
| HTTPS | 10 | 0,007010 | 4 | 0,127482 | 0,017387 |
| syn_count | 11 | 0,006636 | 11 | 0,088439 | 0,011282 |
| psh_flag_number | 12 | 0,006138 | 18 | 0,070240 | 0,009251 |
| Protocol Type | 13 | 0,006011 | 10 | 0,091275 | 0,019917 |
| rst_flag_number | 14 | 0,005760 | 15 | 0,078851 | 0,020268 |
| Max | 15 | 0,005434 | 12 | 0,086589 | 0,014417 |
| Std | 16 | 0,005262 | 30 | 0,031347 | 0,017923 |
| TCP | 17 | 0,004911 | 25 | 0,049235 | 0,016413 |
| Time_To_Live | 18 | 0,004908 | 13 | 0,085465 | 0,016184 |
| HTTP | 19 | 0,004813 | 16 | 0,071408 | 0,020888 |
| Rate | 20 | 0,004590 | 27 | 0,048667 | 0,013550 |
| fin_flag_number | 21 | 0,004471 | 23 | 0,050551 | 0,016540 |
| rst_count | 22 | 0,004194 | 28 | 0,036457 | 0,014736 |
| Header_Length | 23 | 0,003848 | 24 | 0,049740 | 0,019148 |
| DNS | 24 | 0,003630 | 19 | 0,064581 | 0,012010 |
| fin_count | 25 | 0,003529 | 31 | 0,019023 | 0,001171 |
| Min | 26 | 0,003364 | 26 | 0,049204 | 0,008056 |
| SSH | 27 | 0,003206 | 29 | 0,035294 | 0,001381 |
| Variance | 28 | 0,003137 | 22 | 0,057551 | 0,005225 |
| IPv | 29 | 0,002979 | 17 | 0,070815 | 0,016858 |
| ARP | 30 | 0,002748 | 20 | 0,058484 | 0,009165 |
| LLC | 31 | 0,002536 | 21 | 0,057766 | 0,004398 |
| DHCP | 32 | 0,001887 | 32 | 0,001592 | 0,000987 |
| IGMP | 33 | 0,001854 | 34 | 0,001009 | 0,000672 |
| IRC | 34 | 0,001851 | 36 | 0,000310 | 0,000655 |
| cwr_flag_number | 35 | 0,001823 | 35 | 0,000391 | 0,000409 |
| SMTP | 36 | 0,001822 | 38 | -0,000417 | 0,000478 |
| Telnet | 37 | 0,001802 | 33 | 0,001144 | 0,000773 |
| IAT | 38 | 0,001794 | 37 | 0,000000 | 0,000000 |
| ece_flag_number | 39 | 0,001776 | 39 | -0,002103 | 0,001349 |

## 5. ECS

- **ECS_same_1000** (Spearman SHAP / PFI sur les mêmes fenêtres) : 0,8974 (p = 1,03e-14).
- Kendall τ : 0,7355 (p = 4,32e-11). Avec les importances PFI arrondies comme dans NB08a v2 : 0,8974.
- ECS de NB08a v2 (SHAP et PFI sur des fenêtres différentes) : 0,8941 (p = 1,78e-14).
- Top-10 : 9 features communes sur 10 ; seulement SHAP : Tot size ; seulement PFI : Protocol Type.
- Top-20 : 17 features communes sur 20 ; seulement SHAP : Std, TCP, Rate ; seulement PFI : IPv, DNS, ARP.
- Stabilité de SHAP lui-même (importances sur les fenêtres de NB08a v2 contre l'échantillon commun) : Spearman 0,9921 (p = 5,70e-35) ; Top-10 communs : 10 sur 10 (seulement NB08a v2 : aucune ; seulement XAI-1000 : aucune).
- Figure : [xai_1000_rangs_shap_pfi.png](../results/xai_1000/xai_1000_rangs_shap_pfi.png).

## 6. IC95 et stabilité des Top-K

- Bootstrap apparié sur les fenêtres : B = 2 000, graine 42 ; mêmes indices pour SHAP et PFI ; PFI conditionnelle aux permutations d'origine. Durée : 8,5 s.
- IC à 95 % de l'ECS_same_1000 : percentile [0,8463 ; 0,9455] ; BCa [0,8136 ; 0,9279] (calculé). Réplications sans valeur : 0.
- L'ECS de NB08a v2 est dans l'IC percentile.
- Features présentes dans le Top-10 dans au moins 90 % des réplications : 10 pour SHAP, 7 pour PFI.
- Figure : [xai_1000_ecs_bootstrap.png](../results/xai_1000/xai_1000_ecs_bootstrap.png).

Fréquence d'appartenance au Top-K sur les réplications (features apparaissant au moins une fois dans un Top-20) :

| Feature | Top-10 SHAP | Top-10 PFI | Top-20 SHAP | Top-20 PFI |
|---|---|---|---|---|
| AVG | 100,0 % | 100,0 % | 100,0 % | 100,0 % |
| ICMP | 100,0 % | 100,0 % | 100,0 % | 100,0 % |
| Number | 100,0 % | 100,0 % | 100,0 % | 100,0 % |
| Tot sum | 100,0 % | 100,0 % | 100,0 % | 100,0 % |
| ack_count | 100,0 % | 100,0 % | 100,0 % | 100,0 % |
| ack_flag_number | 100,0 % | 99,8 % | 100,0 % | 100,0 % |
| syn_flag_number | 100,0 % | 78,0 % | 100,0 % | 100,0 % |
| UDP | 100,0 % | 73,7 % | 100,0 % | 100,0 % |
| Tot size | 100,0 % | 25,0 % | 100,0 % | 99,9 % |
| HTTPS | 92,0 % | 95,8 % | 100,0 % | 100,0 % |
| syn_count | 7,9 % | 45,6 % | 100,0 % | 100,0 % |
| psh_flag_number | 0,1 % | 2,8 % | 100,0 % | 70,5 % |
| Protocol Type | 0,0 % | 49,2 % | 100,0 % | 100,0 % |
| Time_To_Live | 0,0 % | 15,2 % | 100,0 % | 91,8 % |
| Max | 0,0 % | 9,8 % | 100,0 % | 99,8 % |
| rst_flag_number | 0,0 % | 5,1 % | 100,0 % | 99,8 % |
| LLC | 0,0 % | 0,2 % | 0,0 % | 30,9 % |
| HTTP | 0,0 % | 0,1 % | 98,0 % | 93,0 % |
| Min | 0,0 % | 0,1 % | 0,0 % | 42,0 % |
| ARP | 0,0 % | 0,0 % | 0,0 % | 31,0 % |
| DNS | 0,0 % | 0,0 % | 0,0 % | 36,2 % |
| Header_Length | 0,0 % | 0,0 % | 0,0 % | 31,4 % |
| IPv | 0,0 % | 0,0 % | 0,0 % | 53,5 % |
| Rate | 0,0 % | 0,0 % | 71,2 % | 3,2 % |
| SSH | 0,0 % | 0,0 % | 0,0 % | 11,6 % |
| Std | 0,0 % | 0,0 % | 100,0 % | 4,9 % |
| TCP | 0,0 % | 0,0 % | 100,0 % | 30,6 % |
| Variance | 0,0 % | 0,0 % | 0,0 % | 36,0 % |
| fin_flag_number | 0,0 % | 0,0 % | 30,9 % | 30,0 % |
| rst_count | 0,0 % | 0,0 % | 0,0 % | 4,0 % |

## 7. Groupes

Groupes corrigés : chaque classe dans exactement un groupe ; `DDOS-SLOWLORIS` est dans DDoS seulement.

| Groupe | Classes |
|---|---|
| Injection | BACKDOOR_MALWARE, BROWSERHIJACKING, COMMANDINJECTION, SQLINJECTION, XSS |
| BENIGN | BENIGN |
| DDoS | DDOS-ACK_FRAGMENTATION, DDOS-HTTP_FLOOD, DDOS-ICMP_FLOOD, DDOS-ICMP_FRAGMENTATION, DDOS-PSHACK_FLOOD, DDOS-RSTFINFLOOD, DDOS-SLOWLORIS, DDOS-SYNONYMOUSIP_FLOOD, DDOS-SYN_FLOOD, DDOS-TCP_FLOOD, DDOS-UDP_FLOOD, DDOS-UDP_FRAGMENTATION |
| Other | DICTIONARYBRUTEFORCE, DNS_SPOOFING, MITM-ARPSPOOFING, UPLOADING_ATTACK, VULNERABILITYSCAN |
| DoS | DOS-HTTP_FLOOD, DOS-SYN_FLOOD, DOS-TCP_FLOOD, DOS-UDP_FLOOD |
| Mirai | MIRAI-GREETH_FLOOD, MIRAI-GREIP_FLOOD, MIRAI-UDPPLAIN |
| Recon | RECON-HOSTDISCOVERY, RECON-OSSCAN, RECON-PINGSWEEP, RECON-PORTSCAN |

ECS_groupe = |SHAP| moyen des classes du groupe contre PFI **globale** (définition de NB08a v2), triée du meilleur au moins bon. Les deux dernières colonnes séparent l'effet des groupes (fenêtres de NB08a v2, groupes corrigés) de celui de l'échantillon.

| Groupe | Classes | Fenêtres | ECS_groupe (SHAP groupe / PFI globale) | IC95 percentile | IC95 BCa | NB08a v2 (300 fenêtres, anciens groupes) | Classes NB08a v2 | 300 fenêtres, groupes corrigés |
|---|---|---|---|---|---|---|---|---|
| Mirai | 3 | 115 | 0,8069 | [0,7481 ; 0,8729] | [0,7249 ; 0,8557] | 0,7731 | 3 | 0,7731 |
| Other | 5 | 101 | 0,7678 | [0,6623 ; 0,7992] | [0,7184 ; 0,8112] | 0,7662 | 6 | 0,7648 |
| BENIGN | 1 | 41 | 0,7636 | [0,6633 ; 0,8113] | [0,6682 ; 0,8129] | 0,7352 | 1 | 0,7352 |
| DDoS | 12 | 482 | 0,7575 | [0,7308 ; 0,8567] | [0,6599 ; 0,7913] | 0,7630 | 12 | 0,7630 |
| DoS | 4 | 161 | 0,7281 | [0,6965 ; 0,8081] | [0,6595 ; 0,7607] | 0,7156 | 4 | 0,7156 |
| Injection | 5 | 9 | 0,6607 | [0,5625 ; 0,7579] | [0,4715 ; 0,7150] | 0,6397 | 5 | 0,6397 |
| Recon | 4 | 91 | 0,6182 | [0,5231 ; 0,6759] | [0,5263 ; 0,6763] | 0,6063 | 4 | 0,6063 |

## 8. Attention

- 1 000 fenêtres ; pas de poids moyen maximal toutes classes confondues : T7 (0,0961).
- Entropie normalisée des profils de classe (entropie ÷ 3,9069 bits) : moyenne 0,9326, de 0,7920 (XSS) à 0,9967. Classes au profil proche de l'uniforme (entropie normalisée ≥ 0,95) : 10 sur 34.
- Figure corrigée (carte et entropies sur le même axe) : [xai_1000_attention.png](../results/xai_1000/xai_1000_attention.png). Astérisque : moins de 5 fenêtres.

| Classe | n | Entropie du profil moyen (bits) | Entropie normalisée | Entropie moyenne par fenêtre | Pas max | Poids max |
|---|---|---|---|---|---|---|
| BACKDOOR_MALWARE * | 1 | 3,4356 | 0,8794 | 3,4356 | T8 | 0,1397 |
| BENIGN | 41 | 3,6213 | 0,9269 | 3,5548 | T7 | 0,1144 |
| BROWSERHIJACKING * | 3 | 3,5552 | 0,9100 | 3,4934 | T3 | 0,1236 |
| COMMANDINJECTION * | 2 | 3,6349 | 0,9304 | 3,5562 | T3 | 0,1085 |
| DDOS-ACK_FRAGMENTATION | 29 | 3,7599 | 0,9624 | 3,7576 | T10 | 0,0942 |
| DDOS-HTTP_FLOOD | 19 | 3,5287 | 0,9032 | 3,5127 | T9 | 0,1154 |
| DDOS-ICMP_FLOOD | 62 | 3,7027 | 0,9477 | 3,6962 | T6 | 0,1052 |
| DDOS-ICMP_FRAGMENTATION | 32 | 3,5844 | 0,9175 | 3,5826 | T4 | 0,1161 |
| DDOS-PSHACK_FLOOD | 47 | 3,5759 | 0,9153 | 3,5706 | T5 | 0,1199 |
| DDOS-RSTFINFLOOD | 50 | 3,6999 | 0,9470 | 3,6970 | T5 | 0,0991 |
| DDOS-SLOWLORIS | 14 | 3,6745 | 0,9405 | 3,6272 | T6 | 0,1062 |
| DDOS-SYNONYMOUSIP_FLOOD | 49 | 3,8939 | 0,9967 | 3,8571 | T1 | 0,0756 |
| DDOS-SYN_FLOOD | 49 | 3,7989 | 0,9724 | 3,6534 | T2 | 0,0947 |
| DDOS-TCP_FLOOD | 46 | 3,8645 | 0,9891 | 3,6882 | T3 | 0,0818 |
| DDOS-UDP_FLOOD | 55 | 3,8278 | 0,9797 | 3,7816 | T9 | 0,0900 |
| DDOS-UDP_FRAGMENTATION | 30 | 3,5853 | 0,9177 | 3,5836 | T6 | 0,1147 |
| DICTIONARYBRUTEFORCE | 7 | 3,5543 | 0,9097 | 3,4495 | T4 | 0,1304 |
| DNS_SPOOFING | 30 | 3,6678 | 0,9388 | 3,5973 | T6 | 0,0995 |
| DOS-HTTP_FLOOD | 29 | 3,6845 | 0,9431 | 3,6741 | T8 | 0,0932 |
| DOS-SYN_FLOOD | 36 | 3,7804 | 0,9676 | 3,7001 | T3 | 0,0981 |
| DOS-TCP_FLOOD | 47 | 3,8774 | 0,9924 | 3,7853 | T3 | 0,0798 |
| DOS-UDP_FLOOD | 49 | 3,7120 | 0,9501 | 3,6355 | T7 | 0,0990 |
| MIRAI-GREETH_FLOOD | 41 | 3,6435 | 0,9326 | 3,6354 | T7 | 0,1046 |
| MIRAI-GREIP_FLOOD | 36 | 3,6174 | 0,9259 | 3,6118 | T8 | 0,1017 |
| MIRAI-UDPPLAIN | 38 | 3,5224 | 0,9016 | 3,5190 | T7 | 0,1107 |
| MITM-ARPSPOOFING | 32 | 3,5887 | 0,9186 | 3,5419 | T8 | 0,1077 |
| RECON-HOSTDISCOVERY | 31 | 3,6115 | 0,9244 | 3,5743 | T9 | 0,1119 |
| RECON-OSSCAN | 29 | 3,5276 | 0,9029 | 3,4504 | T10 | 0,1256 |
| RECON-PINGSWEEP * | 1 | 3,7402 | 0,9573 | 3,7402 | T4 | 0,1111 |
| RECON-PORTSCAN | 30 | 3,5900 | 0,9189 | 3,4875 | T8 | 0,1076 |
| SQLINJECTION * | 2 | 3,5926 | 0,9196 | 3,5494 | T9 | 0,1237 |
| UPLOADING_ATTACK * | 1 | 3,7123 | 0,9502 | 3,7123 | T6 | 0,1097 |
| VULNERABILITYSCAN | 31 | 3,6208 | 0,9268 | 3,4922 | T8 | 0,1139 |
| XSS * | 1 | 3,0943 | 0,7920 | 3,0943 | T9 | 0,2052 |

**Bonus exploratoire (attribution par pas de temps, GradientExplainer)** : calculé.
Sur les 300 premières fenêtres de l'échantillon commun (`nsamples` = 200, graine 42, durée 1 737 s) : Spearman entre l'importance par feature et KernelSHAP = 0,9154 (p = 3,39e-16) ; Spearman entre le profil temporel et l'attention moyenne = -0,1036 (p = 7,13e-01) ; pas maximal T2 (gradient) et T6 (attention). Top-5 par gradient : Tot sum, AVG, ack_flag_number, Tot size, ack_count. Résultat exploratoire, sans conclusion principale.

## 9. Fidélité globale

K features masquées par la constante du fond SHAP, contre K features aléatoires (5 tirages, graine 142, identiques pour les deux classements). Ratio = SHAP_drop / Random_drop. Ratio supérieur à un : 4 valeurs de K sur 4 avec le classement de NB08a v2, 4 sur 4 avec celui de XAI-1000. Figure : [xai_1000_fidelite_globale.png](../results/xai_1000/xai_1000_fidelite_globale.png).

| Classement | K | F1 sans masque | F1 masque SHAP | F1 masque aléatoire (écart-type) | SHAP_drop | Random_drop | Ratio |
|---|---|---|---|---|---|---|---|
| (i) SHAP NB08a v2 | 5 | 0,8259 | 0,3858 | 0,6029 (0,0705) | 0,4401 | 0,2230 | 1,9738 |
| (i) SHAP NB08a v2 | 10 | 0,8259 | 0,1635 | 0,4353 (0,0813) | 0,6624 | 0,3906 | 1,6959 |
| (i) SHAP NB08a v2 | 15 | 0,8259 | 0,1475 | 0,3207 (0,0630) | 0,6785 | 0,5052 | 1,3430 |
| (i) SHAP NB08a v2 | 20 | 0,8259 | 0,0878 | 0,2351 (0,0507) | 0,7381 | 0,5908 | 1,2495 |
| (ii) SHAP XAI-1000 | 5 | 0,8259 | 0,3858 | 0,6029 (0,0705) | 0,4401 | 0,2230 | 1,9738 |
| (ii) SHAP XAI-1000 | 10 | 0,8259 | 0,1635 | 0,4353 (0,0813) | 0,6624 | 0,3906 | 1,6959 |
| (ii) SHAP XAI-1000 | 15 | 0,8259 | 0,1475 | 0,3207 (0,0630) | 0,6785 | 0,5052 | 1,3430 |
| (ii) SHAP XAI-1000 | 20 | 0,8259 | 0,0878 | 0,2351 (0,0507) | 0,7381 | 0,5908 | 1,2495 |

## 10. Fidélité locale

(i) Les 30 alertes de NB08a v2, relues sans recalcul. (ii) Les 959 fenêtres expliquées prédites comme attaque (909 bien classées, 50 mal classées ; 41 prédites BENIGN, hors champ) : top-k SHAP de la classe prédite remplacées par la valeur de fond, contre k features aléatoires (5 tirages, graine 42). « SHAP > hasard » : baisse top-k supérieure à la baisse aléatoire moyenne ; IC95 de Wilson. Durée : 19,6 s.

| Ensemble | k | n | Baisse top-k | Baisse hasard | Ratio | SHAP > hasard | Part | IC95 Wilson |
|---|---|---|---|---|---|---|---|---|
| (i) 30 alertes NB08a v2 (relues) | 1 | 30 | 0,5117 | 0,0802 | 6,3816 | 25 | 83,3 % | [66,4 % ; 92,7 %] |
| (i) 30 alertes NB08a v2 (relues) | 3 | 30 | 0,8446 | 0,1345 | 6,2782 | 29 | 96,7 % | [83,3 % ; 99,4 %] |
| (i) 30 alertes NB08a v2 (relues) | 5 | 30 | 0,8820 | 0,2229 | 3,9569 | 29 | 96,7 % | [83,3 % ; 99,4 %] |
| (i) 30 alertes NB08a v2 (relues) | 10 | 30 | 0,9104 | 0,4667 | 1,9506 | 28 | 93,3 % | [78,7 % ; 98,2 %] |
| (ii) toutes les fenetres predites attaque | 1 | 959 | 0,5154 | 0,1143 | 4,5081 | 834 | 87,0 % | [84,7 % ; 88,9 %] |
| (ii) toutes les fenetres predites attaque | 3 | 959 | 0,8211 | 0,1640 | 5,0081 | 919 | 95,8 % | [94,4 % ; 96,9 %] |
| (ii) toutes les fenetres predites attaque | 5 | 959 | 0,8680 | 0,2405 | 3,6091 | 918 | 95,7 % | [94,3 % ; 96,8 %] |
| (ii) toutes les fenetres predites attaque | 10 | 959 | 0,9281 | 0,4362 | 2,1278 | 921 | 96,0 % | [94,6 % ; 97,1 %] |
| (ii) bien classees | 1 | 909 | 0,5205 | 0,1094 | 4,7556 | 802 | 88,2 % | [86,0 % ; 90,2 %] |
| (ii) bien classees | 3 | 909 | 0,8327 | 0,1590 | 5,2365 | 877 | 96,5 % | [95,1 % ; 97,5 %] |
| (ii) bien classees | 5 | 909 | 0,8770 | 0,2323 | 3,7753 | 873 | 96,0 % | [94,6 % ; 97,1 %] |
| (ii) bien classees | 10 | 909 | 0,9404 | 0,4411 | 2,1323 | 877 | 96,5 % | [95,1 % ; 97,5 %] |
| (ii) mal classees | 1 | 50 | 0,4226 | 0,2030 | 2,0821 | 32 | 64,0 % | [50,1 % ; 75,9 %] |
| (ii) mal classees | 3 | 50 | 0,6112 | 0,2539 | 2,4071 | 42 | 84,0 % | [71,5 % ; 91,7 %] |
| (ii) mal classees | 5 | 50 | 0,7047 | 0,3897 | 1,8081 | 45 | 90,0 % | [78,6 % ; 95,7 %] |
| (ii) mal classees | 10 | 50 | 0,7044 | 0,3477 | 2,0258 | 44 | 88,0 % | [76,2 % ; 94,4 %] |

## 11. Exemples

Alertes de NB08a v2 (valeurs relues) : correcte de plus haut score, correcte de plus faible score, et les 2 erreurs du modèle (4 exemples, aucun cas incorrect retiré).

| Alerte | Cas | Classe réelle | Classe prédite | Score | Top 5 SHAP (signe et valeur) | Pas d'attention max | Poids |
|---|---|---|---|---|---|---|---|
| A06 | correcte, score le plus haut | MIRAI-UDPPLAIN | MIRAI-UDPPLAIN | 1,0000 | UDP (+0,402015) ; Tot sum (+0,168239) ; Number (+0,063601) ; AVG (+0,056139) ; Tot size (+0,047395) | T7 | 0,1096 |
| A01 | correcte, score le plus bas | XSS | XSS | 0,3410 | HTTPS (+0,026149) ; Number (-0,020176) ; HTTP (-0,016649) ; AVG (+0,016484) ; Rate (+0,015685) | T9 | 0,2052 |
| A17 | erreur du modele | UPLOADING_ATTACK | BACKDOOR_MALWARE | 0,4425 | DNS (+0,064078) ; Rate (+0,064068) ; Time_To_Live (+0,054602) ; TCP (+0,045914) ; Tot size (+0,039906) | T6 | 0,1097 |
| A26 | erreur du modele | BENIGN | COMMANDINJECTION | 0,3468 | HTTP (-0,017081) ; HTTPS (-0,016799) ; DNS (-0,012711) ; Number (+0,008551) ; ack_flag_number (+0,007904) | T3 | 0,2182 |

## 12. Comparaison avec NB08a v2

| Mesure | NB08a v2 | XAI-1000 |
|---|---|---|
| Fenêtres SHAP | 300 | 1 000 |
| Fenêtres PFI | 1 000 | 1 000 |
| ECS globale (Spearman SHAP / PFI) | 0,8941 | 0,8974 |
| IC95 percentile de l’ECS | — | [0,8463 ; 0,9455] |
| Features communes aux Top-20 SHAP et PFI | 17 | 17 |
| Pas d’attention moyen maximal | T7 | T7 |
| Entropie moyenne des profils de classe (bits) | 3,6389 | 3,6436 |
| Fidélité globale K = 5 : ratio SHAP / hasard | 1,9738 | 1,9738 |
| Fidélité globale K = 10 : ratio SHAP / hasard | 1,6959 | 1,6959 |
| Fidélité globale K = 15 : ratio SHAP / hasard | 1,3430 | 1,3430 |
| Fidélité globale K = 20 : ratio SHAP / hasard | 1,2495 | 1,2495 |
| Fidélité locale k = 1 : part SHAP > hasard | 83,3 % | 87,0 % |
| Fidélité locale k = 3 : part SHAP > hasard | 96,7 % | 95,8 % |
| Fidélité locale k = 5 : part SHAP > hasard | 96,7 % | 95,7 % |
| Fidélité locale k = 10 : part SHAP > hasard | 93,3 % | 96,0 % |

## 13. Réponses aux questions de conclusion

Règles de lecture fixées dans le protocole avant l'exécution.

1. **Cohérence SHAP / PFI** : sur les mêmes fenêtres, ECS = 0,8974, IC95 percentile [0,8463 ; 0,9455], BCa [0,8136 ; 0,9279] ; l'ECS de NB08a v2 (0,8941) est dans cet intervalle.
2. **Stabilité sur les mêmes fenêtres** : Spearman SHAP NB08a v2 / XAI-1000 = 0,9921, Top-10 communs 10 sur 10 ; features dans le Top-10 d'au moins 90 % des réplications : 10 (SHAP), 7 (PFI).
3. **Significativité** : p = 1,03e-14 (seuil 0,05) et IC95 percentile [0,8463 ; 0,9455] : concordance significative selon la règle fixée.
4. **Top-K contre hasard** : ratio supérieur à un pour 4 valeurs de K sur 4 (classement XAI-1000) et 4 sur 4 (classement NB08a v2).
5. **Fidélité locale** : sur les 959 fenêtres prédites attaque, la borne basse de Wilson dépasse 0,50 pour 4 valeurs de k sur 4.
6. **Apport temporel de l'attention** : 10 profils de classe sur 34 sont proches de l'uniforme (entropie normalisée moyenne 0,9326) ; bonus GradientExplainer (exploratoire) : calculé, Spearman profil temporel / attention = -0,1036.
7. **Reproductibilité** : 6 contrôles de reproductibilité PASS sur 6 ; audit complet : 44 PASS sur 44 contrôles (`results/xai_1000/xai_1000_audit.txt`).

## 14. Perspectives

- KernelSHAP porte sur la moyenne temporelle des fenêtres ; l'attribution par pas de temps et par feature n'est explorée ici que par GradientExplainer, sur un sous-échantillon, à titre exploratoire.
- La sélection AIC de `l1_reg="auto"` met à zéro une partie des valeurs SHAP ; une comparaison avec `l1_reg=False` (sans sélection) demanderait un nouveau calcul SHAP complet.
- Le bootstrap est conditionnel aux permutations de la PFI ; tirer de nouvelles permutations à chaque réplication demanderait de nouvelles prédictions du modèle.
- Les classes de moins de 5 fenêtres limitent les conclusions par classe (attention, groupes Injection et Other).
