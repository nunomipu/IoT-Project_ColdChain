#!/usr/bin/env python3
"""train tinyml decision tree on stratified episode split and export c++ header."""

import os
import time
import numpy as np
import pandas as pd
from sklearn.tree import DecisionTreeClassifier, _tree
from sklearn.metrics import accuracy_score, f1_score, confusion_matrix

FEATURES = ["temp_c", "humidity_pct", "door_dist_cm", "light_lux", "pir_motion", "vib_rms"]
CLASS_LABELS = {
    0: "NORMAL_OPERATION",
    1: "VALID_CARGO_LOADING",
    2: "ALARM_DOOR_AJAR_LEAK",
    3: "ALARM_COMPRESSOR_DEGRADATION",
}


def tree_to_cpp_code(clf: DecisionTreeClassifier, feature_names: list[str], indent: str = "    ") -> tuple[str, int, int]:
    """Convert decision tree to C++ if/else rules."""
    tree_ = clf.tree_
    feature_name = [
        f"v_{feature_names[i]}" if i != _tree.TREE_UNDEFINED else "undefined!"
        for i in tree_.feature
    ]

    def uniform_class(node: int) -> int | None:
        if tree_.feature[node] == _tree.TREE_UNDEFINED:
            return int(np.argmax(tree_.value[node][0]))
        left_cls = uniform_class(tree_.children_left[node])
        right_cls = uniform_class(tree_.children_right[node])
        if left_cls is not None and left_cls == right_cls:
            return left_cls
        return None

    lines = []
    leaf_count = 0
    max_effective_depth = 0

    def recurse(node: int, depth: int, level: int):
        nonlocal leaf_count, max_effective_depth
        pad = indent * depth
        collapsed = uniform_class(node)
        if collapsed is not None:
            leaf_count += 1
            if level > max_effective_depth:
                max_effective_depth = level
            class_name = CLASS_LABELS.get(collapsed, "UNKNOWN")
            lines.append(f"{pad}predicted_class = {collapsed}; // {class_name}")
            return
        name = feature_name[node]
        threshold = tree_.threshold[node]
        lines.append(f"{pad}if ({name} <= {threshold:.4f}f) {{")
        recurse(tree_.children_left[node], depth + 1, level + 1)
        lines.append(f"{pad}}}")
        lines.append(f"{pad}else {{")
        recurse(tree_.children_right[node], depth + 1, level + 1)
        lines.append(f"{pad}}}")

    recurse(0, 2, 0)
    return "\n".join(lines), max_effective_depth, leaf_count


def generate_cpp_header(clf: DecisionTreeClassifier, accuracy: float, f1: float, n_samples: int) -> tuple[str, int, int]:
    body_code, eff_depth, eff_leaves = tree_to_cpp_code(clf, FEATURES)
    header = f"""#ifndef __TINYML_MODEL_H__
#define __TINYML_MODEL_H__

// TinyML decision tree (depth={eff_depth}, leaves={eff_leaves})
// Accuracy: {accuracy * 100:.2f}%, Macro F1: {f1 * 100:.2f}%

#include <Arduino.h>
#include <stdint.h>

static inline const char* get_tinyml_label(int class_id) {{
    switch (class_id) {{
        case 0: return "NORMAL_OPERATION";
        case 1: return "VALID_CARGO_LOADING";
        case 2: return "ALARM_DOOR_AJAR_LEAK";
        case 3: return "ALARM_COMPRESSOR_DEGRADATION";
        default: return "UNKNOWN";
    }}
}}

static inline int run_tinyml_inference(
    float temp_c,
    float humidity_pct,
    float door_dist_cm,
    float light_lux,
    int pir_motion,
    float vib_rms,
    uint32_t* infer_time_us
) {{
    volatile float v_temp_c = temp_c;
    volatile float v_humidity_pct = humidity_pct;
    volatile float v_door_dist_cm = door_dist_cm;
    volatile float v_light_lux = light_lux;
    volatile int   v_pir_motion = pir_motion;
    volatile float v_vib_rms = vib_rms;
    volatile int   predicted_class = 0;

    uint32_t t_start = micros();
    for (int iter = 0; iter < 100; ++iter) {{
{body_code}
    }}
    uint32_t total_us = micros() - t_start;

    if (infer_time_us != nullptr) {{
        *infer_time_us = total_us;
    }}
    return predicted_class;
}}

#endif // __TINYML_MODEL_H__
"""
    return header, eff_depth, eff_leaves


