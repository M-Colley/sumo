# Eclipse SUMO, Simulation of Urban MObility; see https://eclipse.dev/sumo
# Copyright (C) 2026 German Aerospace Center (DLR) and others.
# This program and the accompanying materials are made available under the
# terms of the Eclipse Public License 2.0 which is available at
# https://www.eclipse.org/legal/epl-2.0/
# This Source Code may also be made available under the following Secondary
# Licenses when the conditions for such availability set forth in the Eclipse
# Public License, v. 2.0 are satisfied: GNU General Public License, version 2
# or later which is available at
# https://www.gnu.org/licenses/old-licenses/gpl-2.0-standalone.html
# SPDX-License-Identifier: EPL-2.0 OR GPL-2.0-or-later

"""Build a shared elevation model from railML grades and measured heights."""

from bisect import bisect_right
from collections import defaultdict, deque
from dataclasses import dataclass
import math
import sys

from pyproj import Transformer


@dataclass
class TrackElevation:
    coordinates: list
    junctions: dict
    measurements: dict
    gradients: dict


@dataclass
class ElevationPlan:
    shapes: dict
    junctions: dict
    segments: dict
    fallback: dict


def positionAt(pos, positions, coords):
    right = bisect_right(positions, pos)
    if right == 0:
        return coords[0]
    if right == len(positions):
        return coords[-1]
    left = right - 1
    fraction = (pos - positions[left]) / (positions[right] - positions[left])
    return tuple(a + fraction * (b - a) for a, b in zip(coords[left], coords[right]))


def metricCoordinates(coordinates, projection):
    if projection is None:
        return coordinates
    xs, ys = zip(*coordinates)
    return list(zip(*projection.transform(xs, ys)))


def solveElevations(graph, anchors):
    heights = anchors.copy()

    def propagate(queue):
        while queue:
            origin = queue.popleft()
            for destination, difference in graph[origin]:
                if destination not in heights:
                    heights[destination] = heights[origin] + difference
                    queue.append(destination)

    propagate(deque(anchors))
    for vertex in list(graph):
        if vertex not in heights:
            heights[vertex] = 0.0
            propagate(deque([vertex]))
    return heights


def makeElevationPlan(tracks, nodePositions, useGeo):
    # Use the same local UTM zone as the network conversion.
    projection = None
    if useGeo and nodePositions:
        lon, lat = next(iter(nodePositions.values()))[:2]
        zone = max(1, min(60, int((lon + 180) / 6) + 1))
        projection = Transformer.from_crs(4326, (32700 if lat < 0 else 32600) + zone, always_xy=True)

    graph = defaultdict(list)
    anchors = {("junction", node): coord[2] for node, coord in nodePositions.items() if len(coord) == 3}
    segments = {}
    positionData = {}
    for track, profile in tracks.items():
        # Keep the imported horizontal geometry and add vertices where the slope changes.
        source = dict(profile.coordinates)
        sourcePositions, sourceCoords = zip(*profile.coordinates)
        vertices = profile.junctions.keys() | profile.measurements.keys() | profile.gradients.keys()
        positions = sorted(source.keys() | vertices)
        coords = [source[pos] if pos in source else positionAt(pos, sourcePositions, sourceCoords) for pos in positions]
        metric = metricCoordinates(coords, projection)
        distances = [0.0]
        for first, second in zip(metric, metric[1:]):
            distances.append(distances[-1] + math.dist(first, second))
        distanceAt = dict(zip(positions, distances))
        nodeAt = {
            pos: ("junction", profile.junctions[pos]) if pos in profile.junctions else (track, pos)
            for pos in vertices
        }
        for pos, height in profile.measurements.items():
            vertex = nodeAt[pos]
            # At shared junctions the node selected by the importer controls the height.
            anchors.setdefault(vertex, height)
        grade = None
        segments[track] = []
        boundaries = sorted(nodeAt)
        for start, end in zip(boundaries, boundaries[1:]):
            if start in profile.gradients:
                grade = profile.gradients[start]
            if grade is None:
                continue
            startNode, endNode = nodeAt[start], nodeAt[end]
            distance = distanceAt[end] - distanceAt[start]
            delta = distance * grade / 100
            graph[startNode].append((endNode, delta))
            graph[endNode].append((startNode, -delta))
            segments[track].append((start, end, grade, distance, delta))
        positionData[track] = (positions, coords, distances, nodeAt)

    elevations = solveElevations(graph, anchors)
    shapes = {}
    junctions = {}
    plannedSegments = {}
    fallback = {}
    for track, (positions, coords, distances, nodeAt) in positionData.items():
        if not any(graph.get(vertex) for vertex in nodeAt.values()):
            continue
        fallback[track] = {}
        for start, end, grade, distance, expected in segments[track]:
            actual = elevations[nodeAt[end]] - elevations[nodeAt[start]]
            if not math.isclose(actual, expected, abs_tol=0.01) or (distance == 0 and grade != 0):
                fallback[track][start, end] = grade
                print("Keeping grade %.2f%% on track '%s' between %s and %s m because its elevations disagree."
                      % (grade, track, start, end), file=sys.stderr)

        heightDist = []
        heightValues = []
        for pos, distance in zip(positions, distances):
            if pos in nodeAt and nodeAt[pos] in elevations:
                heightDist.append(distance)
                heightValues.append((elevations[nodeAt[pos]],))
        points = {
            pos: coord + positionAt(distance, heightDist, heightValues)
            for pos, coord, distance in zip(positions, coords, distances)
        }
        for pos, vertex in nodeAt.items():
            if vertex in elevations:
                points[pos] = points[pos][:2] + (elevations[vertex],)
        shapes[track] = list(points.values())
        plannedSegments[track] = points
        for pos, node in tracks[track].junctions.items():
            junctions.setdefault(node, points[pos])
    return ElevationPlan(shapes, junctions, plannedSegments, fallback)
