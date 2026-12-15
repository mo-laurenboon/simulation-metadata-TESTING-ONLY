# (C) British Crown Copyright 2026, Met Office.
# Please see LICENSE.md for license details.
"""A script to generate a functional request file using information provided from a given workflow metadata
configuration file.

NOTE: This script relies on inputs given from '.github/ISSUE_TEMPLATE/generate_request_file.yml' and is utilised by the
'.github/workflows/generate_request.yml' workflow automatically upon issue submission.

"""
import os
import re
import sys
import metomi.isodatetime.parsers as parse

from configparser import ConfigParser, SectionProxy
from pathlib import Path
from datetime import datetime
from metomi.isodatetime.data import Calendar
from metomi.isodatetime.exceptions import ISO8601SyntaxError, IsodatetimeError

from constants import WORKFLOW_METADATA_DIR, MIP_TABLE_DIR, CMOR_CV_JSON, DR_VERSION, FALSEY_ISSUE_FORM_VALUES
from common import get_latest_cdds_release

VARIABLE_LIST_DIR = f"variables/v{DR_VERSION}"
REQUEST_FILENAME_PREFIXES = {
    'JASMIN Request': 'jasmin',
    'Standard Met Office Request': 'mo',
}
REQUEST_TEMPLATE = {
    "metadata": {
        "base_date": "",
        "branch_method": "",
        "calendar": "",
        "experiment_id": "",
        "institution_id": "",
        "license": "CC-BY-4.0",
        "mip": "",
        "mip_era": "",
        "model_id": "",
        "variant_label": "",
        "branch_date_in_child": "",
        "branch_date_in_parent": "",
        "parent_experiment_id": "",
        "parent_mip": "",
        "parent_mip_era": "",
        "parent_model_id": "",
        "parent_time_units": "",
        "parent_variant_label": "",
    },
    "netcdf_global_attributes": {
        "data_specs_version": "MIP-DS7.1.0.0",
        "drs_specs": "MIP-DRS7",
        "region": "glb"
    },
    "common": {
        "external_plugin": "",
        "external_plugin_location": "",
        "log_level": "INFO",
        "mip_table_dir": MIP_TABLE_DIR,
        "mode": "strict",
        "package": "",
        "root_ancil_dir": "$CDDS_ETC/ancil/",
        "root_hybrid_heights_dir": "$CDDS_ETC/vertical_coordinates/",
        "root_replacement_coordinates_dir": "$CDDS_ETC/horizontal_coordinates/",
        "root_proc_dir": "$CDDS_DATA/$USER/proc",
        "root_data_dir": "$CDDS_DATA/$USER/data",
        "sites_file": "$CDDS_ETC/cfmip2/cfmip2-sites-orog.txt",
        "standard_names_dir": "$CDDS_ETC/standard_names/",
        "standard_names_version": "93",
        "workflow_basename": ""
    },
    "data": {
        "data_version": f"v{datetime.today().strftime('%Y%m%d')}",
        "end_date": "",
        "mass_data_class": "",
        "mass_ensemble_member": "",
        "model_workflow_id": "",
        "output_mass_suffix": "production",
        "output_mass_root": "moose:/adhoc/projects/cdds",
        "start_date": "",
        "streams": "",
        "variable_list_file": ""
    },
    "inventory": {
        "inventory_check": ""
    },
    "misc": {
        "atmos_timestep": ""
    },
    "conversion": {
        "continue_if_mip_convert_failed": "False",
        "cylc_args": "-v",
        "mip_convert_plugin": "",
        "skip_extract": "False",
        "skip_extract_validation": "False",
        "skip_configure": "False",
        "skip_qc": "False",
        "skip_archive": "False"
    }
}


def process_issue_form() -> dict[str, str]:
    """Extracts the issue body from the submitted issue form.

    Returns
    -------
    dict[str, str]
        The issue body as a dictionary.
    """
    issue_info = {}
    issue_body = os.environ.get("ISSUE_BODY")
    match = re.findall(r"### (.+?)\n\s*\n?(.+)", issue_body)
    for key, value in set(match):
        clean = key.strip().lower().replace(" ", "_")
        issue_info[clean] = value.strip()

    return issue_info


