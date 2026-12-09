import time
import yaml
import os
import numpy as np
import xarray as xr
import matplotlib.pyplot as plt

import model_components as mc


def model_constraints(n, mp):

    def co2_target(n, mp):
        """Net emission target."""
        atmosphere = n.model.variables["Store-e"].sel(name="co2 atmosphere")
        n.model.add_constraints(atmosphere.sel(snapshot=n.snapshots[-1]) <= mp["co2_target"], name="co2_target")

    def offshore_storage_availability(n, mp):
        # Upper bound on the offshore storage capacity; the model chooses the size up to this limit
        offshore_capacity = n.model.variables["Store-e_nom"].sel(name="co2 stored offshore")
        n.model.add_constraints(offshore_capacity <= mp["offshore_storage_availability"], name="offshore_storage_availability")

    def biomass_availability(n, mp):
        # Upper bound on the biomass supply; the model chooses the size up to this limit
        biomass_supply = n.model.variables["Generator-p_nom_max"].sel(name="solid biomass supply")
        n.model.add_constraints(biomass_supply <= mp["biomass_availability"], name="biomass_availability")

    def buffer_storages(n, mp):
        # Transport constraints: buffer storage at both ends of a batch-wise transport route (train, truck, ship) must be
        # buffer_storage_capacity_factor (currently 1.5) times the unit size of the largest transport technology that is built.
        # Pipelines are continuous (unit size 0) and therefore need no buffer constraint.
        #
        # Variable values are unknown before solving, so "is this technology built?" cannot be checked with an if-statement.
        # Instead, a binary variable per transport link is introduced:
        #   p_nom[link] <= M * built[link]                         (link can only have capacity if built = 1)
        #   e_nom[store] >= factor * unit_size[link] * built[link]  (store must fit one batch of every built technology)
        # One constraint per technology automatically yields e_nom >= max(unit sizes of all built technologies).

        factor = mp["buffer_storage_capacity_factor"]
        built = {}

        def transport_built(link):
            # Binary "is built" variable per transport link, shared between all stores the link connects
            if link not in built:
                big_m = n.links.at[link, "p_nom_max"]
                if not np.isfinite(big_m):
                    big_m = mp.get("transport_big_m", 1e7)  # upper bound on transport capacity [t_co2/yr]
                built[link] = n.model.add_variables(binary=True, name=f"{link} built")
                n.model.add_constraints(n.model["Link-p_nom"].sel(name=link) - big_m * built[link] <= 0,
                                        name=f"{link} built big-M")
            return built[link]

        def add_buffer_constraints(stores, unit_sizes, label):
            for store in stores:
                for link, unit_size in unit_sizes.items():
                    if link not in n.links.index or unit_size <= 0:
                        continue
                    required = factor * unit_size * transport_built(link)
                    if n.stores.at[store, "e_nom_extendable"]:
                        store_capacity = n.model["Store-e_nom"].sel(name=store)
                        n.model.add_constraints(store_capacity - required >= 0, name=f"{label} buffer {store} {link}")
                    else:
                        # Fixed store size: the technology may only be built if its batch fits into the store
                        n.model.add_constraints(required <= n.stores.at[store, "e_nom"], name=f"{label} buffer {store} {link}")

        # For land transport (source buffer at the capture site and destination buffer at the harbor terminal)
        for start in ["chp", "dac"]:
            add_buffer_constraints(
                stores=[f"co2 captured {start}", "co2 storage harbor terminal"],
                unit_sizes={f"co2 rail transport {start}": mp["co2_rail_train_capacity"],
                            f"co2 road transport {start}": mp["co2_road_truck_capacity"]},
                label="land")

        # For sea transport
        add_buffer_constraints(
            stores=["co2 storage harbor terminal", "co2 offshore buffer store"],
            unit_sizes={"co2 ship transport small": mp["ship_capacity_small"]},
            label="sea")

    #buffer_storages(n, mp)
    co2_target(n, mp)
    offshore_storage_availability(n, mp)
    biomass_availability(n, mp)

