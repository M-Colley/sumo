#!/usr/bin/env python
# Eclipse SUMO, Simulation of Urban MObility; see https://eclipse.dev/sumo
# Copyright (C) 2008-2026 German Aerospace Center (DLR) and others.
# This program and the accompanying materials are made available under the
# terms of the Eclipse Public License 2.0 which is available at
# https://www.eclipse.org/legal/epl-2.0/
# This Source Code may also be made available under the following Secondary
# Licenses when the conditions for such availability set forth in the Eclipse
# Public License 2.0 are satisfied: GNU General Public License, version 2
# or later which is available at
# https://www.gnu.org/licenses/old-licenses/gpl-2.0-standalone.html
# SPDX-License-Identifier: EPL-2.0 OR GPL-2.0-or-later

# @file    runner.py
# @author  Mark Colley

import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

tests = Path(__file__).resolve().parents[4]
sys.path.append(str(Path(os.environ.get("SUMO_HOME", tests.parent)) / "tools"))
import sumolib  # noqa
import traci  # noqa

fixture = tests / "sumo/junction_model/junction_type/allway_stop"
base = [sumolib.checkBinary("sumo"), "-n", str(fixture / "net.net.xml"), "--mesosim", "--meso-junction-control",
        "--default.speeddev", "0", "--default.departlane", "first", "--default.departspeed", "0",
        "--no-step-log", "--duration-log.disable"]

def junction_entries(args, route):
    args += ["-r", str(route), "--step-length", "0.01",
             "--vehroute-output", "vehicle_routes.xml", "--vehroute-output.exit-times"]
    subprocess.run(args, capture_output=True, check=True)
    return {veh.get("id"): float(veh.find("route").get("exitTimes").split()[0])
            for veh in ET.parse("vehicle_routes.xml").findall("vehicle")}


for ltm in (False, True):
    for internal in (False, True):
        args = list(base)
        if ltm:
            args.append("--meso-ltm")
        scenario = "two_queues_cross" if internal else "two_queues_cross_noInternal"
        if not internal:
            args.append("--no-internal-links")
        route = fixture / scenario / "input_routes.rou.xml"
        entries = junction_entries(args, route)
        assert len(entries) == 10, entries
        assert all(entries["b.%s" % i] - entries["a.%s" % i] > 0.4 for i in range(5)), entries

    priority = fixture.parent / "priority_junction/across_nohindrance"
    args = [*base[:2], str(priority / "net.net.xml"), *base[3:]]
    if ltm:
        args.append("--meso-ltm")
    entries = junction_entries(args, priority / "input_routes.rou.xml")
    assert entries["prio"] == 6.86 and entries["noprio"] - entries["prio"] > 0.5, entries
print("Conflicting movements waited for junction clearance.")


def road_change_time():
    while traci.simulation.getTime() < 160:
        traci.simulationStep()
        if "late" in traci.vehicle.getIDList() and traci.vehicle.getRoadID("late") != "3fi":
            return traci.simulation.getTime()
    raise AssertionError("Late vehicle did not cross")


def clearance(file):
    return [seg.get("state") for seg in ET.parse(file).iter("segment")
            if seg.get("id").startswith("3fi:") and "state" in seg.attrib]


for departure in (104, 124):
    departures = ET.parse("input_routes.rou.xml")
    departures.find("vehicle[@id='late']").set("depart", str(departure))
    departures.write("late.rou.xml", encoding="utf-8")
    traci.start(base + ["--step-length", "0.1", "-r", "late.rou.xml", "--save-state.rng"])
    try:
        traci.simulationStep(102)
        traci.edge.setMaxSpeed(":0_13", 0.48)
        traci.simulationStep(108)
        traci.simulation.saveState("saved.xml")
        expected = clearance("saved.xml")
        assert expected
        assert road_change_time() > 135.3
        traci.simulation.loadState("saved.xml")
        traci.simulation.saveState("restored.xml")
        assert clearance("restored.xml") == expected
        assert road_change_time() > 135.3
    finally:
        traci.close()
print("Movement clearance survived reload and speed changes.")
