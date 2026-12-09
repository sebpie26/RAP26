import numpy as np
import pandas as pd
import os
import time
import yaml

import pypsa

import model_optimize as mop
import model_output as mot

"""Simple modelling of BECCS and DACCS co2 value chains.
    #TODO:
    - If new fossil emission sources are added, flows["co2_emitted_transport"] in model_output.py needs to be updated.
    """

def crf(rate, lifetime):
    """Capital recovery factor (share of the investment paid back per year)."""
    if rate == 0:
        return 1 / lifetime
    return rate / (1 - (1 + rate) ** -lifetime)


def transport_cycles_per_year(distance, speed, handling_time, available_hours):
    """Round trips one vehicle (train car or ship) can make per year.

    This equals the tonnes transported per year per tonne of payload capacity, so a cost per tonne of payload
    divided by this number gives a cost per tonne of annual transport capacity.

    Args:
        distance (float): One-way transport distance in km.
        speed (float): Average speed in km/h.
        handling_time (float): Loading + unloading time per round trip in h.
        available_hours (float): Hours per year the vehicle is in service.

    Returns:
        float: Round trips per year.
    """
    return available_hours / (2 * distance / speed + handling_time)


def base_model(model_parameters):
    """The core model consists of the following components:
        - atmosphere,
        - biomass supply,
        - harbor terminal and offshore storage,
        - chp with post combustion capture and dac with electric boiler,
        - electricity market,
        - co2 and biomass transport.

    Args:
        cost_and_tech_params (dict): Cost and technological parameters for the model components.
        case_study_params (dict): Parameters for the case study.

    Returns:
        n (pypsa.Network): core pypsa network model with the specified components and parameters.
    """


    def co2_atmosphere(n):
        """Simple representation of co2 in the atmosphere.

        Args:
            n (pypsa.Network): The pypsa network object.
        """

        n.add("Carrier", "co2 atmosphere", co2_emissions=-1.0)  #co2_emissions=-1.0 ensures if atmosphere store is charged = positive emissions, discharged = negative emissions
        n.add("Bus", "co2 atmosphere", carrier="co2 atmosphere", unit="t_co2")

        n.add("Store", "co2 atmosphere",
            e_nom=np.inf,
            e_min_pu=-1,
            carrier="co2 atmosphere",
            bus="co2 atmosphere",
            )

    def biomass_supply(n, mp):
        """Solid biomass is consumed from the market.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
        """

        n.add("Carrier", "solid biomass")
        n.add("Bus", "solid biomass dealer", carrier="solid biomass", unit="t_biomass")
        n.add("Bus", "solid biomass source", carrier="solid biomass", unit="t_biomass")

        n.add("Generator", "solid biomass supply",
            bus="solid biomass source",
            carrier="solid biomass",
            p_nom_extendable=True, p_nom_max=mp["biomass_availability"],
            marginal_cost=mp["biomass_price"]
            )
        n.add("Link", "solid biomass supply",
            bus0="solid biomass source", bus1="solid biomass dealer", bus2="co2 atmosphere",
            efficiency=1.0, efficiency2=-(mp["chpccs_co2_emissions"]+mp["chpccs_co2_captured"]),
            p_nom_extendable=True,
            )

    def electricity_market(n, mp):
        """Electricity and carbon credit markets for the biomass chp and offshore storage.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
        """

        # Electricity market
        n.add("Carrier", "electricity")
        n.add("Bus", "electricity", carrier="electricity", unit="MWh_el")

        n.add("Generator", "electricity grid import", bus="electricity", carrier="electricity",
            p_nom_extendable=True,
            marginal_cost=mp["electricity_market_price"]
            )

        # Export is a sink: dispatch is between -p_nom and 0 (negative = electricity sold to the grid).
        # A positive marginal cost times a negative dispatch is the export revenue.
        n.add("Generator", "electricity grid export", bus="electricity", carrier="electricity",
              p_nom_extendable=True, p_min_pu=-1, p_max_pu=0,
              marginal_cost=mp["electricity_market_price"]*(1-mp["electricity_grid_fee"])
              )

    def harbor_terminal(n, mp):
        """Harbor terminal serves as gathering point for co2 on land before it is shipped to the offshore storage side.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
            mp (dict): Parameters for the case study.
        """

        n.add("Carrier", "co2 captured")
        n.add("Bus", "harbor terminal", carrier="co2 captured", unit="t_co2")
        n.add("Store", "co2 storage harbor terminal",
            e_nom_extendable=True,
            carrier="co2 captured",
            bus="harbor terminal",
            capital_cost=mp["co2_store_om"]+mp["co2_store_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_store"]),
            e_cyclic=True
            )

    def offshore_storage(n, mp):
        """Offshore storage consists of a buffer storage and the geological reservoir. Storing CO2 creates revenue.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
            mp (dict): Parameters for the case study.
        """

        n.add("Carrier", "co2 stored offshore")
        n.add("Bus", "co2 stored offshore", carrier="co2 stored offshore", unit="t_co2")
        n.add("Bus", "co2 offshore buffer store", carrier="co2 captured", unit="t_co2")

        n.add("Store", "co2 stored offshore",
            e_nom_extendable=True,
            carrier="co2 stored offshore",
            bus="co2 stored offshore",
            capital_cost=mp["co2_offshore_store_om"]+mp["co2_offshore_store_cc"]*crf(rate=mp["discount_rate"],lifetime=mp["lifetime_co2_offshore_store"]),
            marginal_cost=mp["co2_offshore_store_mc"],
            )
        n.add("Store", "co2 offshore buffer store",
            e_nom_extendable=True,
            carrier="co2 captured",
            bus="co2 offshore buffer store",
            capital_cost=mp["co2_store_om"]+mp["co2_store_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_store"]),
            e_cyclic=True
            )
        n.add("Link", "co2 offshore buffer to offshore storage",
            bus0="co2 offshore buffer store", bus1="co2 stored offshore",
            efficiency=mp["co2_boffer_to_offshore_efficiency"],
            p_nom_extendable=True,
            )

    def chp_ccs_and_dac_eb(n, mp):
        """Biomass chp with a store and dac plant with an electric boiler and store.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
            mp (dict): Parameters for the case study.
        """

        #chp and ccs
        n.add("Carrier", "co2 captured chp")
        n.add("Bus", "co2 captured chp", carrier="co2 captured chp", unit="t_co2")
        n.add("Bus", "solid biomass chp feed", carrier="solid biomass", unit="t_biomass")

        n.add("Store", "co2 captured chp",
            e_nom_extendable=True,
            carrier="co2 captured chp",
            bus="co2 captured chp",
            capital_cost=mp["co2_store_om"]+mp["co2_store_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_store"]),
            e_cyclic=True
            )

        n.add("Link", "chp+ccs",
            bus0="solid biomass chp feed", bus1="electricity", bus2="co2 atmosphere", bus3="co2 captured chp",
            efficiency=mp["chpccs_electric_eff"], efficiency2=mp["chpccs_co2_emissions"], efficiency3=mp["chpccs_co2_captured"],
            p_nom_extendable=True,
            capital_cost=mp["chpccs_om"]+mp["chpccs_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_chpccs"]),
            marginal_cost=mp["chpccs_mc"]
            )


        # DAC and electric boiler
        n.add("Carrier", "co2 captured dac")
        n.add("Bus", "co2 captured dac", carrier="co2 captured dac", unit="t_co2")

        n.add("Store", "co2 captured dac",
            e_nom_extendable=True,
            carrier="co2 captured dac",
            bus="co2 captured dac",
            capital_cost=mp["co2_store_om"]+mp["co2_store_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_store"]),
            e_cyclic=True
            )

        n.add("Link", "dac",
                bus0="co2 atmosphere", bus1="co2 captured dac", bus2="electricity",
                efficiency=mp["dac_capture_eff"], efficiency2=mp["dac_electricity_consum"],
                p_nom_extendable=True,
                capital_cost=mp["dac_om"]+mp["dac_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_dac"])
                )

    def co2_transport(n, mp, land_distance=1000, sea_distance=1000):
        """Land and sea transport of co2 from dac and chp+ccs to harbor terminal and offshore storage.
        Current technologies are rail, road, pipeline and ship.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
            land_distance (int, optional): The distance for land transport in km. Defaults to 1000km.
            sea_distance (int, optional): The distance for sea transport in km. Defaults to 1000km.
        """

        def co2_liquefaction(n, bus_in, bus_out, mp):
            n.add("Link", f"co2 liquefaction {start}",
                bus0=bus_in, bus1=bus_out, bus2="electricity",
                efficiency=mp["co2_liquefaction_eff"],
                efficiency2=mp["co2_liquefaction_electricity_demand"],
                p_nom_extendable=True,
                capital_cost=mp["co2_liquefaction_om"]+mp["co2_liquefaction_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_liquefaction"])
                )

        # Land transport from DAC and CHP+CCS to harbor terminal
        for start in ["chp", "dac"]:

            n.add("Bus", f"co2 captured {start} liquified", carrier="co2 captured", unit="t_co2")

            co2_liquefaction(n, bus_in=f"co2 captured {start}", bus_out=f"co2 captured {start} liquified", mp=mp)

            if mp["co2_rail_transport"]:
                # Tank car cost per tonne of payload, spread over the round trips a car makes per year at this distance
                rail_cycles = transport_cycles_per_year(distance=land_distance[start], speed=mp["rail_speed"],
                                                        handling_time=mp["rail_handling_time"], available_hours=mp["rail_available_hours"])
                n.add("Link", f"co2 rail transport {start}",
                    bus0=f"co2 captured {start} liquified", bus1="harbor terminal", bus2="electricity",
                    efficiency=mp["co2_rail_eff"], efficiency2=mp["co2_rail_el_consum"] * land_distance[start],
                    p_nom_extendable=True,
                    capital_cost=mp["co2_rail_cc_payload"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_rail"])/rail_cycles, marginal_cost=mp["co2_rail_mc"] * land_distance[start]
                    )

            n.add("Link", f"co2 road transport {start}",
                bus0=f"co2 captured {start} liquified", bus1="harbor terminal", bus2="co2 atmosphere",
                efficiency=mp["co2_road_eff"], efficiency2=mp["co2_road_co2_emissions"] * land_distance[start],
                p_nom_extendable=True,
                capital_cost=mp["co2_road_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_road"]), marginal_cost=mp["co2_road_mc1"]+mp["co2_road_mc2"] * land_distance[start]
                )

            if mp["pipeline_onshore_co2_transport"]:
            # Inlet compression to pipeline pressure (fixed per tonne) plus booster stations along the line (per km)
                n.add("Link", f"co2 pipeline {start} small",
                        bus0=f"co2 captured {start}", bus1="harbor terminal", bus2="electricity",
                        efficiency=mp["co2_pipeline_efficiency"], efficiency2=mp["co2_pipeline_inlet_electricity_land"]+mp["co2_pipeline_electricity_demand_small"]*land_distance[start],
                        p_nom_extendable=True, p_nom_min=mp["co2_pipeline_module_size_small"],
                        capital_cost=mp["co2_pipeline_fixed_om"]*land_distance[start]+(mp["co2_pipeline_cc_small"]*land_distance[start] + mp["compressor_station_cc"]*
                                                max(1, round(land_distance[start]/mp["distance_between_compressor_stations_land"])))*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_pipeline"]),
                        )


        # Sea transport from harbor to offshore co2 storage
        # Ship cost and fixed O&M per tonne of cargo capacity, spread over the round trips a ship makes per year at this distance
        ship_cycles = transport_cycles_per_year(distance=sea_distance, speed=mp["ship_speed"],
                                                handling_time=mp["ship_handling_time"], available_hours=mp["ship_available_hours"])
        n.add("Link", "co2 ship transport small",
            bus0="harbor terminal", bus1="co2 offshore buffer store", bus2="co2 atmosphere",
            efficiency=mp["co2_ship_eff"], efficiency2=mp["co2_ship_co2_emissions_small"] * sea_distance,
            p_nom_extendable=True,
            capital_cost=(mp["co2_ship_om_small_payload"]+mp["co2_ship_cc_small_payload"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_ship"]))/ship_cycles,
            marginal_cost=mp["co2_ship_fuel_cost_small"] * sea_distance
            )

        if mp["pipeline_offshore_co2_transport"]:
            # Pumping liquid CO2 from the harbor terminal to pipeline pressure (fixed per tonne) plus boosters (per km)
            n.add("Link", "co2 offshore pipeline",
                bus0="harbor terminal", bus1="co2 offshore buffer store", bus2="electricity",
                efficiency=mp["co2_pipeline_efficiency"], efficiency2=mp["co2_pipeline_inlet_electricity_offshore"]+mp["co2_pipeline_electricity_demand_offshore"]*sea_distance,
                p_nom_extendable=True, p_nom_min=mp["co2_pipeline_module_size_offshore"],
                capital_cost=mp["co2_pipeline_fixed_om"]*sea_distance+(mp["co2_pipeline_cc_offshore"]*sea_distance + mp["compressor_station_cc"]*max(1, round(sea_distance/mp["distance_between_compressor_stations_sea"])))*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_pipeline"]),
                )

    def biomass_transport(n, mp, distance):
        """Road and rail transport of biomass over a specified distance. The default distance is set to 100 km.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
            mp (dict): A dictionary containing the case study parameters.
        """

        n.add("Link", "biomass rail transport chp",
            bus0="solid biomass dealer", bus1="solid biomass chp feed", bus2="electricity",
            efficiency=mp["biomass_rail_eff"], efficiency2=mp["biomass_rail_el_consum"] * distance["chp"],
            p_nom_extendable=True,
            capital_cost=mp["biomass_rail_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_rail"]),
            marginal_cost=mp["biomass_rail_mc"] * distance["chp"]
            )

        n.add("Link", "biomass road transport chp",
                bus0="solid biomass dealer", bus1="solid biomass chp feed", bus2="co2 atmosphere",
                efficiency=mp["biomass_road_eff"], efficiency2=mp["biomass_road_co2_emissions"] * distance["chp"],
                p_nom_extendable=True,
                capital_cost=mp["biomass_road_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_road"]),
                marginal_cost=mp["biomass_road_mc1"]+mp["biomass_road_mc2"] * distance["chp"]
                )


    mp = model_parameters
    n = pypsa.Network()
    n.set_snapshots(range(mp["snapshots"]))

    co2_atmosphere(n=n)
    biomass_supply(n=n, mp=mp)
    electricity_market(n=n, mp=mp)
    harbor_terminal(n=n, mp=mp)
    offshore_storage(n, mp)
    chp_ccs_and_dac_eb(n=n, mp=mp)
    co2_transport(n=n, mp=mp, land_distance=mp["co2_transport_land_distance"], sea_distance=mp["co2_transport_sea_distance"])
    biomass_transport(n=n, mp=mp, distance=mp["biomass_transport_distance"])

    return n


