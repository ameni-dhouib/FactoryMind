"""Build the knowledge graph (the ABox) from the CSV files in data/.

The *sensor data and alerts are real* (SKAB water-pump testbed, processed by the
companion anomaly-detection project). The *plant layout* (2 lines, 5 pumps) is
simulated: each SKAB experiment family is assigned to one pump so that the graph
looks like a small factory.

Run:  python -m factorykg.build_graph
"""
from __future__ import annotations

import pandas as pd
from rdflib import RDF, RDFS, XSD, Graph, Literal, Namespace

from . import config as C

SF = Namespace("http://example.org/smart-factory#")
SOSA = Namespace("http://www.w3.org/ns/sosa/")

# ----------------------------------------------------- simulated plant layout
LINES = {
    "LineA": "Line A - raw water intake",
    "LineB": "Line B - treated water distribution",
}
PUMPS = {  # tag: (line, rated power kW, installation date)
    "P-101": ("LineA", 5.5, "2019-04-12"),
    "P-102": ("LineA", 5.5, "2019-04-12"),
    "P-201": ("LineB", 7.5, "2020-01-20"),
    "P-202": ("LineB", 7.5, "2020-01-20"),
    "P-203": ("LineB", 4.0, "2021-06-03"),
}
SENSORS = {  # SKAB column: (short id, observed property, unit)
    "Accelerometer1RMS": ("ACC1", "Vibration", "g"),
    "Accelerometer2RMS": ("ACC2", "Vibration", "g"),
    "Current": ("CUR", "MotorCurrent", "A"),
    "Voltage": ("VOLT", "MotorVoltage", "V"),
    "Pressure": ("PRES", "Pressure", "bar"),
    "Temperature": ("TMOT", "MotorTemperature", "degC"),
    "Thermocouple": ("TFLU", "FluidTemperature", "degC"),
    "Volume Flow RateRMS": ("FLOW", "FlowRate", "L/min"),
}
FAULTS = {  # SKAB experiment description -> fault type individual
    "Valve closed at the pump inlet": ("ClosedInletValve", "closed inlet valve"),
    "Valve closed at the pump outlet": ("ClosedOutletValve", "closed outlet valve"),
    "Fluid leaks and additions": ("FluidLeak", "fluid leak"),
    "Rotor imbalance": ("RotorImbalance", "rotor imbalance"),
    "Slow increase of water in circuit": ("WaterLevelIncrease", "water level increase"),
    "Sudden increase of water in circuit": ("WaterLevelIncrease", "water level increase"),
    "Cavitation": ("Cavitation", "cavitation"),
    "Fluid temperature increase": ("FluidHeating", "fluid heating"),
}


def fault_of(description: str) -> tuple[str, str]:
    for prefix, fault in FAULTS.items():
        if description.startswith(prefix):
            return fault
    raise ValueError(f"unknown fault description: {description}")


def pump_of(file: str) -> str:
    family, name = file.split("/")
    n = int(name.removesuffix(".csv"))
    if family == "valve1":
        return "P-101"
    if family == "valve2":
        return "P-102"
    if n <= 4 or n in (10, 11):
        return "P-201"   # leaks and water level
    if n <= 9:
        return "P-202"   # rotor imbalance
    return "P-203"       # cavitation, heating


def uri(kind: str, ident: str):
    return SF[f"{kind}_{ident}".replace("-", "_")]


def dt(ts: str) -> Literal:
    return Literal(pd.Timestamp(ts).isoformat(), datatype=XSD.dateTime)


