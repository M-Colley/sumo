#!/usr/bin/env python
# -*- coding: utf-8 -*-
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
# @author  Jakob Erdmann

import os
from pathlib import Path
import sys

sys.path.append(os.path.join(os.environ["SUMO_HOME"], "tools"))

import sumolib  # noqa
import traci  # noqa


def pending_ride(time):
    stages = traci.simulation.findIntermodalRoute(
        "SC", "CN", "public", depart=time, departPos=40, speed=1.2, destStop="B_up")
    return [(item.intended, item.depart, item.destStop)
            for item in stages if item.type == traci.constants.STAGE_DRIVING]


def verify_resume(mode):
    network = Path(__file__).resolve().parents[4] / "bugs" / "ticket4432" / "input_net.net.xml"
    additional = Path(__file__).resolve().parents[1] / "partial_pt_route_bounds" / "input_additional.add.xml"
    command = [sumolib.checkBinary("sumo"), "-n", str(network), "-a", str(additional),
               "--route-steps", "0", "--no-step-log", "--no-duration-log"]
    if mode == "meso":
        command += ["--mesosim", "--meso-junction-control"]
    snapshots = [f"flow-{mode}-{phase}.xml" for phase in range(2)]
    for phase in range(3):
        now = 95 - phase
        if phase == 0:
            load = ["-r", "input_routes.rou.xml"]
        else:
            load = ["--load-state", snapshots[phase - 1], "--load-state.offset", "1", "--begin", str(now)]
        traci.start(command + load, numRetries=1)
        try:
            if phase == 0:
                traci.simulationStep(now)
            assert traci.simulation.getTime() == now
            assert pending_ride(now) == [("flow.1", 125 - phase, "B_up")], pending_ride(now)
            if phase < 2:
                traci.simulation.saveState(snapshots[phase])
            else:
                due = 100 - phase
                traci.simulationStep(due + 1)
                assert traci.simulation.getDepartedIDList() == ("flow.1",)
                stops = [(s.stoppingPlaceID, s.until) for s in traci.vehicle.getStops("flow.1")]
                assert stops == [("A_up", 123.0), ("B_up", 163.0)], stops
                print(mode, "pending flow.1 departure at", float(due), "stops", stops)
        finally:
            traci.close()


for simulation_mode in ("micro", "meso"):
    verify_resume(simulation_mode)