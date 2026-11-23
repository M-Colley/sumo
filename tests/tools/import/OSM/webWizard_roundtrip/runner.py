#!/usr/bin/env python
# Eclipse SUMO, Simulation of Urban MObility; see https://eclipse.dev/sumo
# Copyright (C) 2014-2026 German Aerospace Center (DLR) and others.
# This program and the accompanying materials are made available under the
# terms of the Eclipse Public License 2.0 which is available at
# https://www.eclipse.org/legal/epl-2.0/
# This Source Code may also be made available under the following Secondary
# Licenses when the conditions for such availability set forth in the Eclipse
# Public License 2.0 are satisfied: GNU General Public License, version 2
# or later which is available at
# https://www.gnu.org/licenses/old-licenses/gpl-2.0-standalone.html
# SPDX-License-Identifier: EPL-2.0 OR GPL-2.0-or-later


import gzip
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET
from zipfile import ZipFile


def wizard(directory, *options):
    exe = Path(os.environ["SUMO_HOME"]) / "tools/osmWebWizard.py"
    subprocess.run([sys.executable, str(exe), *options], check=True, capture_output=True, cwd=directory)


def network(path):
    with gzip.open(path, "rb") as net:
        return ET.tostring(ET.parse(net).getroot())


source = Path("osm_bbox.osm.xml").resolve()
with tempfile.TemporaryDirectory() as temporary:
    directory = Path(temporary)
    options = [
        "--build", "--osm-file", str(source), "--bbox", "11,46,12,47", "--begin", "10", "--duration", "120",
        "--polygons", "--public-transport", "--pt-modes", "bus", "--left-hand", "--decal", "false",
        "--tile-zoom", "15", "--car-only-network", "--demand", "passenger:3f1.5", "--language", "en", "--verbose",
        "--road-types", '{"Highway":["primary"]}',
    ]
    wizard(directory, *options, "-C", "manual.webwizcfg")
    wizard(directory, "-c", "manual.webwizcfg", "--remote", "-o", "original scenario")
    with ZipFile(directory / "original scenario/osm.zip") as archive:
        assert all(not Path(name).is_absolute() and ".." not in Path(name).parts for name in archive.namelist())
        archive.extractall(directory / "relocated scenario")

    relocated = directory / "relocated scenario"
    configured = {item.tag: item.attrib["value"] for item in ET.parse(relocated / "osm.webwizcfg").getroot()}
    assert (relocated / configured["osm-file"]).read_bytes() == source.read_bytes()
    assert configured["pt-modes"] == "bus"
    assert configured["tile-zoom"] == "15"
    assert configured["demand"] == "passenger:3f1.5"
    assert configured["bbox"] == "11.0,46.0,12.0,47.0"
    assert configured["decal"] == "false"

    for key in ("net-file", "additional-files", "route-files", "gui-settings-file"):
        entry = ET.parse(relocated / "osm.sumocfg").find(".//" + key)
        assert entry is not None, key
        assert all((relocated / path).is_file() for path in entry.attrib["value"].split(",")), key

    wizard(directory, "-c", str(relocated / "osm.webwizcfg"), "-o", "replicated scenario")
    assert network(directory / "replicated scenario/osm.net.xml.gz") == network(relocated / "osm.net.xml.gz")
    for name in ("osm.passenger.trips.xml", "osm_pt.rou.xml"):
        assert ET.tostring(ET.parse(relocated / name).getroot()) == ET.tostring(
            ET.parse((directory / "replicated scenario") / name).getroot())