def build() -> Graph:
    g = Graph()
    g.bind("sf", SF)
    g.bind("sosa", SOSA)

    plant = SF.Plant_Demo
    g.add((plant, RDF.type, SF.Plant))
    g.add((plant, RDFS.label, Literal("Demo water treatment plant")))
    for line, label in LINES.items():
        g.add((SF[line], RDF.type, SF.ProductionLine))
        g.add((SF[line], RDFS.label, Literal(label)))
        g.add((SF[line], SF.partOf, plant))

    for tag, (line, power, installed) in PUMPS.items():
        m = uri("Pump", tag)
        g.add((m, RDF.type, SF.Pump))
        g.add((m, RDFS.label, Literal(f"Centrifugal pump {tag}")))
        g.add((m, SF.tag, Literal(tag)))
        g.add((m, SF.partOf, SF[line]))
        g.add((m, SF.ratedPowerKW, Literal(power, datatype=XSD.decimal)))
        g.add((m, SF.installationDate, Literal(installed, datatype=XSD.date)))
        for col, (sid, prop, unit) in SENSORS.items():
            s = uri("Sensor", f"{tag}_{sid}")
            g.add((s, RDF.type, SOSA.Sensor))
            g.add((s, RDFS.label, Literal(f"{tag} {sid} ({col})")))
            g.add((s, SOSA.observes, SF[prop]))
            g.add((s, SOSA.isHostedBy, m))
            g.add((s, SF.unit, Literal(unit)))
            g.add((m, SOSA.hosts, s))

    for _, (fid, label) in FAULTS.items():
        g.add((SF[fid], RDF.type, SF.FaultType))
        g.add((SF[fid], RDFS.label, Literal(label)))

    detector = SF.Detector_Autoencoder
    g.add((detector, RDF.type, SF.Detector))
    g.add((detector, RDFS.label, Literal("Autoencoder (MLP)")))

    rules = pd.read_csv(C.DATA_DIR / "rules.csv")
    for r in rules.itertuples():
        node = uri("Rule", r.rule_id)
        g.add((node, RDF.type, SF.DiagnosticRule))
        g.add((node, RDFS.label, Literal(r.rule_id)))
        g.add((node, SF.condition, Literal(r.condition)))
        for col, (_, prop, _) in SENSORS.items():
            if col in r.condition:
                g.add((node, SF.involvesProperty, SF[prop]))

    runs = pd.read_csv(C.DATA_DIR / "runs.csv")
    run_pump = {}
    for r in runs.itertuples():
        run = uri("Run", f"{r.run_id:02d}")
        tag = pump_of(r.file)
        run_pump[r.run_id] = tag
        fid, _ = fault_of(r.description)
        g.add((run, RDF.type, SF.MonitoringRun))
        g.add((run, RDFS.label, Literal(f"Run {r.run_id:02d}: {r.description}")))
        g.add((run, SF.monitors, uri("Pump", tag)))
        g.add((run, SF.hasFault, SF[fid]))
        g.add((run, SF.startTime, dt(r.start_ts)))
        g.add((run, SF.endTime, dt(r.end_ts)))
        g.add((run, SF.durationSeconds, Literal(int(r.duration_s))))
        if isinstance(r.fault_start_ts, str):
            g.add((run, SF.faultStartTime, dt(r.fault_start_ts)))

    alerts = pd.read_csv(C.DATA_DIR / "alert_episodes.csv", keep_default_na=False)
    for a in alerts.itertuples():
        node = uri("Alert", a.alert_id)
        g.add((node, RDF.type, SF.AlertEpisode))
        g.add((node, RDFS.label, Literal(a.alert_id)))
        g.add((node, SF.raisedOn, uri("Pump", run_pump[a.run_id])))
        g.add((node, SF.duringRun, uri("Run", f"{a.run_id:02d}")))
        g.add((node, SF.detectedBy, detector))
        g.add((node, SF.startTime, dt(a.start_ts)))
        g.add((node, SF.endTime, dt(a.end_ts)))
        g.add((node, SF.durationSeconds, Literal(int(a.duration_s))))
        g.add((node, SF.peakScore, Literal(float(a.peak_score), datatype=XSD.decimal)))
        g.add((node, SF.isConfirmed, Literal(str(a.confirmed) == "True")))
        if a.main_rule:
            g.add((node, SF.explainedBy, uri("Rule", a.main_rule)))
    return g


def load_graph() -> Graph:
    """Ontology + instance data, ready to query."""
    g = Graph()
    g.parse(C.ONTOLOGY_FILE)
    if not C.GRAPH_FILE.exists():
        build().serialize(C.GRAPH_FILE, format="turtle")
    g.parse(C.GRAPH_FILE)
    g.bind("sf", SF)
    g.bind("sosa", SOSA)
    return g


def main() -> None:
    g = build()
    g.serialize(C.GRAPH_FILE, format="turtle")
    print(f"wrote {len(g):,} triples to {C.GRAPH_FILE}")


if __name__ == "__main__":
    main()
