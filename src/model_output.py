from datetime import datetime

import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import PathPatch, Rectangle
from matplotlib.path import Path
from matplotlib.ticker import FuncFormatter


ATMOSPHERE = "co2 atmosphere"
HARBOR = "harbor terminal"
TRANSPORT_PREFIX = "co2_transported_"

# Plot colors: series colors for the left and right y-axis, neutral inks for text
SERIES_COLORS = ("#257de0", "#f47230")
INK = "#191919"
INK_SECONDARY = "#666666"

# One fixed color and marker per CO2 transport option (in network order), so an option keeps its style on every sheet
TRANSPORT_COLORS = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
TRANSPORT_MARKERS = ("o", "s", "^", "D", "v", "P", "X", "h")

# Output pairs for the 2x3 sheets with two y-axes: name -> ((left key, left label), (right key, right label))
TWIN_AXIS_PLOTS = {
    "fossil_and_biogenic_co2_emissions": (("co2_emitted_to_atmosphere_biogenic", "Biogenic CO2 emitted [t]"),
                                        ("co2_emitted_to_atmosphere_fossil", "Fossil CO2 emitted [t]")),
    "biomass_chp_and_jet_fuel": (("biomass_chp", "Biomass used in CHP [t DM]"),
                                 ("biomass_jet_fuel", "Biomass used for jet fuel [t DM]")),
    "co2_captured_chp_and_dac": (("co2_captured_chp", "CO2 captured from CHP [t]"),
                                 ("co2_captured_dac", "CO2 captured from DAC [t]")),
    "co2_captured_to_jet_fuel_and_offshore": (("co2_to_jet_fuel", "Captured CO2 to jet fuel [t]"),
                                              ("offshore_storage_level", "Captured CO2 stored offshore [t]")),
}

# Jet fuel streams on one 2x3 sheet: key -> (label, color, marker, line style). Colors match the Sankey nodes (fossil
# carbon, biomass, captured CO2). Drawn in this order with shrinking markers, so streams with the same amount stay
# visible.
JET_FUEL_STREAMS = {
    "jet_fuel_fossil": ("Fossil jet fuel", "#4d4d4d", "o", "-"),
    "jet_fuel_from_biomass_to_jet_fuel": ("Jet fuel from biomass", "#008a17", "s", "--"),
    "jet_fuel_from_power_to_jet_fuel": ("Jet fuel from e-fuels (power to jet fuel)", "#6a4ce2", "^", ":"),
}

# README sheet of model_results.xlsx: name -> (unit, description)
README_SHEET = "README"

PARAMETER_INFO = {
    "electricity_market_price": ("€/MWh_el", "Price of electricity bought from the grid. Electricity sold to the grid "
                                             "earns this price x (1 - electricity_grid_fee)."),
    "biomass_price": ("€/t_DM", "Price of solid biomass (dry matter) at the biomass supply."),
    "jet_fuel_demand": ("t_jet_fuel", "Jet fuel demand, met by power to jet fuel, biomass to jet fuel or fossil jet fuel."),
    "fossil_jet_fuel_price": ("€/t_jet_fuel", "Price of fossil jet fuel bought from the market."),
    "offshore_storage_availability": ("t_CO2", "Upper limit on the capacity of the offshore CO2 storage; the model "
                                               "chooses the size up to this limit."),
    "co2_target": ("t_CO2", "Upper limit on the CO2 left in the atmosphere store at the end, i.e. the net emissions "
                            "of the system. Negative = net removal."),
}

CARBON_FLOW_INFO = {
    "offshore_storage_level": ("t_CO2", "CO2 in the offshore storage at the end (last snapshot)."),
    "co2_emitted_to_atmosphere": ("t_CO2", "Gross CO2 released to the atmosphere by all links, before subtracting "
                                           "biomass uptake and DAC."),
    "co2_emitted_to_atmosphere_biogenic": ("t_CO2", "Biogenic CO2 emitted [t]"),
    "co2_emitted_to_atmosphere_fossil": ("t_CO2", "Fossil CO2 emitted [t]"),
    "biomass_chp": ("t_DM", "Biomass fed to the CHP with carbon capture (chp+ccs)."),
    "biomass_jet_fuel": ("t_DM", "Biomass fed to the biomass to jet fuel plant."),
    "co2_captured_chp": ("t_CO2", "CO2 captured at the CHP."),
    "co2_captured_dac": ("t_CO2", "CO2 captured by direct air capture (DAC)."),
    "co2_to_jet_fuel": ("t_CO2", "Captured CO2 used by the power to jet fuel plant."),
    "co2_to_methanol": ("t_CO2", "Captured CO2 used by methanol synthesis (0 if that CCU extension is switched off)."),
    "co2_biomass_uptake": ("t_CO2", "CO2 taken up from the atmosphere by all biomass supplied (CHP and jet fuel)."),
    "co2_emitted_chp": ("t_CO2", "CO2 of the CHP that is not captured."),
    "co2_biomass_to_jet_fuel": ("t_CO2", "Biomass carbon released by biomass to jet fuel (process CO2 and fuel use)."),
    "co2_fossil_jet_fuel": ("t_CO2", "CO2 released when fossil jet fuel is used."),
    "co2_methanol_emitted": ("t_CO2", "CO2 released when synthetic methanol is used."),
    "co2_jet_fuel_emitted": ("t_CO2", "All CO2 released by jet fuel: power to jet fuel + biomass to jet fuel + "
                                      "fossil jet fuel."),
    "co2_emitted_other": ("t_CO2", "Rest of the gross emissions: fuel of road and ship transport and any source "
                                   "not listed separately."),
    "jet_fuel_fossil": ("t_jet_fuel", "Fossil jet fuel bought from the market and delivered to the jet fuel demand."),
    "jet_fuel_from_biomass_to_jet_fuel": ("t_jet_fuel", "Jet fuel produced by the biomass to jet fuel plant."),
    "jet_fuel_from_power_to_jet_fuel": ("t_jet_fuel", "Jet fuel (e-fuel) produced by the power to jet fuel plant "
                                                      "from electricity and captured CO2."),
}

