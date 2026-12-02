class BaseAdapter(object):
    solver_key = "generic"
    solver_label = "GenericSolver"
    supports_solver_source_patch = False
    default_artifact_types = ["parser", "post-processing script", "audit generator"]

    def __init__(self, case_meta):
        self.case_meta = case_meta

    def describe(self):
        return self.solver_label

    def recommended_instrumentation_modes(self):
        return ["artifact-construction mode"]

    def recommended_artifact_types(self):
        return list(self.default_artifact_types)

    def recommended_actions_for_missing_fields(self, missing_fields):
        actions = []
        for field in missing_fields:
            actions.append(
                {
                    "telemetry_field": field,
                    "recommended_artifact_type": "parser/post-processing artifact generated",
                    "recommended_action": "derive or normalize '{}' through non-physical parsing/export logic".format(field),
                    "solver_source_modified": "no",
                    "physical_logic_modified": "no",
                }
            )
        return actions


class CIPCAdapter(BaseAdapter):
    solver_key = "cipc"
    solver_label = "C-IPC"
    supports_solver_source_patch = False
    default_artifact_types = ["parser", "post-processing script", "summary constructor", "audit generator"]


class ADMMAdapter(BaseAdapter):
    solver_key = "admm"
    solver_label = "ADMM"
    supports_solver_source_patch = False
    default_artifact_types = ["parser", "post-processing script", "summary constructor", "audit generator"]


class StiffGIPCAdapter(BaseAdapter):
    solver_key = "stiffgipc"
    solver_label = "stiffGIPC"
    supports_solver_source_patch = True
    default_artifact_types = ["solver-source logging patch", "telemetry exporter", "CSV writer", "summary constructor", "audit generator"]

    def recommended_actions_for_missing_fields(self, missing_fields):
        actions = []
        for field in missing_fields:
            artifact_type = "telemetry exporter"
            solver_source_modified = "yes"
            if field in ("frame_id", "sim_time", "status_flag"):
                artifact_type = "CSV writer"
            actions.append(
                {
                    "telemetry_field": field,
                    "recommended_artifact_type": artifact_type,
                    "recommended_action": "add non-physical benchmark-facing export path for '{}' without changing solver physics".format(field),
                    "solver_source_modified": solver_source_modified,
                    "physical_logic_modified": "no",
                }
            )
        return actions


def get_adapter_for_case(case_meta):
    solver = str(case_meta.get("solver", "")).lower()
    if "stiffgipc" in solver:
        return StiffGIPCAdapter(case_meta)
    if "admm" in solver:
        return ADMMAdapter(case_meta)
    if "c-ipc" in solver or "cipc" in solver:
        return CIPCAdapter(case_meta)
    return BaseAdapter(case_meta)
