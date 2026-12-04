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

# @file    netdumpdiff.py
# @author  Daniel Krajzewicz
# @author  Michael Behrisch
# @date    2007-10-25

"""Compare numeric edge attributes while retaining the input attribute names."""
from datetime import datetime
from decimal import Decimal
from io import StringIO
from operator import sub
from optparse import OptionParser
from xml.etree import ElementTree
from xml.sax.saxutils import quoteattr


def read_intervals(path):
    with open(path, "rb") as source:
        for _, interval in ElementTree.iterparse(source):
            if interval.tag == "interval":
                yield interval
                interval.clear()


def main(operation, label):
    parser = OptionParser()
    parser.add_option("-1", "--dump1", help="First dump (mandatory)", metavar="FILE")
    parser.add_option("-2", "--dump2", help="Second dump (mandatory)", metavar="FILE")
    parser.add_option("-o", "--output", help="Name for the output", metavar="FILE")
    parser.add_option("-e", "--exclude", help="Attributes to copy unchanged from the first dump")
    parser.add_option("-v", "--verbose", action="store_true", help="tell me what you are doing")
    options, _ = parser.parse_args()
    if not (options.dump1 and options.dump2 and options.output):
        parser.error("Options --dump1, --dump2 and --output are required")
    excluded = set(options.exclude.split(",")) if options.exclude else set()

    if options.verbose:
        print("Reading dump2...")
    reference = {}
    for interval in read_intervals(options.dump2):
        begin = Decimal(interval.attrib["begin"])
        reference[begin] = {edge.attrib["id"]: edge.attrib for edge in interval.findall("edge")}
    if options.verbose:
        print("Reading dump1...")
        print("Computing %s..." % label)
    with StringIO() as output:
        output.write('<?xml version="1.0" encoding="UTF-8"?>\n\n')
        filenames = "   -1 %s\n   -2 %s\n   -o %s\n" % (options.dump1, options.dump2, options.output)
        output.write("<!-- generated on %s by netdump%s.py\n%s-->\n\n" %
                     (datetime.now(), label, filenames.replace("--", "-&#45;")))
        output.write("<netstats>\n")
        for interval in read_intervals(options.dump1):
            begin = interval.attrib["begin"]
            others = reference[Decimal(begin)]
            output.write('   <interval begin=%s end=%s>\n' % (quoteattr(begin), quoteattr(interval.attrib["end"])))
            for edge in interval.findall("edge"):
                edge_id = edge.attrib["id"]
                output.write("      <edge id=%s" % quoteattr(edge_id))
                for attr, raw in edge.attrib.items():
                    if attr != "id":
                        value = float(raw)
                        if attr not in excluded:
                            value = operation(value, float(others[edge_id][attr]))
                        output.write(' %s="%s"' % (attr, value))
                output.write("/>\n")
            output.write("   </interval>\n")
        output.write("</netstats>\n")
        if options.verbose:
            print("Writing...")
        with open(options.output, "w", encoding="utf-8") as destination:
            destination.write(output.getvalue())


if __name__ == "__main__":
    main(sub, "diff")
