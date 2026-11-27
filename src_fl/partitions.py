"""Partitions Non-IID_Moderate de NB05 : fonctions recopiees de notebooks/05_federated_learning.ipynb (cellule 4).

Seul le scenario retenu par NB05 (Non-IID_Moderate, models/05_fl_config.json) est reproduit. Le controle
`verifier_contre_nb05` compare les effectifs par client a results/metrics/05_partition_diagnostics.csv.
"""
import itertools

import numpy as np

CLIENTS = ['ESP32', 'RPi_Zero', 'RPi_3', 'Jetson_Nano', 'Gateway']
DOMINANT_NAMES = ['DDOS-ICMP_FLOOD', 'MIRAI-GREETH_FLOOD', 'DOS-TCP_FLOOD', 'RECON-PORTSCAN', 'BENIGN']
SCENARIO = 'Non-IID_Moderate'


def build_atomic_class_groups(y, base_partitions):
    groups = {}
    for class_id in np.unique(y):
        class_groups = []
        for base_indices in base_partitions:
            block = base_indices[y[base_indices] == class_id]
            assert block.size > 0
            class_groups.append(block.copy())
        groups[int(class_id)] = class_groups
    return groups


def closest_group_subset(class_groups, target_ratio):
    total = sum(len(group) for group in class_groups)
    candidates = []
    group_ids = range(len(class_groups))
    for subset_size in range(1, len(class_groups)):
        for subset in itertools.combinations(group_ids, subset_size):
            share = sum(len(class_groups[i]) for i in subset) / total
            candidates.append((abs(share - target_ratio),
                               abs(subset_size - len(class_groups) / 2),
                               subset))
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    return set(candidates[0][2])


def create_non_iid_moderate(y, base_partitions, seed, dominant_ids,
                            allocation_ratio=0.5):
    rng = np.random.default_rng(seed)
    atomic_groups = build_atomic_class_groups(y, base_partitions)
    client_blocks = [[] for _ in CLIENTS]
    dominant_to_client = {
        int(class_id): client_id
        for client_id, class_id in enumerate(dominant_ids)
    }

    for class_id, class_groups in atomic_groups.items():
        if class_id not in dominant_to_client:
            destinations = rng.permutation(len(CLIENTS))
            for group, destination in zip(class_groups, destinations):
                client_blocks[int(destination)].append(group)
            continue

        target_client = dominant_to_client[class_id]
        target_group_ids = closest_group_subset(class_groups, allocation_ratio)
        for group_id in sorted(target_group_ids):
            client_blocks[target_client].append(class_groups[group_id])

        remaining_group_ids = np.asarray([
            group_id for group_id in range(len(class_groups))
            if group_id not in target_group_ids
        ], dtype=np.int64)
        other_clients = np.asarray([
            client_id for client_id in range(len(CLIENTS))
            if client_id != target_client
        ], dtype=np.int64)
        rng.shuffle(remaining_group_ids)
        rng.shuffle(other_clients)
        for group_id, destination in zip(remaining_group_ids, other_clients):
            client_blocks[int(destination)].append(class_groups[int(group_id)])

    partitions = []
    for blocks in client_blocks:
        indices = np.concatenate(blocks).astype(np.int64)
        rng.shuffle(indices)
        partitions.append(indices)
    return partitions


def partitions_nb05(y_train, partitions_iid, label_classes, seed=42):
    """Partitions Non-IID_Moderate de NB05 (meme graine, memes classes dominantes)."""
    class_to_id = {str(name): i for i, name in enumerate(label_classes)}
    dominant_ids = np.asarray([class_to_id[n] for n in DOMINANT_NAMES], dtype=np.int64)
    base = [np.asarray(p, dtype=np.int64) for p in partitions_iid]
    return create_non_iid_moderate(y_train, base, seed, dominant_ids, allocation_ratio=0.5)


def verifier_contre_nb05(partitions, y_train, n_classes, diagnostics_csv):
    """Compare effectifs et nombre de classes par client a 05_partition_diagnostics.csv. Retourne les ecarts."""
    import pandas as pd
    ref = pd.read_csv(diagnostics_csv)
    ref = ref[ref['Scenario'] == SCENARIO].set_index('Client')
    ecarts = []
    for client, idx in zip(CLIENTS, partitions):
        counts = np.bincount(y_train[idx], minlength=n_classes)
        attendu = (int(ref.loc[client, 'Samples']), int(ref.loc[client, 'N_classes']))
        obtenu = (int(idx.size), int(np.count_nonzero(counts)))
        if attendu != obtenu:
            ecarts.append((client, attendu, obtenu))
    return ecarts


def separer_val_locale(partitions, fraction_val, seed):
    """Separation train/val locale de chaque client (comme Docker : 80/20), graine fixe et identique pour tous."""
    rng = np.random.default_rng(seed)
    locales = []
    for idx in partitions:
        melange = rng.permutation(idx)
        n_val = int(round(fraction_val * len(melange)))
        locales.append((np.sort(melange[n_val:]), np.sort(melange[:n_val])))
    return locales
