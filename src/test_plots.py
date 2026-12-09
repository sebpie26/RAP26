import pickle
import time

import model_output as mot

pkl_save_path = ""
with open(pkl_save_path, 'rb') as file:
    (model_parameters, n_solved, model_results, parameters) = pickle.load(file)

save_path = f"output_data/{int(time.time())}"
show_or_save = "save"

mot.plot_results(results=model_results, parameters=parameters, save_path=save_path, show_or_save=show_or_save)
mot.plot_carbon_sankey(n=n_solved, mp=model_parameters, save_path=save_path, show_or_save=show_or_save)