BUS_UNIT = "bus unit*"
STATISTIC_INFO = {
    "Optimal Capacity": (BUS_UNIT, "Capacity chosen by the optimization (p_nom_opt; e_nom_opt for stores). "
                                   "Links: capacity at their input (bus0)."),
    "Installed Capacity": (BUS_UNIT, "Capacity before the optimization (p_nom / e_nom); 0 for extendable components "
                                     "that start without capacity."),
    "Capacity Factor": ("-", "Average use of the optimal capacity (dispatch / capacity)."),
    "Dispatch": (BUS_UNIT, "Output summed over the snapshots with their weighting."),
    "Transmission": (BUS_UNIT, "Flow through branch components (links), summed over the snapshots."),
    "Withdrawal": (BUS_UNIT, "Amount taken from the buses, summed over the snapshots."),
    "Supply": (BUS_UNIT, "Amount delivered to the buses, summed over the snapshots."),
    "Curtailment": (BUS_UNIT, "Available output that was not used."),
    "Capital Expenditure": ("€", "Optimal capacity x capital_cost (annualized investment plus fixed O&M)."),
    "Operational Expenditure": ("€", "Dispatch x marginal cost."),
    "Revenue": ("€", "Supply and withdrawal valued at the marginal price of the bus."),
    "Market Value": ("€/bus unit*", "Revenue per unit of dispatch."),
}


def _link_port_flow(n, link, port):
    """Snapshot-weighted sum of a link's dispatch at one port (PyPSA sign: positive = withdrawn from that bus).
    Returns 0 if the link is not part of the network (e.g. a CCU extension that is switched off)."""
    if link not in n.links.index:
        return 0.0
    p = n.links_t[f"p{port}"]
    if link not in p.columns:
        return 0.0
    return float((p[link] * n.snapshot_weightings.generators).sum())


def _link_input(n, link):
    """Amount a link takes from its bus0."""
    return _link_port_flow(n, link, 0)


def _link_output(n, link, port):
    """Amount a link delivers to the bus at one of its output ports (bus1, bus2, ...)."""
    return -_link_port_flow(n, link, port)


def _gross_emissions(n, bus=ATMOSPHERE):
    """All CO2 released into the atmosphere bus by links, without subtracting biomass uptake or DAC."""
    weights = n.snapshot_weightings.generators
    ports = sorted(int(column[3:]) for column in n.links.columns if column.startswith("bus") and column[3:].isdigit())
    total = 0.0
    for port in ports:
        links = n.links.index[n.links[f"bus{port}"] == bus]
        p = n.links_t[f"p{port}"].reindex(columns=links, fill_value=0.0)
        total += float((-p).clip(lower=0).mul(weights, axis=0).to_numpy().sum())
    return total

def _net_emissions(n, bus=ATMOSPHERE):
    """Net CO2 emissions to the atmosphere bus: gross emissions of all links minus the CO2 that links withdraw from
    the atmosphere (biomass uptake by solid biomass supply, DAC). Negative = net removal from the atmosphere.
    Matches the net change of the atmosphere store."""
    weights = n.snapshot_weightings.generators
    ports = sorted(int(column[3:]) for column in n.links.columns if column.startswith("bus") and column[3:].isdigit())
    removed = 0.0
    for port in ports:
        links = n.links.index[n.links[f"bus{port}"] == bus]
        p = n.links_t[f"p{port}"].reindex(columns=links, fill_value=0.0)
        removed += float(p.clip(lower=0).mul(weights, axis=0).to_numpy().sum())  # positive p = withdrawn from bus
    return _gross_emissions(n, bus) - removed

