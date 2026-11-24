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

#include <config.h>

#include <algorithm>
#include <netbuild/NBNetBuilder.h>
#include <netedit/GNENet.h>
#include <netedit/elements/additional/GNEAdditional.h>
#include <netedit/elements/demand/GNEStop.h>
#include <netedit/elements/demand/GNEVehicle.h>
#include <netedit/elements/network/GNEEdge.h>
#include <netwrite/NWWriter_SUMO.h>
#include <router/ROAbstractEdgeBuilder.h>
#include <router/ROEdge.h>
#include <router/RONet.h>
#include <router/RONetHandler.h>
#include <router/RONode.h>
#include <router/ROVehicle.h>
#include <utils/iodevices/OutputDevice_String.h>
#include <utils/options/OptionsCont.h>
#include <utils/router/PedestrianRouter.h>
#include <utils/vehicle/SUMOVehicleParserHelper.h>
#include <utils/xml/SUMOSAXReader.h>
#include <utils/xml/XMLSubSys.h>
#include <xercesc/sax/SAXException.hpp>

#include "GNEWalkingPathCalculator.h"

namespace {

class WalkingEdgeBuilder : public ROAbstractEdgeBuilder {
public:
    ROEdge* buildEdge(const std::string& name, RONode* from, RONode* to, const int priority,
                      const std::string& type, const std::string& routingType) override {
        return new ROEdge(name, from, to, getNextIndex(), priority, type, routingType, false);
    }
};

class ScheduleReader : public SUMOSAXHandler {
public:
    std::unique_ptr<SUMOVehicleParameter> service;

private:
    void myStartElement(int element, const SUMOSAXAttributes& attrs) override {
        if (element == SUMO_TAG_FLOW && !service) {
            service.reset(SUMOVehicleParserHelper::parseFlowAttributes(SUMO_TAG_FLOW, attrs, true, true, 0, SUMOTime_MAX));
        }
    }
};

PositionVector
laneGeometry(const ROLane& lane, double departPos, double arrivalPos) {
    const double begin = lane.interpolateLanePosToGeometryPos(departPos);
    const double end = lane.interpolateLanePosToGeometryPos(arrivalPos);
    auto shape = lane.getShape().getSubpart2D(MIN2(begin, end), MAX2(begin, end));
    return begin <= end ? shape : shape.reverse();
}

}

class GNEWalkingPathCalculator::Network {
public:
    using Graph = IntermodalNetwork<ROEdge, ROLane, RONode, ROVehicle>;
    using Router = PedestrianRouter<ROEdge, ROLane, RONode, ROVehicle>;
    using Edge = IntermodalEdge<ROEdge, ROLane, RONode, ROVehicle>;
    using Transit = PublicTransportEdge<ROEdge, ROLane, RONode, ROVehicle>;
    using Trip = IntermodalTrip<ROEdge, RONode, ROVehicle>;
    using ScheduleRouter = DijkstraRouter<Edge, Trip>;

    Network(NBNetBuilder& builder, const OptionsCont& options, bool walkingOnly = true) : edges(false) {
        OutputDevice_String xml;
        NWWriter_SUMO::writeNetworkSnapshot(xml, options, builder);
        WalkingEdgeBuilder edgeBuilder;
        RONetHandler handler(edges, edgeBuilder, options.getBool("no-internal-links"), 0, 0, 0, false);
        SUMOSAXReader reader(handler, "never", nullptr);
        reader.parseString(xml.getString());
        std::vector<ROEdge*> graphEdges;
        graphEdges.reserve(edges.getEdgeMap().size());
        for (const auto& edge : edges.getEdgeMap()) {
            // A permission-only connection placeholder is not a road edge.
            if (edge.second->getNumericalID() >= 0) {
                graphEdges.push_back(edge.second);
            }
        }
        std::sort(graphEdges.begin(), graphEdges.end(), [](const ROEdge* a, const ROEdge* b) {
            return a->getNumericalID() < b->getNumericalID();
        });
        graph = std::make_unique<Graph>(graphEdges, walkingOnly);
        if (walkingOnly) {
            router = std::make_unique<Router>(graph.get());
        }
    }

    bool loadSchedules(const GNENet& editor);
    std::vector<Segment> computeScheduled(const ROEdge* from, const ROEdge* to, double departPos, double arrivalPos,
                                          SUMOTime departure, double walkFactor) const;

    struct Marker {
        size_t index;
        const ROLane* lane;
        double position;
    };
    struct Service {
        std::vector<const ROEdge*> route;
        std::vector<Marker> stops;
        SUMOVehicleClass vClass;
    };

    RONet edges;
    std::unique_ptr<Graph> graph;
    std::unique_ptr<Router> router;
    std::unique_ptr<ScheduleRouter> scheduleRouter;
    std::map<std::string, Service> services;
};

