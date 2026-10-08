import matplotlib.pyplot as plt
import numpy as np
import os
import time

import pypsa

"""Simple modelling of BECCS and DACCS co2 value chains.
    #TODO:
    - Rework pipeline modelling 
    - Split script into multiple files: model components; optimization; plotting; cost and technology parameters (yaml); case study parameters (yaml)
    - Write a new function in this file that adds model alternatives: CCU, electrcity generation
    - Add new script for data output and analysis in excel
    """


def core_model(cost_and_tech_params, case_study_params):
    """The core model consists of the following components:
        - atmosphere,
        - biomass supply,
        - harbor terminal and offshore storage,
        - chp+ccs and dac+heatpump,
        - electricity and heat loads,
        - co2 transport and biomass transport.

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
        
    def biomass_supply(n, catp):
        """Solid biomass is generated and stored.

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
        """
        
        n.add("Carrier", "solid biomass")
        n.add("Bus", "solid biomass dealer", carrier="solid biomass", unit="t_biomass")

        n.add("Store", "solid biomass",
            e_nom_extendable=True,
            e_initial=catp["biomass_potential"],
            carrier="solid biomass",
            bus="solid biomass dealer",
            marginal_cost=catp["biomass_mc"] #biomass price
            )

        n.add("Generator", "solid biomass supply",
            bus="solid biomass dealer",
            carrier="solid biomass",
            p_nom_extendable=True,
            p_nom_max=catp["biomass_potential"]
            )

    def harbor_terminal_and_offshore_storage(n, catp):
        """Harbor terminal serves as gathering point for co2 on land before it is shipped to the offshore storage side.

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
        """

        # Harbor terminal
        n.add("Carrier", "co2 captured")
        n.add("Bus", "harbor terminal", carrier="co2 captured", unit="t_co2")
        n.add("Store", "co2 storage harbor terminal",
            e_nom_extendable=True,
            carrier="co2 captured",
            bus="harbor terminal",
            capital_cost=catp["co2_store_harbor_cc"],
            e_cyclic=True
            )

        # Offshore storage
        n.add("Carrier", "co2 stored offshore")
        n.add("Bus", "co2 stored offshore", carrier="co2 stored offshore")
        n.add("Store", "co2 stored offshore",
            e_nom=catp["offshore_storage_capacity"],
            carrier="co2 stored offshore",
            bus="co2 stored offshore"
            )

    def electricity_and_heat_loads(n, catp):
        """Heat and electricity loads for the biomass chp. And a heat vent for the energy balance.

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
        """

        n.add("Carrier", "electricity")
        n.add("Bus", "electricity", carrier="electricity")
        n.add("Carrier", "heat")
        n.add("Bus", "heat", carrier="heat")
        
        # Loads
        n.add("Load", "heat load", bus="heat", p_set=catp["heat_load"])
        n.add("Load", "electricity load", bus="electricity", p_set=catp["electricity_load"])

        # Heat vent
        n.add("Generator", "heat vent",
            bus="heat",
            carrier="heat",
            p_nom_extendable=True,
            p_max_pu=0,
            p_min_pu=-1,
            )

    def chp_ccs_and_dac_hp(n, catp):
        """Biomass chp with a store and dac plant with a heat pump and store.

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
        """

        #chp and ccs
        n.add("Carrier", "co2 captured chp")
        n.add("Bus", "co2 captured chp", carrier="co2 captured chp", unit="t_co2")
        n.add("Bus", "solid biomass chp feed", carrier="solid biomass", unit="t_biomass",)

        n.add("Store", "co2 captured chp",
            e_nom=catp["chp_cc_co2_store_capacity"],
            carrier="co2 captured chp",
            bus="co2 captured chp",
            e_cyclic=True
            )

        n.add("Link", "chp+ccs",
            bus0="solid biomass chp feed", bus1="electricity", bus2="heat", bus3="co2 atmosphere", bus4="co2 captured chp",
            efficiency=catp["chpccs_electric_eff"], efficiency2=catp["chpccs_thermal_eff"], efficiency3=catp["chpccs_co2_emissions"], efficiency4=catp["chpccs_co2_captured"],
            p_nom_extendable=True, capital_cost=catp["chpccs_cc"], marginal_cost=catp["chpccs_mc"]
            )


        # DAC and heat pump
        n.add("Carrier", "heat_heat_pump")
        n.add("Bus", "heat_heat_pump", carrier="heat_heat_pump")
        n.add("Carrier", "co2 captured dac")
        n.add("Bus", "co2 captured dac", carrier="co2 captured dac", unit="t_co2")

        n.add("Store", "co2 captured dac",
            e_nom=catp["dac_co2_store_capacity"],
            carrier="co2 captured dac",
            bus="co2 captured dac",
            e_cyclic=True
            )
        
        n.add("Link", "heat pump dac",
                bus0="electricity", bus1="heat_heat_pump",
                efficiency=catp["heat_pump_COP"],
                p_nom_extendable=True, capital_cost=catp["heat_pump_cc"]
                )
        
        n.add("Link", "dac",
                bus0="co2 atmosphere", bus1="co2 captured dac", bus2="electricity", bus3="heat_heat_pump",
                efficiency=catp["dac_capture_eff"], efficiency2=catp["dac_electricity_consum"], efficiency3=catp["dac_heat_consum"],
                p_nom_extendable=True, capital_cost=catp["dac_cc"]
                )

    def co2_transport(n, catp, land_distance=1000, sea_distance=1000):
        """Land and sea transport of co2 from dac and chp+ccs to harbor terminal and offshore storage.
        Current technologies are rail, road, pipeline and ship.
        #TODO: Both pipelines needs to be modelled in p_nom_mod.

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
            land_distance (int, optional): The distance for land transport in km. Defaults to 1000km.
            sea_distance (int, optional): The distance for sea transport in km. Defaults to 1000km.
        """
        
        for start in ["chp", "dac"]:
            n.add("Link", f"co2 rail transport {start}",
                bus0=f"co2 captured {start}", bus1="harbor terminal", bus2="electricity",
                efficiency=catp["co2_rail_t_eff"], efficiency2=catp["co2_rail_t_el_consum"] * land_distance,
                p_nom_extendable=True, marginal_cost=catp["co2_rail_t_mc"] * land_distance
                )

            n.add("Link", f"co2 road transport {start}",
                bus0=f"co2 captured {start}", bus1="harbor terminal", bus2="co2 atmosphere",
                efficiency=catp["co2_road_t_eff"], efficiency2=catp["co2_road_t_co2_emissions"] * land_distance,
                p_nom_extendable=True, marginal_cost=catp["co2_road_t_mc"] * land_distance
                )

            n.add("Link", f"co2 pipeline onshore transport {start}",
                    bus0=f"co2 captured {start}", bus1="harbor terminal",
                    efficiency=catp["co2_pipeline_onshore_t_efficiency"],
                    p_nom_extendable=True, capital_cost=catp["co2_pipeline_onshore_t_cc"]
                    )

        

        # Sea transport from harbor to offshore co2 storage, assumed 1000km
        n.add("Link", "co2 ship transport",
            bus0="harbor terminal", bus1="co2 stored offshore", bus2="co2 atmosphere",
            efficiency=catp["co2_ship_t_eff"], efficiency2=catp["co2_ship_t_co2_emissions"] * sea_distance,
            p_nom_extendable=True, marginal_cost=catp["co2_ship_t_mc"] * sea_distance
            )

        n.add("Link", "co2 pipeline offshore transport",
            bus0="harbor terminal", bus1="co2 stored offshore",
            efficiency=catp["co2_pipeline_offshore_t_eff"],
            p_nom_extendable=True, capital_cost=catp["co2_pipeline_offshore_t_cc"]
            )

    def biomass_transport(n, catp, distance=100):
        """Road and rail transport of biomass over a specified distance. The default distance is set to 100 km. 

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
            distance (int, optional): Distance between biomass dealer and chp feed. Defaults to 100km.
        """
        
        n.add("Link", "biomass rail transport",
            bus0="solid biomass dealer", bus1="solid biomass chp feed", bus2="electricity",
            efficiency=catp["biomass_rail_t_eff"], efficiency2=catp["biomass_rail_t_el_consum"] * distance,
            p_nom_extendable=True, marginal_cost=catp["biomass_rail_t_mc"] * distance
            )
    
        n.add("Link", "biomass road transport",
                bus0="solid biomass dealer", bus1="solid biomass chp feed", bus2="co2 atmosphere",
                efficiency=catp["biomass_road_t_eff"], efficiency2=catp["biomass_road_t_co2_emissions"] * distance,
                p_nom_extendable=True, marginal_cost=catp["biomass_road_t_mc"] * distance
                )

    csp = case_study_params
    n = pypsa.Network()
    n.set_snapshots(range(csp["snapshots"]))

    co2_atmosphere(n, catp=cost_and_tech_params)
    biomass_supply(n, catp=cost_and_tech_params)
    harbor_terminal_and_offshore_storage(n, catp=cost_and_tech_params)
    electricity_and_heat_loads(n, catp=cost_and_tech_params)
    chp_ccs_and_dac_hp(n, catp=cost_and_tech_params)
    co2_transport(n, catp=cost_and_tech_params, land_distance=csp["co2_transport_land_distance"], sea_distance=csp["co2_transport_sea_distance"])
    biomass_transport(n, catp=cost_and_tech_params, distance=csp["biomass_transport_distance"])

    return n


def model_optimization_and_plot(n, save_path, show_or_save="show"):
    
    n.optimize.create_model()

    """# Constraint that all co2 stores but the offshore store must be empty in the last snapshot
    stores_to_empty = ["co2 captured chp", "co2 captured dac", "co2 captured harbor"]
    n.model.add_constraints(n.model.variables.Store_e.loc[n.snapshots[-1], stores_to_empty] == 0, name="final_snapshot_conshore_stores_empty")"""

    # Constraint that DAC must remove at least 10 tons of co2 from the atmosphere in every snapshot
    dac_capture = n.model.variables.Link_p.sel(name="dac") * n.links.at["dac", "efficiency"]
    n.model.add_constraints(dac_capture >= 10, name="min_dac_capture_per_snapshot")

    # Track the combined CO2 store state at each snapshot.
    co2_store_names = ["co2 stored offshore", "co2 atmosphere"]
    total_co2_emitted = n.model.add_variables(coords=[n.snapshots], dims=["snapshot"], name="total_co2_emitted")
    n.model.add_constraints(total_co2_emitted == n.model.variables.Store_e.loc[:, co2_store_names].sum("name"),
        name="define_total_co2_emitted")


    status, condition = n.optimize.solve_model(solver_name="gurobi")

    test = n.statistics.prices()
    print(test)

    if condition == "optimal":
        co2_stores = ["co2 atmosphere", "co2 captured harbor", "co2 stored offshore", "co2 captured chp", "co2 captured dac",]
        co2_stores_ax = plt.figure().add_subplot()
        n.stores_t.e[co2_stores].plot(ax=co2_stores_ax)
        n.model.variables["total_co2_emitted"].solution.to_pandas().plot(ax=co2_stores_ax, label="total co2 emitted")

        co2_transport_links = [link for link in n.links_t.p0 if "co2" in link and "transport" in link]
        co2_transport_links_ax = n.links_t.p0[co2_transport_links].plot()

        co2_sources_ax = plt.figure().add_subplot()
        n.links_t.p4["chp+ccs"].plot(ax=co2_sources_ax, label="chp with ccs")
        n.links_t.p1["dac"].plot(ax=co2_sources_ax, label="dac")

        #generators_ax = n.generators_t.p.plot()

        plot_dict = {"co2_stores": co2_stores_ax,
                    "co2_transport_links": co2_transport_links_ax,
                    "co2_sources": co2_sources_ax}

        for name, ax in plot_dict.items():
            ax.set(
                title=name.replace("_", " "),
                ylabel="ton co2",
                xlabel="hours")
            ax.grid(True)
            ax.legend()

        if show_or_save == "show":
            plt.show()
        elif show_or_save == "save":
            for name, ax in plot_dict.items():
                ax.figure.savefig(f"{save_path}/{name}.png", dpi=300)
        
    else:
        print(f"Optimization failed: {status}, {condition}")



if __name__ == "__main__":

    save_path = f"output_data/{int(time.time())}"
    os.makedirs(save_path, exist_ok=True)

    case_study_params = {
        "snapshots": 3,
        "co2_transport_land_distance": 1000, #km
        "co2_transport_sea_distance": 1000, #km
        "biomass_transport_distance": 100, #km
    }

    cost_and_tech_params = {
        "electricity_load": 100, #MW/snapshot
        "heat_load": 100, #MW/snapshot
        "electricity_market_price": 10, #€/MWh
        "biomass_potential": 1000,   #MWh of biomass available in every snapshot (generator) and initially (store)
        "biomass_mc": 30, #€/MWh_biomass
        "co2_rail_t_mc":0.01, # €/t_co2 transported/km
        "co2_store_harbor_cc": 1000,  # €/t_co2 capacity
        "chpccs_electric_eff": 0.35, #MWh_el / MWh_biomass
        "chpccs_thermal_eff": 0.5, #MWh_th / MWh_biomass
        "chpccs_co2_emissions": -0.161, # 0.0345 - 0.1955 t_co2 / MWh_biomass
        "chpccs_co2_captured": 0.1955, #t_co2 / MWh_biomass
        "chpccs_cc": 10000, #€/MW_biomass
        "chpccs_mc": 300, #€/MWh_biomass
        "co2_rail_t_eff": 1, #No losses during transport
        "co2_rail_t_el_consum": -0.000035, #MWh / t_co2 transported / km
        "co2_road_t_eff":1, #No losses during transport
        "co2_road_t_co2_emissions": 0.0001, #t_co2 emitted / t_co2 transported / km
        "co2_road_t_mc": 1.500, # €/t_co2 transported/km
        "offshore_storage_capacity": 6e6, #t_co2
        "co2_ship_t_eff": 1, #No losses during transport
        "co2_ship_t_co2_emissions": 0.00001, #ton_co2 emitted / t_co2 transported / km
        "co2_ship_t_mc": 0.01, # € / ton_co2 transported, 1000km of transport assumed
        "co2_pipeline_offshore_t_eff": 1, #No losses during transport
        "co2_pipeline_offshore_t_cc": 2400000, #€, 1000km of transport assumed
        "biomass_rail_t_eff": 1, #No losses during transport
        "biomass_rail_t_el_consum": -0.000035, #MWh/t_biomass/km
        "biomass_rail_t_mc": 0.01, # €/t_biomass transported/km
        "biomass_road_t_eff": 1, #No losses during transport
        "biomass_road_t_co2_emissions": 0.00008, #t_co2 emitted / t_biomass transported/km
        "biomass_road_t_mc": 1.50, # €/t_biomass transported/km
        "co2_pipeline_onshore_t_efficiency": 1, #No losses during transport
        "co2_pipeline_onshore_t_cc": 2000000, #€, 1000km of transport assumed
        "dac_capture_eff": 1, # Not captured co2 is immediatly released to the atmosphere
        "dac_electricity_consum": -0.35, # MWh_el / ton_co2 captured
        "dac_heat_consum": -2, # MWh_th / ton_co2 captured
        "dac_cc": 8, #€/ ton_co2 captured
        "heat_pump_COP": 3, #coefficient of performance
        "heat_pump_cc": 200000, #€ / MWh_el consumed
        "chp_cc_co2_store_capacity": 1000, #t_co2
        "dac_co2_store_capacity": 1000, #t_co2
        "co2_in_atmosphere": 3.3e9, #t_co2

    }

    n = core_model(cost_and_tech_params, case_study_params)
    
    model_optimization_and_plot(n, save_path)