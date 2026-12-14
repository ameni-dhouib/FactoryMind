"""Import alerts produced by the companion project `pulseguard`.

That project stores one row per alarm second in its SQLite warehouse (`fact_alert`).
Here we compress them into *alert episodes* (consecutive alarms, gaps <= 5 s) and
export two small CSV files that are committed to this repository, so the assistant
works out of the box without re-running the ML pipeline:

    data/runs.csv            one row per monitoring run (SKAB experiment)
    data/alert_episodes.csv  one row per alert episode
    data/rules.csv           the readable IF/THEN rules that explain the alerts

Run:  python -m factorykg.import_alerts --warehouse ../pulseguard/data/warehouse.db
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import pandas as pd

from .config import DATA_DIR

MAX_GAP_S = 5


def export(warehouse: Path, out_dir: Path = DATA_DIR) -> tuple[int, int]:
    con = sqlite3.connect(warehouse)
    runs = pd.read_sql(
        """SELECT e.experiment_id AS run_id, e.file, e.family, e.description,
                  MIN(l.ts) AS start_ts, MAX(l.ts) AS end_ts, COUNT(*) AS duration_s,
                  MIN(CASE WHEN l.anomaly = 1 THEN l.ts END) AS fault_start_ts
           FROM dim_experiment e JOIN fact_label l USING (experiment_id)
           GROUP BY e.experiment_id ORDER BY e.experiment_id""", con)
    alerts = pd.read_sql(
        """SELECT a.experiment_id AS run_id, a.ts, a.step, a.model, a.score, a.rule, l.anomaly
           FROM fact_alert a JOIN fact_label l USING (experiment_id, step)
           ORDER BY a.experiment_id, a.step""", con)
    con.close()

    alerts["new_episode"] = alerts.groupby("run_id")["step"].diff().fillna(MAX_GAP_S + 1) > MAX_GAP_S
    alerts["episode"] = alerts["new_episode"].cumsum()
    alerts["rule_id"] = alerts["rule"].fillna("").str.split(":").str[0]

    def summarise(g: pd.DataFrame) -> pd.Series:
        rules = g.loc[g.rule_id != "", "rule_id"]
        return pd.Series({
            "run_id": g.run_id.iloc[0],
            "start_ts": g.ts.min(), "end_ts": g.ts.max(),
            "duration_s": int(g.step.max() - g.step.min() + 1),
            "peak_score": round(float(g.score.max()), 3),
            "model": g.model.iloc[0],
            "main_rule": rules.mode().iloc[0] if len(rules) else "",
            # an episode is "confirmed" if most of its seconds overlap a labelled fault
            "confirmed": bool(g.anomaly.mean() >= 0.5),
        })

    episodes = alerts.groupby("episode").apply(summarise, include_groups=False).reset_index(drop=True)
    episodes.insert(0, "alert_id", [f"AL-{i + 1:04d}" for i in range(len(episodes))])
    rules = (alerts.loc[alerts.rule_id != "", ["rule_id", "rule"]].drop_duplicates("rule_id")
             .assign(condition=lambda d: d["rule"].str.split(": ", n=1).str[1])
             .drop(columns="rule").sort_values("rule_id"))
    out_dir.mkdir(parents=True, exist_ok=True)
    rules.to_csv(out_dir / "rules.csv", index=False)
    runs.to_csv(out_dir / "runs.csv", index=False)
    episodes.to_csv(out_dir / "alert_episodes.csv", index=False)
    return len(runs), len(episodes)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--warehouse", type=Path, required=True)
    args = p.parse_args()
    n_runs, n_eps = export(args.warehouse)
    print(f"exported {n_runs} runs and {n_eps} alert episodes to {DATA_DIR}")


if __name__ == "__main__":
    main()