def identify_mip_convert_plugin(metadata: SectionProxy) -> str:
    """Identifies the relevant MIP convert plugin using the model id given in the workflow metadata configuration file.

    Parameters
    ----------
    metadata: SectionProxy
        The metadata section of the workflow metadata configuration file.

    Returns
    -------
    str
        The MIP convert plugin.

    Raises
    ------
    RuntimeError
        If a valid plugin cannot be identified from the given model_id.
    """
    model = metadata["model_id"]
    if model in ["UKCM2-0-LL", "UKCM2a-0-HH"]:
        return "UKCM2"
    elif model in ["UKESM1-3-LL", "HadGEM3-GC31-MM"]:
        return "UKESM1p3"
    else:
        raise RuntimeError(f"Unable to map model {model} to a valid plugin")


def update_request(request: dict, config: ConfigParser, issue_info: dict, errors: list) -> dict:
    """Blanket updates the request template with the information given in the configuration file.

    Parameters
    ----------
    request: dict
        The request template fields and values as a dictionary.
    config: ConfigParser
        The full workflow metadata configuration file.
    issue_info: dict
         The issue body as a dictionary.
    errors: list
        The list of errors.

    Returns
    -------
    dict
        The fully populated request template.
    """
    request = populate_request(request, config)
    if request["metadata"]["calendar"] == "gregorian":
        request["metadata"]["calendar"] = "proleptic_gregorian"
    request["data"]["variable_list_file"] = f"<UPDATE_WITH_PATH>/{construct_variable_list_path(config)}"
    request["data"]["streams"] = issue_info["streams"].replace(",", "")
    request = manage_inventory_check(issue_info, request)

    request["common"]["workflow_basename"] = construct_workflow_basename(config, issue_info)
    request["common"]["package"] = issue_info["package_name"]
    request["conversion"]["mip_convert_plugin"] = identify_mip_convert_plugin(config["metadata"])

    if any(issue_info.get(key) not in FALSEY_ISSUE_FORM_VALUES for key in ("start_date_override", "end_date_override")):
        request = override_timerange(issue_info, request, errors)

    return request


def populate_request(request: dict, config: ConfigParser) -> dict:
    """Populates request using the metadata in the configuration file.

    Parameters
    ----------
    request: dict
        The request template fields and values as a dictionary.
    config: ConfigParser
        The full workflow metadata configuration file.

    Returns
    -------from metomi.isodatetime.data import Calendar
    dict
        The updated request.
    """
    sections = ["metadata", "data", "misc"]

    for section in sections:
        for key in request[section]:
            if key in config[section]:
                request[section][key] = config[section][key]

    return request


def construct_variable_list_path(config: ConfigParser) -> str:
    """Constructs the variable list path.

    Parameters
    ----------
    config: ConfigParser
        The full workflow metadata configuration file.

    Returns
    -------
    str
        The template path to the variable list file.
    """
    workflow_id = config["data"]["model_workflow_id"]
    experiment_id = config["metadata"]["experiment_id"]
    model_id = config["metadata"]["model_id"]

    return f'{VARIABLE_LIST_DIR}/{workflow_id}_{experiment_id}_{model_id}.txt'


def manage_inventory_check(issue_info: dict, request: dict) -> dict:
    """Manages inventory check status based on request type and issue form content.

    Parameters
    ----------
    issue_info: dict
        The issue form content.
    request: dict
        The request being populated.

    Returns
    -------
    dict
        The updated request.
    """
    if issue_info["request_type"] == "JASMIN Request":
        request["inventory"]["inventory_check"] = "False\n# Inventory is not currently supported for JASMIN"
    else:
        request["inventory"]["inventory_check"] = issue_info["inventory_check"]

    return request


def construct_workflow_basename(config: ConfigParser, issue_info: dict) -> str:
    """Constructs the workflow basename.

    Parameters
    ----------
    config: ConfigParser
        The full workflow metadata configuration file.
    issue_info: dict
        The issue form content.

    Returns
    -------
    str
        The workflow basename.
    """
    model_id = config["metadata"]["model_id"]
    experiment_id = config["metadata"]["experiment_id"]
    variant_label = config["metadata"]["variant_label"]
    package = issue_info["package_name"]

    return f'{model_id}_{experiment_id}_{variant_label}_{package}'


