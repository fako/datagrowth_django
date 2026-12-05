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
VERSION = "1.2.0+local.1"


def create_package_json(file_path):
    with open(file_path, "w") as json_file:
        json.dump({"name": "datagrowth", "version": VERSION}, json_file, indent=4)