bool
GNEWalkingPathCalculator::Network::loadSchedules(const GNENet& editor) {
    const auto carriers = editor.getAttributeCarriers();
    OutputDevice_String additionalXML;
    additionalXML.writeXMLHeader("additional", "additional_file.xsd");
    std::set<std::string> stopIDs;
    for (const auto tag : {SUMO_TAG_BUS_STOP, SUMO_TAG_TRAIN_STOP}) {
        for (const auto& item : carriers->getAdditionals().at(tag)) {
            if (!stopIDs.insert(item.second->getID()).second) {
                return false;
            }
            item.second->writeAdditional(additionalXML);
        }
    }
    additionalXML.closeTag();
    WalkingEdgeBuilder edgeBuilder;
    RONetHandler stopHandler(edges, edgeBuilder, false, 0, 0, 0, false);
    SUMOSAXReader stopReader(stopHandler, "never", nullptr);
    stopReader.parseString(additionalXML.getString());
    for (const auto& id : stopIDs) {
        const auto* stop = edges.getStoppingPlace(id, SUMO_TAG_BUS_STOP);
        if (stop == nullptr) {
            return false;
        }
        graph->addAccess(id, edges.getEdgeForLaneID(stop->lane), stop->startPos, stop->endPos, 0, SUMO_TAG_BUS_STOP, false, 0);
        for (const auto& access : stop->accessPos) {
            graph->addAccess(id, edges.getEdgeForLaneID(std::get<0>(access)), std::get<1>(access), std::get<1>(access),
                             std::get<2>(access), SUMO_TAG_BUS_STOP, true, 0);
        }
    }

    std::map<std::string, const GNEVehicle*> vehicles;
    for (const auto& byTag : carriers->getDemandElements()) {
        for (const auto& item : byTag.second) {
            const auto* vehicle = dynamic_cast<const GNEVehicle*>(item.second);
            if (vehicle != nullptr && !vehicle->line.empty() && vehicle->line != "taxi") {
                vehicles.emplace(vehicle->getID(), vehicle);
            }
        }
    }
    for (const auto& item : vehicles) {
        const auto* vehicle = item.second;
        SUMOVehicleParameter params = *vehicle;
        if (vehicle->getTagProperty()->isFlow()) {
            OutputDevice_String xml;
            xml.writeXMLHeader("routes", "routes_file.xsd");
            vehicle->writeDemandElement(xml);
            xml.closeTag();
            ScheduleReader handler;
            SUMOSAXReader reader(handler, "never", nullptr);
            reader.parseString(xml.getString());
            if (!handler.service || handler.service->repetitionOffset <= 0 ||
                    handler.service->repetitionNumber == std::numeric_limits<long long>::max() ||
                    handler.service->repetitionProbability > 0) {
                return false;
            }
            params = *handler.service;
        }
        if (params.departProcedure != DepartDefinition::GIVEN) {
            return false;
        }

        const GNEDemandElement* route = nullptr;
        if (vehicle->getTagProperty()->vehicleRoute() && vehicle->getParentDemandElements().size() > 1) {
            route = vehicle->getParentDemandElements().at(1);
        } else if (vehicle->getTagProperty()->vehicleRouteEmbedded() && !vehicle->getChildDemandElements().empty()) {
            route = vehicle->getChildDemandElements().front();
        }
        Service service{{}, {}, vehicle->getVClass()};
        if (route != nullptr && !route->getTagProperty()->isRouteDistribution() &&
                params.departEdgeProcedure == RouteIndexDefinition::DEFAULT && params.arrivalEdgeProcedure == RouteIndexDefinition::DEFAULT &&
                route->getAttribute(SUMO_ATTR_REPEAT) == "0") {
            for (const auto* edge : route->getParentEdges()) {
                service.route.push_back(edges.getEdge(edge->getID()));
            }
        } else if (vehicle->getTagProperty()->vehicleEdges() && !vehicle->getParentEdges().empty() &&
                   vehicle->getParentEdges().front() == vehicle->getParentEdges().back()) {
            service.route.push_back(edges.getEdge(vehicle->getParentEdges().front()->getID()));
        }

        params.stops.clear();
        const auto collectStops = [&](const GNEDemandElement& parent, SUMOTime offset) {
            for (const auto* child : parent.getChildDemandElements()) {
                const auto* stop = dynamic_cast<const GNEStop*>(child);
                if (stop == nullptr || stop->getParentAdditionals().empty()) {
                    continue;
                }
                const auto& stopID = stop->getParentAdditionals().front()->getID();
                const auto* definition = edges.getStoppingPlace(stopID, SUMO_TAG_BUS_STOP);
                if (definition == nullptr || stop->until < 0) {
                    continue;
                }
                auto& scheduled = params.stops.emplace_back(*stop);
                scheduled.busstop = stopID;
                scheduled.lane = definition->lane;
                scheduled.startPos = definition->startPos;
                scheduled.endPos = definition->endPos;
                scheduled.until += offset;
            }
        };
        if (route != nullptr && !route->getTagProperty()->isRouteDistribution()) {
            // SUMO treats route stop times as offsets from the vehicle's departure.
            collectStops(*route, params.depart);
        }
        collectStops(*vehicle, 0);
        if (params.stops.size() < 2) {
            continue;
        }
        if (!std::is_sorted(params.stops.begin(), params.stops.end(), [](const auto& a, const auto& b) {
            return a.until < b.until;
        })) {
            return false;
        }
        // Route stops can share an edge. Advance to the next occurrence when their positions go backwards.
        size_t index = 0;
        double previous = 0;
        for (const auto& stop : params.stops) {
            const auto* lane = edges.getLane(stop.lane);
            const double position = (stop.startPos + stop.endPos) / 2;
            if (index < service.route.size() && service.route[index] == &lane->getEdge() && position < previous) {
                ++index;
            }
            while (index < service.route.size() && service.route[index] != &lane->getEdge()) {
                ++index;
            }
            if (index == service.route.size()) {
                service.stops.clear();
                break;
            }
            service.stops.push_back({index, lane, position});
            previous = position;
        }
        services.emplace(params.id, std::move(service));
        // Keep unresolved routes in route selection. Only a selected unresolved leg falls back.
        graph->addSchedule(params, nullptr, false);
    }
    if (!graph->hasPTSchedules()) {
        return false;
    }
    scheduleRouter = std::make_unique<ScheduleRouter>(graph->getAllEdges(), true, &Edge::getTravelTimeStatic, nullptr, false, nullptr, true);
    return true;
}