def carbon_flows(n, mp):
    """Carbon flows along the value chain of a solved network, in t_CO2 (biomass in t_DM, jet fuel in t_jet_fuel),
    summed over all snapshots.

    Jet fuel and methanol plants pass the carbon of their CO2/biomass input to the atmosphere (incl. process CO2),
    as modelled in model_components.py. co2_emitted_to_atmosphere is the gross emission; the net change of the
    atmosphere store additionally subtracts biomass uptake and DAC. co2_emitted_other holds the fossil CO2 of
    vehicle fuels (road and ship transport) and any other source not listed separately.
    """
    flows = {
        "offshore_storage_level": float(n.stores_t.e["co2 stored offshore"].iloc[-1]),      # Offshore storage capacity installed
        "co2_emitted_to_atmosphere_total": _gross_emissions(n),                          # Gross emissions to the atmosphere bus (all links)
        "co2_emitted_to_atmosphere_fossil": _net_emissions(n),                              # Net emissions to the atmosphere bus (all links, minus biomass uptake and DAC)
        "biomass_chp": _link_input(n, "chp+ccs"),                                           # Biomass input to CHP plant
        "biomass_jet_fuel": _link_input(n, "biomass to jet fuel"),                          # Biomass input to jet fuel plant
        "co2_captured_chp": _link_output(n, "chp+ccs", 3),                                  # CO2 captured by CHP plant
        "co2_captured_dac": _link_output(n, "dac", 1),                                      # CO2 captured by DAC
        "co2_to_jet_fuel": _link_input(n, "power to jet fuel"),                             # Captured CO2 input to jet fuel plant
        "co2_to_methanol": _link_input(n, "methanol synthesis"),                            # Captured CO2 input to methanol synthesis plant
        "co2_biomass_uptake": -_link_output(n, "solid biomass supply", 2),                  # CO2 taken up by biomass from atmosphere
        "co2_emitted_chp": _link_output(n, "chp+ccs", 2),                                   # CO2 emitted by CHP plant
        "co2_biomass_to_jet_fuel": _link_output(n, "biomass to jet fuel", 3),               # CO2 emissions from biomass to jet fuel plant
        "co2_fossil_jet_fuel": _link_output(n, "fossil jet fuel supply", 2),                # CO2 emissions from fossil jet fuel supply
        "co2_methanol_emitted": _link_output(n, "methanol synthesis", 4),                   # CO2 emissions from methanol synthesis plant
        "jet_fuel_from_biomass_to_jet_fuel": _link_output(n, "biomass to jet fuel", 2),     # Jet fuel output from biomass to jet fuel plant
        "jet_fuel_from_power_to_jet_fuel": _link_output(n, "power to jet fuel", 2),         # Jet fuel output from power to jet fuel plant (e-fuel)
        "jet_fuel_fossil": _link_output(n, "fossil jet fuel supply", 1),                    # Fossil jet fuel delivered to the jet fuel market

    }
    flows["co2_jet_fuel_emitted"] = _link_output(n, "power to jet fuel", 3) + flows["co2_biomass_to_jet_fuel"] + flows["co2_fossil_jet_fuel"] # CO2 emissions from all jet fuel sources
    flows["co2_emitted_transport"] = flows["co2_emitted_to_atmosphere_fossil"] - flows["co2_jet_fuel_emitted"]  # CO2 emissions from road and ship transport
    flows["co2_emitted_to_atmosphere_biogenic"] = flows["co2_emitted_chp"] + flows["co2_biomass_to_jet_fuel"] \
        + flows["jet_fuel_from_biomass_to_jet_fuel"]*mp["jet_fuel_co2_emissions"]

    return flows


def co2_transport_flows(n):
    """CO2 moved by every transport option [t_CO2], summed over all snapshots (input at bus0).

    Transport options are the links named co2 ... transport/pipeline. Land: capture site -> harbor terminal,
    sea: harbor terminal -> offshore buffer store. Keys: co2_transported_land | <link> and co2_transported_sea | <link>.
    """
    flows = {}
    for link in n.links.index:
        if link.startswith("co2") and ("transport" in link or "pipeline" in link):
            leg = "sea" if n.links.at[link, "bus0"] == HARBOR else "land"
            flows[f"{TRANSPORT_PREFIX}{leg} | {link}"] = _link_input(n, link)
    return flows


def extract_results(n, mp, parameters, results={}):
    """Append the varied parameters, stats and duals of one solved network to results (dict of lists)."""
    run = {parameter: mp[parameter] for parameter in parameters}
    run["system_costs"] = n.objective + n.objective_constant
    run.update(carbon_flows(n, mp))
    run.update(co2_transport_flows(n))

    # Stats: every column of n.statistics() per component and carrier
    for (component, carrier), row in n.statistics(drop_zero=False).iterrows():
        for column, value in row.items():
            run[f"{column} | {component} | {carrier}"] = value

    # Duals: every entry of every constraint in the optimization model (incl. bus marginal prices)
    for constraint in n.model.constraints:
        dual = n.model.constraints[constraint].dual
        if dual.ndim == 0:
            run[f"dual | {constraint}"] = dual.item()
        else:
            for index, value in dual.to_series().items():
                index = " | ".join(map(str, index)) if isinstance(index, tuple) else index
                run[f"dual | {constraint} | {index}"] = value

    for key, value in run.items():
        results.setdefault(key, []).append(value)

    return results


def _format_amount(value, _position=None):
    return f"{value:,.0f}" if abs(value) >= 10 else f"{value:.3g}"


def _show_or_save(figures, save_path, show_or_save):
    if show_or_save == "save":
        for name, fig in figures.items():
            fig.savefig(f"{save_path}/{name}.png", dpi=300)
            plt.close(fig)
    elif show_or_save == "show":
        plt.show()