def plot_results(n, save_path, show_or_save="show"):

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
            xlabel="years")
        ax.grid(True)
        ax.legend()

    if show_or_save == "show":
        plt.show()
    elif show_or_save == "save":
        for name, ax in plot_dict.items():
            ax.figure.savefig(f"{save_path}/{name}.png", dpi=300)


# Marginal costs that depend on swept parameters: (component, name) -> function of mp
PARAMETER_MARGINAL_COSTS = {
    ("Generator", "electricity grid import"): lambda mp: mp["electricity_market_price"],
    ("Generator", "electricity grid export"): lambda mp: mp["electricity_market_price"] * (1 - mp["electricity_grid_fee"]),  # sink: dispatch <= 0
    ("Generator", "solid biomass supply"): lambda mp: mp["biomass_price"],
    ("Generator", "fossil jet fuel supply"): lambda mp: mp["fossil_jet_fuel_price"],
}
COMPONENT_TABLES = {"Generator": "generators", "Link": "links"}


def build_model(n, mp):
    """Create the optimization model once and remember the objective and marginal costs it was built with."""
    n.optimize.create_model()
    model_constraints(n, mp)

    base = {"objective": n.model.objective.expression, "marginal_cost": {}}
    for (component, name) in PARAMETER_MARGINAL_COSTS:
        table = getattr(n, COMPONENT_TABLES[component])
        if name in table.index:
            base["marginal_cost"][(component, name)] = table.at[name, "marginal_cost"]
    return base


def update_parameters(n, mp, base):
    """Write the current parameter values of mp into the existing model without rebuilding it.

    Covers electricity_market_price, electricity_grid_fee, biomass_price, fossil_jet_fuel_price (objective coefficients),
    jet_fuel_demand (nodal balance rhs), offshore_storage_availability and co2_target (constraint rhs).
    """
    # Marginal costs: add (new - built) * weighting * dispatch to the objective the model was built with
    weights = xr.DataArray(n.snapshot_weightings.objective.values, coords={"snapshot": n.snapshots}, dims="snapshot")
    objective = base["objective"]
    for (component, name), built_cost in base["marginal_cost"].items():
        new_cost = PARAMETER_MARGINAL_COSTS[(component, name)](mp)
        getattr(n, COMPONENT_TABLES[component]).at[name, "marginal_cost"] = new_cost  # keeps n.statistics() consistent
        if new_cost != built_cost:
            dispatch = n.model.variables[f"{component}-p"].sel(name=name)
            objective = objective + ((new_cost - built_cost) * weights * dispatch).sum()
    n.model.objective = objective

    # Jet fuel demand: right-hand side of the nodal balance at the jet fuel market bus (rhs = load p_set)
    if "jet fuel demand" in n.loads.index:
        n.loads.at["jet fuel demand", "p_set"] = mp["jet_fuel_demand"]
        nodal_balance = n.model.constraints["Bus-nodal_balance"]
        rhs = nodal_balance.rhs.copy()
        rhs.loc[{"name": "jet fuel market"}] = mp["jet_fuel_demand"]
        nodal_balance.update(rhs=rhs)

    # Offshore storage availability: right-hand side of the custom constraint
    if "offshore_storage_availability" in n.model.constraints:
        n.model.constraints["offshore_storage_availability"].update(rhs=mp["offshore_storage_availability"])

    # CO2 target: right-hand side of the custom constraint
    if "co2_target" in n.model.constraints:
        n.model.constraints["co2_target"].update(rhs=mp["co2_target"])


def solve(n, p="default", i=1):
    """Solve function is used in Sensitivity Analysis. p shows which parameter is changed. i shows in which iteration the model failed."""
    status, condition = n.optimize.solve_model(solver_name="gurobi")

    if condition == "optimal":
        return n
    else:
        details = f"; Parameter: {p}; Run: {i}" if p != "default" or i != 1 else ""
        raise ValueError(f"Optimization failed: {status}, {condition}{details}")


def model_optimization(n, mp):
    """Build and solve the model in one go (single runs)."""
    build_model(n, mp)
    return solve(n)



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

    n = mc.base_model(model_parameters=model_parameters)

    n_solved = model_optimization(n=n, mp=model_parameters)