/****************************************************************************/
// Eclipse SUMO, Simulation of Urban MObility; see https://eclipse.dev/sumo
// Copyright (C) 2001-2026 German Aerospace Center (DLR) and others.
// This program and the accompanying materials are made available under the
// terms of the Eclipse Public License 2.0 which is available at
// https://www.eclipse.org/legal/epl-2.0/
// This Source Code may also be made available under the following Secondary
// Licenses when the conditions for such availability set forth in the Eclipse
// Public License 2.0 are satisfied: GNU General Public License, version 2
// or later which is available at
// https://www.gnu.org/licenses/old-licenses/gpl-2.0-standalone.html
// SPDX-License-Identifier: EPL-2.0 OR GPL-2.0-or-later
/****************************************************************************/

#pragma once

#include <algorithm>
#include <optional>
#include <utility>
#include <vector>
#include "PublicTransportEdge.h"

template<class Edge>
struct RouteStopPlacement {
    const Edge* edge;
    const Edge* before;
    const Edge* after;
    bool allowed = true;
};

/// @brief Resolve the ordered calls of a fixed route and mark the calls within its travel bounds.
/// The caller supplies the stop's physical edge and, for internal stops, its preceding and following edges.
/// Retained stop indices are also expressed for output with the original full route.
template<class Edge, class ResolveStop>
std::optional<BoundedPublicTransportSchedule>
buildBoundedPublicTransportSchedule(const SUMOVehicleParameter& pars, const std::vector<const Edge*>& route,
                                    const StopParVector* routeStops, SUMOTime routeStopTimeOffset,
                                    const ResolveStop& resolveStop) {
    if (route.empty() || pars.departEdge < 0 || pars.departEdge >= (int)route.size()) {
        return std::nullopt;
    }
    const auto depart = route.begin() + pars.departEdge;
    const auto arrival = pars.arrivalEdge < 0 ? route.end() - 1
                         : route.begin() + std::min(pars.arrivalEdge, (int)route.size() - 1);
    if (arrival < depart) {
        return std::nullopt;
    }

    using RouteIterator = typename std::vector<const Edge*>::const_iterator;
    struct Call {
        SUMOVehicleParameter::Stop stop;
        RouteStopPlacement<Edge> placement;
        RouteIterator occurrence;
    };
    std::vector<Call> calls;
    const auto addCall = [&](SUMOVehicleParameter::Stop stop) {
        const auto placement = resolveStop(stop);
        if (placement.before == nullptr || placement.edge == nullptr) {
            return false;
        }
        const auto find = [&](RouteIterator begin) {
            return std::find(begin, route.end(), placement.before);
        };
        const int count = (int)calls.size();
        const bool fits = stop.index == STOP_INDEX_FIT;
        const bool append = !fits && (stop.index < 0 || stop.index >= count);
        for (auto search = route.begin(); search != route.end();) {
            auto occurrence = find(search);
            int index = append ? count : stop.index;
            if (fits) {
                auto insertion = std::find_if(calls.begin(), calls.end(), [&](const Call& call) {
                    return call.occurrence > occurrence
                           || (call.occurrence == occurrence && placement.after == nullptr && call.stop.endPos >= stop.endPos);
                });
                index = (int)(insertion - calls.begin());
            }
            const Call* previous = index == 0 ? nullptr : &calls[index - 1];
            if (previous != nullptr && (!fits || previous->occurrence > occurrence)) {
                occurrence = find(std::max(search, previous->occurrence));
                if (append && occurrence == previous->occurrence && previous->placement.edge == placement.edge
                        && (previous->stop.endPos > stop.endPos
                            || (previous->stop.endPos == stop.endPos && stop.index == STOP_INDEX_REPEAT))) {
                    occurrence = find(occurrence + 1);
                }
            }
            if (append) {
                for (int skip = stop.index - count; occurrence != route.end() && skip > 0; --skip) {
                    const auto next = find(occurrence + 1);
                    if (next == route.end()) {
                        break;
                    }
                    occurrence = next;
                }
            }
            if (occurrence == route.end()) {
                return false;
            }
            const bool internalMismatch = placement.after != nullptr
                                          && (occurrence + 1 == route.end() || *(occurrence + 1) != placement.after);
            const bool tooEarly = previous != nullptr && (occurrence < previous->occurrence
                                  || (occurrence == previous->occurrence && previous->placement.edge == placement.edge
                                      && previous->stop.endPos > stop.endPos + POSITION_EPS));
            if (!internalMismatch && !tooEarly) {
                calls.insert(calls.begin() + index, Call{std::move(stop), placement, occurrence});
                return true;
            }
            search = occurrence + 1;
        }
        return false;
    };
    if (routeStops != nullptr) {
        for (auto stop : *routeStops) {
            if (stop.until >= 0) {
                stop.until += routeStopTimeOffset;
            }
            if (stop.arrival >= 0) {
                stop.arrival += routeStopTimeOffset;
            }
            if (!addCall(std::move(stop))) {
                return std::nullopt;
            }
        }
    }
    for (const auto& stop : pars.stops) {
        if (!addCall(stop)) {
            return std::nullopt;
        }
    }

    const double departLength = (*depart)->getLength();
    const double departPos = pars.departPosProcedure == DepartPosDefinition::GIVEN
                             ? pars.departPos + (pars.departPos < 0 ? departLength : 0) : 0;
    BoundedPublicTransportSchedule schedule;
    schedule.stops.reserve(calls.size());
    const Call* previous = nullptr;
    int precedingStops = 0;
    for (const auto& call : calls) {
        const bool internal = call.placement.after != nullptr;
        const bool served = call.placement.allowed && call.occurrence >= depart && call.occurrence <= arrival
                            && (!internal || call.occurrence < arrival)
                            && (call.occurrence != depart || departPos <= call.stop.endPos + (internal ? departLength : 0));
        auto stop = call.stop;
        if (served) {
            auto start = previous == nullptr ? route.begin() : previous->occurrence;
            if (previous != nullptr && *start == *call.occurrence && previous->placement.edge == call.placement.edge
                    && previous->stop.endPos > stop.endPos) {
                ++start;
            }
            const auto skips = start < call.occurrence ? std::count(start, call.occurrence, *call.occurrence) : 0;
            stop.index = skips == 0 ? STOP_INDEX_END : precedingStops + (int)skips;
            previous = &call;
            ++precedingStops;
        }
        schedule.stops.push_back({std::move(stop), served});
    }
    return schedule;
}