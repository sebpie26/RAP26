import time
import os
import yaml
import numpy as np
import pickle

import model_components as mc
import model_optimize as mop
import model_output as mot


if __name__ == "__main__":

    model_runs = 5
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

    parameters = ["electricity_market_price", "biomass_price", "jet_fuel_demand", "fossil_jet_fuel_price", "biomass_availability", "offshore_storage_availability", "co2_target"]
    model_results = {parameter: {} for parameter in parameters}


    # Build network and optimization model once; each run only updates parameter values in the model
    n = mc.base_model(model_parameters=model_parameters)
    mc.model_CCU_extension(n, model_parameters)
    base = mop.build_model(n, mp=model_parameters)

    for p in parameters:
        p_range = model_parameters[f"{p}_range"]

        # Adjust the lower boundary of co2_target to default offshore_storage_availability as this is the maximum of co2 that can be removed.
        if p == "co2_target":
            p_range = (-model_parameters["offshore_storage_availability"], p_range[1])

        p_default = model_parameters[p]
        
        for i in np.linspace(p_range[0], p_range[1], model_runs):

            model_parameters.update({p: i})
            mop.update_parameters(n, mp=model_parameters, base=base)

            n_solved = mop.solve(n, p, i)

            mot.extract_results(n=n_solved, mp=model_parameters, parameters=parameters, results=model_results[p])

        model_parameters[p] = p_default  # reset so the next parameter is varied around the default case

    mot.plot_results(results=model_results, parameters=parameters, save_path=save_path, show_or_save=show_or_save)
    mot.save_results_to_excel(results=model_results, save_path=save_path)

    # Default parameterization: carbon flows along the value chain
    mop.update_parameters(n, mp=model_parameters, base=base)
    n_solved = mop.solve(n)
    mot.plot_carbon_sankey(n=n_solved, mp=model_parameters, save_path=save_path, show_or_save=show_or_save)


    pkl_data = (model_parameters, n_solved, model_results, parameters)
    pkl_save_path = save_path+'/model_results.pkl'
    
    with open(pkl_save_path, 'wb') as file:
        pickle.dump(pkl_data, file)