def _plot_one_axis(results, parameters, output, ylabel):
    """2x3 sheet of scatter plots of one output: each subplot shows the runs in which only that parameter was varied."""
    fig, axes = plt.subplots(2, 3, figsize=(15, 8), sharey=True)
    for ax, parameter in zip(axes.flat, parameters):
        ax.scatter(results[parameter][parameter], results[parameter][output], s=36, alpha=0.7, label=output, color=SERIES_COLORS[0], marker="o", zorder=3, clip_on=False)
        xlabel = parameter.replace("_", " ") + " [€]" if "price" in parameter else " [t]"
        ax.set_xlabel(xlabel)
        ax.locator_params(axis="x", nbins=5)
        ax.grid(True, alpha=0.3)
    for ax in axes[:, 0]:
        ax.set_ylabel(ylabel)
    fig.legend(loc="upper center", frameon=False)
    fig.tight_layout()
    return fig


def _plot_two_axes(results, parameters, left, right):
    """2x3 sheet like _plot_one_axis with two outputs per subplot: one on the left and one on the right y-axis.
    Left axes are shared across subplots, right axes too; both start at zero."""
    (left_key, left_label), (right_key, right_label) = left, right
    fig, axes = plt.subplots(2, 3, figsize=(15, 8), sharey=True)
    n_columns = axes.shape[1]

    twins = []
    for i, (ax, parameter) in enumerate(zip(axes.flat, parameters)):
        twin = ax.twinx()
        if twins:
            twin.sharey(twins[0])
        twins.append(twin)

        x = results[parameter][parameter]
        ax.plot(x, results[parameter][left_key], alpha=0.8, color=SERIES_COLORS[0], marker="o", zorder=3,
                   clip_on=False, ms=7, lw=1.5, ls="--")
        twin.plot(x, results[parameter][right_key], alpha=0.8, color=SERIES_COLORS[1], marker="^", zorder=3,
                     clip_on=False, ms=7, lw=1.5, ls="-")
        ax.set_xlabel(parameter.replace("_", " "))
        ax.locator_params(axis="x", nbins=5)
        ax.grid(True, alpha=0.3)

        last_column = i % n_columns == n_columns - 1
        twin.tick_params(axis="y", labelright=last_column)
        if last_column:
            twin.set_ylabel(right_label)

    for ax in axes[:, 0]:
        ax.set_ylabel(left_label)
    for axis in (axes.flat[0], twins[0]):  # shared axes: setting one sets all of the same side
        axis.set_ylim(bottom=0, top=max(axis.get_ylim()[1], 1))
        axis.yaxis.set_major_formatter(FuncFormatter(_format_amount))

    handles = [Line2D([], [], ls="", marker="o", ms=7, color=SERIES_COLORS[0], label=f"{left_label} (left axis)"),
               Line2D([], [], ls="", marker="^", ms=7, color=SERIES_COLORS[1], label=f"{right_label} (right axis)")]
    fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False)

    fig.tight_layout(rect=(0, 0, 1, 0.95))
    return fig