def model_CCU_extension(n, model_parameters):

    def hydrogen_supply(n, mp):
        """Hydrogen supply for other model components like methanol synthesis.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
        """

        n.add("Carrier", "hydrogen")
        n.add("Bus", "hydrogen", carrier="hydrogen", unit="t_hydrogen")

        n.add("Generator", "hydrogen supply",
            bus="hydrogen",
            carrier="hydrogen",
            p_nom_extendable=True,
            marginal_cost=mp["hydrogen_mc"]
            )

    def methanol_market(n, mp):
        """Methanol demand for the methanol synthesis plant. Fossil methanol can be bought from the market but releases its carbon to the atmosphere when it is used.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
        """

        n.add("Carrier", "methanol")
        n.add("Bus", "methanol", carrier="methanol", unit="t_methanol")

        n.add("Load", "methanol demand", bus="methanol", p_set=mp["methanol_demand"])

        n.add("Bus", "fossil methanol", carrier="methanol", unit="t_methanol")
        n.add("Generator", "fossil methanol supply",
                bus="fossil methanol",
                carrier="methanol",
                p_nom_extendable=True,
                marginal_cost=mp["methanol_price"]
                )
        n.add("Link", "fossil methanol supply",
                bus0="fossil methanol", bus1="methanol", bus2="co2 atmosphere",
                efficiency=1, efficiency2=mp["methanol_co2_emissions"],
                p_nom_extendable=True,
                capital_cost=0,
                marginal_cost=0
                )

    def jet_fuel_market(n, mp):
        """Jet fuel demand for the power to jet fuel plant. Fossil jet fuel can be bought from the market but releases emissions to the atmosphere. No money is made with selling fossil jet fuel to the market.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
        """

        n.add("Carrier", "jet fuel")
        n.add("Bus", "jet fuel market", carrier="jet fuel", unit="t_jet_fuel")
        n.add("Load", "jet fuel demand", bus="jet fuel market", p_set=mp["jet_fuel_demand"])

        n.add("Bus", "fossil jet fuel", carrier="jet fuel", unit="t_jet_fuel")
        n.add("Generator", "fossil jet fuel supply",
                bus="fossil jet fuel",
                carrier="jet fuel",
                p_nom_extendable=True,
                marginal_cost=mp["fossil_jet_fuel_price"]
                )
        n.add("Link", "fossil jet fuel supply",
                bus0="fossil jet fuel", bus1="jet fuel market", bus2="co2 atmosphere",
                efficiency=1, efficiency2=mp["jet_fuel_co2_emissions"],
                p_nom_extendable=True,
                capital_cost=0,
                marginal_cost=0
                )

    def methanol_from_hydrogen_and_co2(n, mp):
        """Methanol synthesis from hydrogen and co2. Methanol plant is connected to the harbor terminal.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
        """

        if "hydrogen" not in n.buses.index:
            hydrogen_supply(n, mp)
        if "methanol" not in n.buses.index:
            methanol_market(n, mp)

        # DEA data sheet includes steam demand. This is incorporated in the electricity demand with a conversion efficiency of 100%. Process has waste heat that can be used for district heating.
        # The CO2 input returns to the atmosphere when the methanol is used (bus4), as for fossil methanol.
        n.add("Link", "methanol synthesis",
            bus0="harbor terminal", bus1="hydrogen", bus2="electricity", bus3="methanol", bus4="co2 atmosphere",
            efficiency=mp["methanol_synthesis_h2_demand"], efficiency2=mp["methanol_synthesis_electricity_demand"], efficiency3=mp["methanol_synthesis_efficiency"],
            efficiency4=mp["methanol_synthesis_co2_emissions"],
            p_nom_extendable=True,
            capital_cost=mp["methanol_synthesis_om"]+mp["methanol_synthesis_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_methanol_synthesis"]),
            marginal_cost=mp["methanol_synthesis_mc"]
            )

    def power_to_jet_fuel(n, mp):
        """Power to jet fuel from electricity and co2. Jet fuel plant is connected to the harbor terminal.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
            mp (dict): A dictionary containing the cost and technology parameters.
        """

        if "jet fuel market" not in n.buses.index:
            jet_fuel_market(n, mp)

        # efficiency3: CO2 released per t CO2 input (fuel combustion + process losses)
        n.add("Link", "power to jet fuel",
            bus0="harbor terminal", bus1="electricity", bus2="jet fuel market", bus3="co2 atmosphere",
            efficiency=mp["power_to_jet_fuel_electricity_demand"], efficiency2=mp["power_to_jet_fuel_efficiency"], efficiency3=mp["power_to_jet_fuel_co2_emissions"],
            p_nom_extendable=True,
            capital_cost=mp["power_to_jet_fuel_om"]+mp["power_to_jet_fuel_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_power_to_jet_fuel"]),
            marginal_cost=mp["power_to_jet_fuel_mc"]
            )

    def biomass_to_jet_fuel(n, mp):
        """Biomass to jet fuel. All FT liquids (naphtha, jet fuel and diesel) are counted as jet fuel; by-products are not modelled.

        Args:
            n (pypsa.Network): The pypsa network object.
            mp (dict): A dictionary containing the cost and technology parameters.
            mp (dict): A dictionary containing the cost and technology parameters.
        """
        def biomass_transport(n, mp, distance):
            """Biomass transport from biomass dealer to jet fuel production side.

            Args:
                n (pypsa.Network): The pypsa network object.
                mp (dict): A dictionary containing the cost and technology parameters.
                distance (dict): A dictionary containing the distances for different transport modes.
            """

            n.add("Link", "biomass rail transport jet fuel",
                        bus0="solid biomass dealer", bus1="solid biomass jet fuel feed", bus2="electricity",
                        efficiency=mp["biomass_rail_eff"], efficiency2=mp["biomass_rail_el_consum"] * distance["jet fuel"],
                        p_nom_extendable=True,
                        capital_cost=mp["biomass_rail_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_rail"]),
                        marginal_cost=mp["biomass_rail_mc"] * distance["jet fuel"]
                        )

            n.add("Link", "biomass road transport jet fuel",
                    bus0="solid biomass dealer", bus1="solid biomass jet fuel feed", bus2="co2 atmosphere",
                    efficiency=mp["biomass_road_eff"], efficiency2=mp["biomass_road_co2_emissions"] * distance["jet fuel"],
                    p_nom_extendable=True,
                    capital_cost=mp["biomass_road_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_co2_road"]),
                    marginal_cost=mp["biomass_road_mc1"]+mp["biomass_road_mc2"] * distance["jet fuel"]
                    )

        if "jet fuel market" not in n.buses.index:
            jet_fuel_market(n, mp)

        n.add("Bus", "solid biomass jet fuel feed", carrier="solid biomass", unit="t_biomass")
        biomass_transport(n, mp, distance=mp["biomass_transport_distance"])

        # efficiency3: all biomass carbon returns to the atmosphere (fuels burnt, process CO2 vented)
        n.add("Link", "biomass to jet fuel",
            bus0="solid biomass jet fuel feed", bus1="electricity", bus2="jet fuel market", bus3="co2 atmosphere",
            efficiency=mp["biomass_to_jet_fuel_electricity"], efficiency2=mp["biomass_to_jet_fuel_efficiency"], efficiency3=mp["biomass_to_jet_fuel_co2_emissions"],
            p_nom_extendable=True,
            capital_cost=mp["biomass_to_jet_fuel_om"]+mp["biomass_to_jet_fuel_cc"]*crf(rate=mp["discount_rate"], lifetime=mp["lifetime_biomass_to_jet_fuel"]),
            marginal_cost=mp["biomass_to_jet_fuel_mc"]
            )

    if model_parameters["CCU_extension"]["methanol_synthesis"]:
        methanol_from_hydrogen_and_co2(n, model_parameters)

    if model_parameters["CCU_extension"]["power_to_jet_fuel"]:
        power_to_jet_fuel(n, model_parameters)

    if model_parameters["CCU_extension"]["biomass_to_jet_fuel"]:
        biomass_to_jet_fuel(n, model_parameters)



