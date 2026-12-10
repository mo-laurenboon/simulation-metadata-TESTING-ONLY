# (C) British Crown Copyright 2026, Met Office.
# Please see LICENSE.md for license details.
"""Command line tool to append or remove an item to/from the known issues dictionary used for CMIP7 variables. The use
of this tool can be requested by a user through filling out the issue form
'.github/ISSUE_TEMPLATE/request_change_to_known_issues.yml'.

Note that input is taken from the user during script execution to confirm if the selection is to be added or removed
from the known issues dictionary.

Example command line usage: 'python scripts/edit_known_issues.py --instruction append --source-id UKESM1
--experiment-id 1pctCO2 --variant-label "*" --variable atmos/tas_tavg-h2m-hxy-u@day --comment "Garbled data"'.

Here, "*" is used as a wildcard indicator meaning all.
"""

import argparse
import json
import sys
import re

from common import read_json, get_issue
from constants import DR_FILE_LOCATION, KNOWN_ISSUES_DICT_FILE_LOCATION

VALID_MODELS = ["UKCM2-0-LL", "UKCM2a-0-HH", "UKESM1-3-LL"]


def arg_parser() -> argparse.Namespace:
    """Creates an argument parser to take user inputs from the command line.

    Returns
    -------
    argparse.Namespace
        The argument parser to handle source file paths.
    """
    parser = argparse.ArgumentParser(description=("This is a command line tool to append or remove an item from the "
                                                  "known_issues.json file."))

    parser.add_argument("--instruction", choices=("append", "remove"),
                        help="Append or remove the variable from the known issues.")
    parser.add_argument("--source-id", help="The source id.")
    parser.add_argument("--experiment-id", help=("The experiment id. To append to ALL experiment IDs, input '*' upon "
                                                 "triggering the script."))
    parser.add_argument("--variant-label", help=("The variant_label. To append to ALL variant labels, input '*' upon "
                                                 "triggering the script."))
    parser.add_argument("--variable", help="The variable.")
    parser.add_argument("--comment", help="A brief explanation of the issue with the variable.")

    if len(sys.argv) == 1:
        return None
    elif len(sys.argv) < 7:
        raise ValueError("Missing required arguments. Expected --instruction, --source-id, --experiment-id, "
                         "--variant-label, --variable and --comment.")

    return parser.parse_args()


def get_valid_experiment_ids() -> list:
    """ Returns a list of all valid experiment IDs from the data request information file in reference information.

    Returns
    -------
    list
        A list of all valid experiment IDs.
    """
    data_req_info = read_json(DR_FILE_LOCATION)
    valid_experiment_ids = data_req_info["Header"]["Experiments included"]

    return valid_experiment_ids


def validate_input(model, experiment, variant, valid_experiments) -> None:
    """Verifies the user input for source id, experiment id and variant label against a list of valid values or regular
    expressions. If an exact match is not found then a closest match suggestion is given to the user.

    Parameters
    ----------
    model: str
        The model name.
    experiment: str
        The experiment id.
    variant: str
        The variant label.
    valid_experiments: list
        The list of valid experiment IDs.

    Raises
    ------
    ValueError
        If an invalid entry is provided as an argument by the user.
    """
    if model not in (VALID_MODELS + ["*"]):
        raise ValueError(f"Invalid model '{model}'.")
    if experiment not in (valid_experiments + ["*"]):
        raise ValueError(f"Invalid experiment '{experiment}'.")

    # Confirm that the variant label matches the expected regular expression
    regex_check = re.search(r"^(r\d+)(i\d+[a-e]{0,1})(p\d+)(f\d+)$", variant)
    if variant != "*" and regex_check is None:
        raise ValueError(f"Invalid input value. Variant label '{variant}' does not follow the expected format.")


def check_existance(source_dict: dict, model, experiment, variant, variable) -> bool:
    """Checks if a single model, experiment, variant and variable combination already exists in the source dictionary.
    If it exists it returns True, otherwise False. This is used later to determine if the requested `append` or `remove`
    instruction is possible.

    Parameters
    ----------
    source_dict: dict
        The dictionary of known issues.
    model: str
        The model name.
    experiment: str
        The experiment id.
    variant: str
        The variant label.
    variable: str
        The variable name.

    Returns
    -------
    bool:
        Returns True if the entry exists, otherwise False.
    """
    matches = source_dict.get(model, {}).get(experiment, {}).get(variant, {}).get(variable, {})
    if matches:
        return True

    return False