std::vector<GNEWalkingPathCalculator::Segment>
GNEWalkingPathCalculator::Network::computeScheduled(const ROEdge* from, const ROEdge* to, double departPos, double arrivalPos,
                                                    SUMOTime departure, double walkFactor) const {
    if (from == nullptr || to == nullptr || getSidewalk<ROEdge, ROLane>(from) == nullptr || getSidewalk<ROEdge, ROLane>(to) == nullptr) {
        return {};
    }
    const SUMOVTypeParameter pedestrian(DEFAULT_PEDTYPE_ID, SVC_PEDESTRIAN);
    const double speed = MIN2(pedestrian.maxSpeed, pedestrian.desiredMaxSpeed * pedestrian.speedFactor.getParameter(0)) * walkFactor;
    const Trip trip(from, to, departPos, arrivalPos, speed, departure, nullptr, pedestrian, nullptr, SVC_BUS);
    std::vector<const Edge*> path;
    if (!scheduleRouter->compute(graph->getDepartEdge(from, departPos), graph->getArrivalEdge(to, arrivalPos), &trip, departure, path, true)) {
        return {};
    }
    const auto lastWalking = std::find_if(path.rbegin(), path.rend(), [](const auto* edge) {
        return edge->getLine() == "!ped" && edge->includeInRoute(true);
    });
    std::vector<Segment> result;
    double time = STEPS2TIME(departure);
    double effort = 0;
    double length = 0;
    const Edge* previous = nullptr;
    for (const auto* edge : path) {
        if (const auto* transit = dynamic_cast<const Transit*>(edge)) {
            std::string intended;
            std::string serviceID;
            transit->getScheduledService(time, intended, &serviceID);
            const auto service = services.find(serviceID);
            const size_t stopIndex = transit->getStopIndex();
            if (service == services.end() || stopIndex + 1 >= service->second.stops.size()) {
                return {};
            }
            const auto& route = service->second.route;
            const auto& board = service->second.stops[stopIndex];
            const auto& alight = service->second.stops[stopIndex + 1];
            for (size_t i = board.index; i <= alight.index; ++i) {
                if (route[i] == nullptr) {
                    return {};
                }
                if (i > board.index) {
                    const auto next = route[i];
                    const auto vClass = service->second.vClass;
                    const auto& previousLanes = route[i - 1]->getLanes();
                    const bool connected = std::any_of(previousLanes.begin(), previousLanes.end(), [&](const ROLane* lane) {
                        const auto& connections = lane->getOutgoingViaLanes();
                        return lane->allowsVehicleClass(vClass) &&
                               std::any_of(connections.begin(), connections.end(), [&](const auto& connection) {
                            return &connection.first->getEdge() == next && connection.first->allowsVehicleClass(vClass) &&
                                   (connection.second == nullptr || (connection.second->getPermissions() & vClass) != 0);
                        });
                    });
                    if (!connected) {
                        return {};
                    }
                }
                const auto* lane = i == board.index ? board.lane :
                    (i == alight.index ? alight.lane : getSidewalk<ROEdge, ROLane>(route[i], service->second.vClass));
                if (lane == nullptr || !lane->allowsVehicleClass(service->second.vClass) ||
                        (board.index == alight.index && board.lane != alight.lane)) {
                    return {};
                }
                const double begin = i == board.index ? board.position : 0;
                const double end = i == alight.index ? alight.position : lane->getLength();
                result.push_back({lane->getID(), laneGeometry(*lane, begin, end)});
            }
        } else if (edge->getLine() == "!ped" && edge->includeInRoute(true) && !edge->getEdge()->isWalkingArea()) {
            const auto* lane = getSidewalk<ROEdge, ROLane>(edge->getEdge());
            const double begin = result.empty() && edge->getEdge() == from ? departPos : edge->getStartPos();
            const double end = lastWalking != path.rend() && *lastWalking == edge && edge->getEdge() == to ?
                               arrivalPos : edge->getEndPos();
            result.push_back({lane->getID(), laneGeometry(*lane, begin, end)});
        }
        scheduleRouter->updateViaCost(previous, edge, &trip, time, effort, length);
        previous = edge;
    }
    return result;
}