def override_timerange(issue_info: dict, request: dict, errors: list) -> dict:
    """Overrides start and end dates if specified.

    Parameters
    ----------
    issue_info: dict
        The issue form content.
    request: dict
        The request being updated.
    errors: list
        The list of errors.

    Returns
    -------
    dict
        The updated request.
    """
    calendar = request["metadata"]["calendar"]
    start_date_override = issue_info.get("start_date_override")
    end_date_override = issue_info.get("end_date_override")
    registered_time_range = (request["data"]["start_date"], request["data"]["end_date"])
    base_date = request["metadata"]["base_date"]

    if start_date_override not in FALSEY_ISSUE_FORM_VALUES:
        normalised_start_date_override = validate_time_override(calendar, start_date_override, registered_time_range,
                                                                base_date, "start_date", errors)
        request["data"]["start_date"] = normalised_start_date_override

    if end_date_override not in FALSEY_ISSUE_FORM_VALUES:
        normalised_end_date_override = validate_time_override(calendar, end_date_override, registered_time_range,
                                                              base_date, "end_date", errors)
        request["data"]["end_date"] = normalised_end_date_override

    return request


def validate_time_override(
        calendar_type: str, override: str, registered_time_range: str, base_date: str, key: str, errors: list) -> str:
    """Validates and normalises the time override.

    Parameters
    ----------
    calendar_type: str
        The calendar type, e.g., 360_day or gregorian.
    override: str
        The override date.
    registered_time_range: str
        The registered start and end dates.
    base_date: str
        The base date.
    key: str
        The key being validated e.g. start_date or end_date
    errors: list
        A list to append any validation errors to.

    Returns
    -------
    str
        The normalised date string.

    Raises
    ------
    RuntimeError
        If the override is invalid. e.g. it is of an invalid format all falls outside of the registered range.
    """
    normalised_override = override
    if calendar_type == "360_day":
        Calendar.default().set_mode(calendar_type)
    elif calendar_type == "proleptic_gregorian":
        Calendar.default().set_mode("gregorian")

    try:
        parser = parse.TimePointParser()
        normalised_override = str(parser.parse(override)).replace("+01:00", "Z")  # Handles daylight saving hours

        registered_start, registered_end = registered_time_range
        if parser.parse(normalised_override) < parser.parse(base_date):
            errors.append(f"{key} cannot be earlier than the base date: '{base_date}'")
        if (parser.parse(normalised_override) < parser.parse(registered_start) or
            parser.parse(normalised_override) > parser.parse(registered_end)):
            errors.append(f"{key} must be within the registered time range '{registered_start} - {registered_end}'")

    except (IsodatetimeError, ISO8601SyntaxError):
        errors.append(f"Invalid datetime format for overriding {key} '{override}'.")

    return normalised_override


def validate_request(request: dict, errors: list) -> None:
    """Validates the request file content against the cmor CMIP7 cvs.

    Parameters
    ----------
    request: dict
        The fully populated request template fields and values as a dictionary.
    errors: list
        A list to append any validation errors to.
    """
    cv = CMOR_CV_JSON

    if request["metadata"]["institution_id"] not in cv["CV"]["institution_id"]:
        errors.append(f"institution_id could not be found in the cvs")
    if request["metadata"]["license"] not in cv["CV"]["license"]["license_id"]:
        errors.append(f"license does not match one of the expected values given in the cvs")
    if request["metadata"]["experiment_id"] not in cv["CV"]["experiment_id"]:
        errors.append(f"experiment id could not be found in the cvs")
        raise RuntimeError(f"Unable to locate experiment id against cvs, unable to continue validation:\n{errors}")

    experiment_cv_info = cv["CV"]["experiment_id"][request["metadata"]["experiment_id"]]
    if request["metadata"]["mip"] not in experiment_cv_info["activity_id"]:
        errors.append(f"mip does not match one of the expected values given in the cvs")
    if request["metadata"]["branch_method"] == "standard":
        if request["metadata"]["parent_experiment_id"] not in experiment_cv_info["parent_experiment_id"]:
            errors.append(f"parent experiment id does not match one of the expected values given in the cvs")
        if request["metadata"]["parent_mip"] not in experiment_cv_info["parent_activity_id"]:
            errors.append(f"parent mip does not match one of the expected values given in the cvs")


