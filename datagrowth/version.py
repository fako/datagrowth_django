import json


# Local changes on top of the 1.2.0 bundle, to be brought upstream.
# The "+local.N" suffix of VERSION marks that this copy differs from the released bundle.
#
# 1.2.0+local.1
# * resources/session/base.py: SessionResource gets two hooks that extract_session calls for every session step.
#   - prepare_session_step_inputs(step, args, kwargs) returns the (args, kwargs) a step extracts with.
#     Override it to pass data from the Session to a later step. By default it returns the inputs unchanged.
#   - prepare_session_step_signature(step, signature) returns the Signature a step extracts with.
#     Override it to add auth data, such as cookies or a CSRF token from an earlier step, to HttpAuth
#     without exposing that data as step inputs. When the hook returns another Signature than it got,
#     the step extracts with that Signature instead of its inputs.
#   Needed by workflows.resources.AdminUserStatsSessionResource, which sends the CSRF token and cookie
#   of the login page along with the login form. Originally added to the 1.0.2 bundle in commits
#   08f9e0e and 215d8c6 of this repository.
#
# Known issues, worked around outside of this copy and to be fixed upstream:
# * django/resources/storage.py: DjangoStorage.load rebuilds a Resource from the columns of its row, which don't
#   include the llm of a PromptResource. PromptResource.llm is a required field without a default, and the
#   set_llm_or_default validator doesn't run for missing fields. Loading any stored prompt response therefore raises
#   a ValidationError ("llm: Field required"). The same goes for creating a prompt Resource without an llm.
#   Possible fixes: declare llm as Field(default=None, validate_default=True), so that set_llm_or_default fills in
#   DEFAULT_MODEL, and/or store the llm with the row and pass it on load.
#   Worked around in dgschemadiscovery.resources.SchemaDiscoveryPromptResource, which gives llm a default.
VERSION = "1.2.0+local.1"


def create_package_json(file_path):
    with open(file_path, "w") as json_file:
        json.dump({"name": "datagrowth", "version": VERSION}, json_file, indent=4)