def append_to_issues_dict(source_dict: dict, model, experiment, variant, variable, comment) -> dict:
    """Adds the new entry to the issues dictionary.

    Parameters
    ----------
    source_dict: dict
        The dictionary of known issues.
    model: str
        The model name.
    experiment: str
        The experiment id.
    variant: str
        The variant label.
    variable: str
        The variable name.
    comment: str
        The comment to add.

    Returns
    -------
    dict
        The updated dictionary with the new entry.
    """
    if model not in source_dict.keys():
        source_dict[model] = {}
    if experiment not in source_dict[model].keys():
        source_dict[model][experiment] = {}
    if variant not in source_dict[model][experiment].keys():
        source_dict[model][experiment][variant] = {}

    variable_list = source_dict[model][experiment][variant]
    variable_list[variable] = comment

    return source_dict


def remove_from_issues_dict(source_dict: dict, model, experiment, variant, variable) -> dict:
    """Deletes the input entry from the known issues JSON.

    Parameters
    ----------
    source_dict: dict
        The dictionary of known issues.
    model: str
        The model name.
    experiment: str
        The experiment id.
    variant: str
        The variant label.
    variable: str
        The variable name.

    Returns
    -------
    dict
        The updated dictionary after removing the entry.
    """
    source_dict[model][experiment][variant].remove(variable)

    return source_dict


def main():
    """Holds the main body of the script"""
    args = arg_parser()
    if not args:
        print("No command line arguments provided, using issue body...\n")
        issue_body = get_issue()['body']
        if not issue_body:
            raise RuntimeError("No command line arguments or issue body found.")

        try:
            changes_dict = json.loads(issue_body)
            args = argparse.ArgumentParser().parse_args()
            args.instruction = "append"
        except json.JSONDecodeError:
            raise RuntimeError("Issue body is not valid JSON.")
    else:
        print("Using command line arguments...\n")
        changes_dict = {args.model: {args.experiment_id: {args.variant_label: {args.variable: args.comment}}}}

    valid_experiments = get_valid_experiment_ids()
    source_dict = read_json(KNOWN_ISSUES_DICT_FILE_LOCATION)
    instruction = args.instruction
    success = 0

    for model, experiment in changes_dict.items():
        for experiment_id, variants in experiment.items():
            for variant_label, variables in variants.items():
                for variable, comment in variables.items():
                    validate_input(model, experiment_id, variant_label, valid_experiments)
                    existance = check_existance(source_dict, model, experiment_id, variant_label, variable)

                    if instruction == "append":
                        if existance is False:
                            source_dict = append_to_issues_dict(source_dict, model, experiment_id, variant_label,
                                                                variable, comment)
                            print(f"Successfully added {model}.{experiment_id}.{variant_label}.{variable} to the "
                                  "known issues.")
                            success += 1
                        elif existance is True:
                            print(f"Failed to add {model}.{experiment_id}.{variant_label}.{variable} to the known "
                                  "issues: variable already exists.")

                    elif instruction == "remove":
                        if existance is True:
                            source_dict = remove_from_issues_dict(source_dict, args)
                            print(f"Successfully removed {model}.{experiment_id}.{variant_label}.{variable} from the "
                                  "known issues.")
                            success += 1
                        elif existance is False:
                            print(f"Failed to remove {model}.{experiment_id}.{variant_label}.{variable} from the known "
                                  "issues: variable not found.")

    if success == 0:
        if instruction == "append":
            message = "No variables were appended as all requested variables are already known issues."
        else:
            message = "No variables were removed as none of the requested variables were found in the known issues."
        raise RuntimeError(f"{message} No changes were saved. If this seems incorrect, please contact the CDDS team.")

    with open(KNOWN_ISSUES_DICT_FILE_LOCATION, "w") as outfile:
        json.dump(source_dict, outfile, indent=4)


if __name__ == "__main__":
    main()