def write_request(filename_prefix, data: SectionProxy, request: dict, errors: list, release: str) -> str:
    """Writes out the fully populated REQUEST TEMPLATE dictionary to a configuration file format.

    Parameters
    ----------
    data: SectionProxy
        The data section of the workflow metadata configuration file.
    request: dict
        The fully populated request template fields and values as a dictionary.
    errors: list
        A list containing any errors flagged in validation
    release: str
        The latestCDDS release version in the form vX.Y.Z.

    Returns
    -------
    str
        The request filename.
    """
    ensemble_id = data['mass_ensemble_member']
    workflow_id = data['model_workflow_id']
    package = request['common']['package']
    if ensemble_id:
        filename = f"{filename_prefix}_request_{workflow_id}_{ensemble_id}_{package}.cfg"
    else:
        filename = f"{filename_prefix}_request_{workflow_id}_{package}.cfg"

    with open(Path("requests") / filename, "w") as f:
        if errors:
            f.write(f"# WARNING: This request was merged by force, bypassing {errors}")
        f.write(f"# At the point of request generation the latest CDDS release is {release}.\n")
        f.write("# You can activate this by running the command `source ~cdds/bin/setup_env_for_cdds "
                f"{release.lstrip('v')}`\n")
        for section_header, content in request.items():
            f.write(f"[{section_header}]\n")
            if isinstance(content, dict):
                for parameter, value in content.items():
                    f.write(f"{parameter} = {value}\n")
                f.write("\n")

    return filename


def generate_request_config() -> None:
    """Generates a functional request file using the information given in the workflow metadata issue form."""
    errors = []
    issue_info = process_issue_form()
    workflow_id = issue_info.get('model_workflow_id')
    ens_id = issue_info.get('ensemble_member_id')
    req_type = issue_info.get('request_type')
    request = REQUEST_TEMPLATE

    # If the user needs a JASMIN request, an additional field is needed to identify their JASMIN account (to be updated
    # locally by the user once the request has been downloaded).
    filename_prefix = REQUEST_FILENAME_PREFIXES.get(req_type)
    if filename_prefix is None:
        err_msg = f"Unrecognised request type: '{req_type}'. Expected 'JASMIN Request' or 'Standard Met Office Request'"
        with open(os.environ['GITHUB_OUTPUT'], 'a') as gh:
            gh.write(f'err_msg={err_msg}\n')
        sys.exit(1)
    if req_type == 'JASMIN Request':
        request['conversion']['jasmin_account'] = ''

    # Identify the workflow metadata config file associated with the workflow ID given in the issue. This file must
    # exist to proceed.
    cfg_file = (f"{WORKFLOW_METADATA_DIR}/{workflow_id}-{ens_id}.cfg" if ens_id not in FALSEY_ISSUE_FORM_VALUES
                else f"{WORKFLOW_METADATA_DIR}/{workflow_id}.cfg")
    if not os.path.exists(cfg_file):
        err_msg = (f"The metadata configuration file {cfg_file} does not exist.")
        with open(os.environ["GITHUB_OUTPUT"], "a") as gh:
            gh.write(f"err_msg={err_msg}")
            sys.exit(1)
    config = ConfigParser()
    config.read(cfg_file)

    # Populate the request template with values from the workflow metadata config file and re validate where possible.
    update_request(request, config, issue_info, errors)
    validate_request(request, errors)
    try:
        release = get_latest_cdds_release()
    except RuntimeError as context:
        release = "unknown"
        errors.append(context)
    filename = write_request(filename_prefix, config["data"], request, errors, release)
    delim = "EOF"

    # Note the relative path to the generated request and assocaited variable list to help with user navigation.
    with open(os.environ["GITHUB_OUTPUT"], "a") as gh:
        gh.write(f"var_list={request['data']['variable_list_file'].replace("<UPDATE_WITH_PATH>/", "")}\n")
        gh.write(f"request_filename={filename}\n")
        gh.write(f"errors<<{delim}\n")
        gh.write(f"{errors}\n")
        gh.write(f"{delim}\n")

    if errors:
        sys.exit(1)


if __name__ == "__main__":
    generate_request_config()
