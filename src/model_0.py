import matplotlib.pyplot as plt
import numpy as np
import os
import time
import yaml

import pypsa

from result_output import shadow_price_report

"""Simple modelling of BECCS and DACCS co2 value chains.
    #TODO:
    - Split script into multiple files: model components; optimization; plotting/output
    - Postponed: Write a new function in this file that adds model alternatives: electrcity generation
    - Model stores and road, rail, ship transport more detailed.
    """


def base_model(cost_and_tech_params, case_study_params):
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
        n.add("Load", "heat load", bus="heat", p_set=catp["heat_load_chpccs"])
        n.add("Load", "electricity load", bus="electricity", p_set=catp["electricity_load"])

        # Heat vent
        n.add("Generator", "heat vent",
            bus="heat",
            carrier="heat",
            p_nom_extendable=True,
            p_max_pu=0,
            p_min_pu=-1,
            )

    def chp_ccs_and_dac_eb(n, catp):
        """Biomass chp with a store and dac plant with an electric boiler and store.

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


        # DAC and electric boiler
        """n.add("Carrier", "heat pump")
        n.add("Bus", "heat pump", carrier="heat pump", unit="MWh_th")"""
        n.add("Carrier", "co2 captured dac")
        n.add("Bus", "co2 captured dac", carrier="co2 captured dac", unit="t_co2")

        n.add("Store", "co2 captured dac",
            e_nom=catp["dac_co2_store_capacity"],
            carrier="co2 captured dac",
            bus="co2 captured dac",
            e_cyclic=True
            )
        """
        n.add("Link", "heat pump dac",
                bus0="electricity", bus1="heat pump",
                efficiency=catp["heat_pump_COP"],
                p_nom_extendable=True, capital_cost=catp["heat_pump_cc"]
                )"""
        
        n.add("Link", "dac",
                bus0="co2 atmosphere", bus1="co2 captured dac", bus2="electricity", #bus3="heat pump",
                efficiency=catp["dac_capture_eff"], efficiency2=catp["dac_electricity_consum"], #efficiency3=catp["dac_heat_consum"],
                p_nom_extendable=True, capital_cost=catp["dac_cc"], marginal_cost=catp["dac_mc"]
                )

    def co2_transport(n, catp, land_distance=1000, sea_distance=1000):
        """Land and sea transport of co2 from dac and chp+ccs to harbor terminal and offshore storage.
        Current technologies are rail, road, pipeline and ship.

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
            land_distance (int, optional): The distance for land transport in km. Defaults to 1000km.
            sea_distance (int, optional): The distance for sea transport in km. Defaults to 1000km.
        """
        
        for start in ["chp", "dac"]:
            n.add("Link", f"co2 rail transport {start}",
                bus0=f"co2 captured {start}", bus1="harbor terminal", bus2="electricity",
                efficiency=catp["co2_rail_eff"], efficiency2=catp["co2_rail_el_consum"] * land_distance,
                p_nom_extendable=True, marginal_cost=catp["co2_rail_mc"] * land_distance
                )

            n.add("Link", f"co2 road transport {start}",
                bus0=f"co2 captured {start}", bus1="harbor terminal", bus2="co2 atmosphere",
                efficiency=catp["co2_road_eff"], efficiency2=catp["co2_road_co2_emissions"] * land_distance,
                p_nom_extendable=True, marginal_cost=catp["co2_road_mc"] * land_distance
                )

            for size in ["small", "medium", "large"]:
                n.add("Link", f"co2 pipeline {start} {size}",
                        bus0=f"co2 captured {start}", bus1="harbor terminal", bus2="electricity",
                        efficiency=catp["co2_pipeline_efficiency"], efficiency2=catp[f"co2_pipeline_electricity_demand_{size}"]*land_distance,
                        p_nom_extendable=True,
                        p_nom_mod=catp[f"co2_pipeline_module_size_{size}"],
                        capital_cost=catp[f"co2_pipeline_cc_{size}"]*land_distance + catp["compressor_station_cc"]*max(1, round(land_distance/catp["distance_between_compressor_stations_land"])),
                        marginal_cost=catp["co2_pipeline_fixed_om"]*land_distance
                        )

        

        # Sea transport from harbor to offshore co2 storage, assumed 1000km
        n.add("Link", "co2 ship transport",
            bus0="harbor terminal", bus1="co2 stored offshore", bus2="co2 atmosphere",
            efficiency=catp["co2_ship_eff"], efficiency2=catp["co2_ship_co2_emissions"] * sea_distance,
            p_nom_extendable=True, marginal_cost=catp["co2_ship_mc"] * sea_distance
            )

        n.add("Link", "co2 offshore pipeline",
            bus0="harbor terminal", bus1="co2 stored offshore", bus2="electricity",
            efficiency=catp["co2_pipeline_efficiency"], efficiency2=catp[f"co2_pipeline_electricity_demand_offshore"]*sea_distance,
            p_nom_extendable=True,
            p_nom_mod=catp["co2_pipeline_module_size_offshore"],
            capital_cost=catp["co2_pipeline_cc_offshore"]*sea_distance + catp["compressor_station_cc"]*max(1, round(sea_distance/catp["distance_between_compressor_stations_sea"])),
            marginal_cost=catp["co2_pipeline_fixed_om"]*sea_distance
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
            efficiency=catp["biomass_rail_eff"], efficiency2=catp["biomass_rail_el_consum"] * distance,
            p_nom_extendable=True, marginal_cost=catp["biomass_rail_mc"] * distance
            )
    
        n.add("Link", "biomass road transport",
                bus0="solid biomass dealer", bus1="solid biomass chp feed", bus2="co2 atmosphere",
                efficiency=catp["biomass_road_eff"], efficiency2=catp["biomass_road_co2_emissions"] * distance,
                p_nom_extendable=True, marginal_cost=catp["biomass_road_mc"] * distance
                )


    csp = case_study_params
    n = pypsa.Network()
    n.set_snapshots(range(csp["snapshots"]))

    co2_atmosphere(n=n)
    biomass_supply(n=n, catp=cost_and_tech_params)
    harbor_terminal_and_offshore_storage(n=n, catp=cost_and_tech_params)
    electricity_and_heat_loads(n=n, catp=cost_and_tech_params)
    chp_ccs_and_dac_eb(n=n, catp=cost_and_tech_params)
    co2_transport(n=n, catp=cost_and_tech_params, land_distance=csp["co2_transport_land_distance"], sea_distance=csp["co2_transport_sea_distance"])
    biomass_transport(n=n, catp=cost_and_tech_params, distance=csp["biomass_transport_distance"])

    return n


def model_CCU_extension(n, cost_and_tech_params, case_study_params):

    def hydrogen_supply(n, catp):
        """Hydrogen supply for other model components like methanol synthesis.

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
        """
        
        n.add("Carrier", "hydrogen")
        n.add("Bus", "hydrogen", carrier="hydrogen", unit="t_hydrogen")

        n.add("Generator", "hydrogen supply",
            bus="hydrogen",
            carrier="hydrogen",
            p_nom_extendable=True,
            marginal_cost=catp["hydrogen_mc"]
            )

    def methanol_demand(n, catp):
        """Methanol demand for the methanol synthesis plant.

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
        """
        
        n.add("Carrier", "methanol")
        n.add("Bus", "methanol", carrier="methanol", unit="t_methanol")

        n.add("Load", "methanol demand", bus="methanol", p_set=catp["methanol_demand"])

    def jet_fuel_demand(n, catp):
        """Jet fuel demand for the power to jet fuel plant.

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
        """
        
        n.add("Carrier", "jet fuel")
        n.add("Bus", "jet fuel", carrier="jet fuel", unit="t_jet_fuel")

        n.add("Load", "jet fuel demand", bus="jet fuel", p_set=catp["jet_fuel_demand"])
    
    def methanol_from_hydrogen_and_co2(n, catp):
        """Methanol synthesis from hydrogen and co2. Methanol plant is connected to the harbor terminal. 

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
        """

        if "hydrogen" not in n.buses.index:
            hydrogen_supply(n, catp)
        if "methanol" not in n.buses.index:
            methanol_demand(n, catp)

        # DEA data sheet includes steam demand. This is incorporated in the electricity demand with a conversion efficiency of 100%. Process has waste heat that can be used for district heating.
        n.add("Link", "methanol synthesis",
            bus0="harbor terminal", bus1="hydrogen", bus2="electricity", bus3="methanol",
            efficiency=catp["methanol_synthesis_h2_demand"], efficiency2=catp["methanol_synthesis_electricity_demand"], efficiency3=catp["methanol_synthesis_efficiency"],
            p_nom_extendable=True, capital_cost=catp["methanol_synthesis_cc"], marginal_cost=catp["methanol_synthesis_mc"]
            )

    def power_to_jet_fuel(n, catp):
        """Power to jet fuel from electricity and co2. Jet fuel plant is connected to the harbor terminal.

        Args:
            n (pypsa.Network): The pypsa network object.
            catp (dict): A dictionary containing the cost and technology parameters.
        """

        if "jet fuel" not in n.buses.index:
            jet_fuel_demand(n, catp)

        n.add("Link", "power to jet fuel",
            bus0="harbor terminal", bus1="electricity", bus2="jet fuel",
            efficiency=catp["power_to_jet_fuel_electricity_demand"], efficiency2=catp["power_to_jet_fuel_efficiency"],
            p_nom_extendable=True, capital_cost=catp["power_to_jet_fuel_cc"], marginal_cost=catp["power_to_jet_fuel_mc"]
            )

    if case_study_params["CCU_extension"]["methanol_synthesis"]:
        methanol_from_hydrogen_and_co2(n, cost_and_tech_params)

    if case_study_params["CCU_extension"]["power_to_jet_fuel"]:
        power_to_jet_fuel(n, cost_and_tech_params)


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
        co2_stores = ["co2 atmosphere", "co2 storage harbor terminal", "co2 stored offshore", "co2 captured chp", "co2 captured dac",]
        co2_stores_ax = plt.figure().add_subplot()
        n.stores_t.e[co2_stores].plot(ax=co2_stores_ax)
        #n.model.variables["total_co2_emitted"].solution.to_pandas().plot(ax=co2_stores_ax, label="total co2 emitted")

        co2_transport_links = [link for link in n.links_t.p0 if "co2" in link]
        co2_transport_links_ax = n.links_t.p0[co2_transport_links].plot()

        co2_sources = [link for link in n.links_t.p0 if "co2" not in link and "transport" not in link]
        co2_sources_ax = n.links_t.p0[co2_sources].plot()
        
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

    show_or_save = "save"
    save_path = f"output_data/{int(time.time())}"


    yaml_files = ["model_component_data.yaml", "market_data.yaml", "case_study_data.yaml"]
    cost_and_tech_params, case_study_params = {}, {}

    for yaml_file in yaml_files:
        with open(os.path.join("input_data", yaml_file), "r") as f:
            data = yaml.safe_load(f)
            if yaml_file == "model_component_data.yaml" or yaml_file == "market_data.yaml":
                cost_and_tech_params.update(data)
            elif yaml_file == "case_study_data.yaml":
                case_study_params.update(data)
    
    if show_or_save == "save":
        os.makedirs(save_path)


    n = base_model(cost_and_tech_params=cost_and_tech_params, case_study_params=case_study_params)

    model_CCU_extension(n, cost_and_tech_params, case_study_params)
    
    model_optimization_and_plot(n=n, save_path=save_path, show_or_save=show_or_save)

    rep = shadow_price_report(n, save_path=save_path)