def _plot_jet_fuel(results, parameters):
    """2x3 sheet like _plot_one_axis with the three jet fuel streams in every subplot: fossil jet fuel, jet fuel from
    biomass (biomass to jet fuel) and e-fuel (power to jet fuel). All streams share one y-axis starting at zero, so in
    every run they add up to the jet fuel demand. Each stream has a distinct line style, and markers shrink from
    stream to stream so streams with the same amount (e.g. two streams at zero) stay visible."""
    fig, axes = plt.subplots(2, 3, figsize=(15, 8), sharey=True)
    for ax, parameter in zip(axes.flat, parameters):
        x = results[parameter][parameter]
        for i, (key, (label, color, marker, line_style)) in enumerate(JET_FUEL_STREAMS.items()):
            y = results[parameter].get(key, [0.0] * len(x))  # 0 for results saved before this output existed
            ax.plot(x, y, color=color, marker=marker, linestyle=line_style, ms=9 - 2 * i, lw=1.5, alpha=0.85,
                    clip_on=False, zorder=3 + i, label=label)
        ax.set_xlabel(parameter.replace("_", " "))
        ax.locator_params(axis="x", nbins=5)
        ax.grid(True, alpha=0.3)
    for ax in axes[:, 0]:
        ax.set_ylabel("Jet fuel supplied [t]")
    axes.flat[0].set_ylim(bottom=0, top=max(axes.flat[0].get_ylim()[1], 1))
    axes.flat[0].yaxis.set_major_formatter(FuncFormatter(_format_amount))

    fig.legend(*axes.flat[0].get_legend_handles_labels(), loc="upper center", ncol=len(JET_FUEL_STREAMS),
               frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    return fig


def _plot_transport(results, parameters):
    """2x3 sheet like _plot_one_axis with one series per CO2 land and sea transport option that moves CO2 in at
    least one run of the sheet. Land legs: thick solid lines, large filled markers; sea legs: thin dashed lines,
    small hollow markers drawn on top, so both stay visible where a land and a sea leg carry the same amount."""
    options = [key for key in results[parameters[0]] if key.startswith(TRANSPORT_PREFIX)]
    style = {key: (TRANSPORT_COLORS[i % len(TRANSPORT_COLORS)], TRANSPORT_MARKERS[i % len(TRANSPORT_MARKERS)])
             for i, key in enumerate(options)}
    largest = max((v for parameter in parameters for key in options for v in results[parameter][key]), default=0.0)
    threshold = max(1e-6 * largest, 1e-9)  # zero up to solver tolerance
    used = [key for key in options if any(v > threshold for parameter in parameters for v in results[parameter][key])]

    fig, axes = plt.subplots(2, 3, figsize=(15, 8), sharey=True)
    for ax, parameter in zip(axes.flat, parameters):
        for key in used:
            color, marker = style[key]
            leg, link = key[len(TRANSPORT_PREFIX):].split(" | ", 1)
            sea = leg == "sea"
            ax.plot(results[parameter][parameter], results[parameter][key], color=color, marker=marker,
                    ms=7, lw=1.5, ls="--" if sea else "-",
                    markerfacecolor="white" if sea else color, clip_on=False, zorder=4 if sea else 3,
                    label=f"{leg.capitalize()}: {link.removeprefix('co2 ')}")
        ax.set_xlabel(parameter.replace("_", " "))
        ax.locator_params(axis="x", nbins=5)
        ax.grid(True, alpha=0.3)
    for ax in axes[:, 0]:
        ax.set_ylabel("CO2 transported [t]")
    axes.flat[0].set_ylim(bottom=0, top=max(axes.flat[0].get_ylim()[1], 1))
    axes.flat[0].yaxis.set_major_formatter(FuncFormatter(_format_amount))

    legend_rows = -(-len(used) // 4)
    if used:
        fig.legend(*axes.flat[0].get_legend_handles_labels(), loc="upper center", ncol=min(len(used), 4), frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.035 * max(legend_rows, 1) - 0.01))
    return fig


def plot_results(results, parameters, save_path, show_or_save="show"):
    """2x3 sheets of scatter plots, each subplot showing the runs in which only that parameter was varied:
    one sheet for the system costs, one sheet with two y-axes for every output pair in TWIN_AXIS_PLOTS, one sheet
    with the three jet fuel streams (fossil, biomass, e-fuel) and one sheet with the CO2 moved by every land and sea
    transport option that is used."""
    figures = {"system_costs_vs_parameters": _plot_one_axis(results, parameters, "system_costs", "System costs [€]")}
    for name, (left, right) in TWIN_AXIS_PLOTS.items():
        figures[f"{name}_vs_parameters"] = _plot_two_axes(results, parameters, left, right)
    figures["jet_fuel_streams_vs_parameters"] = _plot_jet_fuel(results, parameters)
    figures["co2_transport_vs_parameters"] = _plot_transport(results, parameters)

    _show_or_save(figures, save_path, show_or_save)


def _sankey_layout(columns, segments, clearance, gap=0.04, iterations=50, sweeps=4):
    """Vertical positions of the nodes of a Sankey diagram on a 0..1 scale (0 = top).

    columns: column index -> node keys from top to bottom, including lane nodes that carry flows past a column.
    segments: (node, node, value) between adjacent columns.
    clearance: node -> free space kept above the node (for its label).
    Inner columns are reordered by the barycenter heuristic to reduce crossings; the first and last column keep the
    given order. Nodes then move towards the nodes they exchange carbon with (as in d3-sankey) without overlapping.
    Returns the top edge and height of every node and the scale in plot units per t_CO2.
    """
    value = {key: max(sum(v for a, b, v in segments if b == key), sum(v for a, b, v in segments if a == key))
             for keys in columns.values() for key in keys}
    order = {column: list(keys) for column, keys in columns.items()}

    def sort_key(key, column, neighbors):
        rank = {other: i for i, other in enumerate(neighbors)}
        linked = ([(rank[a], v) for a, b, v in segments if b == key and a in rank]
                  + [(rank[b], v) for a, b, v in segments if a == key and b in rank])
        if not linked:
            return order[column].index(key)
        return sum(r * v for r, v in linked) / sum(v for _, v in linked)

    inner = sorted(order)[1:-1]
    for _ in range(sweeps):
        for passing, step in ((inner, -1), (inner[::-1], 1)):
            for column in passing:
                neighbors = order.get(column + step, [])
                keys = {key: sort_key(key, column, neighbors) for key in order[column]}
                order[column].sort(key=keys.get)

    space = {column: gap * (len(keys) - 1) + sum(clearance.get(key, 0.0) for key in keys) for column, keys in order.items()}
    scale = min((1 - space[column]) / sum(value[key] for key in keys) for column, keys in order.items())
    height = {key: value[key] * scale for key in value}
    top = {}
    for keys in order.values():
        y = 0.0
        for key in keys:
            y += clearance.get(key, 0.0)
            top[key], y = y, y + height[key] + gap

    for _ in range(iterations):
        for key in value:
            linked = [(b, v) for a, b, v in segments if a == key] + [(a, v) for a, b, v in segments if b == key]
            target = sum((top[other] + height[other] / 2) * v for other, v in linked) / sum(v for _, v in linked)
            top[key] += 0.5 * (target - height[key] / 2 - top[key])
        for keys in order.values():
            for previous, key in zip([None] + keys[:-1], keys):  # push down to remove overlaps
                lower_bound = 0.0 if previous is None else top[previous] + height[previous] + gap
                top[key] = max(top[key], lower_bound + clearance.get(key, 0.0))
            for following, key in zip([None] + keys[::-1][:-1], keys[::-1]):  # push up to stay inside the plot
                upper_bound = 1.0 if following is None else top[following] - clearance.get(following, 0.0) - gap
                top[key] = min(top[key], upper_bound - height[key])

    return top, height, scale


def _stack_ports(segments, top, scale, side, order):
    """Top edge of every segment at its left (side=0) or right (side=1) node, stacked from the node top in the given order."""
    start, offset = {}, {}
    for segment in sorted(segments, key=lambda segment: order[segment]):
        node = segment[side]
        start[segment] = top[node] + offset.get(node, 0.0)
        offset[node] = offset.get(node, 0.0) + segment[2] * scale
    return start


def _band_path(ends, band):
    """Closed band of constant thickness through consecutive segments given as (x0, y0_top, x1, y1_top)."""
    vertices, codes = [(ends[0][0], ends[0][1])], [Path.MOVETO]
    for i, (x0, y0, x1, y1) in enumerate(ends):  # top edge, left to right
        if i:
            vertices.append((x0, y0))
            codes.append(Path.LINETO)
        xm = (x0 + x1) / 2
        vertices += [(xm, y0), (xm, y1), (x1, y1)]
        codes += [Path.CURVE4] * 3
    for x0, y0, x1, y1 in reversed(ends):  # bottom edge, right to left
        xm = (x0 + x1) / 2
        vertices += [(x1, y1 - band), (xm, y1 - band), (xm, y0 - band), (x0, y0 - band)]
        codes += [Path.LINETO] + [Path.CURVE4] * 3
    vertices.append(vertices[0])
    codes.append(Path.CLOSEPOLY)
    return Path(vertices, codes)


def plot_carbon_sankey(n, mp, save_path, show_or_save="show"):
    """Sankey diagram of the carbon flows [t_CO2] in one solved network.

    Atmosphere -> biomass (growth) or captured CO2 (DAC); biomass -> captured CO2 (CHP+CCS), jet fuel (biomass to jet
    fuel) or back to the atmosphere (uncaptured CHP emissions); captured CO2 -> jet fuel (power to jet fuel) or offshore
    storage; jet fuel -> atmosphere. Fossil carbon (fossil jet fuel, vehicle fuels of road and ship transport) enters
    as a second source so the atmosphere balances: atmosphere out - atmosphere in = net change of the atmosphere store.
    """
    f = carbon_flows(n, mp)

    # key: (column, label, color); order inside the first and last column = top to bottom
    nodes = {
        "atmosphere_in": (0, "Atmosphere", "#9a9a9a"),
        "fossil": (0, "Fossil carbon", "#4d4d4d"),
        "biomass": (1, "Biomass", "#008a17"),
        "captured": (2, "Captured CO2", "#6a4ce2"),
        "jet_fuel": (3, "Jet fuel", "#f47230"),
        "methanol": (3, "Methanol", "#ee7fac"),
        "offshore": (4, "Offshore storage", "#257de0"),
        "atmosphere_out": (4, "Atmosphere", "#9a9a9a"),
    }
    flows = [
        ("atmosphere_in", "biomass", f["co2_biomass_uptake"]),
        ("atmosphere_in", "captured", f["co2_captured_dac"]),
        ("biomass", "captured", f["co2_captured_chp"]),
        ("biomass", "jet_fuel", f["co2_biomass_to_jet_fuel"]),
        ("biomass", "atmosphere_out", f["co2_emitted_chp"]),
        ("captured", "jet_fuel", f["co2_to_jet_fuel"]),
        ("captured", "methanol", f["co2_to_methanol"]),
        ("captured", "offshore", f["offshore_storage_level"]),
        ("fossil", "jet_fuel", f["co2_fossil_jet_fuel"]),
        ("fossil", "atmosphere_out", f["co2_emitted_transport"]),
        ("jet_fuel", "atmosphere_out", f["co2_jet_fuel_emitted"]),
        ("methanol", "atmosphere_out", f["co2_methanol_emitted"]),
    ]
    threshold = 1e-6 * max(v for *_, v in flows)  # drop flows that are zero up to solver tolerance
    flows = [(s, t, v) for s, t, v in flows if v > threshold]
    used = {key for s, t, _ in flows for key in (s, t)}
    nodes = {key: node for key, node in nodes.items() if key in used}

    # A flow that skips columns gets an invisible lane node in every column it passes, so it never runs behind a node
    column = {key: node[0] for key, node in nodes.items()}
    columns = {}
    for key in nodes:
        columns.setdefault(column[key], []).append(key)
    chains, segments = [], []
    for i, (source, target, v) in enumerate(flows):
        lanes = [("lane", i, c) for c in range(column[source] + 1, column[target])]
        for lane in lanes:
            column[lane] = lane[2]
            columns.setdefault(lane[2], []).append(lane)
        chain = [source] + lanes + [target]
        chains.append((source, v, [(a, b, v) for a, b in zip(chain[:-1], chain[1:])]))
        segments += chains[-1][2]
    columns = dict(sorted(columns.items()))

    label_space = 0.09  # room for a two-line label above the nodes of the inner columns
    clearance = {key: label_space for key in nodes if 0 < column[key] < max(columns)}
    top, height, scale = _sankey_layout(columns, segments, clearance)
    x_step, width = 1.0, 0.06
    x = {key: c * x_step for key, c in column.items()}
    last_column = max(columns)

    fig, ax = plt.subplots(figsize=(13, 6.5))

    # Segments leave a node in the order in which they arrive at their right node and enter a node in the order in
    # which they leave their left node (starting from the node centers), so that bands do not cross at the nodes
    center = {key: top[key] + height[key] / 2 for key in column}
    out_start = _stack_ports(segments, top, scale, side=0, order={s: center[s[1]] for s in segments})
    for _ in range(2):
        in_start = _stack_ports(segments, top, scale, side=1, order=out_start)
        out_start = _stack_ports(segments, top, scale, side=0, order=in_start)

    last_label = {}
    for source, v, chain in sorted(chains, key=lambda chain: out_start[chain[2][0]]):
        band = v * scale
        ends = [(x[s[0]] + width, 1 - out_start[s], x[s[1]], 1 - in_start[s]) for s in chain]
        ax.add_patch(PathPatch(_band_path(ends, band), facecolor=nodes[source][2], edgecolor="none", alpha=0.35))
        if sum(1 for flow in flows if flow[0] == source) > 1:  # split of a node: label each branch at its start
            y_label = min(ends[0][1] - band / 2, last_label.get(source, 2.0) - 0.03)  # keep labels of thin bands apart
            last_label[source] = y_label
            ax.text(ends[0][0] + 0.02, y_label, f"{v:,.0f}", ha="left", va="center", fontsize=8, color=INK_SECONDARY)

    for key, (c, label, color) in nodes.items():
        y_top, y_bottom = 1 - top[key], 1 - top[key] - height[key]
        ax.add_patch(Rectangle((x[key], y_bottom), width, height[key], facecolor=color, edgecolor="none"))
        text = f"{label}\n{height[key] / scale:,.0f} t"
        if c == 0:
            ax.text(x[key] - 0.03, (y_top + y_bottom) / 2, text, ha="right", va="center", fontsize=10, color=INK)
        elif c == last_column:
            ax.text(x[key] + width + 0.03, (y_top + y_bottom) / 2, text, ha="left", va="center", fontsize=10, color=INK)
        else:
            ax.text(x[key] + width / 2, y_top + 0.012, text, ha="center", va="bottom", fontsize=10, color=INK)

    net = round(float(n.stores_t.e[ATMOSPHERE].iloc[-1]))
    fig.text(0.01, 0.98, "Carbon flows along the value chain [t CO2]", ha="left", va="top", fontsize=13, color=INK)
    fig.text(0.01, 0.93, f"Net change of CO2 in the atmosphere: {net:,} t", ha="left", va="top", fontsize=10,
             color=INK_SECONDARY)
    ax.set_xlim(-0.75, last_column * x_step + width + 0.75)
    ax.set_ylim(-0.02, 1.02)
    ax.axis("off")
    fig.tight_layout(rect=(0, 0, 1, 0.9))

    _show_or_save({"carbon_flow_sankey": fig}, save_path, show_or_save)


def _readme_rows(results):
    """Rows (section, name, unit, description) of the README sheet. Sheets, runs, transport options, statistics and
    constraints are read from results, so the README always matches the file it is written to."""
    parameters = list(results)
    first = results[parameters[0]]
    keys = list(first)

    rows = [
        ("About", "model_results.xlsx", "",
         "Results of the parameter sweep in main.py: BECCS/DACCS CO2 value chain, cost-minimizing optimization with "
         "PyPSA (solver Gurobi). Each varied parameter is stepped through evenly spaced values between the bounds of "
         "its <parameter>_range (input_data/*.yaml) while all other parameters keep their default values."),
        ("About", "Time basis", "",
         "Flows and costs are summed over all snapshots with their weighting. With snapshots: 1 (case_study_data.yaml) "
         "the single snapshot stands for one year, so amounts are per year and costs are annual costs."),
        ("About", "Plots", "",
         "If the results were saved, the PNG files in the same folder plot these runs (*_vs_parameters.png). "
         "carbon_flow_sankey.png shows the carbon flows of the default case."),
        ("About", "Created", "", datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("About", "* bus unit", "",
         "Unit of the bus the component is connected to (bus0 for links): MWh_el for electricity, t_CO2 for CO2, "
         "t_DM for biomass, t_jet_fuel for jet fuel, t for hydrogen and methanol."),
    ]

    # Sheets
    rows.append(("Sheets", README_SHEET, "", "This sheet."))
    for parameter in parameters:
        values = results[parameter][parameter]
        unit = PARAMETER_INFO.get(parameter, ("", ""))[0]
        rows.append(("Sheets", parameter, unit,
                     f"{len(values)} runs in which only {parameter} is varied, from {min(values):,.6g} to "
                     f"{max(values):,.6g} {unit}. One row per run, one column per result (duals in sheet 'duals')."))
    rows.append(("Sheets", "duals", "",
                 "Dual values (shadow prices) of all constraints for every run of every parameter sheet, one row per run."))

    # Columns of the parameter sheets
    section = "Columns: parameter sheets"
    rows.append((section, "run", "", "Run number, starting at 0, in order of increasing parameter value."))
    for parameter in parameters:
        unit, description = PARAMETER_INFO.get(parameter, ("", ""))
        rows.append((section, parameter, unit,
                     f"Input parameter. {description} Varied on its own sheet, default value on the other sheets."))
    rows.append((section, "system_costs", "€",
                 "Objective value: annualized capital costs (incl. fixed O&M) and operating costs of all components "
                 "(incl. purchases of electricity, biomass and fossil jet fuel), minus revenue from electricity sold."))
    for key, (unit, description) in CARBON_FLOW_INFO.items():
        if key in first:
            rows.append((section, key, unit, description))

    for key in keys:
        if key.startswith(TRANSPORT_PREFIX):
            leg, link = key[len(TRANSPORT_PREFIX):].split(" | ", 1)
            route = "capture site -> harbor terminal" if leg == "land" else "harbor terminal -> offshore buffer store"
            rows.append((section, key, "t_CO2", f"CO2 moved by '{link}' ({leg} leg: {route}), measured at its input."))

    stats = [key.split(" | ") for key in keys
             if not key.startswith(("dual |", TRANSPORT_PREFIX)) and key.count(" | ") == 2]
    if stats:
        rows.append((section, "<statistic> | <component> | <carrier>", "",
                     "PyPSA n.statistics(): one column per statistic, component type and carrier. Components of the "
                     "same type and carrier are added up."))
        for statistic in dict.fromkeys(name for name, _, _ in stats):
            unit, description = STATISTIC_INFO.get(statistic, ("", "See the PyPSA documentation of n.statistics()."))
            rows.append((section, f"{statistic} | ... | ...", unit, description))
        carriers = {}
        for _, component, carrier in stats:
            carriers.setdefault(component, {})[carrier or "(empty)"] = None
        for component, names in carriers.items():
            rows.append((section, f"... | {component} | ...", "", "Carriers in this file: " + ", ".join(names) + "."))
        rows.append((section, "Note on carriers", "",
                     "An empty carrier adds up all components of that type without a carrier; in this model that is "
                     "every link, so those columns mix different links and units. Generator | electricity combines "
                     "grid import and export; Store | co2 captured combines the harbor terminal and offshore buffer "
                     "stores. For single technologies use the carbon flow and transport columns above."))

    # Columns of the duals sheet
    section = "Columns: duals"
    rows += [
        (section, "varied parameter", "", "Name of the parameter sheet the run belongs to."),
        (section, "run", "", "Run number on that sheet."),
        (section, "parameter value", "", "Value of the varied parameter in that run (unit as on the parameter sheet)."),
        (section, "dual | <constraint> | <index>", "",
         "Dual value of one constraint entry. Solver convention: change of system costs [€] if the right-hand side "
         "of the constraint rises by one unit; 0 = not binding. <index> names the entry (e.g. bus and snapshot)."),
    ]
    dual_keys = [key for key in results[parameters[0]] if key.startswith("dual |")]

    def example(prefix):
        return next((key for key in dual_keys if key.startswith(prefix)), None)

    if key := example("dual | Bus-nodal_balance"):
        rows.append((section, "dual | Bus-nodal_balance | ...", "€/bus unit*",
                     f"Marginal price of a bus: cost of one more unit of demand there (e.g. €/MWh_el for electricity, "
                     f"€/t_CO2 for a CO2 bus). Example column: '{key}'."))
    if example("dual | co2_target"):
        rows.append((section, "dual | co2_target", "€/t_CO2",
                     "Change of system costs per t_CO2 that co2_target is raised; <= 0. Minus this value is the cost "
                     "of one more t_CO2 of net removal (CO2 price). 0 if the target is not binding."))
    if example("dual | offshore_storage_availability"):
        rows.append((section, "dual | offshore_storage_availability", "€/t_CO2",
                     "Change of system costs per t_CO2 of extra offshore storage availability; <= 0. Minus this value "
                     "is the value of one more t_CO2 of storage capacity. 0 if the limit is not binding."))
    rows.append((section, "dual | <other constraints>", "",
                 "Duals of PyPSA's standard constraints (capacity limits, store energy balance, ...). Mostly 0; "
                 "non-zero where a limit is binding."))
    return rows


def _format_readme(writer, sheet_name, widths):
    """Column widths, wrapped text and a frozen header row for the README sheet."""
    sheet = writer.sheets[sheet_name]
    if writer.engine == "openpyxl":
        from openpyxl.styles import Alignment
        from openpyxl.utils import get_column_letter
        for i, width in enumerate(widths, start=1):
            sheet.column_dimensions[get_column_letter(i)].width = width
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.freeze_panes = "A2"
    elif writer.engine == "xlsxwriter":
        wrap = writer.book.add_format({"text_wrap": True, "valign": "top"})
        for i, width in enumerate(widths):
            sheet.set_column(i, i, width, wrap)
        sheet.freeze_panes(1, 0)


def save_results_to_excel(results, save_path):
    """Write results to Excel: a README sheet that explains the file, one sheet per varied parameter (without duals)
    and one sheet with the duals of all runs."""
    duals = {}
    with pd.ExcelWriter(f"{save_path}/model_results.xlsx") as writer:
        readme = pd.DataFrame(_readme_rows(results), columns=["section", "name", "unit", "description"])
        readme.to_excel(writer, sheet_name=README_SHEET, index=False)
        _format_readme(writer, README_SHEET, widths=(24, 46, 14, 110))

        for parameter, data in results.items():
            df = pd.DataFrame(data)
            is_dual = df.columns.str.startswith("dual |")
            df.loc[:, ~is_dual].to_excel(writer, sheet_name=parameter, index_label="run")
            duals[parameter] = pd.concat([df[parameter].rename("parameter value"), df.loc[:, is_dual]], axis=1)
        pd.concat(duals).to_excel(writer, sheet_name="duals", index_label=["varied parameter", "run"], merge_cells=False)
