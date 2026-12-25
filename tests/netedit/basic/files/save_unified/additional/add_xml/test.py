#!/usr/bin/env python
# Eclipse SUMO, Simulation of Urban MObility; see https://eclipse.dev/sumo
# Copyright (C) 2009-2026 German Aerospace Center (DLR) and others.
# This program and the accompanying materials are made available under the
# terms of the Eclipse Public License 2.0 which is available at
# https://www.eclipse.org/legal/epl-2.0/
# This Source Code may also be made available under the following Secondary
# Licenses when the conditions for such availability set forth in the Eclipse
# Public License 2.0 are satisfied: GNU General Public License, version 2
# or later which is available at
# https://www.gnu.org/licenses/old-licenses/gpl-2.0-standalone.html
# SPDX-License-Identifier: EPL-2.0 OR GPL-2.0-or-later

# @file    test.py
# @author  Pablo Alvarez Lopez
# @date    2019-07-16

# import common functions for netedit tests
import os
import sys

sys.path.append(os.path.join(os.environ.get("SUMO_HOME", "."), "tools"))
import neteditTestFunctions as netedit  # noqa

# Open netedit
neteditProcess, referencePosition = netedit.setupAndStart()

# go to additional mode
netedit.changeMode("additional")

# select busStop
netedit.changeElement("additionalFrame", "busStop")

# create busStop in mode "Reference Left"
netedit.leftClick(referencePosition, netedit.positions.elements.edge0)

# Assign an edge type so the routing preference can select it.
netedit.changeMode("inspect")
netedit.leftClick(referencePosition, netedit.positions.elements.edge0)
netedit.modifyAttribute(netedit.attrs.edge.inspect.type, "priorityRoad")

# Create a routing preference without placing an object on the map.
netedit.changeMode("additional")
netedit.changeElement("additionalFrame", "preference")
netedit.modifyVClassDialog_DisallowAll(netedit.attrs.preference.create.vClassesButton, netedit.attrs.dialog.allowVClass.passenger)
netedit.modifyAttribute(netedit.attrs.preference.create.vTypes, "blue")
netedit.modifyAttribute(netedit.attrs.preference.create.priority, "0.0000000001")
netedit.modifyBoolAttribute(netedit.attrs.preference.create.createButton)

# A zero priority must leave the file unchanged.
netedit.modifyAttribute(netedit.attrs.preference.create.priority, "0")
netedit.modifyBoolAttribute(netedit.attrs.preference.create.createButton)

netedit.saveUnifiedFileAs(referencePosition, "additional", "add.xml", 0)

# Check undo redo
netedit.checkUndoRedo(referencePosition)

# save Netedit config
netedit.saveExistentFile("neteditConfig")

# quit netedit
netedit.quit(neteditProcess)
