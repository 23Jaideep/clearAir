"""Checks on infra/template.yaml that keep it in step with the code (no AWS calls)."""
import importlib
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "infra" / "template.yaml"


class CfnLoader(yaml.SafeLoader):
    pass


def _tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    return {f"!{suffix}": value}


CfnLoader.add_multi_constructor("!", _tag)


@pytest.fixture(scope="module")
def tpl():
    return yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)


@pytest.fixture(scope="module")
def res(tpl):
    return tpl["Resources"]


def functions(res):
    return {k: v for k, v in res.items() if v["Type"] == "AWS::Serverless::Function"}


def statements(fn):
    return [s for p in fn["Properties"].get("Policies", []) if isinstance(p, dict) and "Statement" in p
            for s in p["Statement"]]


def test_handlers_exist(res):
    for name, fn in functions(res).items():
        module, func = fn["Properties"]["Handler"].rsplit(".", 1)
        assert callable(getattr(importlib.import_module(module), func)), name


def test_code_uri_points_at_the_package(tpl):
    code_uri = (TEMPLATE.parent / tpl["Globals"]["Function"]["CodeUri"]).resolve()
    assert (code_uri / "clearair" / "__init__.py").exists()
    assert "tzdata" in (code_uri / "requirements.txt").read_text(encoding="utf-8")


def test_runtime_matches_project(tpl):
    assert tpl["Globals"]["Function"]["Runtime"] == "python3.13"


def test_no_wildcard_actions_and_api_is_read_only(res):
    fns = functions(res)
    for name, fn in fns.items():
        for st in statements(fn):
            actions = st["Action"] if isinstance(st["Action"], list) else [st["Action"]]
            assert all("*" not in a for a in actions), (name, actions)
            assert st["Resource"] != "*", name
            assert not {"dynamodb:Scan", "dynamodb:DeleteItem", "dynamodb:DeleteTable"} & set(actions), name
    api_actions = {a for st in statements(fns["ApiFunction"]) for a in
                   (st["Action"] if isinstance(st["Action"], list) else [st["Action"]])}
    assert api_actions == {"dynamodb:GetItem", "dynamodb:Query", "ssm:GetParameter"}


def test_store_calls_are_covered_by_ingest_policy(res):
    """Every DynamoDB operation DynamoStore makes while ingesting is allowed, and nothing more."""
    ingest = {a for st in statements(functions(res)["IngestFunction"]) for a in
              (st["Action"] if isinstance(st["Action"], list) else [st["Action"]]) if a.startswith("dynamodb:")}
    src = (ROOT / "backend" / "src" / "clearair" / "store" / "dynamo.py").read_text(encoding="utf-8")
    used = {"dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:BatchWriteItem", "dynamodb:GetItem"}
    for op in ("put_item", "update_item", "batch_write_item", "get_item"):
        assert f'"{op}"' in src
    assert ingest == used


def test_no_secret_in_template():
    text = TEMPLATE.read_text(encoding="utf-8")
    assert "OPENAQ_API_KEY:" not in text  # only the parameter *name* (OPENAQ_API_KEY_PARAM) is passed
    assert "GEOAPIFY_API_KEY:" not in text  # likewise GEOAPIFY_API_KEY_PARAM


def _ssm_resources(fn):
    return [st["Resource"] for st in statements(fn)
            if (st["Action"] if isinstance(st["Action"], list) else [st["Action"]]) == ["ssm:GetParameter"]]


def test_api_reads_only_grounds_and_the_two_keys(res):
    """The API may read exactly three parameters: grounds.json, the Geoapify key and the OpenAQ key (/nearby)."""
    resources = _ssm_resources(functions(res)["ApiFunction"])
    subs = sorted(r["!Sub"] for r in resources)
    assert subs == sorted([
        "arn:${AWS::Partition}:ssm:${AWS::Region}:${AWS::AccountId}:parameter${GeoapifyApiKeyParameterName}",
        "arn:${AWS::Partition}:ssm:${AWS::Region}:${AWS::AccountId}:parameter${GroundsParameterName}",
        "arn:${AWS::Partition}:ssm:${AWS::Region}:${AWS::AccountId}:parameter${ApiKeyParameterName}",
    ])


def test_finder_key_goes_to_api_only(tpl, res):
    fns = functions(res)
    api_env = fns["ApiFunction"]["Properties"]["Environment"]["Variables"]
    assert api_env["GEOAPIFY_API_KEY_PARAM"] == {"!Ref": "GeoapifyApiKeyParameterName"}
    assert "GEOAPIFY_API_KEY_PARAM" not in fns["IngestFunction"]["Properties"]["Environment"]["Variables"]
    ingest_res = str(_ssm_resources(fns["IngestFunction"]))
    assert "GeoapifyApiKeyParameterName" not in ingest_res
    p = tpl["Parameters"]["GeoapifyApiKeyParameterName"]
    assert p["Default"] == "/clearair/geoapify-api-key" and p["Type"] == "String"


def test_both_functions_get_the_key_parameter_name_not_the_key(res):
    fns = functions(res)
    for fn in ("IngestFunction", "ApiFunction"):
        assert fns[fn]["Properties"]["Environment"]["Variables"]["OPENAQ_API_KEY_PARAM"] == {"!Ref": "ApiKeyParameterName"}
    assert fns["ApiFunction"]["Properties"]["Environment"]["Variables"]["CLEARAIR_DATA_MODE"] == "stored"


def test_table_matches_store_design(res):
    p = res["Table"]["Properties"]
    assert p["BillingMode"] == "PAY_PER_REQUEST"
    assert [k["AttributeName"] for k in p["KeySchema"]] == ["pk", "sk"]
    assert p["TimeToLiveSpecification"] == {"AttributeName": "ttl", "Enabled": True}
    assert "GlobalSecondaryIndexes" not in p


def test_ingest_runs_on_an_eventbridge_schedule(res):
    events = functions(res)["IngestFunction"]["Properties"]["Events"]
    (ev,) = events.values()
    assert ev["Type"] == "Schedule"
    assert functions(res)["IngestFunction"]["Properties"]["EventInvokeConfig"]["MaximumRetryAttempts"] == 1


def test_public_url_has_both_invoke_permissions(res):
    perms = [r["Properties"] for r in res.values() if r["Type"] == "AWS::Lambda::Permission"]
    assert {p["Action"] for p in perms} == {"lambda:InvokeFunctionUrl", "lambda:InvokeFunction"}
    invoke = next(p for p in perms if p["Action"] == "lambda:InvokeFunction")
    assert invoke["InvokedViaFunctionUrl"] is True
    url = res["ApiFunctionUrl"]["Properties"]
    assert url["AuthType"] == "NONE" and url["Cors"]["AllowMethods"] == ["GET", "HEAD"]


def test_all_four_required_services_present(res):
    types = {r["Type"] for r in res.values()}
    assert {"AWS::DynamoDB::Table", "AWS::Serverless::Function", "AWS::Amplify::App"} <= types
    assert any(e["Type"] == "Schedule" for f in functions(res).values() for e in f["Properties"].get("Events", {}).values())