if __name__ == "__main__":

    show_or_save = "save"
    save_path = f"output_data/{int(time.time())}"


    yaml_files = ["model_component_data.yaml", "market_data.yaml", "case_study_data.yaml"]
    model_parameters = {}

    for yaml_file in yaml_files:
        with open(os.path.join("input_data", yaml_file), "r") as f:
            data = yaml.safe_load(f)
            model_parameters.update(data)

    if show_or_save == "save":
        os.makedirs(save_path)


    n = base_model(model_parameters=model_parameters)

    model_CCU_extension(n, model_parameters)

    n_solved = mop.model_optimization(n=n, mp=model_parameters)

    mot.plot_carbon_sankey(n=n_solved, mp=model_parameters, save_path=save_path, show_or_save=show_or_save)

    print(f"system cost: {n_solved.objective + n_solved.objective_constant}")
    print(f"Stored: {n_solved.stores_t.e['co2 stored offshore'].iloc[-1]}")
    co2_price = n_solved.model.constraints["co2_target"].dual
    print(f"CO2 shadow price: {float(co2_price)}")

    # Optimal capacities (p_nom_opt refers to the input at bus0 of each link)
    capacity_links = ["chp+ccs", "dac", "power to jet fuel", "biomass to jet fuel"]
    capacities = n_solved.links.p_nom_opt.reindex(capacity_links)  # NaN if a CCU extension is switched off
    print(f"Capacities:\n{capacities}")

    # Store capacities (atmosphere excluded, e_nom = inf)
    store_capacities = pd.DataFrame({
        "installed": n_solved.stores.e_nom_opt,
        "used": n_solved.stores_t.e.max(),  # highest filling level over all snapshots
    }).drop("co2 atmosphere")
    print(f"Store capacities [t]:\n{store_capacities}")

    # Used CO2 transport routes: built capacity and total CO2 transported (input at bus0)
    co2_routes = [link for link in n_solved.links.index
                  if link.startswith("co2") and ("transport" in link or "pipeline" in link)]
    weights = n_solved.snapshot_weightings.generators
    route_summary = pd.DataFrame({
        "capacity": n_solved.links.p_nom_opt[co2_routes],
        "transported": n_solved.links_t.p0[co2_routes].mul(weights, axis=0).sum(),
    })
    used_routes = route_summary[(route_summary["capacity"] > 1e-3) | (route_summary["transported"] > 1e-3)]
    print(f"Used CO2 transport routes [t_co2]:\n{used_routes}")

    # Fossil jet fuel import (only exists if a jet fuel CCU extension is active)
    if "fossil jet fuel supply" in n_solved.links.index:
        fossil_import = n_solved.links_t.p0["fossil jet fuel supply"].mul(weights)
        print(f"Fossil jet fuel import per snapshot [t_jet_fuel]:\n{fossil_import}")
        print(f"Fossil jet fuel import total [t_jet_fuel]: {fossil_import.sum()}")