def train_and_export(
    csv_path: str,
    header_out_path: str | None = None,
    max_depth: int = 5,
    min_samples_leaf: int = 15,
) -> dict:
    df = pd.read_csv(csv_path)
    X = df[FEATURES].values
    y = df["class_id"].values

    if "episode_id" in df.columns and df["episode_id"].notna().all():
        # 80/20 episode split
        test_eps = set()
        for cid in sorted(df["class_id"].unique()):
            c_eps = sorted(df.loc[df["class_id"] == cid, "episode_id"].unique())
            if len(c_eps) > 1:
                for idx, ep in enumerate(c_eps):
                    if idx % 5 == 2:
                        test_eps.add(ep)
        test_mask = df["episode_id"].isin(test_eps).values
        train_mask = ~test_mask
        X_train, y_train = X[train_mask], y[train_mask]
        X_test, y_test = X[test_mask], y[test_mask]
    else:
        n_train = int(len(df) * 0.80)
        X_train, y_train = X[:n_train], y[:n_train]
        X_test, y_test = X[n_train:], y[n_train:]

    t0 = time.perf_counter()
    clf = DecisionTreeClassifier(
        max_depth=max_depth,
        min_samples_leaf=min_samples_leaf,
        random_state=42,
    )
    clf.fit(X_train, y_train)
    train_ms = (time.perf_counter() - t0) * 1000.0

    for _ in range(5):
        clf.predict(X_test[:1])

    t1 = time.perf_counter()
    y_pred = clf.predict(X_test)
    batch_infer_us = ((time.perf_counter() - t1) * 1e6) / max(1, len(X_test))

    t2 = time.perf_counter()
    for i in range(len(X_test)):
        clf.predict(X_test[i : i + 1])
    single_infer_us = ((time.perf_counter() - t2) * 1e6) / max(1, len(X_test))

    acc = float(accuracy_score(y_test, y_pred))
    f1 = float(f1_score(y_test, y_pred, average="macro"))
    cm = confusion_matrix(y_test, y_pred).tolist()
    n_correct = int((y_test == y_pred).sum())

    cpp_header, eff_depth, eff_leaves = generate_cpp_header(clf, acc, f1, len(df))
    if header_out_path:
        os.makedirs(os.path.dirname(header_out_path), exist_ok=True)
        with open(header_out_path, "w", encoding="utf-8") as f:
            f.write(cpp_header)

    return {
        "accuracy_pct": round(acc * 100.0, 2),
        "f1_pct": round(f1 * 100.0, 2),
        "n_train": int(len(y_train)),
        "n_test": int(len(y_test)),
        "n_correct": n_correct,
        "train_ms": round(train_ms, 2),
        "infer_us": round(single_infer_us, 2),
        "batch_infer_us": round(batch_infer_us, 2),
        "depth": int(eff_depth),
        "leaves": int(eff_leaves),
        "samples": len(df),
        "confusion_matrix": cm,
        "cpp_header": cpp_header,
        "header_path": header_out_path or "(Dry Run — Not Exported)",
    }


def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    root_dir = os.path.dirname(base_dir)
    csv_path = os.path.join(base_dir, "coldchain_dataset.csv")
    if not os.path.exists(csv_path):
        from dataset_generator import main as gen_main
        gen_main()

    header_out = os.path.join(root_dir, "YoloUNO_PlatformIO", "include", "tinyml_model.h")
    metrics = train_and_export(csv_path, header_out, max_depth=5)
    print(f"[TinyML Trainer] Model trained on {metrics['samples']} samples (Stratified Episode Split: train={metrics['n_train']}, test={metrics['n_test']}):")
    print(f"  -> Out-of-Episode Test Accuracy: {metrics['accuracy_pct']}% ({metrics['n_correct']}/{metrics['n_test']}) | Macro F1: {metrics['f1_pct']}%")
    print(f"  -> Tree Depth: {metrics['depth']} | Leaves: {metrics['leaves']}")
    print(f"  -> Exported C/C++ header to: {metrics['header_path']}")


if __name__ == "__main__":
    main()