GNEWalkingPathCalculator::GNEWalkingPathCalculator(NBNetBuilder& builder, const OptionsCont& options) {
    if (!options.getBool("no-internal-links")) {
        for (const auto& edge : builder.getEdgeCont()) {
            const auto& connections = edge.second->getConnections();
            // Netedit can ask for a road path before generated junction lanes exist.
            if (std::any_of(connections.begin(), connections.end(), [](const NBEdge::Connection& connection) {
                return connection.toEdge == nullptr || connection.id.empty() || connection.shape.size() < 2;
            })) {
                return;
            }
        }
    }
    try {
        myNetwork = std::make_unique<Network>(builder, options);
    } catch (const ProcessError& e) {
        WRITE_WARNINGF(TL("Could not prepare walking paths: %"), e.what());
    } catch (const XERCES_CPP_NAMESPACE::SAXException& e) {
        WRITE_WARNINGF(TL("Could not prepare walking paths: %"), XMLSubSys::transcode(e.getMessage()));
    }
}


GNEWalkingPathCalculator::~GNEWalkingPathCalculator() {}


bool
GNEWalkingPathCalculator::isAvailable() const {
    return myNetwork != nullptr;
}


std::vector<GNEWalkingPathCalculator::Segment>
GNEWalkingPathCalculator::compute(const std::string& fromID, const std::string& toID,
                                  double departPos, double arrivalPos) const {
    if (!myNetwork) {
        return {};
    }
    const ROEdge* from = myNetwork->edges.getEdge(fromID);
    const ROEdge* to = myNetwork->edges.getEdge(toID);
    if (from == nullptr || to == nullptr || getSidewalk<ROEdge, ROLane>(from) == nullptr || getSidewalk<ROEdge, ROLane>(to) == nullptr) {
        return {};
    }
    const SUMOVTypeParameter person(DEFAULT_PEDTYPE_ID, SVC_PEDESTRIAN);
    std::vector<const ROEdge*> path;
    std::vector<Network::Router::PathSegment> segments;
    myNetwork->router->compute(from, to, departPos, arrivalPos, person.maxSpeed, 0, nullptr, person, path, false, &segments);
    std::vector<Segment> result;
    result.reserve(segments.size());
    for (const auto& segment : segments) {
        if (segment.edge->isWalkingArea()) {
            // The lane shape is the area outline. Join its adjacent paths in the display.
            continue;
        }
        const ROLane* lane = getSidewalk<ROEdge, ROLane>(segment.edge);
        result.push_back({lane->getID(), laneGeometry(*lane, segment.startPos, segment.endPos)});
    }
    return result;
}


std::vector<GNEWalkingPathCalculator::Segment>
GNEWalkingPathCalculator::computeScheduled(const GNENet& editor, const std::string& fromID, const std::string& toID,
                                           double departPos, double arrivalPos, SUMOTime departure, double walkFactor) const {
    const auto revision = editor.getSavingStatus()->getScheduleRevision();
    if (myScheduleRevision != revision) {
        myScheduleRevision = revision;
        myScheduleNetwork.reset();
        try {
            auto snapshot = std::make_unique<Network>(*editor.getNetBuilder(), OptionsCont::getOptions(), false);
            if (snapshot->loadSchedules(editor)) {
                myScheduleNetwork = std::move(snapshot);
            }
        } catch (const std::exception&) {
            return {};
        } catch (const XERCES_CPP_NAMESPACE::SAXException&) {
            return {};
        }
    }
    if (!myScheduleNetwork) {
        return {};
    }
    return myScheduleNetwork->computeScheduled(myScheduleNetwork->edges.getEdge(fromID), myScheduleNetwork->edges.getEdge(toID),
                                                departPos, arrivalPos, departure, walkFactor);
}
